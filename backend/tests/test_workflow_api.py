from fastapi.testclient import TestClient

from app.main import app


def test_validation_endpoint_returns_order_and_validation_errors():
    client = TestClient(app)
    nodes = [
        {"id": "trigger", "type": "manual_trigger"},
        {"id": "action", "type": "transform"},
    ]
    valid = client.post(
        "/api/v1/workflows/validate",
        json={"nodes": nodes, "edges": [{"source": "trigger", "target": "action"}]},
    )
    assert valid.status_code == 200
    assert valid.json() == {
        "valid": True,
        "topological_order": ["trigger", "action"],
        "error": None,
    }

    cycle = client.post(
        "/api/v1/workflows/validate",
        json={
            "nodes": nodes,
            "edges": [
                {"source": "trigger", "target": "action"},
                {"source": "action", "target": "trigger"},
            ],
        },
    )
    assert cycle.status_code == 200
    assert cycle.json()["valid"] is False
    assert cycle.json()["error"] == "Workflow graph contains a cycle"
