"""The legal-hold check scripts/restore.sh runs before it replaces the
database files (app.services.restore_holds).

A held photo or document, a held photo's links, and its flights' telemetry
that the restored files would drop or change stop the script restore, unless
--allow-held-changes is given; then each is recorded in the restored audit log.
"""

import sqlite3
from datetime import date
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.database import Base
from app.models.audit_log import AuditLog
from app.models.document import Document
from app.models.flight import Flight
from app.models.incident import Incident
from app.models.photo import Photo, PhotoFlight, PhotoIncident
from app.models.telemetry import TelemetryBase, TelemetryPoint
from app.services import restore_holds

REPO = Path(__file__).resolve().parents[2]


def _files(folder):
    """drone_unit_manager.db and telemetry.db with the app's schema in folder."""
    folder.mkdir(exist_ok=True)
    main, tel = folder / restore_holds.MAIN_DB, folder / restore_holds.TELEMETRY_DB
    engine, tel_engine = create_engine(f"sqlite:///{main}"), create_engine(f"sqlite:///{tel}")
    Base.metadata.create_all(engine)
    TelemetryBase.metadata.create_all(tel_engine)
    return engine, tel_engine, str(main), str(tel)


def _add(engine, *rows):
    with Session(engine) as session:
        for row in rows:
            session.add(row)
            session.flush()
        session.commit()


def _photo(**kw):
    return Photo(id=1, filename="p1.jpg", original_filename="scene.jpg", title="Scene photo", legal_hold=True,
                 sha256="a" * 64, **kw)


def _flight():
    return Flight(id=5, date=date(2026, 3, 4), duration_seconds=60, external_id="HOLD-F")


def _point(timestamp_ms=0, flight_id=5):
    return TelemetryPoint(flight_id=flight_id, timestamp_ms=timestamp_ms, lat=10.0, lon=20.0, source="test")


def _pair(tmp_path):
    live = _files(tmp_path)
    new = _files(tmp_path / ".restore-new")
    return live, new


def _args(live, new):
    return [live[2], live[3], new[2], new[3]]


def _held_entries(new_engine):
    with Session(new_engine) as session:
        return [(e.entity_type, e.entity_id, e.user_name, e.sealed)
                for e in session.query(AuditLog).filter_by(action="restore_held_item")]


def test_a_held_photo_linked_to_a_flight_the_backup_lacks_is_refused(tmp_path, capsys):
    live, new = _pair(tmp_path)
    _add(live[0], _photo(), _flight(), PhotoFlight(photo_id=1, flight_id=5))
    _add(new[0], _photo())

    assert restore_holds.main([], data_dir=str(tmp_path)) == restore_holds.DIFFERENCES

    assert "photo 1: Scene photo" in capsys.readouterr().out
    assert _held_entries(new[0]) == []


def test_with_the_flag_the_restore_goes_ahead_and_records_each_held_item(tmp_path):
    live, new = _pair(tmp_path)
    _add(live[0], _photo(), _flight(), PhotoFlight(photo_id=1, flight_id=5))
    _add(new[0], _photo())

    assert restore_holds.main(["--record"], data_dir=str(tmp_path)) == 0

    assert _held_entries(new[0]) == [("photo", 1, "scripts/restore.sh", True)]


def _incident():
    return Incident(id=9, date=date(2026, 3, 4), title="Scene", severity="minor", category="other",
                    description="d")


def test_unchanged_holds_links_and_telemetry_pass(tmp_path):
    live, new = _pair(tmp_path)
    for files in (live, new):
        _add(files[0], _photo(), _flight(), _incident(),
             PhotoFlight(photo_id=1, flight_id=5), PhotoIncident(photo_id=1, incident_id=9))
        _add(files[1], _point())

    assert restore_holds.main([], data_dir=str(tmp_path)) == 0


def test_a_missing_or_changed_held_document_is_refused(tmp_path):
    live, new = _pair(tmp_path)
    doc = dict(id=3, entity_type="general", document_type="other", title="Report", filename="r.pdf",
               file_path="documents/r.pdf", mime_type="application/pdf", file_size_bytes=10, legal_hold=True,
               sha256="d" * 64)
    _add(live[0], Document(**doc))
    _add(new[0], Document(**dict(doc, sha256="e" * 64)))

    items = restore_holds.affected_items(*_args(live, new))

    assert items == [{"type": "document", "id": 3, "title": "Report"}]


def test_a_dropped_incident_link_is_refused(tmp_path):
    live, new = _pair(tmp_path)
    _add(live[0], _photo(), _incident(), PhotoIncident(photo_id=1, incident_id=9))
    _add(new[0], _photo())

    assert [i["id"] for i in restore_holds.affected_items(*_args(live, new))] == [1]


def test_changed_telemetry_of_a_held_photos_flight_is_refused(tmp_path):
    live, new = _pair(tmp_path)
    for engine in (live[0], new[0]):
        _add(engine, _photo(), _flight(), PhotoFlight(photo_id=1, flight_id=5))
    _add(live[1], _point(0), _point(1000))
    _add(new[1], _point(0))

    assert [i["id"] for i in restore_holds.affected_items(*_args(live, new))] == [1]


def test_the_same_points_in_another_mix_are_refused(tmp_path):
    """Points are compared as a multiset: the same count with one point
    doubled in place of another still differs."""
    live, new = _pair(tmp_path)
    for engine in (live[0], new[0]):
        _add(engine, _photo(), _flight(), PhotoFlight(photo_id=1, flight_id=5))
    _add(live[1], _point(0), _point(0), _point(1000))
    _add(new[1], _point(1000), _point(0), _point(1000))

    assert [i["id"] for i in restore_holds.affected_items(*_args(live, new))] == [1]


def test_points_are_tallied_in_fixed_memory(tmp_path):
    """A flight's points become a count and a keyed sum, the way the in-app
    restore compares them: the points themselves are not kept."""
    live, _ = _pair(tmp_path)
    _add(live[1], *[_point(t) for t in range(300)])
    conn = restore_holds._open(live[3])
    try:
        tally = restore_holds._points(conn, {5}, ["timestamp_ms", "lat", "lon"], b"k" * 32)[5]
    finally:
        conn.close()

    assert tally.count == 300
    assert set(vars(tally)) == {"key", "count", "total"}


def test_points_with_a_text_flight_id_are_not_passed_over(tmp_path):
    """A restored telemetry file whose flight_id column keeps text: "5" still
    counts as flight 5."""
    live, new = _pair(tmp_path)
    for engine in (live[0], new[0]):
        _add(engine, _photo(), _flight(), PhotoFlight(photo_id=1, flight_id=5))
    new_tel = tmp_path / "new-text-telemetry.db"
    conn = sqlite3.connect(new_tel)
    with conn:
        conn.execute("CREATE TABLE telemetry_points (id, flight_id, timestamp_ms, lat, lon, source)")
        conn.execute("INSERT INTO telemetry_points VALUES (1, '5', 0, 10.0, 20.0, 'test')")
    conn.close()

    assert [i["id"] for i in restore_holds.affected_items(live[2], live[3], new[2], str(new_tel))] == [1]


def test_an_install_with_no_live_database_holds_nothing(tmp_path):
    _files(tmp_path / ".restore-new")

    assert restore_holds.main([], data_dir=str(tmp_path)) == 0
    assert not (tmp_path / restore_holds.MAIN_DB).exists()


def test_it_takes_no_paths():
    assert restore_holds.main(["/elsewhere/other.db"]) == 2


def test_ids_are_compared_as_whole_numbers():
    assert restore_holds._norm("7") == 7
    assert restore_holds._norm(" 7 ") == 7
    assert restore_holds._norm(7.0) == 7
    assert restore_holds._norm(True) == 1
    assert restore_holds._norm("seven") == "seven"


def test_restore_sh_checks_holds_after_the_snapshot_and_before_anything_is_replaced():
    script = (REPO / "scripts" / "restore.sh").read_text()
    step = script.index("python -m app.services.restore_holds")
    assert script.index('mv "$snap.part" "$snap"') < step
    assert script.index('cp -a /restore/. "$d/.restore-new/"') < step
    assert step < script.index('rm -f "$d"/drone_unit_manager.db')
    assert "--allow-held-changes" in script


def test_restore_sh_checks_the_image_can_run_both_steps_before_the_app_stops():
    script = (REPO / "scripts" / "restore.sh").read_text()
    preflight = script.index("import app.services.restore_sign_ins, app.services.restore_holds")
    assert preflight < script.index('docker compose stop "$SERVICE"')
    assert "Nothing was changed: pull the matching image first" in script


def test_revert_sh_passes_the_flag_only_when_given():
    script = (REPO / "scripts" / "revert.sh").read_text()
    assert "--allow-held-changes) allow_held=1" in script
    assert '[[ $allow_held -eq 0 ]] || restore_args+=(--allow-held-changes)' in script


def test_a_held_title_that_reads_as_a_number_is_compared_as_text(tmp_path):
    """"007" and "7" are the same number but two titles: the restore would
    change the held photo, so it is refused."""
    live, new = _pair(tmp_path)
    _add(live[0], Photo(id=1, filename="p1.jpg", original_filename="007", title="007", legal_hold=True,
                        sha256="a" * 64))
    _add(new[0], Photo(id=1, filename="p1.jpg", original_filename="007", title="7", legal_hold=True,
                       sha256="a" * 64))

    assert restore_holds.affected_items(*_args(live, new)) == [{"type": "photo", "id": 1, "title": "007"}]


def test_numeric_fields_of_a_held_item_still_match_whatever_their_stored_type(tmp_path):
    live, new = _pair(tmp_path)
    _add(live[0], _photo(file_size=2048))
    _add(new[0], _photo(file_size=2048))
    with sqlite3.connect(new[2]) as conn:
        conn.execute("UPDATE photos SET file_size = '2048', legal_hold = '1'")

    assert restore_holds.affected_items(*_args(live, new)) == []


def test_update_sh_records_the_update_as_started_only_after_both_pulls():
    """A pull that fails must leave the record of the last real update in
    place, or the next run treats it as unfinished and loses the rollback
    target."""
    script = (REPO / "scripts" / "update.sh").read_text()
    started = script.index('"$new_ref" "$backup" started')
    assert script.count('" started') == 1
    assert script.index('docker pull "$image"') < started
    assert script.index('docker compose pull "$PROXY"') < started
    assert started < script.index('docker tag "$new_ref" "$target"')
