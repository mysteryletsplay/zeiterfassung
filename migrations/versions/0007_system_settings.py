"""system settings (AD, mail, login) and AD login name

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-03 14:00:00
"""
import os

from alembic import op
import sqlalchemy as sa


revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'system_settings',
        sa.Column('key', sa.String(length=64), nullable=False),
        sa.Column('value', sa.Text(), nullable=False),
        sa.Column('encrypted', sa.Boolean(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_by_id', sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(['updated_by_id'], ['users.id']),
        sa.PrimaryKeyConstraint('key'),
    )
    op.add_column('users', sa.Column('ad_upn', sa.String(length=254), nullable=True))
    op.create_unique_constraint('uq_users_ad_upn', 'users', ['ad_upn'])
    app_user = os.environ.get("APP_DB_USER")
    if app_user:
        if not app_user.replace("_", "").isalnum():
            raise ValueError("APP_DB_USER enthält ungültige Zeichen")
        op.execute(f'GRANT SELECT, INSERT, UPDATE, DELETE ON system_settings TO "{app_user}"')


def downgrade() -> None:
    op.drop_constraint('uq_users_ad_upn', 'users', type_='unique')
    op.drop_column('users', 'ad_upn')
    op.drop_table('system_settings')
