"""payment modes: demo / test / live money never share a ledger

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-12
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for table in ("donations", "spending_entries"):
        op.add_column(table, sa.Column("mode", sa.String(length=8), server_default="live", nullable=False))
        op.create_index(op.f(f"ix_{table}_mode"), table, ["mode"], unique=False)
    # Everything recorded so far was made with the demo simulator (no Razorpay keys existed yet).
    op.execute("UPDATE donations SET mode = CASE WHEN provider = 'demo' THEN 'demo' ELSE 'test' END")
    op.execute("UPDATE spending_entries SET mode = 'demo'")


def downgrade() -> None:
    for table in ("spending_entries", "donations"):
        op.drop_index(op.f(f"ix_{table}_mode"), table_name=table)
        op.drop_column(table, "mode")
