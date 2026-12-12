"""issue regions: state / district / city codes on each issue, for public region pages

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-12
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Directory agency codes (IN-29, DIST-29-bengaluruurban, ULB-802563 / GBA-5), filled by app.regions.refresh
    op.add_column("issues", sa.Column("region_state", sa.String(length=4), nullable=True))
    op.add_column("issues", sa.Column("region_district", sa.String(length=64), nullable=True))
    op.add_column("issues", sa.Column("region_body", sa.String(length=64), nullable=True))
    op.create_index("ix_issues_region_state", "issues", ["region_state", "status"], unique=False)
    op.create_index("ix_issues_region_district", "issues", ["region_district", "status"], unique=False)
    op.create_index("ix_issues_region_body", "issues", ["region_body", "status"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_issues_region_body", table_name="issues")
    op.drop_index("ix_issues_region_district", table_name="issues")
    op.drop_index("ix_issues_region_state", table_name="issues")
    op.drop_column("issues", "region_body")
    op.drop_column("issues", "region_district")
    op.drop_column("issues", "region_state")
