"""three themes

4.1.0 keeps three themes: sandstone (the default), white-sandstone and
carbon-amber. Every account on any other theme moves to sandstone, as do
accounts with none set.

The downgrade changes nothing: older releases offer sandstone and
carbon-amber, and show their default for white-sandstone.

Revision ID: 0027_three_themes
Revises: 0026_flight_plan_times_utc
Create Date: 2026-12-23 11:00:00.000000

"""
from typing import Sequence

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0027_three_themes'
down_revision: str | None = '0026_flight_plan_times_utc'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.get_bind().execute(sa.text(
        "UPDATE users SET theme = 'sandstone' "
        "WHERE theme IS NULL OR theme NOT IN ('sandstone', 'white-sandstone', 'carbon-amber')"))


def downgrade() -> None:
    pass
