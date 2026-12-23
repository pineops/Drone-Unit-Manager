"""Regression tests for the operations fixes: incidents, alerts, geofence
removal, weather and search (staging test 2026-11-08, Area 6)."""

import httpx
from tests.age_helpers import restore_upload

BRIEFING_URL = "/api/weather/briefing"

# A public airport near the test point; the second entry is a non-METAR site.
STATION_KXYZ = {"icaoId": "KXYZ", "site": "Example Regional", "lat": 38.4734, "lon": -99.1866,
                "siteType": ["METAR", "TAF"]}

CALM_LOCAL = {
    "current": {"temperature_2m": 60, "relative_humidity_2m": 50, "wind_speed_10m": 3,
                "wind_direction_10m": 180, "wind_gusts_10m": 5, "precipitation": 0,
                "cloud_cover": 10, "visibility": 20000, "weather_code": 0},
    "hourly": {"time": ["2026-11-08T22:00"], "temperature_2m": [58],
               "precipitation_probability": [0], "wind_speed_10m": [3],
               "wind_gusts_10m": [5], "visibility": [20000], "cloud_cover": [10]},
}


def _metar(**overrides):
    m = {"rawOb": "KXYZ 090353Z 00000KT 10SM CLR 16/10 A3012", "temp": 16, "dewp": 10,
         "wdir": 0, "wspd": 0, "wgst": None, "visib": "10+", "fltCat": "VFR",
         "altim": 1020, "reportTime": "2026-11-09T04:00:00Z", "clouds": []}
    m.update(overrides)
    return m


def _weather_handler(stations=None, metar=None, local=None, seen=None):
    """Route the four upstream weather calls to canned responses.

    A None value for a source makes that upstream answer 500."""
    def handler(request):
        url = str(request.url)
        if seen is not None:
            seen.append(request)
        if "stationinfo" in url:
            return httpx.Response(200, json=stations) if stations is not None else httpx.Response(500)
        if "/metar" in url:
            return httpx.Response(200, json=[metar]) if metar is not None else httpx.Response(500)
        if "/taf" in url:
            return httpx.Response(200, json=[])
        if "open-meteo" in url:
            return httpx.Response(200, json=local) if local is not None else httpx.Response(500)
        raise AssertionError(f"unexpected request {url}")
    return handler


def _briefing(client, headers, lat=38.44, lon=-99.23):
    r = client.get(BRIEFING_URL, headers=headers, params={"lat": lat, "lon": lon})
    assert r.status_code == 200, r.text
    return r.json()


# --- D-12: flight category, ceiling and the no-data advisory ---


def test_briefing_reads_flight_category_and_ceiling(client, admin_headers, mock_httpx):
    clouds = [{"cover": "FEW", "base": 300}, {"cover": "BKN", "base": 1200},
              {"cover": "OVC", "base": 800}]
    mock_httpx(_weather_handler([STATION_KXYZ], _metar(fltCat="MVFR", clouds=clouds), CALM_LOCAL))
    body = _briefing(client, admin_headers)
    assert body["metar"]["flight_category"] == "MVFR"
    assert body["metar"]["ceiling_ft"] == 800
    assert body["advisory"]["status"] == "caution"
    assert "Flight category: MVFR" in body["advisory"]["reasons"]


def test_briefing_ceiling_ignores_few_and_scattered_layers(client, admin_headers, mock_httpx):
    clouds = [{"cover": "FEW", "base": 200}, {"cover": "SCT", "base": 300}]
    mock_httpx(_weather_handler([STATION_KXYZ], _metar(clouds=clouds), CALM_LOCAL))
    body = _briefing(client, admin_headers)
    assert body["metar"]["ceiling_ft"] is None
    assert body["advisory"]["status"] == "go"


def test_briefing_vertical_visibility_counts_as_ceiling(client, admin_headers, mock_httpx):
    mock_httpx(_weather_handler([STATION_KXYZ], _metar(clouds=[{"cover": "OVX", "base": None}], vertVis=100),
                                CALM_LOCAL))
    body = _briefing(client, admin_headers)
    assert body["metar"]["ceiling_ft"] == 100


def test_ifr_gives_no_go(client, admin_headers, mock_httpx):
    mock_httpx(_weather_handler([STATION_KXYZ],
                                _metar(fltCat="IFR", clouds=[{"cover": "OVC", "base": 700}]), CALM_LOCAL))
    advisory = _briefing(client, admin_headers)["advisory"]
    assert advisory["status"] == "no_go"
    assert "Flight category: IFR" in advisory["reasons"]


def test_low_ceiling_gives_caution(client, admin_headers, mock_httpx):
    mock_httpx(_weather_handler([STATION_KXYZ], _metar(clouds=[{"cover": "BKN", "base": 400}]), CALM_LOCAL))
    advisory = _briefing(client, admin_headers)["advisory"]
    assert advisory["status"] == "caution"
    assert any("Ceiling 400 ft" in r for r in advisory["reasons"])


def test_no_weather_data_gives_unknown(client, admin_headers, mock_httpx):
    mock_httpx(_weather_handler())
    advisory = _briefing(client, admin_headers, lat=-89, lon=179)["advisory"]
    assert advisory["status"] == "unknown"
    assert "All conditions within safe operating limits" not in advisory["reasons"]


def test_missing_metar_gives_caution_not_go(client, admin_headers, mock_httpx):
    mock_httpx(_weather_handler(stations=[], local=CALM_LOCAL))
    advisory = _briefing(client, admin_headers)["advisory"]
    assert advisory["status"] == "caution"
    assert "All conditions within safe operating limits" not in advisory["reasons"]


def test_full_data_within_limits_gives_go(client, admin_headers, mock_httpx):
    mock_httpx(_weather_handler([STATION_KXYZ], _metar(), CALM_LOCAL))
    advisory = _briefing(client, admin_headers)["advisory"]
    assert advisory["status"] == "go"
    assert advisory["reasons"] == ["All conditions within safe operating limits"]


# --- D-10: the geofence feature is removed ---


def test_geofence_api_is_gone(client, admin_headers):
    assert client.get("/api/geofences", headers=admin_headers).status_code == 404
    assert client.get("/api/geofences/check", headers=admin_headers,
                      params={"lat": 38.44, "lon": -99.23}).status_code == 404


def test_geofence_table_is_not_in_the_schema():
    from app.database import Base
    import app.models  # noqa: F401
    from app.routers.backup import EXPORT_ORDER
    assert "geofences" not in Base.metadata.tables
    assert "geofences" not in [name for name, _ in EXPORT_ORDER]


def test_operations_token_scope_and_permissions_drop_geofences():
    from app.services.api_tokens import SCOPE_PREFIXES
    from app.services.permissions import _DEFAULT_GRID
    assert "/api/geofences" not in SCOPE_PREFIXES["operations"]
    assert not any("geofence" in title.lower() for title, _ in _DEFAULT_GRID)


def test_migration_drops_geofences_and_downgrade_restores_it(tmp_path, monkeypatch):
    from pathlib import Path
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, inspect
    import app.config

    url = f"sqlite:///{tmp_path / 'existing.db'}"
    monkeypatch.setattr(app.config.settings, "DATABASE_URL", url)
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parent.parent / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "0014_autoincrement_ids")
    command.upgrade(cfg, "head")
    engine = create_engine(url)
    try:
        assert "geofences" not in inspect(engine).get_table_names()
    finally:
        engine.dispose()
    command.downgrade(cfg, "0014_autoincrement_ids")
    engine = create_engine(url)
    try:
        assert "geofences" in inspect(engine).get_table_names()
    finally:
        engine.dispose()


def test_restore_of_an_old_backup_with_geofences_succeeds(client, db, telemetry_db, tmp_path, monkeypatch):
    import io
    import json
    import zipfile
    from sqlalchemy import text
    from app.config import settings as app_settings
    from app.models.pilot import Pilot
    from app.routers.backup import DATABASE_FILE, EXPORT_ORDER, _install_token_path, build_backup_archive
    from tests.audit_helpers import clear_audit_log

    monkeypatch.setattr(app_settings, "UPLOAD_DIR", tmp_path / "uploads")
    (tmp_path / "uploads").mkdir()
    monkeypatch.setattr(app_settings, "DATA_DIR", tmp_path)
    db.add(Pilot(first_name="Test", last_name="Restore", status="active"))
    db.commit()
    spooled, _ = build_backup_archive(db, include_telemetry=False)

    # Re-pack the archive with the geofences table an older version exported.
    src = zipfile.ZipFile(io.BytesIO(spooled.read()))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as dst:
        for name in src.namelist():
            data = src.read(name)
            if name == DATABASE_FILE:
                tables = json.loads(data)
                tables["geofences"] = [{"id": 1, "name": "Old zone", "zone_type": "caution",
                                        "geometry_type": "circle", "center_lat": 38.0,
                                        "center_lon": -99.0, "radius_m": 100.0, "is_active": True,
                                        "created_at": "2026-01-01T00:00:00"}]
                data = json.dumps(tables)
            dst.writestr(name, data)

    clear_audit_log(db)  # sealed entries need the triggers lifted
    db.execute(text("PRAGMA foreign_keys=OFF"))
    for name, model in EXPORT_ORDER:
        if name != "audit_logs":
            db.execute(model.__table__.delete())
    db.commit()
    db.execute(text("PRAGMA foreign_keys=ON"))
    token = "geofence-restore-token"
    with open(_install_token_path(), "w") as f:
        f.write(token)

    r = client.post("/api/backup/import", headers={"X-Install-Token": token},
                    **restore_upload(out.getvalue()))
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.query(Pilot).filter_by(last_name="Restore").count() == 1


# --- Incidents ---

INCIDENTS_URL = "/api/incidents"


def _incident_body(**overrides):
    body = {"date": "2026-11-07", "title": "Hard landing", "severity": "minor",
            "category": "other", "description": "Landed hard on the pad"}
    body.update(overrides)
    return body


def _make_incident(db, **kwargs):
    from datetime import date
    from app.models.incident import Incident
    values = {"date": date(2026, 11, 1), "title": "Old", "severity": "minor",
              "category": "other", "description": "d"}
    values.update(kwargs)
    inc = Incident(**values)
    db.add(inc)
    db.commit()
    db.refresh(inc)
    return inc


# D-1: category must be one of the page's lists


def test_create_refuses_unknown_category(client, admin_headers):
    r = client.post(INCIDENTS_URL, headers=admin_headers, json=_incident_body(category="banana"))
    assert r.status_code == 422
    assert "category must be one of" in r.text


def test_create_accepts_incident_and_success_categories(client, admin_headers):
    assert client.post(INCIDENTS_URL, headers=admin_headers,
                       json=_incident_body(category="near_miss")).status_code == 200
    assert client.post(INCIDENTS_URL, headers=admin_headers,
                       json=_incident_body(category="suspect_located", report_type="success")).status_code == 200


def test_patch_refuses_unknown_category_but_keeps_a_stored_one(client, db, admin_headers):
    inc = _make_incident(db, category="legacy_value")
    r = client.patch(f"{INCIDENTS_URL}/{inc.id}", headers=admin_headers, json={"category": "zzz"})
    assert r.status_code == 422
    r = client.patch(f"{INCIDENTS_URL}/{inc.id}", headers=admin_headers,
                     json={"category": "legacy_value", "title": "Renamed"})
    assert r.status_code == 200, r.text


# D-2: title and description are required, after trimming


def test_create_refuses_blank_title_and_description(client, admin_headers):
    for field in ("title", "description"):
        for blank in ("", "   "):
            r = client.post(INCIDENTS_URL, headers=admin_headers, json=_incident_body(**{field: blank}))
            assert r.status_code == 422, (field, blank, r.text)
            assert field in r.text


def test_create_trims_title(client, admin_headers):
    r = client.post(INCIDENTS_URL, headers=admin_headers, json=_incident_body(title="  Prop strike  "))
    assert r.status_code == 200, r.text
    assert r.json()["title"] == "Prop strike"


def test_patch_refuses_blank_or_null_title_and_description(client, db, admin_headers):
    inc = _make_incident(db)
    for body in ({"title": "  "}, {"description": ""}, {"title": None}, {"description": None}):
        r = client.patch(f"{INCIDENTS_URL}/{inc.id}", headers=admin_headers, json=body)
        assert r.status_code == 422, (body, r.text)


# --- D-13: the nearest station that reports METAR ---


def test_briefing_skips_stations_without_an_icao_id_or_metar(client, admin_headers, mock_httpx):
    seen = []
    no_icao = {"icaoId": None, "id": "PCLF1", "site": "Buoy", "lat": 38.44, "lon": -99.23,
               "siteType": []}
    taf_only = {"icaoId": "KXXA", "site": "No obs", "lat": 38.441, "lon": -99.231, "siteType": ["TAF"]}
    mock_httpx(_weather_handler([no_icao, taf_only, STATION_KXYZ], _metar(), CALM_LOCAL, seen))
    body = _briefing(client, admin_headers)
    assert body["station"]["id"] == "KXYZ"
    metar_requests = [r for r in seen if "/metar" in str(r.url)]
    assert metar_requests[0].url.params["ids"] == "KXYZ"
    assert body["metar"]["station"] == "KXYZ"


# --- D-14: station name from the upstream "site" key ---


def test_briefing_station_name_comes_from_site(client, admin_headers, mock_httpx):
    mock_httpx(_weather_handler([STATION_KXYZ], _metar(), CALM_LOCAL))
    assert _briefing(client, admin_headers)["station"]["name"] == "Example Regional"


# --- D-15: forecast hours in the location's own time zone ---


def test_open_meteo_is_asked_for_local_time(client, admin_headers, mock_httpx):
    seen = []
    mock_httpx(_weather_handler([STATION_KXYZ], _metar(), CALM_LOCAL, seen))
    body = _briefing(client, admin_headers)
    meteo = next(r for r in seen if "open-meteo" in str(r.url))
    assert meteo.url.params["timezone"] == "auto"
    assert body["forecast"][0]["time"] == "2026-11-08T22:00"


# D-3: coordinates and cost ranges


def test_create_refuses_out_of_range_coordinates_and_negative_cost(client, admin_headers):
    for extra in ({"lat": 999}, {"lat": -90.5}, {"lon": -999}, {"lon": 180.5}, {"estimated_cost": -50}):
        r = client.post(INCIDENTS_URL, headers=admin_headers, json=_incident_body(**extra))
        assert r.status_code == 422, (extra, r.text)
    ok = client.post(INCIDENTS_URL, headers=admin_headers,
                     json=_incident_body(lat=90, lon=-180, estimated_cost=0))
    assert ok.status_code == 200, ok.text


def test_patch_refuses_out_of_range_coordinates_and_negative_cost(client, db, admin_headers):
    inc = _make_incident(db)
    for extra in ({"lat": 91}, {"lon": 181}, {"estimated_cost": -1}):
        r = client.patch(f"{INCIDENTS_URL}/{inc.id}", headers=admin_headers, json=extra)
        assert r.status_code == 422, (extra, r.text)


# D-5: incident and resolution dates


def test_create_refuses_a_future_incident_date(client, admin_headers):
    r = client.post(INCIDENTS_URL, headers=admin_headers, json=_incident_body(date="2030-01-01"))
    assert r.status_code == 422
    assert "Incident date cannot be in the future" in r.text


def test_patch_refuses_a_future_incident_date(client, db, admin_headers):
    inc = _make_incident(db)
    r = client.patch(f"{INCIDENTS_URL}/{inc.id}", headers=admin_headers, json={"date": "2030-01-01"})
    assert r.status_code == 422


def test_patch_refuses_resolution_before_the_incident_date(client, db, admin_headers):
    from datetime import date
    inc = _make_incident(db, date=date(2026, 11, 1))
    r = client.patch(f"{INCIDENTS_URL}/{inc.id}", headers=admin_headers,
                     json={"status": "closed", "resolution_date": "2020-01-01"})
    assert r.status_code == 422
    assert "Resolution date cannot be before the incident date" in r.text
    ok = client.patch(f"{INCIDENTS_URL}/{inc.id}", headers=admin_headers,
                      json={"status": "closed", "resolution_date": "2026-11-01"})
    assert ok.status_code == 200, ok.text


def test_patch_refuses_moving_the_incident_date_after_its_resolution(client, db, admin_headers):
    from datetime import date
    inc = _make_incident(db, date=date(2026, 10, 1), status="closed", resolution_date=date(2026, 10, 5))
    r = client.patch(f"{INCIDENTS_URL}/{inc.id}", headers=admin_headers, json={"date": "2026-10-20"})
    assert r.status_code == 422


# D-6: per_page bounds on the list


def test_list_refuses_per_page_below_one(client, admin_headers):
    for value in (-5, 0):
        assert client.get(INCIDENTS_URL, headers=admin_headers,
                          params={"per_page": value}).status_code == 422
    assert client.get(INCIDENTS_URL, headers=admin_headers, params={"per_page": 1}).status_code == 200


# --- D-17: search treats % and _ literally ---


def test_search_does_not_treat_like_wildcards_as_wildcards(client, db, admin_headers):
    from app.models.pilot import Pilot
    from app.models.vehicle import Vehicle
    db.add_all([Pilot(first_name="Ana", last_name="Plain", status="active"),
                Pilot(first_name="Under_score", last_name="Pilot", status="active"),
                Vehicle(serial_number="SN-100", manufacturer="Acme", model="X1", status="active")])
    db.commit()
    for q in ("__", "%%"):
        r = client.get("/api/search", headers=admin_headers, params={"q": q})
        assert r.status_code == 200
        assert r.json()["results"] == [], q
    r = client.get("/api/search", headers=admin_headers, params={"q": "r_s"})
    assert [x["title"] for x in r.json()["results"]] == ["Under_score Pilot"]
