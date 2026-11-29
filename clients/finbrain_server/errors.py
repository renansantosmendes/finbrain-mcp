"""Errors raised when the MCP server cannot answer through finbrain-server."""


class FinbrainServerError(Exception):
    """Failure while signing in to, or calling, finbrain-server.

    The message is safe to show to the model: it never contains tokens,
    passwords or the full response body.

    Example
    -------
    >>> raise FinbrainServerError("finbrain-server returned HTTP 404.")
    """
