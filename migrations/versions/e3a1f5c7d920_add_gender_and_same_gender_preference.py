"""Add the self-declared gender and the optional same-gender ride preference to users

Existing accounts keep all their data: gender is NULL (not asked yet) and same_gender_only is false, so nothing
about their matching changes until they choose it on their profile.

Revision ID: e3a1f5c7d920
Revises: 051cd427cdee
Create Date: 2026-11-26 02:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'e3a1f5c7d920'
down_revision = '051cd427cdee'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('gender', sa.String(length=10), nullable=True))
        batch_op.add_column(sa.Column('same_gender_only', sa.Boolean(), server_default=sa.false(), nullable=False))
        batch_op.create_check_constraint(op.f('ck_users_gender_valid'),
                                         "gender IS NULL OR gender IN ('female', 'male')")


def downgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_constraint(op.f('ck_users_gender_valid'), type_='check')
        batch_op.drop_column('same_gender_only')
        batch_op.drop_column('gender')
