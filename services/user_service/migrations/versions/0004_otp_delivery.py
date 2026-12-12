"""OTP delivery: send log for rate limits, resend cooldown

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-12
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("otp_challenges", sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        "otp_sends",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("phone_hash", sa.String(length=64), nullable=False),
        sa.Column("ip_hash", sa.String(length=64), nullable=True),
        sa.Column("purpose", sa.String(length=16), nullable=False),
        sa.Column("provider", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("message_id", sa.String(length=100), nullable=True),
        sa.Column("error", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_otp_sends_phone_at", "otp_sends", ["phone_hash", "created_at"], unique=False)
    op.create_index("ix_otp_sends_ip_at", "otp_sends", ["ip_hash", "created_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_otp_sends_ip_at", table_name="otp_sends")
    op.drop_index("ix_otp_sends_phone_at", table_name="otp_sends")
    op.drop_table("otp_sends")
    op.drop_column("otp_challenges", "sent_at")
