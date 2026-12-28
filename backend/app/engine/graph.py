from collections import deque


class GraphValidationError(ValueError):
    pass


TRIGGER_TYPES = {"manual_trigger", "scheduled_trigger", "webhook_trigger"}
SUPPORTED_TYPES = TRIGGER_TYPES | {
    "http_request",
    "transform",
    "extract_json",
    "math",
    "delay",
    "notification",
    "create_record",
    "condition",
    "parallel",
    "join",
    "approval",
    "end",
}


def validate_dag(
    nodes: list[dict[str, object]],
    edges: list[dict[str, object]],
) -> list[str]:
    ordered_ids: list[str] = []
    for node in nodes:
        node_id = node.get("id")
        if not isinstance(node_id, str) or not node_id:
            raise GraphValidationError("Every node must have a non-empty string id")
        ordered_ids.append(node_id)
    node_ids = set(ordered_ids)
    if len(node_ids) != len(ordered_ids):
        raise GraphValidationError("Duplicate node identifiers")

    adjacency: dict[str, list[str]] = {node_id: [] for node_id in ordered_ids}
    indegree = {node_id: 0 for node_id in ordered_ids}
    for edge in edges:
        source = edge.get("source")
        target = edge.get("target")
        if not isinstance(source, str) or not isinstance(target, str):
            raise GraphValidationError("Edge source and target must be string node ids")
        if source not in node_ids or target not in node_ids:
            raise GraphValidationError("Edge references an unknown node")
        adjacency[source].append(target)
        indegree[target] += 1

    queue = deque(node_id for node_id in ordered_ids if indegree[node_id] == 0)
    order: list[str] = []
    while queue:
        node_id = queue.popleft()
        order.append(node_id)
        for target in adjacency[node_id]:
            indegree[target] -= 1
            if indegree[target] == 0:
                queue.append(target)

    if len(order) != len(ordered_ids):
        raise GraphValidationError("Workflow graph contains a cycle")
    return order


def validate_workflow(
    nodes: list[dict[str, object]],
    edges: list[dict[str, object]],
) -> list[str]:
    order = validate_dag(nodes, edges)
    for node in nodes:
        if node.get("type") not in SUPPORTED_TYPES:
            raise GraphValidationError(f"Unsupported node type: {node.get('type')}")

    triggers: list[str] = []
    for node in nodes:
        node_id = node.get("id")
        if node.get("type") in TRIGGER_TYPES and isinstance(node_id, str):
            triggers.append(node_id)
    if len(triggers) != 1:
        raise GraphValidationError("Workflow must contain exactly one supported trigger")

    adjacency: dict[str, list[str]] = {node_id: [] for node_id in order}
    for edge in edges:
        source = edge.get("source")
        target = edge.get("target")
        if not isinstance(source, str) or not isinstance(target, str):
            raise GraphValidationError("Edge source and target must be string node ids")
        adjacency[source].append(target)
    reachable: set[str] = set()
    queue = deque([triggers[0]])
    while queue:
        node_id = queue.popleft()
        if node_id in reachable:
            continue
        reachable.add(node_id)
        queue.extend(adjacency[node_id])
    if reachable != set(adjacency):
        raise GraphValidationError("Every node must be reachable from the workflow trigger")
    return order
