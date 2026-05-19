"""Transforms API JSON payloads into pandas DataFrames.

The functions in this module are the single place that knows how to map
the public v2 record shapes to DataFrames. Two output shapes are
supported for tabular readings:

* **wide** (default): one row per station, one column per variable.
  Best for mapping and "what's the temperature where I am" workflows.
* **long**: one row per (station, variable) pair. Matches the API's CSV
  output and is best for cross-network comparison of a single variable.

A ``geo=True`` flag on relevant client methods bubbles down to here and
returns a :class:`geopandas.GeoDataFrame` with WGS84 point geometries.
geopandas is an optional dependency; if it isn't installed we raise a
helpful ImportError directing the user to ``pip install mangru[geo]``.
"""

from __future__ import annotations

from typing import Any

import pandas as pd


# Columns common to every reading. Listing them explicitly (rather than
# pulling from the first record) keeps schemas stable across empty results.
_READING_META_COLS = ("id", "network", "lat", "lng", "ts", "country")
_STATION_META_COLS = ("id", "network", "name", "lat", "lng", "country")


def readings_to_dataframe(
    readings: list[dict[str, Any]],
    *,
    format: str = "wide",
    geo: bool = False,
) -> pd.DataFrame:
    """Convert a list of v2 reading records to a DataFrame.

    Parameters
    ----------
    readings:
        The ``data`` array from a ``/v2/readings`` response.
    format:
        ``"wide"`` (default) puts each variable in its own column.
        ``"long"`` produces one row per (station, variable) pair with
        ``variable`` and ``value`` columns.
    geo:
        If ``True``, return a :class:`geopandas.GeoDataFrame` with a
        WGS84 ``geometry`` column.

    The ``ts`` column is integer Unix seconds; users who want timezone-
    aware timestamps can do ``df["ts"] = pd.to_datetime(df["ts"], unit="s",
    utc=True)`` themselves. Keeping integers by default avoids surprising
    timezone gymnastics in plotting libraries.
    """
    if format not in ("wide", "long"):
        raise ValueError(f"format must be 'wide' or 'long', got {format!r}")

    if not readings:
        # Build an empty frame with the expected column set so downstream
        # operations don't fail on missing columns.
        cols = list(_READING_META_COLS)
        if format == "long":
            cols += ["variable", "value"]
        df = pd.DataFrame(columns=cols)
        return _maybe_geo(df, geo=geo)

    if format == "wide":
        rows = []
        for r in readings:
            row = {col: r.get(col) for col in _READING_META_COLS}
            # Spread `values` dict into top-level columns. Variables not
            # present in a given record stay NaN — pandas handles this
            # automatically when constructing from heterogeneous dicts.
            row.update(r.get("values") or {})
            rows.append(row)
        df = pd.DataFrame(rows)
    else:  # long
        rows = []
        for r in readings:
            base = {col: r.get(col) for col in _READING_META_COLS}
            for variable, value in (r.get("values") or {}).items():
                rows.append({**base, "variable": variable, "value": value})
        df = pd.DataFrame(rows)

    return _maybe_geo(df, geo=geo)


def stations_to_dataframe(
    stations: list[dict[str, Any]],
    *,
    geo: bool = False,
) -> pd.DataFrame:
    """Convert a list of v2 station records to a DataFrame.

    Stations carry identity and location only — no measurement values —
    so there's nothing to pivot. The wide/long distinction doesn't apply.
    """
    if not stations:
        return _maybe_geo(
            pd.DataFrame(columns=list(_STATION_META_COLS)), geo=geo,
        )
    df = pd.DataFrame([
        {col: s.get(col) for col in _STATION_META_COLS}
        for s in stations
    ])
    return _maybe_geo(df, geo=geo)


def history_to_dataframe(
    history: dict[str, Any],
    *,
    format: str = "wide",
) -> pd.DataFrame:
    """Convert a v2 history bundle to a DataFrame.

    The history endpoint returns
    ``{station: {...}, readings: [{ts, values}, ...]}`` — one record per
    sampled timestep for a single station. Geo flags don't apply since
    every row is the same station.
    """
    if format not in ("wide", "long"):
        raise ValueError(f"format must be 'wide' or 'long', got {format!r}")

    readings = history.get("readings") or []
    if not readings:
        cols = ["ts"] if format == "wide" else ["ts", "variable", "value"]
        return pd.DataFrame(columns=cols)

    if format == "wide":
        rows = []
        for r in readings:
            row = {"ts": r.get("ts")}
            row.update(r.get("values") or {})
            rows.append(row)
        return pd.DataFrame(rows)

    # long
    rows = []
    for r in readings:
        ts = r.get("ts")
        for variable, value in (r.get("values") or {}).items():
            rows.append({"ts": ts, "variable": variable, "value": value})
    return pd.DataFrame(rows)


# ── geopandas opt-in ──────────────────────────────────────────────────


def _maybe_geo(df: pd.DataFrame, *, geo: bool) -> pd.DataFrame:
    """Wrap a DataFrame as a GeoDataFrame if ``geo=True``.

    Raises a friendly ImportError if geopandas isn't available, since the
    geo path is opt-in via the ``[geo]`` extra.
    """
    if not geo:
        return df

    try:
        import geopandas as gpd
        from shapely.geometry import Point
    except ImportError as exc:
        raise ImportError(
            "geo=True requires geopandas and shapely. Install with: "
            "pip install 'mangru[geo]'"
        ) from exc

    if df.empty:
        # An empty GeoDataFrame still needs the geometry column to be a
        # proper geometry dtype so downstream code can treat it normally.
        return gpd.GeoDataFrame(df.copy(), geometry=[], crs="EPSG:4326")

    # Some rows may have missing lat/lng (uncommon, but possible for
    # partial records). shapely Point doesn't accept NaN, so we use None
    # for those, and geopandas treats that as a missing geometry.
    geometry = [
        Point(lng, lat) if pd.notna(lat) and pd.notna(lng) else None
        for lat, lng in zip(df["lat"], df["lng"])
    ]
    return gpd.GeoDataFrame(df.copy(), geometry=geometry, crs="EPSG:4326")