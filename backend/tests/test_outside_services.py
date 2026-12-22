"""Location switches: one Settings switch per outside service.

Each switch is on until an admin turns it off, so an upgrade keeps today's
behavior. With a switch off, nothing reaches that service: every caller checks
its switch before sending, and the screens get a clear "off" state rather than
an error.
"""

import httpx
import pytest

from app.models.flight import Flight
from app.models.setting import Setting
from app.services import outside_services
from app.services.outside_services import ADDRESS_LOOKUP, ADSB, AVIATION_WEATHER, FORECAST_WEATHER, MAP_TILES


def _turn_off(db, key):
    db.merge(Setting(key=key, value="false"))
    db.commit()


@pytest.fixture
def calls(mock_httpx):
    """Every outbound request, answered with an empty JSON list."""
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(200, json=[])

    mock_httpx(handler)
    return seen


def test_every_switch_defaults_on(db):
    assert all(outside_services.enabled(db, key) for key in outside_services.SWITCH_KEYS)


def test_admin_turns_a_switch_off_and_everyone_can_read_it(client, db, admin_headers, viewer_headers):
    resp = client.put("/api/settings", headers=admin_headers, json={"key": MAP_TILES, "value": "false"})
    assert resp.status_code == 200, resp.text

    assert not outside_services.enabled(db, MAP_TILES)
    values = {s["key"]: s["value"] for s in client.get("/api/settings", headers=viewer_headers).json()}
    assert values[MAP_TILES] == "false"


def test_a_switch_takes_only_true_or_false(client, admin_headers):
    resp = client.put("/api/settings", headers=admin_headers, json={"key": ADSB, "value": "off"})
    assert resp.status_code == 422


# Address lookup -----------------------------------------------------------------

@pytest.mark.parametrize("path, params", [
    ("/api/geocode", {"q": "1 Example Street"}),
    ("/api/geocode/reverse", {"lat": 8.5, "lon": -12.5}),
])
def test_geocode_routes_refuse_when_address_lookup_is_off(client, db, admin_headers, calls, path, params):
    _turn_off(db, ADDRESS_LOOKUP)

    resp = client.get(path, headers=admin_headers, params=params)

    assert resp.status_code == 409
    assert resp.json()["detail"] == outside_services.OFF_MESSAGES[ADDRESS_LOOKUP]
    assert calls == []


def test_geocode_reaches_nominatim_while_on(client, admin_headers, calls):
    client.get("/api/geocode", headers=admin_headers, params={"q": "1 Example Street"})

    assert calls and "nominatim" in calls[0]


def test_sync_address_fill_sends_nothing_when_off(db, calls):
    from app.services import sync_manager

    flight = Flight(takeoff_lat=8.5, takeoff_lon=-12.5)
    db.add(flight)
    db.commit()
    _turn_off(db, ADDRESS_LOOKUP)

    sync_manager._geocode_missing_addresses(db, [flight])

    assert calls == []
    assert flight.takeoff_address is None


def test_track_backfill_skips_addresses_when_off(db, monkeypatch):
    from app.services import flight_track

    looked_up = []
    monkeypatch.setattr(flight_track, "_geocode", lambda lat, lon: looked_up.append((lat, lon)) or "Somewhere")
    db.add(Flight(landing_lat=8.5, landing_lon=-12.5))
    _turn_off(db, ADDRESS_LOOKUP)

    stats = flight_track.fill_missing()

    assert looked_up == []
    assert stats["geocoded"] == 0
    # The pass skipped every address, so a later pass with lookups on still runs.
    db.expire_all()
    assert not flight_track.backfill_done(db)


def test_brinc_import_keeps_known_addresses_and_sends_nothing_when_off(db, calls):
    from app.services import brinc_import

    db.add(Flight(takeoff_address="1 Example Street", takeoff_lat=8.5, takeoff_lon=-12.5))
    _turn_off(db, ADDRESS_LOOKUP)

    resolved, unresolved = brinc_import._resolve_addresses(db, {"1 Example Street", "2 Example Street"})

    assert resolved == {"1 Example Street": (8.5, -12.5)}
    assert unresolved == 1
    assert calls == []


@pytest.fixture
def off_after_first(mock_httpx):
    """Every outbound request; the first one also turns address lookup off,
    from another session, as an admin would mid-pass."""
    from app import database
    seen = []

    def handler(request):
        seen.append(str(request.url))
        if len(seen) == 1:
            with database.SessionLocal() as other:
                other.merge(Setting(key=ADDRESS_LOOKUP, value="false"))
                other.commit()
        return httpx.Response(200, json=[])

    mock_httpx(handler)
    return seen


def test_sync_address_fill_stops_when_turned_off_mid_pass(db, off_after_first):
    from app.services import sync_manager

    flights = [Flight(takeoff_lat=8.5, takeoff_lon=-12.5), Flight(takeoff_lat=9.5, takeoff_lon=-13.5)]
    db.add_all(flights)
    db.commit()
    assert outside_services.enabled(db, ADDRESS_LOOKUP)

    sync_manager._geocode_missing_addresses(db, flights)

    assert len(off_after_first) == 1


def test_brinc_import_stops_looking_up_when_turned_off_mid_import(db, off_after_first, monkeypatch):
    from app.services import brinc_import

    monkeypatch.setattr(brinc_import, "GEOCODE_INTERVAL_SECONDS", 0)

    resolved, unresolved = brinc_import._resolve_addresses(db, {"1 Example Street", "2 Example Street"})

    assert len(off_after_first) == 1
    assert resolved == {}
    assert unresolved == 2


# Weather and ADS-B --------------------------------------------------------------

BRIEFING = "/api/weather/briefing"


def test_briefing_skips_aviation_weather_when_off(client, db, admin_headers, calls):
    _turn_off(db, AVIATION_WEATHER)

    body = client.get(BRIEFING, headers=admin_headers, params={"lat": 8.5, "lon": -12.5}).json()

    assert body["off"] == {"aviation": True, "forecast": False}
    assert not [url for url in calls if "aviationweather" in url]
    assert [url for url in calls if "open-meteo" in url]


def test_briefing_skips_forecast_weather_when_off(client, db, admin_headers, calls):
    _turn_off(db, FORECAST_WEATHER)

    body = client.get(BRIEFING, headers=admin_headers, params={"lat": 8.5, "lon": -12.5}).json()

    assert body["off"] == {"aviation": False, "forecast": True}
    assert not [url for url in calls if "open-meteo" in url]


def test_briefing_with_both_off_says_so(client, db, admin_headers, calls):
    _turn_off(db, AVIATION_WEATHER)
    _turn_off(db, FORECAST_WEATHER)

    body = client.get(BRIEFING, headers=admin_headers, params={"lat": 8.5, "lon": -12.5}).json()

    assert calls == []
    assert body["advisory"] == {"status": "unknown", "reasons": ["Weather sources are off in Settings"]}


def test_adsb_sends_nothing_when_off(client, db, admin_headers, calls):
    _turn_off(db, ADSB)

    resp = client.get("/api/adsb/nearby", headers=admin_headers, params={"lat": 8.5, "lon": -12.5})

    assert resp.status_code == 200
    assert resp.json()["off"] is True
    assert resp.json()["aircraft"] == []
    assert calls == []


def test_track_backfill_fills_a_takeoff_address_skipped_while_off(db, monkeypatch):
    """A sync with address lookup off leaves the takeoff address empty; the
    backfill fills it once lookup is on again."""
    from app.services import flight_track

    monkeypatch.setattr(flight_track, "GEOCODE_INTERVAL_S", 0)
    monkeypatch.setattr(flight_track, "_geocode", lambda lat, lon: f"Near {lat}, {lon}")
    flight = Flight(takeoff_lat=8.5, takeoff_lon=-12.5)
    db.add(flight)
    _turn_off(db, ADDRESS_LOOKUP)
    flight_track.fill_missing()
    db.expire_all()
    assert db.get(Flight, flight.id).takeoff_address is None

    db.merge(Setting(key=ADDRESS_LOOKUP, value="true"))
    db.commit()
    stats = flight_track.fill_missing()

    db.expire_all()
    assert db.get(Flight, flight.id).takeoff_address == "Near 8.5, -12.5"
    assert stats["geocoded"] == 1


def test_turning_lookup_off_stops_a_running_backfill(db, monkeypatch):
    """The switch is read before every request, not once per pass."""
    from app import database
    from app.services import flight_track

    looked_up = []

    def geocode_then_turn_off(lat, lon):
        looked_up.append((lat, lon))
        with database.SessionLocal() as other:
            other.merge(Setting(key=ADDRESS_LOOKUP, value="false"))
            other.commit()
        return "Somewhere"

    monkeypatch.setattr(flight_track, "GEOCODE_INTERVAL_S", 0)
    monkeypatch.setattr(flight_track, "_geocode", geocode_then_turn_off)
    db.add_all([Flight(landing_lat=8.5, landing_lon=-12.5), Flight(landing_lat=9.5, landing_lon=-13.5)])
    db.commit()

    stats = flight_track.fill_missing()

    assert len(looked_up) == 1
    assert stats["lookups_off"] is True
    db.expire_all()
    assert not flight_track.backfill_done(db)
