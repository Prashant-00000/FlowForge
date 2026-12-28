from collections import defaultdict, deque

from app.engine.node_registry import TRIGGER_TYPES, NodeType, validate_node_config
from app.schemas.workflow import GraphValidationIssue, GraphValidationResponse, WorkflowDefinition


def validate_workflow_definition(definition: WorkflowDefinition) -> GraphValidationResponse:
    errors: list[GraphValidationIssue] = []

    def add_error(
        code: str,
        message: str,
        *,
        node_id: str | None = None,
        edge_id: str | None = None,
    ) -> None:
        errors.append(
            GraphValidationIssue(code=code, message=message, node_id=node_id, edge_id=edge_id)
        )

    nodes = [node.model_dump() for node in definition.nodes]
    edges = [edge.model_dump(by_alias=True) for edge in definition.edges]
    node_by_id: dict[str, dict[str, object]] = {}
    duplicate_node_ids: set[str] = set()
    for node in nodes:
        node_id = str(node["id"])
        if node_id in node_by_id:
            duplicate_node_ids.add(node_id)
            add_error(
                "duplicate_node",
                f"Node identifier '{node_id}' is duplicated",
                node_id=node_id,
            )
        else:
            node_by_id[node_id] = node

    node_ids = set(node_by_id)
    outgoing: dict[str, list[dict[str, object]]] = defaultdict(list)
    adjacency: dict[str, list[str]] = {node_id: [] for node_id in node_ids}
    reverse: dict[str, list[str]] = {node_id: [] for node_id in node_ids}
    edge_signatures: set[tuple[object, ...]] = set()
    edge_ids: set[str] = set()
    indegree = {node_id: 0 for node_id in node_ids}

    for edge in edges:
        edge_id = str(edge["id"])
        if edge_id in edge_ids:
            add_error("duplicate_edge_id", f"Edge identifier '{edge_id}' is duplicated", edge_id=edge_id)
        edge_ids.add(edge_id)
        source = str(edge["source"])
        target = str(edge["target"])
        source_handle = edge.get("sourceHandle")
        target_handle = edge.get("targetHandle")
        signature = (source, target, source_handle, target_handle)
        if signature in edge_signatures:
            add_error("duplicate_edge", "Duplicate edge connection", edge_id=edge_id)
        edge_signatures.add(signature)
        if source not in node_ids or target not in node_ids:
            add_error(
                "invalid_edge_reference",
                "Edge source or target references a missing node",
                edge_id=edge_id,
            )
            continue
        if source == target:
            add_error("self_loop", "A node cannot connect to itself", node_id=source, edge_id=edge_id)
        outgoing[source].append(edge)
        adjacency[source].append(target)
        reverse[target].append(source)
        indegree[target] += 1

    triggers: list[str] = []
    for node_id, node in node_by_id.items():
        node_type = str(node["type"])
        try:
            parsed_type = NodeType(node_type)
        except ValueError:
            add_error(
                "unsupported_node_type",
                f"Unsupported node type: {node_type}",
                node_id=node_id,
            )
            continue
        if parsed_type in TRIGGER_TYPES:
            triggers.append(node_id)
        config = node["config"]
        if isinstance(config, dict):
            for message in validate_node_config(node_type, config):
                add_error("invalid_node_config", message, node_id=node_id)
        else:
            add_error("invalid_node_config", "Node configuration must be an object", node_id=node_id)

    if len(triggers) != 1:
        add_error("trigger_count", "Workflow must contain exactly one supported trigger")

    queue = deque(node_id for node_id in node_ids if indegree[node_id] == 0)
    remaining_indegree = indegree.copy()
    topological_order: list[str] = []
    while queue:
        node_id = queue.popleft()
        topological_order.append(node_id)
        for target in adjacency[node_id]:
            remaining_indegree[target] -= 1
            if remaining_indegree[target] == 0:
                queue.append(target)
    has_cycle = len(topological_order) != len(node_ids)
    if has_cycle:
        add_error("cycle_detected", "Workflow graph contains a cycle")

    if len(triggers) == 1:
        trigger_id = triggers[0]
        if indegree[trigger_id] > 0:
            add_error(
                "trigger_has_input",
                "The workflow trigger cannot have incoming edges",
                node_id=trigger_id,
            )
        reachable: set[str] = set()
        queue = deque([trigger_id])
        while queue:
            node_id = queue.popleft()
            if node_id in reachable:
                continue
            reachable.add(node_id)
            queue.extend(adjacency[node_id])
        for node_id in node_ids - reachable:
            add_error(
                "unreachable_node",
                "Node is not reachable from the workflow trigger",
                node_id=node_id,
            )

    undirected: dict[str, list[str]] = {node_id: [] for node_id in node_ids}
    for source, targets in adjacency.items():
        for target in targets:
            undirected[source].append(target)
            undirected[target].append(source)
    unvisited = set(node_ids)
    component_roots: list[str] = []
    while unvisited:
        root = next(iter(unvisited))
        component_roots.append(root)
        queue = deque([root])
        unvisited.remove(root)
        while queue:
            node_id = queue.popleft()
            for neighbor in undirected[node_id]:
                if neighbor in unvisited:
                    unvisited.remove(neighbor)
                    queue.append(neighbor)
    if len(component_roots) > 1:
        for root in component_roots[1:]:
            add_error(
                "disconnected_component",
                "Workflow graph contains a disconnected component",
                node_id=root,
            )

    end_nodes = {
        node_id for node_id, node in node_by_id.items() if str(node["type"]) == NodeType.END
    }
    if not end_nodes:
        add_error("terminal_missing", "Workflow must contain at least one End node")
    for node_id in node_ids:
        node_type = str(node_by_id[node_id]["type"])
        destinations = outgoing[node_id]
        if node_type == NodeType.END and destinations:
            add_error("end_has_outgoing", "End nodes cannot have outgoing edges", node_id=node_id)
        elif not destinations and node_type != NodeType.END:
            add_error("terminal_invalid", "Every terminal path must end at an End node", node_id=node_id)

    parallel_nodes = {
        node_id for node_id, node in node_by_id.items() if node["type"] == NodeType.PARALLEL
    }
    joins_by_parallel: dict[str, list[str]] = defaultdict(list)
    for node_id, node in node_by_id.items():
        node_type = str(node["type"])
        if node_type == NodeType.CONDITION:
            handles = [
                edge.get("sourceHandle") or edge.get("label")
                for edge in outgoing[node_id]
            ]
            if len(handles) != 2 or set(handles) != {"true", "false"}:
                add_error(
                    "condition_branches",
                    "Conditional nodes require exactly one true and one false branch",
                    node_id=node_id,
                )
        elif node_type == NodeType.PARALLEL:
            branch_count = node["config"].get("branch_count") if isinstance(node["config"], dict) else None
            handles = [edge.get("sourceHandle") for edge in outgoing[node_id]]
            expected = {f"branch_{index}" for index in range(1, branch_count + 1)} if isinstance(
                branch_count, int
            ) else set()
            if not expected or len(handles) != branch_count or set(handles) != expected:
                add_error(
                    "parallel_branches",
                    "Parallel nodes require the configured number of uniquely labeled branch handles",
                    node_id=node_id,
                )
        elif node_type == NodeType.JOIN:
            config = node["config"] if isinstance(node["config"], dict) else {}
            parallel_id = config.get("parallel_node_id")
            if not isinstance(parallel_id, str) or parallel_id not in parallel_nodes:
                add_error(
                    "join_parallel_missing",
                    "Join must reference an existing parallel node",
                    node_id=node_id,
                )
            else:
                joins_by_parallel[parallel_id].append(node_id)

    for parallel_id in parallel_nodes:
        join_ids = joins_by_parallel.get(parallel_id, [])
        if len(join_ids) != 1:
            add_error(
                "parallel_join_count",
                "Each parallel node must have exactly one matching Join",
                node_id=parallel_id,
            )
            continue
        join_id = join_ids[0]
        ancestors = {join_id}
        queue = deque([join_id])
        while queue:
            node_id = queue.popleft()
            for parent_id in reverse[node_id]:
                if parent_id not in ancestors:
                    ancestors.add(parent_id)
                    queue.append(parent_id)
        for edge in outgoing[parallel_id]:
            target = str(edge["target"])
            if target not in ancestors:
                add_error(
                    "parallel_branch_not_joined",
                    "Every parallel branch must reach its matching Join",
                    node_id=parallel_id,
                    edge_id=str(edge["id"]),
                )

    return GraphValidationResponse(
        valid=not errors,
        topological_order=topological_order if not has_cycle else [],
        errors=errors,
    )
