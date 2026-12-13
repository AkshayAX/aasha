"""Indexes for cursor (keyset) pagination of the complaint feed, history and outbox.

Each index matches a feed's ORDER BY exactly (status first, then the sort keys, id last), so every page is an
index range scan whatever its depth.

Revision ID: 0011
Revises: 0010
"""
from collections.abc import Sequence

from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INDEXES = {
    "ix_issues_feed_recent": ("issues", ["status", "last_reported_at", "id"]),
    "ix_issues_feed_reporters": ("issues", ["status", "reporters_count", "last_reported_at", "id"]),
    "ix_issues_lat_lng": ("issues", ["lat", "lng"]),  # map viewport queries
    "ix_issue_events_issue_time": ("issue_events", ["issue_id", "created_at", "id"]),
    "ix_outbound_mails_created": ("outbound_mails", ["created_at", "id"]),
}


def upgrade() -> None:
    for name, (table, cols) in INDEXES.items():
        op.create_index(name, table, cols)


def downgrade() -> None:
    for name, (table, _) in INDEXES.items():
        op.drop_index(name, table_name=table)
