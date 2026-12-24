"""Check a script restore against the legal holds of the data it replaces.

    python -m app.services.restore_holds [--record]

scripts/restore.sh (and scripts/revert.sh through it) puts whole database
files back. Before it does, this compares the live files in the data folder with
the restored ones it staged in .restore-new (fixed paths: it takes none), ids
aside, the way the in-app restore does (routers/backup.py):

- each held photo and document: present, with the same key fields;
- each held photo's flight and incident links, and whether the linked flights
  and incidents are still there;
- the telemetry of those linked flights.

Exit 0 when nothing held would change. Exit 3, listing the held items, when
something would. With --record it exits 0 instead and writes one
restore_held_item entry per item into the restored audit log (the append-only
triggers allow inserts), so the record survives the restore.

Plain sqlite3 and no app imports, like restore_sign_ins: it runs as root in a
one-off container on files the app is not using. A live file that does not
exist holds nothing; a table a file does not have is empty. Ids and numeric
fields are compared as whole numbers whatever type they are stored as, so "7"
cannot pass for something other than 7; text fields are compared as stored.
"""

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import sys
from datetime import datetime, timezone

DIFFERENCES = 3
# The data folder inside the app container (scripts/restore.sh mounts it here)
# and the files compared; restore.sh stages the restored ones in .restore-new.
DATA_DIR = "/app/data"
MAIN_DB = "drone_unit_manager.db"
TELEMETRY_DB = "telemetry.db"

# Fixed statements only: nothing is built from a string at run time.
_ROWS = {
    "photos": "SELECT * FROM photos",
    "documents": "SELECT * FROM documents",
    "photo_flights": "SELECT * FROM photo_flights",
    "photo_incidents": "SELECT * FROM photo_incidents",
    "flights": "SELECT id FROM flights",
    "incidents": "SELECT id FROM incidents",
}
# A point belongs to a watched flight when its id matches; a point whose id is
# not stored as an integer is read too and matched after normalizing.
_POINTS = ("SELECT * FROM telemetry_points WHERE flight_id IN (SELECT value FROM json_each(?)) "
           "OR typeof(flight_id) <> 'integer'")
_POINT_COLUMNS = "PRAGMA table_info(telemetry_points)"
_AUDIT_COLUMNS = "PRAGMA table_info(audit_logs)"
_AUDIT_INSERT = ("INSERT INTO audit_logs (user_name, action, entity_type, entity_id, entity_name, details, "
                 "created_at, imported, sealed) VALUES (?, 'restore_held_item', ?, ?, ?, ?, ?, 0, 1)")
_AUDIT_INSERT_OLD = ("INSERT INTO audit_logs (user_name, action, entity_type, entity_id, entity_name, details, "
                     "created_at) VALUES (?, 'restore_held_item', ?, ?, ?, ?, ?)")

# kind, table, key fields (a missing one counts as a difference), descriptive
# fields (compared only when the restored table has them).
HELD = (
    ("photo", "photos", ("filename", "sha256", "legal_hold", "deleted_at"),
     ("title", "original_filename", "file_size")),
    ("document", "documents", ("filename", "file_path", "sha256", "legal_hold", "deleted_at"),
     ("title", "file_size_bytes")),
)
# Fields that hold numbers; the rest (names, titles, paths, digests, dates) are
# text and compared as stored, so "007" and "7" stay two titles.
NUMERIC_FIELDS = {"legal_hold", "file_size", "file_size_bytes"}
LINKS = (("photo_flights", "flight_id", "flights"), ("photo_incidents", "incident_id", "incidents"))
_MULTISET_MODULUS = 1 << 256


def _norm(value):
    """A whole number for anything that holds one (7, 7.0, "7", True); other
    values as they are."""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            return value
    return value


def _open(path: str) -> sqlite3.Connection | None:
    if not os.path.exists(path):
        return None
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def _tables(conn) -> set[str]:
    if conn is None:
        return set()
    return {name for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def _rows(conn, tables: set[str], table: str) -> list[dict]:
    if table not in tables:
        return []
    return [dict(r) for r in conn.execute(_ROWS[table])]


def _links(rows: list[dict], column: str, photos: set) -> dict:
    links: dict = {}
    for r in rows:
        photo = _norm(r.get("photo_id"))
        if photo in photos:
            links.setdefault(photo, set()).add(_norm(r.get(column)))
    return links


def _held_items(live, new) -> tuple[list[dict], set]:
    """Held photos and documents that are missing or changed in the restored
    data, and the ids of every held photo."""
    live_tables, new_tables = _tables(live), _tables(new)
    affected, held_photos = [], set()
    for kind, table, fields, meta in HELD:
        restored = {_norm(r.get("id")): r for r in _rows(new, new_tables, table)}
        for item in _rows(live, live_tables, table):
            if _norm(item.get("legal_hold")) != 1:
                continue
            item_id = _norm(item["id"])
            if kind == "photo":
                held_photos.add(item_id)
            if _differs(restored.get(item_id), item, fields, meta):
                affected.append(_item(kind, item))
    return affected, held_photos


def _differs(row: dict | None, item: dict, fields: tuple, meta: tuple) -> bool:
    """Missing, a key field changed, or a descriptive field the restored row has changed."""
    if row is None:
        return True
    if any(_field(f, row.get(f)) != _field(f, item.get(f)) for f in fields):
        return True
    return any(_field(f, row[f]) != _field(f, item.get(f)) for f in meta if f in row)


def _field(name: str, value):
    """A held item's field as compared: numbers as whole numbers, text as is."""
    return _norm(value) if name in NUMERIC_FIELDS else value


def _item(kind: str, row: dict) -> dict:
    return {"type": kind, "id": _norm(row["id"]), "title": row.get("title") or row.get("filename") or ""}


def _changed_links(live, new, held_photos: set) -> tuple[set, dict]:
    """Held photos whose links differ or point at a record the restored data
    lacks, and each held photo's live flights."""
    live_tables, new_tables = _tables(live), _tables(new)
    changed, flights_of = set(), {}
    for table, column, parents in LINKS:
        mine = _links(_rows(live, live_tables, table), column, held_photos)
        theirs = _links(_rows(new, new_tables, table), column, held_photos)
        present = {_norm(r.get("id")) for r in _rows(new, new_tables, parents)}
        for photo in held_photos:
            links = mine.get(photo, set())
            if links != theirs.get(photo, set()) or not links <= present:
                changed.add(photo)
        if table == "photo_flights":
            flights_of = mine
    return changed, flights_of


def _point_columns(conn) -> set[str]:
    if conn is None or "telemetry_points" not in _tables(conn):
        return set()
    return {r[1] for r in conn.execute(_POINT_COLUMNS)}


class _PointTally:
    """A flight's points as a count and a keyed multiset hash, as the in-app
    restore compares them (routers/backup.py): the sum of each point's HMAC,
    so order does not matter, a point that appears twice counts twice, and
    memory stays the same however many points there are."""

    def __init__(self, key: bytes):
        self.key, self.count, self.total = key, 0, 0

    def add(self, point: tuple) -> None:
        digest = hmac.new(self.key, repr(point).encode(), hashlib.sha256).digest()
        self.count += 1
        self.total = (self.total + int.from_bytes(digest, "big")) % _MULTISET_MODULUS

    def __eq__(self, other) -> bool:
        return (self.count, self.total) == (other.count, other.total)

    __hash__ = None


def _points(conn, flights: set, columns: list[str], key: bytes) -> dict:
    """Each watched flight's points, over the given columns, as a _PointTally."""
    points = {f: _PointTally(key) for f in flights}
    if conn is None or "telemetry_points" not in _tables(conn):
        return points
    for r in conn.execute(_POINTS, (json.dumps(sorted(flights)),)):
        flight = _norm(r["flight_id"])
        if flight in points:
            points[flight].add(tuple(_norm(r[c]) for c in columns))
    return points


def _flights_with_different_points(live_t, new_t, flights: set) -> set:
    """Of flights, those whose points differ, ids aside. Columns only one file
    has (an older schema) are left out; a file with no points table has none."""
    mine_cols, their_cols = _point_columns(live_t), _point_columns(new_t)
    shared = (mine_cols & their_cols) if mine_cols and their_cols else (mine_cols | their_cols)
    columns = sorted(shared - {"id", "flight_id"})
    key = secrets.token_bytes(32)  # new for each run, so no file can be built to match
    mine, theirs = _points(live_t, flights, columns, key), _points(new_t, flights, columns, key)
    return {f for f in flights if mine[f] != theirs[f]}


def affected_items(live_db: str, live_tel: str, new_db: str, new_tel: str) -> list[dict]:
    """Every held item the restore would remove or change."""
    live, new = _open(live_db), _open(new_db)
    live_t, new_t = _open(live_tel), _open(new_tel)
    try:
        if live is None:
            return []
        affected, held_photos = _held_items(live, new)
        changed, flights_of = _changed_links(live, new, held_photos)
        listed = {i["id"] for i in affected if i["type"] == "photo"}
        watched = {f for p in held_photos - changed - listed for f in flights_of.get(p, ())}
        if watched:
            differ = _flights_with_different_points(live_t, new_t, watched)
            changed |= {p for p in held_photos - changed if flights_of.get(p, set()) & differ}
        photos = {_norm(r["id"]): r for r in _rows(live, _tables(live), "photos")}
        affected += [_item("photo", photos[p]) for p in sorted(changed - listed)]
        return affected
    finally:
        for conn in (live, new, live_t, new_t):
            if conn is not None:
                conn.close()


def record(new_db: str, items: list[dict]) -> None:
    """One restore_held_item entry per item in the restored audit log."""
    now = datetime.now(timezone.utc).replace(tzinfo=None).isoformat(sep=" ")
    conn = sqlite3.connect(new_db)
    try:
        columns = {r[1] for r in conn.execute(_AUDIT_COLUMNS)}
        insert = _AUDIT_INSERT if {"imported", "sealed"} <= columns else _AUDIT_INSERT_OLD
        with conn:
            for i in items:
                conn.execute(insert, ("scripts/restore.sh", i["type"], i["id"], i["title"],
                                      "Held item removed or changed by a script restore", now))
    finally:
        conn.close()


def main(argv: list[str], data_dir: str = DATA_DIR) -> int:
    if argv not in ([], ["--record"]):
        print("usage: python -m app.services.restore_holds [--record]", file=sys.stderr)
        return 2
    staged = os.path.join(data_dir, ".restore-new")
    live_db, new_db = os.path.join(data_dir, MAIN_DB), os.path.join(staged, MAIN_DB)
    items = affected_items(live_db, os.path.join(data_dir, TELEMETRY_DB), new_db, os.path.join(staged, TELEMETRY_DB))
    if not items:
        return 0
    print("The restore would remove or change these items under legal hold:")
    for i in items:
        print(f"  {i['type']} {i['id']}: {i['title']}")
    if not argv:
        return DIFFERENCES
    record(new_db, items)
    print(f"Recorded {len(items)} held item(s) in the restored audit log.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
