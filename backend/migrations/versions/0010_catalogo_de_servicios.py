"""catálogo de servicios

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-01 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0010'
down_revision: Union[str, Sequence[str], None] = '0009'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('services',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('slug', sa.String(length=60), nullable=False),
    sa.Column('name', sa.Unicode(length=120), nullable=False),
    sa.Column('description', sa.Unicode(length=500), nullable=True),
    sa.Column('owner', sa.Unicode(length=200), nullable=True),
    sa.Column('repo_url', sa.Unicode(length=300), nullable=True),
    sa.Column('runbook_url', sa.Unicode(length=300), nullable=True),
    sa.Column('check_url', sa.Unicode(length=300), nullable=True),
    sa.Column('project', sa.Unicode(length=120), nullable=True),
    sa.Column('cluster', sa.String(length=100), nullable=True),
    sa.Column('namespace', sa.String(length=100), nullable=True),
    sa.Column('updated_by', sa.Unicode(length=320), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('slug', name='uq_services_slug')
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('services')
