"""half free days (Arbeitgeber gibt halben Tag frei)

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-03 12:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('holidays', sa.Column('half_day', sa.Boolean(), server_default=sa.text('false'), nullable=False))


def downgrade() -> None:
    op.drop_column('holidays', 'half_day')
