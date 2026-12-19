"""phase1_1_session_profile_id

Revision ID: 803df409f716
Revises: 2d9ce6882d7d
Create Date: 2026-12-19 23:16:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '803df409f716'
down_revision: Union[str, None] = '2d9ce6882d7d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('remote_terminal_sessions', schema=None) as batch_op:
        batch_op.add_column(sa.Column('profile_id', sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f('ix_remote_terminal_sessions_profile_id'), ['profile_id'], unique=False)
        batch_op.create_foreign_key('fk_remote_terminal_sessions_profile_id', 'connection_profiles', ['profile_id'], ['id'], ondelete='SET NULL')


def downgrade() -> None:
    with op.batch_alter_table('remote_terminal_sessions', schema=None) as batch_op:
        batch_op.drop_constraint('fk_remote_terminal_sessions_profile_id', type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_remote_terminal_sessions_profile_id'))
        batch_op.drop_column('profile_id')
