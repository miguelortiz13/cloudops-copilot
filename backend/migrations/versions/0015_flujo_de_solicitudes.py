"""flujo de solicitudes

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-02 22:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0015'
down_revision: Union[str, Sequence[str], None] = '0014'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('golden_path_requests', sa.Column('kind', sa.String(length=20), nullable=False, server_default='complemento'))
    op.add_column('golden_path_requests', sa.Column('requested_oid', sa.String(length=64), nullable=True))
    op.add_column('golden_path_requests', sa.Column('decided_by', sa.Unicode(length=320), nullable=True))
    op.add_column('golden_path_requests', sa.Column('decided_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('golden_path_requests', sa.Column('auto_approved', sa.Boolean(), nullable=True))
    op.create_table('golden_path_events',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('request_id', sa.Integer(), nullable=False),
    sa.Column('at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('actor', sa.Unicode(length=320), nullable=False),
    sa.Column('event', sa.String(length=30), nullable=False),
    sa.Column('from_status', sa.String(length=20), nullable=True),
    sa.Column('to_status', sa.String(length=20), nullable=True),
    sa.Column('comment', sa.UnicodeText(), nullable=True),
    sa.ForeignKeyConstraint(['request_id'], ['golden_path_requests.id']),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_golden_path_events_request_id', 'golden_path_events', ['request_id'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('golden_path_events')
    for c in ('auto_approved', 'decided_at', 'decided_by', 'requested_oid', 'kind'):
        op.drop_column('golden_path_requests', c)
