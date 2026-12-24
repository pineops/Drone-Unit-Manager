"""flight plan times in UTC

flight_plans.date_planned held the wall-clock time the browser sent, with no
zone. It now holds the UTC moment, like every other stored time. Each
existing value is read as the unit's local time (the display time zone in
Settings, else the TZ variable, else America/Chicago, as the app reads it) and
converted to UTC with that zone's daylight-saving rules for its date.

The downgrade converts back to local wall-clock time with the same zone.

Revision ID: 0026_flight_plan_times_utc
Revises: 0025_unique_user_email
Create Date: 2026-12-23 10:00:00.000000

"""
import os
from datetime import timezone
from typing import Sequence
from zoneinfo import ZoneInfo

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0026_flight_plan_times_utc'
down_revision: str | None = '0025_unique_user_email'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DEFAULT_TIMEZONE = "America/Chicago"
PLANS = sa.table('flight_plans', sa.column('id', sa.Integer), sa.column('date_planned', sa.DateTime))


def _zone(bind) -> ZoneInfo:
    """The display zone, read the way app.services.local_time does."""
    name = bind.execute(sa.text("SELECT value FROM settings WHERE key = 'display_timezone'")).scalar()
    try:
        return ZoneInfo(name or os.environ.get("TZ", DEFAULT_TIMEZONE))
    except Exception:
        return ZoneInfo(DEFAULT_TIMEZONE)


def _convert(to_utc: bool) -> None:
    bind = op.get_bind()
    zone = _zone(bind)
    rows = bind.execute(sa.select(PLANS.c.id, PLANS.c.date_planned)
                        .where(PLANS.c.date_planned.isnot(None))).all()
    for plan_id, value in rows:
        if to_utc:
            moved = value.replace(tzinfo=zone).astimezone(timezone.utc)
        else:
            moved = value.replace(tzinfo=timezone.utc).astimezone(zone)
        bind.execute(PLANS.update().where(PLANS.c.id == plan_id)
                     .values(date_planned=moved.replace(tzinfo=None)))


def upgrade() -> None:
    _convert(to_utc=True)


def downgrade() -> None:
    _convert(to_utc=False)
