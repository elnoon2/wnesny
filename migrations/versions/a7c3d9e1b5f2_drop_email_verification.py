"""Remove email verification from users

The email verification feature was dropped. This removes the unused users.email_verified_at column.

Revision ID: a7c3d9e1b5f2
Revises: f4b8c1d2e6a3
Create Date: 2026-12-17 22:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'a7c3d9e1b5f2'
down_revision = 'f4b8c1d2e6a3'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('email_verified_at')


def downgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('email_verified_at', sa.DateTime(timezone=True), nullable=True))
