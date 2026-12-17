"""postura de respaldo por recurso (plan 16, 10.2)

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-16 22:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0021'
down_revision: Union[str, Sequence[str], None] = '0020'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'backup_posture',
        sa.Column('resource_uid', sa.String(length=450), nullable=False),
        sa.Column('account_uid', sa.String(length=200), nullable=False),
        sa.Column('name', sa.Unicode(length=200), nullable=True),
        sa.Column('native_type', sa.String(length=120), nullable=False),
        sa.Column('kind', sa.String(length=8), nullable=False),
        sa.Column('protected', sa.Boolean(), nullable=True),
        sa.Column('source', sa.String(length=40), nullable=True),
        sa.Column('last_backup_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_status', sa.String(length=40), nullable=True),
        sa.Column('rpo_minutes', sa.Integer(), nullable=True),
        sa.Column('geo_redundant', sa.Boolean(), nullable=True),
        sa.Column('vault', sa.String(length=450), nullable=True),
        sa.Column('policy', sa.Unicode(length=200), nullable=True),
        sa.Column('details', sa.JSON(), nullable=False),
        sa.Column('checked_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('resource_uid'),
    )
    op.create_index(op.f('ix_backup_posture_account_uid'), 'backup_posture', ['account_uid'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_backup_posture_account_uid'), table_name='backup_posture')
    op.drop_table('backup_posture')
