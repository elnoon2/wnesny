"""Add email verification to users

Existing accounts keep working: email_verified_at is NULL for them (not verified yet). The site shows them a banner
with a "send the link again" button; nothing is blocked unless REQUIRE_VERIFIED_EMAIL is turned on.

Revision ID: f4b8c1d2e6a3
Revises: e3a1f5c7d920
Create Date: 2026-12-17 21:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'f4b8c1d2e6a3'
down_revision = 'e3a1f5c7d920'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('email_verified_at', sa.DateTime(timezone=True), nullable=True))


def downgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('email_verified_at')
