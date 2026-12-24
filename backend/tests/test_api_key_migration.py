"""Migration 0028: each 4.0.0 API key keeps what it could reach."""

import json
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine

import app.config
from app.services import api_tokens as api_tokens_service

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"

KEYS = [
    # name, read_only, scopes
    ("fleet reader", 1, '["fleet"]'),
    ("all areas writer", 0, None),
    ("audit only", 1, '["audit"]'),
    ("broken", 0, "not json"),
]


def _config(url):
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def test_keys_become_permissions_and_back(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'keys.db'}"
    monkeypatch.setattr(app.config.settings, "DATABASE_URL", url)
    cfg = _config(url)
    command.upgrade(cfg, "0027_three_themes")
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql("INSERT INTO users (id, username, password_hash, display_name, role, is_active, "
                                 "token_version, theme) VALUES (1, 'admin', 'x', 'Admin', 'admin', 1, 0, 'sandstone')")
            for i, (name, read_only, scopes) in enumerate(KEYS, start=1):
                conn.exec_driver_sql(
                    "INSERT INTO api_tokens (name, token_hash, token_prefix, user_id, read_only, scopes) "
                    "VALUES (?, ?, 'dum_x', 1, ?, ?)", (name, f"hash{i}", read_only, scopes))
        command.upgrade(cfg, "0028_api_key_permissions")
        with engine.begin() as conn:
            rows = {name: (json.loads(p), json.loads(s)) for name, p, s in
                    conn.exec_driver_sql("SELECT name, permissions, sensitive FROM api_tokens").all()}
            columns = {r[1] for r in conn.exec_driver_sql("PRAGMA table_info(api_tokens)").all()}
        assert {"read_only", "scopes"}.isdisjoint(columns)
        assert all(sensitive == {} for _, sensitive in rows.values())
        assert rows["fleet reader"][0] == {"fleet.view": "yes", "registrations.view": "yes"}
        writer = rows["all areas writer"][0]
        assert writer["flights.edit"] == "all" and writer["fleet.manage"] == "yes"
        assert "audit.view" not in writer and "authority.view" not in writer
        assert rows["audit only"][0] == {"audit.view": "yes"}
        assert rows["broken"][0] == {}
        # The migration's frozen copy agrees with the restore's conversion.
        for name, read_only, scopes in KEYS:
            converted = api_tokens_service.restorable_row({"read_only": bool(read_only), "scopes": scopes})
            assert json.loads(converted["permissions"]) == rows[name][0], name

        command.downgrade(cfg, "0027_three_themes")
        with engine.begin() as conn:
            back = {name: (bool(r), s) for name, r, s in
                    conn.exec_driver_sql("SELECT name, read_only, scopes FROM api_tokens").all()}
        assert back["fleet reader"] == (True, '["fleet"]')
        assert back["audit only"] == (True, '["audit"]')
        assert back["broken"] == (True, "[]")
        read_only, scopes = back["all areas writer"]
        assert read_only is False
        assert set(json.loads(scopes)) == {"fleet", "flights", "pilots", "maintenance", "operations",
                                           "documents", "reports"}
    finally:
        engine.dispose()
