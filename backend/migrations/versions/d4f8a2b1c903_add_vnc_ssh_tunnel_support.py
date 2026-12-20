"""add vnc ssh tunnel support

Revision ID: d4f8a2b1c903
Revises: c3e1a9d4f802
Create Date: 2026-12-20 17:40:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d4f8a2b1c903"
down_revision: Union[str, None] = "c3e1a9d4f802"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("vnc_connection_profiles") as batch_op:
        batch_op.add_column(sa.Column("ssh_profile_id", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column(
                "remote_vnc_host",
                sa.String(length=255),
                nullable=False,
                server_default="127.0.0.1",
            )
        )
        batch_op.create_index(
            "ix_vnc_connection_profiles_ssh_profile_id",
            ["ssh_profile_id"],
            unique=False,
        )
        batch_op.create_foreign_key(
            "fk_vnc_connection_profiles_ssh_profile_id",
            "connection_profiles",
            ["ssh_profile_id"],
            ["id"],
            ondelete="SET NULL",
        )

    with op.batch_alter_table("vnc_sessions") as batch_op:
        batch_op.add_column(sa.Column("tunnel_id", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("tunnel_bind_host", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("tunnel_local_port", sa.Integer(), nullable=True))
        batch_op.create_index("ix_vnc_sessions_tunnel_id", ["tunnel_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("vnc_sessions") as batch_op:
        batch_op.drop_index("ix_vnc_sessions_tunnel_id")
        batch_op.drop_column("tunnel_local_port")
        batch_op.drop_column("tunnel_bind_host")
        batch_op.drop_column("tunnel_id")

    with op.batch_alter_table("vnc_connection_profiles") as batch_op:
        batch_op.drop_constraint(
            "fk_vnc_connection_profiles_ssh_profile_id", type_="foreignkey"
        )
        batch_op.drop_index("ix_vnc_connection_profiles_ssh_profile_id")
        batch_op.drop_column("remote_vnc_host")
        batch_op.drop_column("ssh_profile_id")
