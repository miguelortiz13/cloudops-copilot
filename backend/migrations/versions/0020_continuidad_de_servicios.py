"""continuidad de cada servicio según el BIA (plan 16, 10.1)

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-16 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0020'
down_revision: Union[str, Sequence[str], None] = '0019'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'service_continuity',
        sa.Column('service_id', sa.Integer(), nullable=False),
        sa.Column('tier', sa.String(length=4), nullable=False),
        sa.Column('rto_minutes', sa.Integer(), nullable=False),
        sa.Column('rpo_minutes', sa.Integer(), nullable=False),
        sa.Column('mtpd_minutes', sa.Integer(), nullable=True),
        sa.Column('health_sector', sa.Boolean(), nullable=False),
        sa.Column('depends_on', sa.JSON(), nullable=False),
        sa.Column('bia_ref', sa.Unicode(length=200), nullable=True),
        sa.Column('drp_ref', sa.Unicode(length=300), nullable=True),
        sa.Column('reviewed_at', sa.Date(), nullable=True),
        sa.Column('updated_by', sa.Unicode(length=320), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['service_id'], ['services.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('service_id'),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('service_continuity')
