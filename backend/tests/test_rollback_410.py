"""ROLLBACK.md: 4.1.0 steps back to 4.0.0 with one downgrade to 0023, and up again."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

import app.config

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"


def test_downgrade_to_400_and_back(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'rollback.db'}"
    monkeypatch.setattr(app.config.settings, "DATABASE_URL", url)
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    cfg.set_main_option("sqlalchemy.url", url)

    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0023_flight_soft_delete")
    engine = create_engine(url)
    columns = {c["name"] for c in inspect(engine).get_columns("api_tokens")}
    indexes = {i["name"] for i in inspect(engine).get_indexes("users")}
    engine.dispose()
    assert {"read_only", "scopes"} <= columns and "permissions" not in columns
    assert "ux_users_email" not in indexes

    command.upgrade(cfg, "head")
