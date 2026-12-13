"""nivel y conexión de las solicitudes de infraestructura (asistente)

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-13 05:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0018'
down_revision: Union[str, Sequence[str], None] = '0017'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('golden_path_requests', sa.Column('tier', sa.String(length=1), nullable=True))
    op.add_column('golden_path_requests', sa.Column('connection', sa.String(length=80), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('golden_path_requests', 'connection')
    op.drop_column('golden_path_requests', 'tier')
