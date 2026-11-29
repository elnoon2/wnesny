"""Add the price agreed before commit (price_status), the live pickup ETA cache and the driver's heading

Existing rows keep their data. Older requests get price_status NULL, which means "sent before prices were confirmed
in advance": they keep the older suggested contribution, clearly labelled. All new columns are nullable.

Revision ID: 051cd427cdee
Revises: 7192aa378266
Create Date: 2026-11-23 20:03:27.222405

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '051cd427cdee'
down_revision = '7192aa378266'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('ride_requests', schema=None) as batch_op:
        batch_op.add_column(sa.Column('price_status', sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column('eta_distance_m', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('eta_duration_s', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('eta_route_geometry', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('eta_from_lat', sa.Float(), nullable=True))
        batch_op.add_column(sa.Column('eta_from_lng', sa.Float(), nullable=True))
        batch_op.add_column(sa.Column('eta_checked_at', sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column('eta_status', sa.String(length=20), nullable=True))
        batch_op.create_check_constraint(op.f('ck_ride_requests_price_status_valid'),
                                         "price_status IS NULL OR price_status IN ('quoted', 'unpriced')")
        batch_op.create_check_constraint(op.f('ck_ride_requests_eta_status_valid'),
                                         "eta_status IS NULL OR eta_status IN ('ok', 'unavailable')")

    # Requests that already carry a confirmed quote amount were priced before commit.
    op.execute("UPDATE ride_requests SET price_status = 'quoted' WHERE confirmed_amount_piasters IS NOT NULL")

    with op.batch_alter_table('rides', schema=None) as batch_op:
        batch_op.add_column(sa.Column('current_heading', sa.Float(), nullable=True))


def downgrade():
    with op.batch_alter_table('rides', schema=None) as batch_op:
        batch_op.drop_column('current_heading')

    with op.batch_alter_table('ride_requests', schema=None) as batch_op:
        batch_op.drop_constraint(op.f('ck_ride_requests_eta_status_valid'), type_='check')
        batch_op.drop_constraint(op.f('ck_ride_requests_price_status_valid'), type_='check')
        batch_op.drop_column('eta_status')
        batch_op.drop_column('eta_checked_at')
        batch_op.drop_column('eta_from_lng')
        batch_op.drop_column('eta_from_lat')
        batch_op.drop_column('eta_route_geometry')
        batch_op.drop_column('eta_duration_s')
        batch_op.drop_column('eta_distance_m')
        batch_op.drop_column('price_status')
