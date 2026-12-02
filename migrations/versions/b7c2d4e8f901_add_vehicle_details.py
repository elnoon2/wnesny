"""Add optional vehicle details to users

Revision ID: b7c2d4e8f901
Revises: 9caea3bd5d38
Create Date: 2026-11-22 10:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'b7c2d4e8f901'
down_revision = '9caea3bd5d38'
branch_labels = None
depends_on = None


def upgrade():
    # All nullable: drivers fill them in on their profile; passengers see them only after acceptance.
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('vehicle_model', sa.String(length=60), nullable=True))
        batch_op.add_column(sa.Column('vehicle_color', sa.String(length=30), nullable=True))
        batch_op.add_column(sa.Column('vehicle_plate', sa.String(length=20), nullable=True))


def downgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('vehicle_plate')
        batch_op.drop_column('vehicle_color')
        batch_op.drop_column('vehicle_model')
