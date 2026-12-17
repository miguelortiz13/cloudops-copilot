"""bóveda de evidencia y bitácora de continuidad (plan 16, 10.3)

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-17 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0022'
down_revision: Union[str, Sequence[str], None] = '0021'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'evidence',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('service_slug', sa.String(length=120), nullable=True),
        sa.Column('kind', sa.String(length=20), nullable=False),
        sa.Column('filename', sa.Unicode(length=200), nullable=False),
        sa.Column('content_type', sa.String(length=120), nullable=False),
        sa.Column('size', sa.Integer(), nullable=False),
        sa.Column('sha256', sa.String(length=64), nullable=False),
        sa.Column('container', sa.String(length=63), nullable=False),
        sa.Column('blob', sa.String(length=300), nullable=False),
        sa.Column('description', sa.Unicode(length=500), nullable=True),
        sa.Column('retention_years', sa.Integer(), nullable=False),
        sa.Column('uploaded_by', sa.Unicode(length=320), nullable=False),
        sa.Column('uploaded_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('verified_ok', sa.Boolean(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_evidence_service_slug'), 'evidence', ['service_slug'], unique=False)
    op.create_index(op.f('ix_evidence_sha256'), 'evidence', ['sha256'], unique=False)
    op.create_table(
        'continuity_log',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('service_slug', sa.String(length=120), nullable=True),
        sa.Column('at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('actor', sa.Unicode(length=320), nullable=False),
        sa.Column('kind', sa.String(length=20), nullable=False),
        sa.Column('text', sa.UnicodeText(), nullable=False),
        sa.Column('evidence_id', sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(['evidence_id'], ['evidence.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_continuity_log_service_slug'), 'continuity_log', ['service_slug'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_continuity_log_service_slug'), table_name='continuity_log')
    op.drop_table('continuity_log')
    op.drop_index(op.f('ix_evidence_sha256'), table_name='evidence')
    op.drop_index(op.f('ix_evidence_service_slug'), table_name='evidence')
    op.drop_table('evidence')
