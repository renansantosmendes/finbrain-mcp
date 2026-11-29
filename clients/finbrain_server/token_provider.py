"""Access tokens used by the MCP server to call finbrain-server."""

from datetime import datetime, timedelta, timezone
from typing import Any, Protocol

import httpx

from clients.finbrain_server.errors import FinbrainServerError

APPLICATION_NAME = "finbrain"
REFRESH_MARGIN = timedelta(seconds=60)
AUTH_TIMEOUT_SECONDS = 30.0


class AccessTokenProvider(Protocol):
    """Source of the bearer token sent with every finbrain-server request."""

    def get_token(self) -> str | None:
        """Return a token that is valid right now.

        Returns
        -------
        str | None
            Bearer token, or None when the requests should be sent without
            an ``Authorization`` header.
        """
        ...


class StaticTokenProvider:
    """Provider that always returns the same token.

    Parameters
    ----------
    token : str | None
        Bearer token to send. None sends requests without authentication.

    Example
    -------
    >>> StaticTokenProvider("abc").get_token()
    'abc'
    """

    def __init__(self, token: str | None) -> None:
        """Store the token that will be returned on every call.

        Parameters
        ----------
        token : str | None
            Bearer token, or None for unauthenticated requests.
        """
        self._token = token or None

    def get_token(self) -> str | None:
        """Return the stored token.

        Returns
        -------
        str | None
            The token given to the constructor.
        """
        return self._token


class ServiceAccountTokenProvider:
    """Sign in to auth_service as a service account and keep its tokens fresh.

    The first call logs in with the service account credentials. Later calls
    reuse the access token until it is close to expiring, then rotate it with
    the refresh token. If the refresh fails, the provider logs in again.

    Parameters
    ----------
    auth_base_url : str
        Base URL of auth_service, without ``/api/v1``.
    email : str
        E-mail of the service account.
    password : str
        Password of the service account.
    transport : httpx.BaseTransport | None
        Optional transport, used by the tests to avoid real network calls.

    Example
    -------
    >>> provider = ServiceAccountTokenProvider(
    ...     "https://authservice-delta.vercel.app",
    ...     "service@example.com",
    ...     "secret",
    ... )
    >>> token = provider.get_token()
    """

    def __init__(
        self,
        auth_base_url: str,
        email: str,
        password: str,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        """Prepare the HTTP client for auth_service without signing in yet.

        Parameters
        ----------
        auth_base_url : str
            Base URL of auth_service, without ``/api/v1``.
        email : str
            E-mail of the service account.
        password : str
            Password of the service account.
        transport : httpx.BaseTransport | None
            Optional transport, used by the tests.
        """
        self._email = email
        self._password = password
        self._http = httpx.Client(
            base_url=auth_base_url.rstrip("/"),
            timeout=AUTH_TIMEOUT_SECONDS,
            transport=transport,
        )
        self._access_token = None
        self._access_expires_at = None
        self._refresh_token = None

    def get_token(self) -> str:
        """Return a valid access token, signing in or refreshing when needed.

        Returns
        -------
        str
            Bearer token for finbrain-server.

        Raises
        ------
        FinbrainServerError
            When auth_service rejects the service account or cannot be reached.
        """
        if self._has_fresh_access_token():
            return self._access_token
        if self._refresh_token is not None:
            try:
                self._store_session(
                    self._post_auth(
                        "/api/v1/auth/refresh",
                        {"refresh_token": self._refresh_token},
                    )
                )
                return self._access_token
            except FinbrainServerError:
                self._refresh_token = None
        self._store_session(
            self._post_auth(
                "/api/v1/auth/login",
                {
                    "email": self._email,
                    "password": self._password,
                    "application": APPLICATION_NAME,
                },
            )
        )
        return self._access_token

    def _has_fresh_access_token(self) -> bool:
        """Tell whether the cached access token can still be used.

        Returns
        -------
        bool
            True when a token is cached and expires after the safety margin.
        """
        if self._access_token is None or self._access_expires_at is None:
            return False
        expires_after_margin = self._access_expires_at - REFRESH_MARGIN
        return datetime.now(timezone.utc) < expires_after_margin

    def _post_auth(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        """Send a POST to auth_service and return the decoded JSON body.

        Parameters
        ----------
        path : str
            Path of the auth_service endpoint.
        body : dict[str, Any]
            JSON body of the request.

        Returns
        -------
        dict[str, Any]
            Decoded JSON response.

        Raises
        ------
        FinbrainServerError
            When the request fails, the status is an error or the body is
            not a JSON object. The message never contains the password.
        """
        try:
            response = self._http.post(path, json=body)
        except httpx.HTTPError as error:
            raise FinbrainServerError(
                f"auth_service could not be reached ({type(error).__name__})."
            ) from error
        if response.status_code >= 400:
            raise FinbrainServerError(
                "auth_service rejected the service account "
                f"(HTTP {response.status_code})."
            )
        try:
            payload = response.json()
        except ValueError as error:
            raise FinbrainServerError(
                "auth_service returned a body that is not JSON."
            ) from error
        if not isinstance(payload, dict):
            raise FinbrainServerError(
                "auth_service returned an unexpected body."
            )
        return payload

    def _store_session(self, payload: dict[str, Any]) -> None:
        """Keep the tokens from an auth_service response in memory.

        Parameters
        ----------
        payload : dict[str, Any]
            Response of the login or refresh endpoint.

        Raises
        ------
        FinbrainServerError
            When the response does not contain the expected token fields.
        """
        try:
            self._access_token = payload["access_token"]
            self._access_expires_at = datetime.fromisoformat(
                payload["access_token_expires_at"]
            )
            self._refresh_token = payload["refresh_token"]
        except (KeyError, TypeError, ValueError) as error:
            self._access_token = None
            self._access_expires_at = None
            self._refresh_token = None
            raise FinbrainServerError(
                "auth_service returned a session without the expected tokens."
            ) from error
