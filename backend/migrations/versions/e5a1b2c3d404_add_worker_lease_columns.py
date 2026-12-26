"""Add worker ownership lease columns to connectivity_jobs and software_deployments

Revision ID: e5a1b2c3d404
Revises: d4f8a2b1c903
Create Date: 2026-12-26 06:50:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e5a1b2c3d404"
down_revision: Union[str, None] = "d4f8a2b1c903"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("connectivity_jobs", schema=None) as batch_op:
        batch_op.add_column(sa.Column("locked_by", sa.String(length=128), nullable=True))
        batch_op.add_column(sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True))

    with op.batch_alter_table("software_deployments", schema=None) as batch_op:
        batch_op.add_column(sa.Column("locked_by", sa.String(length=128), nullable=True))
        batch_op.add_column(sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("software_deployments", schema=None) as batch_op:
        batch_op.drop_column("locked_at")
        batch_op.drop_column("locked_by")

    with op.batch_alter_table("connectivity_jobs", schema=None) as batch_op:
        batch_op.drop_column("locked_at")
        batch_op.drop_column("locked_by")
