"""ward boundaries (PostGIS)

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-12
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from geoalchemy2 import Geometry

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")
    op.create_table(
        "boundary_datasets",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("version", sa.String(length=32), nullable=False),
        sa.Column("source_url", sa.String(length=512), nullable=False),
        sa.Column("licence", sa.String(length=64), nullable=False),
        sa.Column("attribution", sa.String(length=255), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("feature_count", sa.Integer(), nullable=False),
        sa.Column("imported_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("key", "sha256", name="uq_boundary_datasets_key_sha256"),
    )
    op.create_index(op.f("ix_boundary_datasets_key"), "boundary_datasets", ["key"], unique=False)
    op.create_table(
        "wards",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("dataset_id", sa.Integer(), nullable=False),
        sa.Column("external_id", sa.String(length=64), nullable=False),
        sa.Column("number", sa.String(length=16), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("names", sa.JSON(), nullable=True),
        sa.Column("body", sa.String(length=160), nullable=False),
        sa.Column("body_code", sa.String(length=32), nullable=True),
        sa.Column("zone", sa.String(length=80), nullable=True),
        sa.Column("district", sa.String(length=80), nullable=False),
        sa.Column("district_code", sa.String(length=16), nullable=True),
        sa.Column("state", sa.String(length=80), nullable=False),
        sa.Column("state_code", sa.String(length=8), nullable=True),
        sa.Column("lgd_code", sa.String(length=16), nullable=True),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("current", sa.Boolean(), nullable=False),
        sa.Column("geom", Geometry("MULTIPOLYGON", srid=4326, spatial_index=False), nullable=False),
        sa.ForeignKeyConstraint(["dataset_id"], ["boundary_datasets.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("dataset_id", "external_id", name="uq_wards_dataset_external"),
    )
    op.create_index(op.f("ix_wards_dataset_id"), "wards", ["dataset_id"], unique=False)
    op.create_index("ix_wards_geom", "wards", ["geom"], unique=False, postgresql_using="gist")
    op.create_index("ix_wards_current_state", "wards", ["current", "state_code"], unique=False)
    op.add_column("issues", sa.Column("ward_id", sa.Integer(), nullable=True))
    op.create_index(op.f("ix_issues_ward_id"), "issues", ["ward_id"], unique=False)
    op.create_foreign_key("fk_issues_ward_id_wards", "issues", "wards", ["ward_id"], ["id"])


def downgrade() -> None:
    op.drop_constraint("fk_issues_ward_id_wards", "issues", type_="foreignkey")
    op.drop_index(op.f("ix_issues_ward_id"), table_name="issues")
    op.drop_column("issues", "ward_id")
    op.drop_index("ix_wards_current_state", table_name="wards")
    op.drop_index("ix_wards_geom", table_name="wards", postgresql_using="gist")
    op.drop_index(op.f("ix_wards_dataset_id"), table_name="wards")
    op.drop_table("wards")
    op.drop_index(op.f("ix_boundary_datasets_key"), table_name="boundary_datasets")
    op.drop_table("boundary_datasets")
    # The postgis extension is left installed: other objects may depend on it.
