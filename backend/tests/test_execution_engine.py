from threading import Event
from typing import Any

import httpx
import pytest

from app.engine.execution_context import (
    ExecutionContext,
    ExecutionDataError,
    redact_sensitive_data,
    resolve_reference,
)
from app.engine.execution_state import (
    ExecutionStatus,
    InvalidStateTransition,
    NodeExecutionStatus,
    ensure_execution_transition,
    ensure_node_transition,
)
from app.engine.node_executors import ExecutionFailure, NodeResult, execute_node
from app.engine.node_registry import validate_node_config
from app.engine.safe_http import (
    SafeHTTPError,
    SSRFProtectedTransport,
    request_json,
    validate_url_credentials,
)
from app.schemas.workflow import GraphNode


def _node(node_type: str, config: dict[str, Any]) -> GraphNode:
    return GraphNode(id="node_1", type=node_type, config=config)


def _context(
    workflow_input: dict[str, Any] | None = None,
    *,
    variables: dict[str, Any] | None = None,
    outputs: dict[str, Any] | None = None,
    current_input: Any = None,
) -> ExecutionContext:
    return ExecutionContext(
        workflow_input=workflow_input or {},
        variables=variables or {},
        node_outputs=outputs or {},
        current_input=current_input,
        cancellation=Event(),
    )


def test_execution_context_resolves_supported_reference_roots_and_arrays() -> None:
    context = _context(
        {"customer_id": "customer-7"},
        variables={"threshold": 9},
        outputs={
            "fetch": {"customer": {"name": "Ada"}, "items": [2, 4]},
            "fetch_array": [2, 4],
        },
        current_input={"items": [{"id": 1}, {"id": 2}]},
    )

    assert resolve_reference("input.customer_id", context) == "customer-7"
    assert resolve_reference("nodes.fetch.output.customer.name", context) == "Ada"
    assert resolve_reference("nodes.fetch.output.items[1]", context) == 4
    assert resolve_reference("nodes.fetch_array.output[0]", context) == 2
    assert resolve_reference("variables.threshold", context) == 9
    assert resolve_reference("$.items[1].id", context) == 2


def test_execution_context_rejects_missing_references_and_redacts_sensitive_values() -> None:
    with pytest.raises(ExecutionDataError, match="could not be resolved"):
        resolve_reference("nodes.missing.output.value", _context())

    assert redact_sensitive_data(
        {"customer": {"api_key": "private", "name": "Ada"}, "items": [{"password": "x"}]}
    ) == {
        "customer": {"api_key": "[REDACTED]", "name": "Ada"},
        "items": [{"password": "[REDACTED]"}],
    }


def test_math_executor_resolves_inputs_and_reports_runtime_divide_by_zero() -> None:
    add = execute_node(
        _node("math", {"operation": "add", "operands": ["input.amount", 3]}),
        _context({"amount": 7}),
    )
    assert add == NodeResult({"value": 10})

    divide = _node("math", {"operation": "divide", "operands": [12, "input.divisor"]})
    assert validate_node_config("math", divide.config) == []
    with pytest.raises(ExecutionFailure, match="Division by zero") as failure:
        execute_node(divide, _context({"divisor": 0}))
    assert failure.value.category == "invalid_input"


def test_conditional_and_json_extraction_use_restricted_references() -> None:
    condition = execute_node(
        _node(
            "condition",
            {"field": "input.approved", "operator": "equals", "value": True},
        ),
        _context({"approved": True}),
    )
    assert condition == NodeResult({"condition": True}, active_handle="true")

    extracted = execute_node(
        _node(
            "extract_json",
            {"json_path": "$.items[1].name", "output_key": "selected"},
        ),
        _context(current_input={"items": [{"name": "one"}, {"name": "two"}]}),
    )
    assert extracted.output == {"selected": "two"}


def test_transform_executor_resolves_mapping_values_without_dynamic_code() -> None:
    result = execute_node(
        _node(
            "transform",
            {
                "operation": "map",
                "mappings": {
                    "customer_name": "input.customer.name",
                    "threshold": "variables.threshold",
                },
            },
        ),
        _context(
            {"customer": {"name": "Ada"}},
            variables={"threshold": 4},
        ),
    )
    assert result.output == {"customer_name": "Ada", "threshold": 4}


def test_execution_state_machine_rejects_transitions_out_of_terminal_states() -> None:
    ensure_execution_transition("pending", ExecutionStatus.RUNNING)
    ensure_node_transition("pending", NodeExecutionStatus.READY)
    with pytest.raises(InvalidStateTransition):
        ensure_execution_transition("succeeded", ExecutionStatus.RUNNING)
    with pytest.raises(InvalidStateTransition):
        ensure_node_transition("failed", NodeExecutionStatus.RUNNING)


def test_ssrf_transport_blocks_private_addresses_and_private_redirects() -> None:
    transport = SSRFProtectedTransport(
        resolver=lambda _host, _port: ["127.0.0.1"],
        inner_transport=httpx.MockTransport(
            lambda _request: httpx.Response(200, json={"ok": True})
        ),
    )
    with pytest.raises(SafeHTTPError) as blocked:
        transport.handle_request(httpx.Request("GET", "https://public.example"))
    assert blocked.value.category == "ssrf_blocked"
    transport.close()

    def mock_public_response(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "93.184.216.34"
        return httpx.Response(
            302,
            headers={"location": "http://127.0.0.1/latest"},
        )

    redirect_transport = SSRFProtectedTransport(
        resolver=lambda host, _port: [
            "127.0.0.1" if host == "127.0.0.1" else "93.184.216.34"
        ],
        inner_transport=httpx.MockTransport(mock_public_response),
    )
    with pytest.raises(SafeHTTPError) as redirect:
        request_json(
            method="GET",
            url="https://public.example/data",
            headers={},
            body=None,
            timeout_seconds=2,
            transport=redirect_transport,
        )
    assert redirect.value.category == "ssrf_blocked"
    redirect_transport.close()


def test_http_request_pins_public_host_and_parses_bounded_json_response() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "93.184.216.34"
        assert request.headers["host"] == "api.example"
        return httpx.Response(
            200,
            headers={"content-type": "application/json"},
            json={"customer": {"id": 4}},
        )

    transport = SSRFProtectedTransport(
        resolver=lambda _host, _port: ["93.184.216.34"],
        inner_transport=httpx.MockTransport(respond),
    )
    result = request_json(
        method="POST",
        url="https://api.example/customers",
        headers={"Content-Type": "application/json"},
        body={"name": "Ada"},
        timeout_seconds=2,
        transport=transport,
    )
    assert result == {
        "status_code": 200,
        "headers": {"content-type": "application/json"},
        "body": {"customer": {"id": 4}},
    }
    transport.close()


def test_sensitive_redaction_covers_token_variants() -> None:
    assert redact_sensitive_data(
        {
            "id_token": "token-value",
            "session_token": "session-value",
            "api_token": "api-value",
            "bearer_token": "bearer-value",
            "private_key": "key-value",
            "x_amz_security_token": "aws-value",
            "safe": "visible",
        }
    ) == {
        "id_token": "[REDACTED]",
        "session_token": "[REDACTED]",
        "api_token": "[REDACTED]",
        "bearer_token": "[REDACTED]",
        "private_key": "[REDACTED]",
        "x_amz_security_token": "[REDACTED]",
        "safe": "visible",
    }


def test_http_destination_rejects_encoded_and_case_insensitive_credential_queries() -> None:
    rejected = [
        "https://public.example/?API_TOKEN=secret",
        "https://public.example/?id_token=secret",
        "https://public.example/?session_token",
        "https://public.example/?%2561pi_token=secret",
    ]
    for url in rejected:
        assert validate_node_config("http_request", {"method": "GET", "url": url})
        with pytest.raises(SafeHTTPError, match="credential parameters"):
            validate_url_credentials(url)

    assert not validate_node_config(
        "http_request",
        {"method": "GET", "url": "https://public.example/?customer_id=42"},
    )


def test_http_timeout_is_returned_as_structured_failure() -> None:
    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("controlled timeout", request=request)

    with pytest.raises(SafeHTTPError) as failure:
        request_json(
            method="GET",
            url="https://api.example/slow",
            headers={},
            body=None,
            timeout_seconds=1,
            transport=httpx.MockTransport(timeout),
        )
    assert failure.value.category == "timeout"
