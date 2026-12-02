"""check de golden paths

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-02 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0013'
down_revision: Union[str, Sequence[str], None] = '0012'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('golden_path_requests', sa.Column('checked_sha', sa.String(length=40), nullable=True))
    op.add_column('golden_path_requests', sa.Column('check_ok', sa.Boolean(), nullable=True))
    op.add_column('golden_path_requests', sa.Column('check_detail', sa.Unicode(length=300), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('golden_path_requests', 'check_detail')
    op.drop_column('golden_path_requests', 'check_ok')
    op.drop_column('golden_path_requests', 'checked_sha')
