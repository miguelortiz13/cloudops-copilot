"""golden paths

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-01 20:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0011'
down_revision: Union[str, Sequence[str], None] = '0010'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('golden_path_requests',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('path', sa.String(length=40), nullable=False),
    sa.Column('project', sa.Unicode(length=120), nullable=False),
    sa.Column('name', sa.String(length=20), nullable=False),
    sa.Column('size_gb', sa.Integer(), nullable=True),
    sa.Column('reason', sa.Unicode(length=500), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('requested_by', sa.Unicode(length=320), nullable=False),
    sa.Column('repo', sa.String(length=200), nullable=False),
    sa.Column('pr_number', sa.Integer(), nullable=True),
    sa.Column('pr_url', sa.Unicode(length=300), nullable=True),
    sa.Column('cost_usd', sa.Float(), nullable=False),
    sa.Column('error', sa.Unicode(length=500), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_golden_path_requests_project', 'golden_path_requests', ['project'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('golden_path_requests')
