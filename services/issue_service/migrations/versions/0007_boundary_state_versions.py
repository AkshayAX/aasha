"""boundary datasets: one version per (file, state selection)

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-12
"""
from collections.abc import Sequence

from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("uq_boundary_datasets_key_sha256", "boundary_datasets", type_="unique")
    op.create_unique_constraint("uq_boundary_datasets_key_sha256_states", "boundary_datasets",
                                ["key", "sha256", "states"], postgresql_nulls_not_distinct=True)


def downgrade() -> None:
    op.drop_constraint("uq_boundary_datasets_key_sha256_states", "boundary_datasets", type_="unique")
    op.create_unique_constraint("uq_boundary_datasets_key_sha256", "boundary_datasets", ["key", "sha256"])
