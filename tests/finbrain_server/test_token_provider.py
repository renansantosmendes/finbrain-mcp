import json
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import pytest

from clients.finbrain_server.errors import FinbrainServerError
from clients.finbrain_server.token_provider import (
    ServiceAccountTokenProvider,
    StaticTokenProvider,
)

AUTH_URL = "https://auth.test"
EMAIL = "service@example.com"
PASSWORD = "Sup3r-Secret-Password"


def _session_payload(
    access_token: str,
    refresh_token: str,
    expires_in: timedelta,
) -> dict[str, Any]:
    expires_at = datetime.now(timezone.utc) + expires_in
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "access_token_expires_at": expires_at.isoformat(),
        "refresh_token": refresh_token,
        "refresh_token_expires_at": (
            expires_at + timedelta(days=7)
        ).isoformat(),
    }


def _provider_with(
    handler: Any,
) -> ServiceAccountTokenProvider:
    return ServiceAccountTokenProvider(
        AUTH_URL,
        EMAIL,
        PASSWORD,
        transport=httpx.MockTransport(handler),
    )


def test_static_provider_returns_the_token() -> None:
    assert StaticTokenProvider("abc").get_token() == "abc"


@pytest.mark.parametrize("token", [None, ""])
def test_static_provider_without_token_returns_none(token: str | None) -> None:
    assert StaticTokenProvider(token).get_token() is None


def test_service_account_logs_in_with_finbrain_application() -> None:
    seen_bodies = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/auth/login"
        seen_bodies.append(json.loads(request.content))
        return httpx.Response(
            200,
            json=_session_payload("access-1", "refresh-1", timedelta(minutes=15)),
        )

    provider = _provider_with(handler)

    assert provider.get_token() == "access-1"
    assert seen_bodies == [
        {"email": EMAIL, "password": PASSWORD, "application": "finbrain"}
    ]


def test_service_account_reuses_a_fresh_token_without_new_requests() -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(
            200,
            json=_session_payload("access-1", "refresh-1", timedelta(minutes=15)),
        )

    provider = _provider_with(handler)
    provider.get_token()
    provider.get_token()

    assert calls == ["/api/v1/auth/login"]


def test_service_account_refreshes_when_access_token_is_about_to_expire() -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append((request.url.path, body))
        if request.url.path == "/api/v1/auth/login":
            return httpx.Response(
                200,
                json=_session_payload("access-1", "refresh-1", timedelta(seconds=10)),
            )
        return httpx.Response(
            200,
            json=_session_payload("access-2", "refresh-2", timedelta(minutes=15)),
        )

    provider = _provider_with(handler)
    provider.get_token()

    assert provider.get_token() == "access-2"
    assert calls[1] == ("/api/v1/auth/refresh", {"refresh_token": "refresh-1"})


def test_service_account_logs_in_again_when_refresh_fails() -> None:
    paths = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if request.url.path == "/api/v1/auth/refresh":
            return httpx.Response(401, json={"detail": "revoked"})
        return httpx.Response(
            200,
            json=_session_payload(
                f"access-{len(paths)}",
                "refresh",
                timedelta(seconds=10),
            ),
        )

    provider = _provider_with(handler)
    provider.get_token()
    provider.get_token()

    assert paths == [
        "/api/v1/auth/login",
        "/api/v1/auth/refresh",
        "/api/v1/auth/login",
    ]


def test_login_rejection_raises_without_leaking_the_password() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"detail": "invalid credentials"})

    provider = _provider_with(handler)

    with pytest.raises(FinbrainServerError) as error:
        provider.get_token()

    assert "HTTP 401" in str(error.value)
    assert PASSWORD not in str(error.value)


def test_unreachable_auth_service_raises_finbrain_server_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    provider = _provider_with(handler)

    with pytest.raises(FinbrainServerError, match="could not be reached"):
        provider.get_token()


def test_session_without_access_token_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"unexpected": True})

    provider = _provider_with(handler)

    with pytest.raises(FinbrainServerError, match="expected tokens"):
        provider.get_token()


def test_non_json_session_body_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>")

    provider = _provider_with(handler)

    with pytest.raises(FinbrainServerError, match="not JSON"):
        provider.get_token()
