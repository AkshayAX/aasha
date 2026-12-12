"""directory uploads: audit who uploaded which file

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
    op.add_column("directory_imports", sa.Column("kind", sa.String(length=16), server_default="sync", nullable=False))
    op.add_column("directory_imports", sa.Column("mode", sa.String(length=16), nullable=True))
    op.add_column("directory_imports", sa.Column("actor", sa.String(length=80), server_default="system",
                                                 nullable=False))
    op.add_column("directory_imports", sa.Column("filename", sa.String(length=200), nullable=True))
    op.add_column("directory_imports", sa.Column("content", sa.Text(), nullable=True))
    op.create_index("ix_directory_imports_imported_at", "directory_imports", ["imported_at"], unique=False)
    # Contacts are now owned by admin uploads; earlier syncs stored fictional demo rows. Clear them so the
    # next sync regenerates consistent placeholders (real contacts did not exist yet).
    op.execute("UPDATE positions SET holder_name = NULL, email = NULL, phone = NULL, contact_status = 'unverified', "
               "notes = NULL WHERE contact_status = 'demo'")


def downgrade() -> None:
    op.drop_index("ix_directory_imports_imported_at", table_name="directory_imports")
    for col in ("content", "filename", "actor", "mode", "kind"):
        op.drop_column("directory_imports", col)
