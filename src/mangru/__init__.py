"""Mangru — Python client for the Mangru sensor data API.

Mangru is a planetary network of public environmental sensors —
weather, air quality, hydrology, ocean buoys — aggregated and served
through a single API at https://api.mangru.live. This package wraps
that API in a thin synchronous client that returns pandas DataFrames
(or GeoDataFrames with the ``[geo]`` extra).

Typical use::

    from mangru import Client

    m = Client(api_key="msk_live_...")  # or set MANGRU_API_KEY env var

    # Latest readings, optionally filtered
    df  = m.readings(network="metar", bbox=(126, 37, 128, 38))
    gdf = m.readings(network="aws", geo=True)  # GeoDataFrame

    # Last 24h for one station
    ts = m.history(network="aws", station="108")

    # Reference data
    nets = m.networks()
    vars = m.variables()

The full API reference, including all filter parameters and response
fields, lives at https://docs.mangru.live.
"""

from __future__ import annotations

__version__ = "0.1.0"

from ._client import Client
from ._errors import (
    AuthError,
    InvalidRequestError,
    MangruError,
    NotFoundError,
    RateLimitError,
    ServerError,
    UpstreamUnavailableError,
)

__all__ = [
    "__version__",
    "Client",
    "MangruError",
    "AuthError",
    "NotFoundError",
    "InvalidRequestError",
    "RateLimitError",
    "ServerError",
    "UpstreamUnavailableError",
]