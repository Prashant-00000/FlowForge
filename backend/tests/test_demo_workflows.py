import json
from pathlib import Path

from app.engine.validation import validate_workflow_definition
from app.schemas.workflow import WorkflowDefinition


def test_all_documented_demo_workflows_are_valid_definitions() -> None:
    examples = Path(__file__).parents[2] / "docs" / "examples" / "workflows"
    files = sorted(examples.glob("*.json"))
    assert len(files) == 5

    for path in files:
        payload = json.loads(path.read_text(encoding="utf-8"))
        definition = WorkflowDefinition.model_validate(
            {key: payload[key] for key in ("nodes", "edges", "variables")}
        )
        result = validate_workflow_definition(definition)
        assert result.valid, f"{path.name}: {[issue.model_dump() for issue in result.errors]}"
