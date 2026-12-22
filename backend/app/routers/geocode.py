"""Forward-geocoding endpoint backed by Nominatim.

Lets an admin resolve a typed address to coordinates for the organization
default location. Mirrors the HTTP pattern used by
``services/sync_manager._reverse_geocode`` (httpx, DroneUnitManager User-Agent,
short timeout).
"""

import logging
import threading
import time
from typing import Annotated

import httpx
from fastapi import APIRouter, HTTPException, Query

from app.deps import CurrentUser, DBSession
from app.logsafe import for_log
from app.responses import responses
from app.services import outside_services

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/geocode", tags=["geocode"])

_NOMINATIM = "https://nominatim.openstreetmap.org"
_HEADERS = {"User-Agent": "DroneUnitManager/1.0"}

# Nominatim allows one request a second. Answers are kept per process, keyed by
# the request, so a repeated lookup costs no request at all.
_MIN_INTERVAL_SECONDS = 1.0
_CACHE_SIZE = 256
# Coordinates are rounded to this many decimals (about 11 m) before the lookup.
_COORD_DECIMALS = 4
_cache: dict[tuple, object] = {}
_cache_lock = threading.Lock()
_throttle = threading.Lock()
# The longest a lookup waits for its turn. Past it a queue is building, and the
# request is refused rather than holding a worker thread asleep.
_MAX_WAIT_SECONDS = 2.0
BUSY = "Too many lookups, try again shortly"
_next_free = 0.0  # monotonic time of the next free request slot


def _wait_for_turn() -> None:
    """Take the next one-a-second request slot and wait for it, outside the lock.

    Raises:
        HTTPException: 429 when the slot is more than _MAX_WAIT_SECONDS away.
    """
    global _next_free
    with _throttle:
        now = time.monotonic()
        slot = max(now, _next_free)
        wait = slot - now
        if wait > _MAX_WAIT_SECONDS:
            raise HTTPException(status_code=429, detail=BUSY)
        _next_free = slot + _MIN_INTERVAL_SECONDS
    if wait > 0:
        time.sleep(wait)


def _nominatim(endpoint: str, params: dict, context: str):
    """GET a Nominatim endpoint and return the parsed JSON, from the cache when
    the same request was answered before.

    Raises 502 on any upstream/network error, logging ``context`` (already
    log-sanitized by the caller). Shared by forward and reverse geocoding.
    """
    key = (endpoint, tuple(sorted(params.items())))
    with _cache_lock:
        if key in _cache:
            return _cache[key]
    _wait_for_turn()
    try:
        resp = httpx.get(f"{_NOMINATIM}/{endpoint}", params=params, headers=_HEADERS, timeout=8.0)
        resp.raise_for_status()
        result = resp.json()
    except Exception as e:
        logger.warning("%s failed for %s: %s", endpoint, context, e)
        raise HTTPException(status_code=502, detail="Geocoding service unavailable")
    with _cache_lock:
        if len(_cache) >= _CACHE_SIZE:
            _cache.pop(next(iter(_cache)))  # the oldest entry
        _cache[key] = result
    return result


@router.get("", responses=responses(404, 409, 429, 502))
def geocode(q: Annotated[str, Query(min_length=2, max_length=200)], user: CurrentUser, db: DBSession):
    """Forward-geocode an address via Nominatim and return the best match.

    Returns ``{lat, lon, display_name}`` for the first result. Raises 404 when
    there is no match, 409 when address lookup is off in Settings, and 502 on
    any upstream/network error.
    """
    outside_services.require_enabled(db, outside_services.ADDRESS_LOOKUP)
    results = _nominatim(
        "search",
        {"q": q, "format": "jsonv2", "limit": 1, "addressdetails": 0},
        for_log(q),
    )
    if not results:
        raise HTTPException(status_code=404, detail="No match for that address")
    r = results[0]
    try:
        lat = float(r["lat"])
        lon = float(r["lon"])
    except (KeyError, TypeError, ValueError):
        raise HTTPException(status_code=404, detail="No usable coordinates for that address")
    return {"lat": lat, "lon": lon, "display_name": r.get("display_name", q)}


@router.get("/reverse", responses=responses(404, 409, 429, 502))
def reverse_geocode(
    lat: Annotated[float, Query(ge=-90, le=90)],
    lon: Annotated[float, Query(ge=-180, le=180)],
    user: CurrentUser,
    db: DBSession,
):
    """Reverse-geocode coordinates to a display address via Nominatim.

    Returns ``{lat, lon, display_name}``. Raises 404 when there is no address
    for the point, 409 when address lookup is off in Settings, and 502 on any
    upstream/network error. Lets the weather location picker fill the address
    field when the user clicks the map.
    """
    outside_services.require_enabled(db, outside_services.ADDRESS_LOOKUP)
    lat, lon = round(lat, _COORD_DECIMALS), round(lon, _COORD_DECIMALS)
    result = _nominatim(
        "reverse",
        {"lat": lat, "lon": lon, "format": "jsonv2", "zoom": 18, "addressdetails": 0},
        f"{lat},{lon}",
    )
    name = result.get("display_name") if isinstance(result, dict) else None
    if not name:
        raise HTTPException(status_code=404, detail="No address for those coordinates")
    return {"lat": lat, "lon": lon, "display_name": name}
