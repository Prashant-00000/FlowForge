from fastapi import APIRouter

from app.engine.graph import GraphValidationError
from app.engine.graph import validate_workflow as validate_definition
from app.schemas.workflow import LegacyWorkflowDefinition, WorkflowValidationResponse

router = APIRouter(prefix="/workflows", tags=["workflows"])


@router.post("/validate", response_model=WorkflowValidationResponse)
def validate_workflow(definition: LegacyWorkflowDefinition) -> WorkflowValidationResponse:
    try:
        order = validate_definition(definition.nodes, definition.edges)
        return WorkflowValidationResponse(valid=True, topological_order=order)
    except (GraphValidationError, KeyError) as exc:
        return WorkflowValidationResponse(valid=False, error=str(exc))
