import pytest

from app.engine.graph import GraphValidationError, validate_dag, validate_workflow


def test_validate_dag_returns_topological_order():
    nodes = [{"id": "trigger"}, {"id": "action"}]
    edges = [{"source": "trigger", "target": "action"}]
    assert validate_dag(nodes, edges) == ["trigger", "action"]


def test_validate_dag_rejects_cycle():
    nodes = [{"id": "a"}, {"id": "b"}]
    edges = [{"source": "a", "target": "b"}, {"source": "b", "target": "a"}]
    with pytest.raises(GraphValidationError):
        validate_dag(nodes, edges)


def test_validate_workflow_requires_one_trigger_and_reachable_nodes():
    nodes = [
        {"id": "trigger", "type": "manual_trigger"},
        {"id": "action", "type": "http_request"},
    ]
    edges = [{"source": "trigger", "target": "action"}]
    assert validate_workflow(nodes, edges) == ["trigger", "action"]

    with pytest.raises(GraphValidationError, match="reachable"):
        validate_workflow(nodes + [{"id": "orphan", "type": "end"}], edges)


def test_validate_workflow_rejects_missing_or_unsupported_trigger():
    with pytest.raises(GraphValidationError, match="exactly one"):
        validate_workflow([{"id": "action", "type": "http_request"}], [])

    with pytest.raises(GraphValidationError, match="Unsupported"):
        validate_workflow([{"id": "trigger", "type": "custom"}], [])


def test_validate_dag_reports_malformed_edges_instead_of_type_errors():
    with pytest.raises(GraphValidationError, match="must be string"):
        validate_dag([{"id": "trigger"}], [{"source": [], "target": "trigger"}])
