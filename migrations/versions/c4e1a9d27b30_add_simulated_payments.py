"""Add simulated payments (no real money; card details are never stored)

Revision ID: c4e1a9d27b30
Revises: b7c2d4e8f901
Create Date: 2026-11-23 10:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'c4e1a9d27b30'
down_revision = 'b7c2d4e8f901'
branch_labels = None
depends_on = None


def upgrade():
    # Money is integer piasters. One payment per request (unique request_id). Only a masked method label is stored.
    op.create_table(
        'payments',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('request_id', sa.Integer(), nullable=False),
        sa.Column('payer_id', sa.Integer(), nullable=False),
        sa.Column('payee_id', sa.Integer(), nullable=False),
        sa.Column('amount_piasters', sa.Integer(), nullable=False),
        sa.Column('currency', sa.String(length=3), nullable=False),
        sa.Column('method', sa.String(length=20), nullable=False),
        sa.Column('method_label', sa.String(length=40), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('failure_reason', sa.String(length=120), nullable=True),
        sa.Column('reference', sa.String(length=20), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('paid_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('refunded_at', sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint('amount_piasters > 0', name=op.f('ck_payments_amount_positive')),
        sa.CheckConstraint("method IN ('cash', 'demo_card', 'demo_wallet')", name=op.f('ck_payments_method_valid')),
        sa.CheckConstraint("status IN ('pending', 'paid', 'failed', 'refunded')", name=op.f('ck_payments_status_valid')),
        sa.ForeignKeyConstraint(['payee_id'], ['users.id'], name=op.f('fk_payments_payee_id_users')),
        sa.ForeignKeyConstraint(['payer_id'], ['users.id'], name=op.f('fk_payments_payer_id_users')),
        sa.ForeignKeyConstraint(['request_id'], ['ride_requests.id'], name=op.f('fk_payments_request_id_ride_requests')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_payments')),
        sa.UniqueConstraint('reference', name=op.f('uq_payments_reference')),
        sa.UniqueConstraint('request_id', name=op.f('uq_payments_request_id')),
    )
    with op.batch_alter_table('payments', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_payments_payee_id'), ['payee_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_payments_payer_id'), ['payer_id'], unique=False)


def downgrade():
    with op.batch_alter_table('payments', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_payments_payer_id'))
        batch_op.drop_index(batch_op.f('ix_payments_payee_id'))
    op.drop_table('payments')
