import ipaddress
import json
import re
import socket
from collections.abc import Callable, Sequence
from urllib.parse import parse_qsl, unquote, urljoin, urlsplit

import httpx

MAX_HTTP_RESPONSE_BYTES = 1024 * 1024
MAX_HTTP_REDIRECTS = 3
_SENSITIVE_QUERY_NAME = re.compile(
    r"(?:password|passwd|passcode|secret|private[_-]?key|api[_-]?(?:key|token)|"
    r"(?:access|refresh|id|session|bearer|auth(?:entication)?|x[-_]?access)[_-]?token|"
    r"authorization|credential|client[_-]?secret|security[_-]?token)",
    re.IGNORECASE,
)


def validate_url_credentials(url: str) -> None:
    parts = urlsplit(url)
    for raw_name, _ in parse_qsl(parts.query, keep_blank_values=True):
        name = raw_name
        for _ in range(3):
            decoded = unquote(name)
            if decoded == name:
                break
            name = decoded
        if _SENSITIVE_QUERY_NAME.search(name):
            raise SafeHTTPError("ssrf_blocked", "HTTP destination URL contains credential parameters")


class SafeHTTPError(ValueError):
    def __init__(self, category: str, message: str) -> None:
        super().__init__(message)
        self.category = category
        self.message = message


def _system_resolve(host: str, port: int) -> list[str]:
    records = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(record[4][0]) for record in records))


class SSRFProtectedTransport(httpx.BaseTransport):
    def __init__(
        self,
        *,
        resolver: Callable[[str, int], Sequence[str]] = _system_resolve,
        inner_transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._resolver = resolver
        self._inner = inner_transport or httpx.HTTPTransport(
            trust_env=False,
            retries=0,
        )

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host.rstrip(".").lower()
        if (
            not host
            or host == "localhost"
            or host.endswith((".localhost", ".local", ".internal"))
        ):
            raise SafeHTTPError("ssrf_blocked", "HTTP destination is not publicly routable")

        port = request.url.port or (443 if request.url.scheme == "https" else 80)
        try:
            resolved = self._resolver(host, port)
            addresses = [ipaddress.ip_address(address) for address in resolved]
        except (OSError, ValueError) as exc:
            raise SafeHTTPError("http_request_failure", "HTTP destination could not be resolved") from exc
        if not addresses or any(not address.is_global for address in addresses):
            raise SafeHTTPError("ssrf_blocked", "HTTP destination is not publicly routable")

        pinned = str(addresses[0])
        rewritten_url = request.url.copy_with(host=pinned)
        headers = request.headers.copy()
        original_host = host
        if ":" in original_host:
            original_host = f"[{original_host}]"
        default_port = 443 if request.url.scheme == "https" else 80
        if port != default_port:
            original_host = f"{original_host}:{port}"
        headers["Host"] = original_host
        extensions = dict(request.extensions)
        if request.url.scheme == "https":
            extensions["sni_hostname"] = request.url.raw_host
        pinned_request = httpx.Request(
            request.method,
            rewritten_url,
            headers=headers,
            content=request.stream,
            extensions=extensions,
        )
        return self._inner.handle_request(pinned_request)

    def close(self) -> None:
        self._inner.close()


def _validate_destination(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password:
        raise SafeHTTPError("ssrf_blocked", "HTTP destination URL is invalid")
    if parts.fragment:
        raise SafeHTTPError("ssrf_blocked", "HTTP destination URL cannot contain a fragment")
    validate_url_credentials(url)


def _bounded_body(response: httpx.Response) -> bytes:
    chunks: list[bytes] = []
    length = 0
    try:
        for chunk in response.iter_bytes():
            length += len(chunk)
            if length > MAX_HTTP_RESPONSE_BYTES:
                raise SafeHTTPError("http_request_failure", "HTTP response exceeded the size limit")
            chunks.append(chunk)
    except httpx.TimeoutException as exc:
        raise SafeHTTPError("timeout", "HTTP request timed out") from exc
    return b"".join(chunks)


def request_json(
    *,
    method: str,
    url: str,
    headers: dict[str, str],
    body: object | None,
    timeout_seconds: int,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, object]:
    current_url = url
    current_method = method
    current_body = body
    _validate_destination(current_url)
    try:
        with httpx.Client(
            transport=transport or SSRFProtectedTransport(),
            timeout=httpx.Timeout(timeout_seconds, connect=min(timeout_seconds, 10)),
            follow_redirects=False,
            trust_env=False,
        ) as client:
            for redirect_count in range(MAX_HTTP_REDIRECTS + 1):
                _validate_destination(current_url)
                with client.stream(
                    current_method,
                    current_url,
                    headers=headers,
                    json=current_body if current_method not in {"GET", "DELETE"} else None,
                ) as response:
                    if response.status_code in {301, 302, 303, 307, 308}:
                        location = response.headers.get("location")
                        if not location or redirect_count == MAX_HTTP_REDIRECTS:
                            raise SafeHTTPError(
                                "http_request_failure",
                                "HTTP redirect could not be followed safely",
                            )
                        current_url = urljoin(current_url, location)
                        if response.status_code == 303 or (
                            response.status_code in {301, 302} and current_method == "POST"
                        ):
                            current_method = "GET"
                            current_body = None
                        continue

                    if not 200 <= response.status_code < 300:
                        raise SafeHTTPError(
                            "http_request_failure",
                            f"HTTP request returned status {response.status_code}",
                        )
                    body_bytes = _bounded_body(response)
                    content_type = response.headers.get("content-type", "").lower()
                    try:
                        if "json" in content_type:
                            parsed_body: object = json.loads(body_bytes)
                        else:
                            parsed_body = body_bytes.decode("utf-8", errors="replace")
                    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                        raise SafeHTTPError(
                            "http_request_failure",
                            "HTTP response body could not be parsed",
                        ) from exc
                    return {
                        "status_code": response.status_code,
                        "headers": {
                            "content-type": response.headers.get("content-type", ""),
                        },
                        "body": parsed_body,
                    }
    except SafeHTTPError:
        raise
    except httpx.TimeoutException as exc:
        raise SafeHTTPError("timeout", "HTTP request timed out") from exc
    except httpx.RequestError as exc:
        raise SafeHTTPError("http_request_failure", "HTTP request could not be completed") from exc
    raise SafeHTTPError("http_request_failure", "HTTP redirect limit was exceeded")
