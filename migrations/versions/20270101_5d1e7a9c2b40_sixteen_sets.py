"""sixteen sets: set numbers 0 to 15 (keys 0-9, then Q W E A S D)

Widens the CHECK on set_members and set_details from 0-9 to 0-15. SQLite
cannot alter a CHECK, so each table is copied under the new one (batch
mode). Downgrading first deletes rows of sets 10-15, which 0-9 cannot hold.

Revision ID: 5d1e7a9c2b40
Revises: 3bbf1c4fc8b2
Create Date: 2027-01-01 14:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "5d1e7a9c2b40"
down_revision: str | None = "3bbf1c4fc8b2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("set_members", "set_details")


def _range_check(table: str, highest: int) -> None:
    """Replace ``table``'s set_number CHECK with one allowing 0 to ``highest``."""
    with op.batch_alter_table(table, recreate="always") as batch_op:
        batch_op.drop_constraint(op.f(f"ck_{table}_set_number_range"), type_="check")
        batch_op.create_check_constraint(
            "set_number_range", sa.text(f"set_number BETWEEN 0 AND {highest}")
        )


def upgrade() -> None:
    for table in TABLES:
        _range_check(table, 15)


def downgrade() -> None:
    for table in TABLES:
        op.execute(f"DELETE FROM {table} WHERE set_number > 9")
        _range_check(table, 9)
