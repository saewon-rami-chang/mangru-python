"""Low-level HTTP transport for the Mangru API.

This module owns the single :class:`requests.Session` used by a
:class:`mangru.Client`, sets standard headers (auth, user-agent), parses
the response envelope, and translates structured API errors into the
typed exceptions from :mod:`mangru._errors`.

The transport is deliberately thin. It knows about:

* the API base URL,
* how to attach the API key,
* how to read a ``{meta, data}`` JSON envelope,
* how to map HTTP failures to typed exceptions,
* how to walk cursor pagination across pages,

and nothing else. Endpoint-specific shapes (readings, stations, history)
live in :mod:`mangru._client`; DataFrame construction lives in
:mod:`mangru._transform`.
"""

from __future__ import annotations

from typing import Any, Iterator
from urllib.parse import urljoin

import requests

from . import __version__
from ._errors import MangruError, error_for_code


DEFAULT_BASE_URL = "https://api.mangru.live"
DEFAULT_TIMEOUT = 60  # seconds. The cache is fast; long timeouts are a smell.


class Transport:
    """HTTP transport around a single requests.Session."""

    def __init__(
        self,
        api_key: str | None,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

        self._session = requests.Session()
        self._session.headers.update({
            "User-Agent": f"mangru-python/{__version__}",
            "Accept": "application/json",
        })
        if api_key:
            self._session.headers["Authorization"] = f"Bearer {api_key}"

    # ── Single request ────────────────────────────────────────────────

    def get(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        *,
        accept: str = "application/json",
    ) -> dict[str, Any]:
        """Issue a GET against the API.

        Returns the parsed JSON envelope ``{meta, data}`` on success.
        Raises a :class:`mangru.MangruError` subclass on failure — the
        specific subclass is determined by the API's structured ``error.code``
        when present, falling back to HTTP-status-based mapping otherwise.

        ``params`` are passed through to ``requests``; ``None`` values are
        dropped so callers can pass optional parameters unconditionally.
        """
        url = urljoin(self.base_url + "/", path.lstrip("/"))
        clean_params = (
            {k: v for k, v in params.items() if v is not None}
            if params else None
        )

        try:
            resp = self._session.get(
                url,
                params=clean_params,
                timeout=self.timeout,
                headers={"Accept": accept},
            )
        except requests.RequestException as exc:
            # DNS failure, connection refused, read timeout, etc. No
            # response to parse, no request_id available.
            raise MangruError(f"network error contacting {url}: {exc}") from exc

        return self._handle_response(resp)

    # ── Pagination ────────────────────────────────────────────────────

    def get_paginated(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        max_pages: int = 1000,
    ) -> Iterator[dict[str, Any]]:
        """Yield each page envelope from a cursor-paginated endpoint.

        ``max_pages`` is a safety stop; the cache layer enforces real
        limits via the server's cursor mechanics. Set to a high number to
        effectively disable.
        """
        params = dict(params or {})
        for _ in range(max_pages):
            envelope = self.get(path, params)
            yield envelope
            cursor = (envelope.get("meta") or {}).get("next_cursor")
            if not cursor:
                return
            params["cursor"] = cursor

    # ── Response handling ─────────────────────────────────────────────

    @staticmethod
    def _handle_response(resp: requests.Response) -> dict[str, Any]:
        """Parse the response or raise an appropriate MangruError."""
        # If the body isn't JSON (e.g. an upstream proxy 502 page), fall
        # back to a status-based message. Don't try to be clever.
        try:
            body = resp.json()
        except ValueError:
            if resp.ok:
                # Unexpected: 200 OK with non-JSON body. Treat as server
                # error since the API contract says JSON.
                raise MangruError(
                    f"non-JSON response from API (status {resp.status_code})",
                    status_code=resp.status_code,
                )
            raise MangruError(
                f"HTTP {resp.status_code} from API",
                status_code=resp.status_code,
            )

        meta = body.get("meta") or {}
        request_id = meta.get("request_id")

        if resp.ok and "data" in body:
            return body

        # Structured error envelope. The API always returns one for known
        # error conditions; codes are documented and stable.
        err = body.get("error") or {}
        code = err.get("code")
        message = err.get("message") or f"HTTP {resp.status_code}"
        cls = error_for_code(code)
        raise cls(
            message,
            code=code,
            request_id=request_id,
            status_code=resp.status_code,
        )