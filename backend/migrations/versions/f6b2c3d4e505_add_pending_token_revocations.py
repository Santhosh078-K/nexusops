"""Add pending_token_revocations table for durable encrypted Guacamole cleanup

Revision ID: f6b2c3d4e505
Revises: e5a1b2c3d404
Create Date: 2026-12-26 07:05:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f6b2c3d4e505"
down_revision: Union[str, None] = "e5a1b2c3d404"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "pending_token_revocations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("session_uuid", sa.String(length=64), nullable=False),
        sa.Column("protocol", sa.String(length=16), nullable=False, server_default="rdp"),
        sa.Column("encrypted_token", sa.Text(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.String(length=255), nullable=True),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("session_uuid", name="uq_pending_token_revocations_session_uuid"),
    )
    op.create_index(
        op.f("ix_pending_token_revocations_id"),
        "pending_token_revocations",
        ["id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_pending_token_revocations_session_uuid"),
        "pending_token_revocations",
        ["session_uuid"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_pending_token_revocations_session_uuid"),
        table_name="pending_token_revocations",
    )
    op.drop_index(
        op.f("ix_pending_token_revocations_id"),
        table_name="pending_token_revocations",
    )
    op.drop_table("pending_token_revocations")
