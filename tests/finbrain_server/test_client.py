import json

import httpx
import pytest

from clients.finbrain_server.client import (
    FinbrainServerClient,
    build_client_from_env,
)
from clients.finbrain_server.errors import FinbrainServerError
from clients.finbrain_server.token_provider import (
    ServiceAccountTokenProvider,
    StaticTokenProvider,
)

BASE_URL = "https://fb.test/"
EMAIL_FOR_TESTS = "service@example.com"


def _client_with(
    handler: object,
    token: str | None = "token-123",
) -> FinbrainServerClient:
    return FinbrainServerClient(
        BASE_URL,
        StaticTokenProvider(token),
        transport=httpx.MockTransport(handler),
    )


def test_get_sends_query_params_without_none_values() -> None:
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"ok": True})

    result = _client_with(handler).get(
        "/api/v1/assets/PETR4.SA/risk",
        {"period": "1y", "benchmark": None},
    )

    assert result == {"ok": True}
    assert seen[0].method == "GET"
    assert seen[0].url.path == "/api/v1/assets/PETR4.SA/risk"
    assert dict(seen[0].url.params) == {"period": "1y"}


def test_get_sends_the_bearer_token() -> None:
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={})

    _client_with(handler).get("/api/v1/health")

    assert seen[0].headers["Authorization"] == "Bearer token-123"


def test_request_without_token_has_no_authorization_header() -> None:
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={})

    _client_with(handler, token=None).get("/api/v1/health")

    assert "Authorization" not in seen[0].headers


def test_post_sends_json_body() -> None:
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"risk": 0.2})

    result = _client_with(handler).post(
        "/api/v1/portfolio/risk",
        {"positions": [{"ticker": "PETR4.SA", "weight": 1.0}]},
    )

    assert result == {"risk": 0.2}
    assert seen[0].method == "POST"
    assert seen[0].url.path == "/api/v1/portfolio/risk"
    assert json.loads(seen[0].read()) == {
        "positions": [{"ticker": "PETR4.SA", "weight": 1.0}]
    }


def test_error_status_raises_with_server_detail() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"detail": "Ticker not found"})

    with pytest.raises(FinbrainServerError) as error:
        _client_with(handler).get("/api/v1/assets/XXXX/risk")

    assert "HTTP 404" in str(error.value)
    assert "Ticker not found" in str(error.value)


def test_error_status_without_json_uses_the_raw_text() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(502, text="Bad gateway")

    with pytest.raises(FinbrainServerError, match="Bad gateway"):
        _client_with(handler).get("/api/v1/health")


def test_unreachable_server_raises_finbrain_server_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(FinbrainServerError, match="could not be reached"):
        _client_with(handler).get("/api/v1/health")


def test_success_with_non_json_body_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="not json")

    with pytest.raises(FinbrainServerError, match="not JSON"):
        _client_with(handler).get("/api/v1/health")


def test_build_client_prefers_static_token() -> None:
    client = build_client_from_env(
        {
            "FINBRAIN_SERVER_TOKEN": "static",
            "FINBRAIN_SERVICE_EMAIL": EMAIL_FOR_TESTS,
            "FINBRAIN_SERVICE_PASSWORD": "pw",
        }
    )

    assert isinstance(client._token_provider, StaticTokenProvider)
    assert client._token_provider.get_token() == "static"


def test_build_client_uses_service_account_when_credentials_are_set() -> None:
    client = build_client_from_env(
        {
            "FINBRAIN_SERVICE_EMAIL": EMAIL_FOR_TESTS,
            "FINBRAIN_SERVICE_PASSWORD": "pw",
            "AUTH_SERVICE_URL": "https://auth.custom",
        }
    )

    assert isinstance(client._token_provider, ServiceAccountTokenProvider)


def test_build_client_without_credentials_sends_no_token() -> None:
    client = build_client_from_env({})

    assert isinstance(client._token_provider, StaticTokenProvider)
    assert client._token_provider.get_token() is None


def test_build_client_reads_server_url_from_environment() -> None:
    client = build_client_from_env({"FINBRAIN_SERVER_URL": "https://x.test/"})

    assert str(client._http.base_url) == "https://x.test"
