"""The public :class:`Client` class.

This is the only thing most users need to import. Each method maps to a
single API endpoint and returns a pandas DataFrame (or a GeoDataFrame
when ``geo=True``). The ``raw_*`` counterparts return the parsed JSON
envelope for users who need access to ``meta`` or want to walk the data
themselves.
"""

from __future__ import annotations

import os
from typing import Any, Iterable

import pandas as pd

from ._api import DEFAULT_BASE_URL, DEFAULT_TIMEOUT, Transport
from ._transform import (
    history_to_dataframe,
    readings_to_dataframe,
    stations_to_dataframe,
)


def _join_csv(value: str | Iterable[str] | None) -> str | None:
    """Accept a string or an iterable of strings; produce a CSV string.

    Lets callers write either ``networks="metar,aws"`` or
    ``networks=["metar", "aws"]``. Returns ``None`` unchanged.
    """
    if value is None or isinstance(value, str):
        return value
    return ",".join(str(v) for v in value)


def _bbox_to_str(bbox: Any) -> str | None:
    """Coerce a bbox tuple/list to ``"minLng,minLat,maxLng,maxLat"``.

    Accepts strings (passed through) for parity with the URL form. The
    explicit type check avoids accepting things like a dict that happens
    to iterate.
    """
    if bbox is None or isinstance(bbox, str):
        return bbox
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        raise ValueError(
            "bbox must be a tuple of 4 numbers (minLng, minLat, maxLng, maxLat) "
            "or a comma-separated string"
        )
    return ",".join(str(v) for v in bbox)


def _center_to_str(center: Any) -> str | None:
    """Coerce a center tuple/list to ``"lng,lat"`` string."""
    if center is None or isinstance(center, str):
        return center
    if not isinstance(center, (list, tuple)) or len(center) != 2:
        raise ValueError(
            "center must be a tuple of 2 numbers (lng, lat) or a "
            "comma-separated string"
        )
    return ",".join(str(v) for v in center)


class Client:
    """Synchronous client for the Mangru sensor data API.

    Parameters
    ----------
    api_key:
        Your Mangru API key. If not provided, reads ``MANGRU_API_KEY``
        from the environment. The ``/v2/status`` endpoint works without
        a key; everything else requires one.
    base_url:
        Override the API base URL. The default points at the production
        deployment at ``https://api.mangru.live``.
    timeout:
        Per-request timeout in seconds.

    Examples
    --------
    >>> from mangru import Client
    >>> m = Client()  # reads MANGRU_API_KEY from env
    >>> df = m.readings(network="metar", bbox=(126, 37, 128, 38))
    >>> df.head()
    """

    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        if api_key is None:
            api_key = os.environ.get("MANGRU_API_KEY")
        self._transport = Transport(api_key, base_url=base_url, timeout=timeout)

    # ── Readings ──────────────────────────────────────────────────────

    def readings(
        self,
        *,
        network: str | None = None,
        networks: str | Iterable[str] | None = None,
        variable: str | None = None,
        variables: str | Iterable[str] | None = None,
        bbox: tuple[float, float, float, float] | str | None = None,
        center: tuple[float, float] | str | None = None,
        within_km: float | None = None,
        station: str | None = None,
        limit: int | None = None,
        format: str = "wide",
        geo: bool = False,
        paginate: bool = True,
    ) -> pd.DataFrame:
        """Latest reading for every matching station.

        With no filters, returns the latest reading from every active
        network — usually tens of thousands of rows. Filter by ``network``,
        ``bbox``, ``center`` + ``within_km``, etc. to narrow it down. See
        the API docs for full parameter semantics.

        Parameters
        ----------
        network, networks:
            Filter by network key(s). Pass either ``network="metar"`` for
            a single network or ``networks=["metar", "aws"]`` for several.
        variable, variables:
            Filter to readings that include the given variable(s). Only
            those variables appear in the returned ``values``.
        bbox:
            Geographic bounding box as ``(minLng, minLat, maxLng, maxLat)``.
        center, within_km:
            Circular search: ``center=(lng, lat)`` and ``within_km=10``.
        station:
            Single station ID. Requires exactly one ``network``.
        limit:
            Maximum rows per page. The default (server-side) is 50000 and
            usually doesn't need overriding.
        format:
            ``"wide"`` (default) or ``"long"`` — see module docs.
        geo:
            Return a :class:`geopandas.GeoDataFrame` with WGS84 point
            geometries. Requires the ``mangru[geo]`` extra.
        paginate:
            If True (default) and the response is paginated, fetch all
            pages and concatenate. Set False to fetch only the first page.
        """
        if format not in ("wide", "long"):
            raise ValueError(f"format must be 'wide' or 'long', got {format!r}")
        params = self._readings_params(
            network=network,
            networks=networks,
            variable=variable,
            variables=variables,
            bbox=bbox,
            center=center,
            within_km=within_km,
            station=station,
            limit=limit,
        )
        records = self._fetch_paginated("/v2/readings", params, paginate=paginate)
        return readings_to_dataframe(records, format=format, geo=geo)

    def raw_readings(self, **kwargs: Any) -> dict[str, Any]:
        """Like :meth:`readings`, but returns the first-page JSON envelope.

        Accepts the same filter parameters. Useful when you need
        ``meta.next_cursor`` or want to inspect the raw shape.
        """
        params = self._readings_params(**kwargs)
        return self._transport.get("/v2/readings", params)

    @staticmethod
    def _readings_params(
        *,
        network: str | None = None,
        networks: str | Iterable[str] | None = None,
        variable: str | None = None,
        variables: str | Iterable[str] | None = None,
        bbox: Any = None,
        center: Any = None,
        within_km: float | None = None,
        station: str | None = None,
        limit: int | None = None,
        **_: Any,  # absorb any extra kwargs from raw_readings callers
    ) -> dict[str, Any]:
        return {
            "network":    network,
            "networks":   _join_csv(networks),
            "variable":   variable,
            "variables":  _join_csv(variables),
            "bbox":       _bbox_to_str(bbox),
            "center":     _center_to_str(center),
            "within_km":  within_km,
            "station":    station,
            "limit":      limit,
        }

    # ── Stations ──────────────────────────────────────────────────────

    def stations(
        self,
        *,
        network: str | None = None,
        networks: str | Iterable[str] | None = None,
        bbox: tuple[float, float, float, float] | str | None = None,
        limit: int | None = None,
        geo: bool = False,
        paginate: bool = True,
    ) -> pd.DataFrame:
        """Station inventory — identity and geography only, no readings.

        Useful for mapping out coverage before pulling values. See
        :meth:`readings` for shared parameter semantics.
        """
        params = {
            "network":   network,
            "networks":  _join_csv(networks),
            "bbox":      _bbox_to_str(bbox),
            "limit":     limit,
        }
        records = self._fetch_paginated("/v2/stations", params, paginate=paginate)
        return stations_to_dataframe(records, geo=geo)

    # ── History ───────────────────────────────────────────────────────

    def history(
        self,
        network: str,
        station: str,
        *,
        since: str | None = None,
        until: str | None = None,
        format: str = "wide",
    ) -> pd.DataFrame:
        """Time-series readings for a single station.

        Parameters
        ----------
        network, station:
            The network key and station ID. Both required.
        since, until:
            ISO 8601 bounds, inclusive. Either full timestamps
            (``"2026-05-18T00:00:00Z"``) or date-only (``"2026-05-18"``,
            treated as the start of that day UTC). Naive datetimes are
            treated as UTC. Currently the API retains up to 24 hours.
        format:
            ``"wide"`` (default) — one column per variable, ``ts`` column.
            ``"long"`` — one row per (ts, variable, value).
        """
        if format not in ("wide", "long"):
            raise ValueError(f"format must be 'wide' or 'long', got {format!r}")
        params = {"network": network, "station": station,
                  "since": since, "until": until}
        envelope = self._transport.get("/v2/history", params)
        return history_to_dataframe(envelope.get("data") or {}, format=format)

    # ── Reference data ────────────────────────────────────────────────

    def networks(self, *, network_type: str | None = None) -> pd.DataFrame:
        """The registry of active data networks.

        Returns one row per network with columns ``key``, ``name``,
        ``network_type``, ``color``, ``refresh_s``, plus any link metadata
        the API surfaces. Use ``network_type=`` to filter to a single type
        (see :meth:`network_types`).
        """
        params = {"network_type": network_type}
        envelope = self._transport.get("/v2/networks", params)
        return pd.DataFrame(envelope.get("data") or [])

    def network_types(self) -> pd.DataFrame:
        """Network type registry — broad groupings like ``wmo``, ``civic``."""
        envelope = self._transport.get("/v2/network-types")
        return pd.DataFrame(envelope.get("data") or [])

    def variables(self) -> pd.DataFrame:
        """The variable registry — canonical measurement keys and units.

        Returns the variable list as a DataFrame with columns ``key``,
        ``name``, ``unit``, ``category``, plus any link metadata. The
        bundle also includes categories; access them via
        :meth:`raw_variables` if needed.
        """
        envelope = self._transport.get("/v2/variables")
        data = envelope.get("data") or {}
        return pd.DataFrame(data.get("variables") or [])

    def raw_variables(self) -> dict[str, Any]:
        """The full ``/v2/variables`` bundle including ``categories``."""
        return self._transport.get("/v2/variables")

    # ── Status (no auth required) ─────────────────────────────────────

    def status(self) -> pd.DataFrame:
        """Per-network freshness and degradation flags.

        This endpoint is unauthenticated; you can call it without an API
        key. One row per network with columns including latest timestamp,
        record count, and degradation flags.
        """
        envelope = self._transport.get("/v2/status")
        return pd.DataFrame(envelope.get("data") or [])

    # ── Internal helpers ──────────────────────────────────────────────

    def _fetch_paginated(
        self,
        path: str,
        params: dict[str, Any],
        *,
        paginate: bool,
    ) -> list[dict[str, Any]]:
        """Fetch one or all pages of a paginated endpoint.

        When ``paginate=False``, the first page's records are returned
        as-is. When ``True``, walks ``next_cursor`` until exhausted and
        concatenates. The cursor mechanism is opaque to callers either way.
        """
        if not paginate:
            envelope = self._transport.get(path, params)
            return list(envelope.get("data") or [])

        all_records: list[dict[str, Any]] = []
        for envelope in self._transport.get_paginated(path, params):
            all_records.extend(envelope.get("data") or [])
        return all_records