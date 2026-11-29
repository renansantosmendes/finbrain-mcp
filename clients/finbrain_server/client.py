"""HTTP client that the MCP tools use to call finbrain-server."""

import os
from collections.abc import Mapping
from functools import lru_cache
from typing import Any

import httpx

from clients.finbrain_server.errors import FinbrainServerError
from clients.finbrain_server.token_provider import (
    AccessTokenProvider,
    ServiceAccountTokenProvider,
    StaticTokenProvider,
)

DEFAULT_SERVER_URL = "https://finbrain-server.vercel.app"
DEFAULT_AUTH_SERVICE_URL = "https://authservice-delta.vercel.app"
REQUEST_TIMEOUT_SECONDS = 90.0
ERROR_DETAIL_MAX_CHARS = 200


class FinbrainServerClient:
    """Send authenticated GET and POST requests to finbrain-server.

    Parameters
    ----------
    base_url : str
        Base URL of finbrain-server, without ``/api/v1``.
    token_provider : AccessTokenProvider
        Source of the bearer token for each request.
    transport : httpx.BaseTransport | None
        Optional transport, used by the tests to avoid real network calls.

    Example
    -------
    >>> client = FinbrainServerClient(
    ...     "https://finbrain-server.vercel.app",
    ...     StaticTokenProvider(None),
    ... )
    >>> client.get("/api/v1/health")
    """

    def __init__(
        self,
        base_url: str,
        token_provider: AccessTokenProvider,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        """Create the HTTP client bound to finbrain-server.

        Parameters
        ----------
        base_url : str
            Base URL of finbrain-server, without ``/api/v1``.
        token_provider : AccessTokenProvider
            Source of the bearer token for each request.
        transport : httpx.BaseTransport | None
            Optional transport, used by the tests.
        """
        self._token_provider = token_provider
        self._http = httpx.Client(
            base_url=base_url.rstrip("/"),
            timeout=REQUEST_TIMEOUT_SECONDS,
            transport=transport,
        )

    def get(
        self,
        path: str,
        params: Mapping[str, Any] | None = None,
    ) -> Any:
        """Send a GET request and return the decoded JSON body.

        Parameters
        ----------
        path : str
            Path of the endpoint, starting with ``/api/v1``.
        params : Mapping[str, Any] | None
            Query string parameters. None values are left out.

        Returns
        -------
        Any
            Decoded JSON body of the response.

        Raises
        ------
        FinbrainServerError
            When the server cannot be reached or answers with an error.
        """
        return self._request("GET", path, params=_drop_none(params))

    def post(self, path: str, body: Mapping[str, Any]) -> Any:
        """Send a POST request with a JSON body and return the response body.

        Parameters
        ----------
        path : str
            Path of the endpoint, starting with ``/api/v1``.
        body : Mapping[str, Any]
            JSON body of the request.

        Returns
        -------
        Any
            Decoded JSON body of the response.

        Raises
        ------
        FinbrainServerError
            When the server cannot be reached or answers with an error.
        """
        return self._request("POST", path, json_body=dict(body))

    def _request(
        self,
        method: str,
        path: str,
        params: Mapping[str, Any] | None = None,
        json_body: Mapping[str, Any] | None = None,
    ) -> Any:
        """Run one request, adding the bearer token when there is one.

        Parameters
        ----------
        method : str
            HTTP method, ``GET`` or ``POST``.
        path : str
            Path of the endpoint.
        params : Mapping[str, Any] | None
            Query string parameters.
        json_body : Mapping[str, Any] | None
            JSON body of the request.

        Returns
        -------
        Any
            Decoded JSON body of the response.

        Raises
        ------
        FinbrainServerError
            When the server cannot be reached or answers with an error.
        """
        headers = {}
        token = self._token_provider.get_token()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        try:
            response = self._http.request(
                method,
                path,
                params=params,
                json=json_body,
                headers=headers,
            )
        except httpx.HTTPError as error:
            raise FinbrainServerError(
                f"finbrain-server could not be reached "
                f"({type(error).__name__})."
            ) from error
        if response.status_code >= 400:
            raise FinbrainServerError(
                f"finbrain-server returned HTTP {response.status_code}: "
                f"{_error_detail(response)}"
            )
        try:
            return response.json()
        except ValueError as error:
            raise FinbrainServerError(
                "finbrain-server returned a body that is not JSON."
            ) from error


def _drop_none(params: Mapping[str, Any] | None) -> dict[str, Any]:
    """Remove the parameters whose value is None.

    Parameters
    ----------
    params : Mapping[str, Any] | None
        Query parameters, possibly with None values.

    Returns
    -------
    dict[str, Any]
        Parameters without the None entries.
    """
    if not params:
        return {}
    return {key: value for key, value in params.items() if value is not None}


def _error_detail(response: httpx.Response) -> str:
    """Extract a short error message from an error response.

    Parameters
    ----------
    response : httpx.Response
        Response with an error status.

    Returns
    -------
    str
        The ``detail`` field of the JSON body, or the start of the raw text.
    """
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):
        detail = None
    if detail is None:
        detail = response.text
    return str(detail)[:ERROR_DETAIL_MAX_CHARS]


def build_client_from_env(
    environ: Mapping[str, str] | None = None,
) -> FinbrainServerClient:
    """Create the client from the environment variables of the server.

    A static token in ``FINBRAIN_SERVER_TOKEN`` takes precedence. Otherwise,
    when ``FINBRAIN_SERVICE_EMAIL`` and ``FINBRAIN_SERVICE_PASSWORD`` are
    set, the client signs in to auth_service as that service account. With
    neither, requests are sent without a token, which works while
    finbrain-server runs with authentication turned off.

    Parameters
    ----------
    environ : Mapping[str, str] | None
        Environment to read. None uses ``os.environ``.

    Returns
    -------
    FinbrainServerClient
        Client ready to call finbrain-server.

    Example
    -------
    >>> client = build_client_from_env({"FINBRAIN_SERVER_TOKEN": "abc"})
    """
    variables = os.environ if environ is None else environ
    base_url = variables.get("FINBRAIN_SERVER_URL") or DEFAULT_SERVER_URL
    return FinbrainServerClient(
        base_url,
        _build_token_provider(variables),
    )


def _build_token_provider(
    variables: Mapping[str, str],
) -> AccessTokenProvider:
    """Choose how the client obtains its bearer token.

    Parameters
    ----------
    variables : Mapping[str, str]
        Environment variables to read.

    Returns
    -------
    AccessTokenProvider
        Static token provider, service account provider, or a provider that
        sends no token when no credentials are configured.
    """
    static_token = variables.get("FINBRAIN_SERVER_TOKEN")
    if static_token:
        return StaticTokenProvider(static_token)
    email = variables.get("FINBRAIN_SERVICE_EMAIL")
    password = variables.get("FINBRAIN_SERVICE_PASSWORD")
    if email and password:
        return ServiceAccountTokenProvider(
            variables.get("AUTH_SERVICE_URL") or DEFAULT_AUTH_SERVICE_URL,
            email,
            password,
        )
    return StaticTokenProvider(None)


@lru_cache(maxsize=1)
def get_finbrain_server_client() -> FinbrainServerClient:
    """Return the shared client, created once from the environment.

    Returns
    -------
    FinbrainServerClient
        Client shared by all the finbrain-server tools.

    Example
    -------
    >>> client = get_finbrain_server_client()
    """
    return build_client_from_env()
