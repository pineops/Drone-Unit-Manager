"""ADS-B aircraft tracking proxy endpoint.

Proxies requests to the adsb.lol API with server-side caching to respect rate
limits and avoid CORS issues. adsb.lol is an open, free ADS-B feed with no API
key; it serves the same readsb ``/v2/point`` schema that airplanes.live did.
The app moved off airplanes.live because that service began returning 403 to
server-side requests, directing programmatic users to contact them first.
"""

import logging
import math
import time
import threading
from typing import Annotated, Optional

import httpx
from fastapi import APIRouter, HTTPException, Query
from app.deps import CurrentUser, DBSession
from app.services import outside_services

logger = logging.getLogger(__name__)

ADSB_UNAVAILABLE = "ADS-B data is unavailable right now"

router = APIRouter(prefix="/api/adsb", tags=["adsb"])

# In-memory cache to keep polling light on the upstream feed
_cache = {"data": None, "timestamp": 0, "key": ""}
_cache_lock = threading.Lock()
_CACHE_TTL = 5  # seconds

# adsb.lol asks callers to send a descriptive User-Agent.
_ADSB_BASE = "https://api.adsb.lol/v2/point"
_USER_AGENT = "DroneUnitManager (self-hosted drone fleet manager)"


def _number(value) -> float | int | None:
    """The value when it is a finite number, otherwise None. The feed is not
    trusted: the page puts this heading into the aircraft icon."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if math.isfinite(value) else None


@router.get("/nearby")
def get_nearby_aircraft(

    _user: CurrentUser,

    db: DBSession,

    lat: Annotated[float, Query(ge=-90, le=90, description="Latitude")],

    lon: Annotated[float, Query(ge=-180, le=180, description="Longitude")],

    radius_nm: Annotated[int, Query(ge=5, le=250, description="Search radius in nautical miles")] = 30,
):
    """Fetch nearby aircraft positions from the adsb.lol ADS-B API.

    Results are cached for 5 seconds to keep polling light on the upstream feed.
    Aircraft without position data are filtered out.

    Args:
        lat: Center latitude for the search area.
        lon: Center longitude for the search area.
        radius_nm: Search radius in nautical miles (5-250).

    Returns:
        Dict with aircraft list and metadata (count, cache_age). With ADS-B off in
        Settings, an empty list with ``off`` set, and nothing is sent.
    """
    global _cache

    if not outside_services.enabled(db, outside_services.ADSB):
        return {"aircraft": [], "count": 0, "cached": False, "off": True,
                "error": outside_services.OFF_MESSAGES[outside_services.ADSB]}

    cache_key = f"{lat:.2f},{lon:.2f},{radius_nm}"
    now = time.time()

    # Return cached data if fresh enough (thread-safe read)
    with _cache_lock:
        if _cache["key"] == cache_key and (now - _cache["timestamp"]) < _CACHE_TTL:
            return {
                "aircraft": _cache["data"],
                "count": len(_cache["data"]),
                "cached": True,
                "cache_age_seconds": round(now - _cache["timestamp"], 1),
            }

    # Fetch from adsb.lol (longer timeout for large radius queries)
    url = f"{_ADSB_BASE}/{lat}/{lon}/{radius_nm}"
    try:
        with httpx.Client(timeout=30.0, headers={"User-Agent": _USER_AGENT}) as client:
            resp = client.get(url)
            resp.raise_for_status()
            data = resp.json()
    except (httpx.TimeoutException, httpx.HTTPStatusError, Exception) as e:
        logger.warning("ADS-B fetch failed: %s", e)
        # Return stale cache if available instead of erroring
        with _cache_lock:
            if _cache["data"] is not None:
                return {
                    "aircraft": _cache["data"],
                    "count": len(_cache["data"]),
                    "cached": True,
                    "cache_age_seconds": round(now - _cache["timestamp"], 1),
                    "stale": True,
                }
        # No cache available — return empty result instead of error
        return {"aircraft": [], "count": 0, "cached": False, "error": ADSB_UNAVAILABLE}

    # Parse and clean aircraft data
    raw_aircraft = data.get("ac", [])
    aircraft = []
    for ac in raw_aircraft:
        # Skip entries without position
        if ac.get("lat") is None or ac.get("lon") is None:
            continue

        aircraft.append({
            "icao": ac.get("hex", "").upper(),
            "callsign": (ac.get("flight") or "").strip(),
            "registration": ac.get("r", ""),
            "aircraft_type": ac.get("t", ""),
            "category": ac.get("category", ""),
            "lat": ac["lat"],
            "lon": ac["lon"],
            "alt_baro": ac.get("alt_baro"),
            "alt_geom": ac.get("alt_geom"),
            "gs": ac.get("gs"),  # Ground speed in knots
            "track": _number(ac.get("track")),  # Heading in degrees
            "baro_rate": ac.get("baro_rate"),  # Vertical rate ft/min
            "squawk": ac.get("squawk", ""),
            "emergency": ac.get("emergency", "none"),
            "seen": ac.get("seen", 0),  # Seconds since last message
        })

    # Update cache (thread-safe write)
    with _cache_lock:
        _cache = {"data": aircraft, "timestamp": now, "key": cache_key}

    return {
        "aircraft": aircraft,
        "count": len(aircraft),
        "cached": False,
        "cache_age_seconds": 0,
    }
