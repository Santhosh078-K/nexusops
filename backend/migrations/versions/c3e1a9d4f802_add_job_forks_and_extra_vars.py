"""add job forks and extra_vars

Revision ID: c3e1a9d4f802
Revises: 7ddab90b129a
Create Date: 2026-12-20 17:15:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c3e1a9d4f802"
down_revision: Union[str, None] = "7ddab90b129a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("jobs") as batch_op:
        batch_op.add_column(
            sa.Column("forks", sa.Integer(), nullable=False, server_default="5")
        )
        batch_op.add_column(sa.Column("extra_vars", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("jobs") as batch_op:
        batch_op.drop_column("extra_vars")
        batch_op.drop_column("forks")
