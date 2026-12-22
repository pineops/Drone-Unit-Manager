"""Switches for the outside services that receive locations.

Each outside service the app sends a location to has its own Settings switch.
Every caller checks its switch before it sends anything. A switch is on unless
an admin turned it off, so an upgrade keeps today's behavior. The user manual
lists what each service receives.
"""

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.setting import Setting

# Nominatim (OpenStreetMap): address search, map-click addresses, and the
# addresses filled in for synced, imported and backfilled flights.
ADDRESS_LOOKUP = "outside_address_lookup"
# OpenStreetMap tile servers, fetched by the browser for every map.
MAP_TILES = "outside_map_tiles"
# aviationweather.gov: METAR, TAF and station lookups on the Weather page.
AVIATION_WEATHER = "outside_aviation_weather"
# Open-Meteo: current conditions and the hourly forecast on the Weather page.
FORECAST_WEATHER = "outside_forecast_weather"
# adsb.lol: nearby aircraft on the Airspace page.
ADSB = "outside_adsb"

SWITCH_KEYS = (ADDRESS_LOOKUP, MAP_TILES, AVIATION_WEATHER, FORECAST_WEATHER, ADSB)

OFF_MESSAGES = {
    ADDRESS_LOOKUP: "Address lookup is turned off in Settings.",
    MAP_TILES: "Map backgrounds are turned off in Settings.",
    AVIATION_WEATHER: "Aviation weather is turned off in Settings.",
    FORECAST_WEATHER: "Forecast weather is turned off in Settings.",
    ADSB: "ADS-B traffic is turned off in Settings.",
}


def enabled(db: Session, key: str) -> bool:
    """Whether the outside service behind ``key`` may be used. On unless an
    admin stored "false"."""
    row = db.get(Setting, key)
    return row is None or row.value != "false"


def enabled_now(key: str) -> bool:
    """enabled(), read in a session of its own: a long pass checks this before
    each request, so an admin turning the switch off stops it, where its own
    session could still hold the setting it read first."""
    from app import database
    with database.SessionLocal() as db:
        return enabled(db, key)


def require_enabled(db: Session, key: str) -> None:
    """Refuse a request that would reach a switched-off service.

    Raises:
        HTTPException: 409 with the service's off message.
    """
    if not enabled(db, key):
        raise HTTPException(status_code=409, detail=OFF_MESSAGES[key])
