"""revision de accesos

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-02 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0014'
down_revision: Union[str, Sequence[str], None] = '0013'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('access_reviews',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('quarter', sa.String(length=7), nullable=False),
    sa.Column('profile', sa.Unicode(length=80), nullable=False),
    sa.Column('member_oid', sa.String(length=64), nullable=False),
    sa.Column('member_name', sa.Unicode(length=320), nullable=False),
    sa.Column('decision', sa.String(length=20), nullable=False),
    sa.Column('note', sa.Unicode(length=300), nullable=True),
    sa.Column('decided_by', sa.Unicode(length=320), nullable=False),
    sa.Column('decided_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('quarter', 'profile', 'member_oid', name='uq_access_review')
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('access_reviews')
