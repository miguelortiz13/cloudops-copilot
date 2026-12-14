"""stacks, cambios, bajas, vencimientos y verificación de las solicitudes (fase 9.2-9.6)

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-14 08:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0019'
down_revision: Union[str, Sequence[str], None] = '0018'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

COLUMNAS = [
    sa.Column('manifest', sa.UnicodeText(), nullable=True),
    sa.Column('parent_id', sa.Integer(), nullable=True),
    sa.Column('expires_on', sa.Date(), nullable=True),
    sa.Column('file_path', sa.String(length=200), nullable=True),
    sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('real_cost_usd', sa.Float(), nullable=True),
]


def upgrade() -> None:
    """Upgrade schema."""
    for c in COLUMNAS:
        op.add_column('golden_path_requests', c)
    op.create_index('ix_golden_path_requests_parent_id', 'golden_path_requests', ['parent_id'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_golden_path_requests_parent_id', table_name='golden_path_requests')
    for c in reversed(COLUMNAS):
        op.drop_column('golden_path_requests', c.name)
