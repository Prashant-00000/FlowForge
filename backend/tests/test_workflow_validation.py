from app.engine.node_registry import validate_node_config
from app.engine.validation import validate_workflow_definition
from app.schemas.workflow import WorkflowDefinition


def graph(nodes: list[dict[str, object]], edges: list[dict[str, object]]) -> WorkflowDefinition:
    return WorkflowDefinition.model_validate(
        {"nodes": nodes, "edges": edges, "variables": []}
    )


def node(node_id: str, node_type: str, config: dict[str, object] | None = None) -> dict[str, object]:
    return {"id": node_id, "type": node_type, "config": config or {}}


def edge(
    edge_id: str,
    source: str,
    target: str,
    handle: str | None = None,
) -> dict[str, object]:
    result: dict[str, object] = {"id": edge_id, "source": source, "target": target}
    if handle:
        result["sourceHandle"] = handle
    return result


def test_valid_graph_returns_a_topological_order() -> None:
    result = validate_workflow_definition(
        graph(
            [node("start", "manual_trigger"), node("finish", "end")],
            [edge("start-finish", "start", "finish")],
        )
    )
    assert result.valid is True
    assert result.topological_order == ["start", "finish"]


def test_cycle_invalid_edge_duplicate_edge_and_unreachable_node_are_reported() -> None:
    result = validate_workflow_definition(
        graph(
            [
                node("start", "manual_trigger"),
                node("finish", "end"),
                node("orphan", "end"),
            ],
            [
                edge("first", "start", "finish"),
                edge("duplicate", "start", "finish"),
                edge("cycle", "finish", "start"),
                edge("missing", "unknown", "orphan"),
            ],
        )
    )
    codes = {issue.code for issue in result.errors}
    assert result.valid is False
    assert {"duplicate_edge", "cycle_detected", "invalid_edge_reference", "unreachable_node"} <= codes
    assert result.topological_order == []


def test_duplicate_node_ids_and_self_loops_are_reported() -> None:
    result = validate_workflow_definition(
        graph(
            [
                node("start", "manual_trigger"),
                node("start", "manual_trigger"),
                node("finish", "end"),
            ],
            [
                edge("loop", "start", "start"),
                edge("finish", "start", "finish"),
            ],
        )
    )
    codes = {issue.code for issue in result.errors}
    assert {"duplicate_node", "self_loop"} <= codes


def test_conditional_requires_two_labeled_branches_and_valid_config() -> None:
    result = validate_workflow_definition(
        graph(
            [
                node("start", "manual_trigger"),
                node("condition", "condition", {"field": "$.order.status", "operator": "equals", "value": "ready"}),
                node("finish", "end"),
            ],
            [
                edge("start-condition", "start", "condition"),
                edge("true-path", "condition", "finish", "true"),
                edge("false-path", "condition", "finish", "false"),
            ],
        )
    )
    assert result.valid is True

    invalid = validate_workflow_definition(
        graph(
            [node("start", "manual_trigger"), node("condition", "condition", {})],
            [edge("start-condition", "start", "condition")],
        )
    )
    codes = {issue.code for issue in invalid.errors}
    assert {"condition_branches", "invalid_node_config", "terminal_missing"} <= codes


def test_parallel_branches_must_converge_at_the_matching_join() -> None:
    result = validate_workflow_definition(
        graph(
            [
                node("start", "manual_trigger"),
                node("fork", "parallel", {"branch_count": 2}),
                node("left", "delay", {"seconds": 1}),
                node("right", "delay", {"seconds": 2}),
                node("join", "join", {"parallel_node_id": "fork"}),
                node("finish", "end"),
            ],
            [
                edge("start-fork", "start", "fork"),
                edge("fork-left", "fork", "left", "branch_1"),
                edge("fork-right", "fork", "right", "branch_2"),
                edge("left-join", "left", "join"),
                edge("right-join", "right", "join"),
                edge("join-finish", "join", "finish"),
            ],
        )
    )
    assert result.valid is True

    disconnected_branch = validate_workflow_definition(
        graph(
            [
                node("start", "manual_trigger"),
                node("fork", "parallel", {"branch_count": 2}),
                node("left", "delay", {"seconds": 1}),
                node("right", "delay", {"seconds": 2}),
                node("join", "join", {"parallel_node_id": "fork"}),
                node("finish", "end"),
            ],
            [
                edge("start-fork", "start", "fork"),
                edge("fork-left", "fork", "left", "branch_1"),
                edge("fork-right", "fork", "right", "branch_2"),
                edge("left-join", "left", "join"),
                edge("join-finish", "join", "finish"),
            ],
        )
    )
    assert "parallel_branch_not_joined" in {issue.code for issue in disconnected_branch.errors}


def test_node_registry_rejects_bad_schedules_and_embedded_http_secrets() -> None:
    assert validate_node_config(
        "scheduled_trigger",
        {"cron": "60 * * * *", "timezone": "UTC"},
    )
    for query in (
        "access_token=secret",
        "refresh_token=secret",
        "client_secret=secret",
    ):
        assert validate_node_config(
            "http_request",
            {"method": "GET", "url": f"https://example.test/?{query}"},
        )
    assert validate_node_config(
        "math",
        {"operation": "add", "operands": [True, 1]},
    )
