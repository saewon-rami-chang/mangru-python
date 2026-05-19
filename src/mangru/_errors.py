"""Exception hierarchy for the Mangru client.

Every error raised by the client subclasses :class:`MangruError`, so callers
can write a single ``except MangruError`` to catch anything. More specific
subclasses map to the stable error codes returned by the HTTP API; the
``code`` and ``request_id`` attributes are always populated when the
exception originates from a structured API error response, and are
``None`` for transport-level errors (DNS failures, timeouts, etc).

The mapping from API ``error.code`` strings to exception classes lives in
:data:`_CODE_MAP` and is used by :mod:`mangru._api`.
"""

from __future__ import annotations


class MangruError(Exception):
    """Base class for every error raised by the Mangru client.

    Attributes
    ----------
    code:
        The stable error code string returned by the API (e.g.
        ``"invalid_bbox"``), or ``None`` for transport-level errors that
        didn't reach the API or didn't return a structured response.
    request_id:
        The ``meta.request_id`` value from the API response, useful for
        including in bug reports. ``None`` for transport-level errors.
    status_code:
        The HTTP status code, or ``None`` if the response never arrived.
    """

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        request_id: str | None = None,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.request_id = request_id
        self.status_code = status_code


class AuthError(MangruError):
    """The API key was missing, invalid, or not authorized for the resource.

    Covers HTTP 401 (``unauthorized``) and 403 (``forbidden``).
    """


class NotFoundError(MangruError):
    """The requested endpoint or resource doesn't exist (HTTP 404)."""


class InvalidRequestError(MangruError):
    """A query parameter was malformed or a required parameter was missing.

    Covers the ``invalid_*``, ``missing_*``, and ``unknown_network`` codes.
    """


class RateLimitError(MangruError):
    """The per-hour request quota for this API key has been exceeded.

    The X-RateLimit-* headers from the response describe quota state; they
    are not parsed into attributes here because callers who need them
    should generally back off and retry rather than introspect.
    """


class UpstreamUnavailableError(MangruError):
    """The upstream data source is temporarily unavailable (HTTP 503)."""


class ServerError(MangruError):
    """An unexpected server-side error (HTTP 5xx other than 503)."""


# Codes returned in API error responses → exception classes. Any code not
# listed here falls back to MangruError. Keeping this conservative — only
# codes documented in the public error format are mapped explicitly.
_CODE_MAP: dict[str, type[MangruError]] = {
    "unauthorized":          AuthError,
    "forbidden":             AuthError,
    "not_found":             NotFoundError,
    "invalid_request":       InvalidRequestError,
    "invalid_bbox":          InvalidRequestError,
    "invalid_center":        InvalidRequestError,
    "invalid_within_km":     InvalidRequestError,
    "invalid_timestamp":     InvalidRequestError,
    "missing_network":       InvalidRequestError,
    "missing_station":       InvalidRequestError,
    "unknown_network":       InvalidRequestError,
    "rate_limited":          RateLimitError,
    "upstream_unavailable":  UpstreamUnavailableError,
    "server_error":          ServerError,
}


def error_for_code(code: str | None) -> type[MangruError]:
    """Return the exception class for an API error code, or MangruError."""
    if code is None:
        return MangruError
    return _CODE_MAP.get(code, MangruError)