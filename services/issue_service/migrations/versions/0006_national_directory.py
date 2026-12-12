"""national directory: state / district / municipal agencies, layered routing, state-aware boundary loads

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-12
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("boundary_datasets", sa.Column("states", sa.Text(), nullable=True))
    op.alter_column("agencies", "code", type_=sa.String(64), existing_type=sa.String(32))
    op.alter_column("agencies", "parent_code", type_=sa.String(64), existing_type=sa.String(32))
    op.add_column("agencies", sa.Column("state_code", sa.String(length=4), nullable=True))
    op.create_index(op.f("ix_agencies_state_code"), "agencies", ["state_code"], unique=False)
    op.alter_column("offices", "code", type_=sa.String(120), existing_type=sa.String(80))
    op.add_column("positions", sa.Column("rank", sa.Integer(), server_default="0", nullable=False))
    op.alter_column("routing_rules", "scope", type_=sa.String(64), existing_type=sa.String(32))
    op.alter_column("routing_rules", "agency_code", type_=sa.String(64), existing_type=sa.String(32))
    # Existing loads were made with a state filter recorded nowhere; mark the all-India layer as Karnataka-only
    # (what the default BOUNDARIES_STATES loaded) so a load for more states is not skipped as "already loaded".
    op.execute("UPDATE boundary_datasets SET states = '29' WHERE key = 'sbm_wards'")


def downgrade() -> None:
    op.alter_column("routing_rules", "agency_code", type_=sa.String(32), existing_type=sa.String(64))
    op.alter_column("routing_rules", "scope", type_=sa.String(32), existing_type=sa.String(64))
    op.drop_column("positions", "rank")
    op.alter_column("offices", "code", type_=sa.String(80), existing_type=sa.String(120))
    op.drop_index(op.f("ix_agencies_state_code"), table_name="agencies")
    op.drop_column("agencies", "state_code")
    op.alter_column("agencies", "parent_code", type_=sa.String(32), existing_type=sa.String(64))
    op.alter_column("agencies", "code", type_=sa.String(32), existing_type=sa.String(64))
    op.drop_column("boundary_datasets", "states")
