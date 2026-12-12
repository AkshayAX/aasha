"""points ledger, badges and the event inbox (points computed from issue-service domain events)

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-12
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "processed_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("type", sa.String(length=48), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "issue_reports",
        sa.Column("report_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("issue_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("is_first", sa.Boolean(), nullable=False),
        sa.Column("has_photo", sa.Boolean(), nullable=False),
        sa.Column("withdrawn", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("report_id"),
    )
    op.create_index(op.f("ix_issue_reports_issue_id"), "issue_reports", ["issue_id"], unique=False)
    op.create_index(op.f("ix_issue_reports_user_id"), "issue_reports", ["user_id"], unique=False)
    op.create_table(
        "points_ledger",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("rule", sa.String(length=32), nullable=False),
        sa.Column("ref", sa.String(length=80), nullable=False),
        sa.Column("points", sa.Integer(), nullable=False),
        sa.Column("issue_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("issue_code", sa.String(length=16), nullable=True),
        sa.Column("ward_id", sa.Integer(), nullable=True),
        sa.Column("state_code", sa.String(length=4), nullable=True),
        sa.Column("reverses_id", sa.Integer(), nullable=True),
        sa.Column("note", sa.String(length=64), nullable=True),
        sa.Column("event_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("earned_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("reverses_id"),
        sa.UniqueConstraint("user_id", "rule", "ref", name="uq_points_ledger_award"),
    )
    op.create_index("ix_points_ledger_user_rule", "points_ledger", ["user_id", "rule"], unique=False)
    op.create_index("ix_points_ledger_earned", "points_ledger", ["earned_at"], unique=False)
    op.create_index("ix_points_ledger_state_earned", "points_ledger", ["state_code", "earned_at"], unique=False)
    op.create_index(op.f("ix_points_ledger_issue_id"), "points_ledger", ["issue_id"], unique=False)
    op.create_table(
        "user_badges",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("badge", sa.String(length=32), nullable=False),
        sa.Column("tier", sa.Integer(), nullable=False),
        sa.Column("awarded_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id", "badge", "tier"),
    )
    # Points are now the sum of the ledger, rebuilt from domain events (issue-service backfills its history).
    op.execute("UPDATE users SET reputation = 0")


def downgrade() -> None:
    op.drop_table("user_badges")
    op.drop_index(op.f("ix_points_ledger_issue_id"), table_name="points_ledger")
    op.drop_index("ix_points_ledger_state_earned", table_name="points_ledger")
    op.drop_index("ix_points_ledger_earned", table_name="points_ledger")
    op.drop_index("ix_points_ledger_user_rule", table_name="points_ledger")
    op.drop_table("points_ledger")
    op.drop_index(op.f("ix_issue_reports_user_id"), table_name="issue_reports")
    op.drop_index(op.f("ix_issue_reports_issue_id"), table_name="issue_reports")
    op.drop_table("issue_reports")
    op.drop_table("processed_events")
