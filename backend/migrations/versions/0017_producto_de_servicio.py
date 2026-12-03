"""producto de cada servicio (plan 15, A5)

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-03 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0017'
down_revision: Union[str, Sequence[str], None] = '0016'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('services', sa.Column('product', sa.Unicode(length=120), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('services', 'product')
