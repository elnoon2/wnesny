"""Add zones, fare quotes, trip stages with pickup PIN, ride preferences, onboarding, admin review of reports

Existing rows keep their data: every new column is nullable or has a server default. Before the new partial unique
index (one pending "Ride now" offer per passenger) is created, any older duplicate pending instant offers of the
same passenger (expired offers left by the old dispatch race) are marked cancelled, keeping the newest one.

Revision ID: 7192aa378266
Revises: c4e1a9d27b30
Create Date: 2026-11-23 17:59:14.120640

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '7192aa378266'
down_revision = 'c4e1a9d27b30'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('zones',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('slug', sa.String(length=40), nullable=False),
    sa.Column('name_en', sa.String(length=80), nullable=False),
    sa.Column('name_ar', sa.String(length=80), nullable=False),
    sa.Column('governorate', sa.String(length=20), nullable=False),
    sa.Column('point_name', sa.String(length=120), nullable=False),
    sa.Column('lat', sa.Float(), nullable=False),
    sa.Column('lng', sa.Float(), nullable=False),
    sa.Column('source', sa.String(length=255), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_zones')),
    sa.UniqueConstraint('slug', name=op.f('uq_zones_slug'))
    )
    op.create_table('interest_suggestions',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('category', sa.String(length=40), nullable=False),
    sa.Column('interest_name', sa.String(length=80), nullable=False),
    sa.Column('confidence', sa.Float(), nullable=False),
    sa.Column('snippet', sa.String(length=200), nullable=True),
    sa.Column('model', sa.String(length=60), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('decided_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint("status IN ('suggested', 'accepted', 'removed')", name=op.f('ck_interest_suggestions_status_valid')),
    sa.CheckConstraint('confidence >= 0 AND confidence <= 1', name=op.f('ck_interest_suggestions_confidence_range')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_interest_suggestions_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_interest_suggestions')),
    sa.UniqueConstraint('user_id', 'interest_name', name='uq_interest_suggestions_user_interest')
    )
    with op.batch_alter_table('interest_suggestions', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_interest_suggestions_user_id'), ['user_id'], unique=False)

    op.create_table('onboarding_answers',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('question_key', sa.String(length=40), nullable=False),
    sa.Column('choice', sa.String(length=40), nullable=True),
    sa.Column('text', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_onboarding_answers_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_onboarding_answers')),
    sa.UniqueConstraint('user_id', 'question_key', name='uq_onboarding_answers_user_question')
    )
    with op.batch_alter_table('onboarding_answers', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_onboarding_answers_user_id'), ['user_id'], unique=False)

    op.create_table('zone_routes',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('from_zone_id', sa.Integer(), nullable=False),
    sa.Column('to_zone_id', sa.Integer(), nullable=False),
    sa.Column('distance_m', sa.Integer(), nullable=False),
    sa.Column('duration_s', sa.Integer(), nullable=False),
    sa.Column('is_graph_edge', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('verified', sa.Boolean(), nullable=False),
    sa.Column('source', sa.String(length=255), nullable=False),
    sa.Column('loaded_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint('distance_m > 0 AND duration_s > 0', name=op.f('ck_zone_routes_positive')),
    sa.CheckConstraint('from_zone_id <> to_zone_id', name=op.f('ck_zone_routes_not_self_route')),
    sa.ForeignKeyConstraint(['from_zone_id'], ['zones.id'], name=op.f('fk_zone_routes_from_zone_id_zones'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['to_zone_id'], ['zones.id'], name=op.f('fk_zone_routes_to_zone_id_zones'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_zone_routes')),
    sa.UniqueConstraint('from_zone_id', 'to_zone_id', name='uq_zone_routes_from_to')
    )
    with op.batch_alter_table('zone_routes', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_zone_routes_from_zone_id'), ['from_zone_id'], unique=False)

    op.create_table('fare_quotes',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('ride_id', sa.Integer(), nullable=True),
    sa.Column('ride_mode', sa.String(length=20), nullable=False),
    sa.Column('pickup_text', sa.String(length=255), nullable=True),
    sa.Column('pickup_lat', sa.Float(), nullable=False),
    sa.Column('pickup_lng', sa.Float(), nullable=False),
    sa.Column('dropoff_text', sa.String(length=255), nullable=True),
    sa.Column('dropoff_lat', sa.Float(), nullable=False),
    sa.Column('dropoff_lng', sa.Float(), nullable=False),
    sa.Column('distance_m', sa.Integer(), nullable=False),
    sa.Column('duration_s', sa.Integer(), nullable=False),
    sa.Column('route_geometry', sa.Text(), nullable=True),
    sa.Column('breakdown_json', sa.Text(), nullable=False),
    sa.Column('total_piasters', sa.Integer(), nullable=False),
    sa.Column('pricing_version', sa.String(length=40), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('confirmed_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint("ride_mode IN ('shared', 'instant')", name=op.f('ck_fare_quotes_mode_valid')),
    sa.CheckConstraint("status IN ('active', 'confirmed')", name=op.f('ck_fare_quotes_status_valid')),
    sa.CheckConstraint('total_piasters > 0', name=op.f('ck_fare_quotes_total_positive')),
    sa.ForeignKeyConstraint(['ride_id'], ['rides.id'], name=op.f('fk_fare_quotes_ride_id_rides')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_fare_quotes_user_id_users')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_fare_quotes'))
    )
    with op.batch_alter_table('fare_quotes', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_fare_quotes_ride_id'), ['ride_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_fare_quotes_user_id'), ['user_id'], unique=False)

    op.create_table('ride_preferred_interests',
    sa.Column('ride_id', sa.Integer(), nullable=False),
    sa.Column('interest_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['interest_id'], ['interests.id'], name=op.f('fk_ride_preferred_interests_interest_id_interests'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['ride_id'], ['rides.id'], name=op.f('fk_ride_preferred_interests_ride_id_rides'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('ride_id', 'interest_id', name=op.f('pk_ride_preferred_interests'))
    )
    with op.batch_alter_table('interests', schema=None) as batch_op:
        batch_op.add_column(sa.Column('is_custom', sa.Boolean(), server_default=sa.false(), nullable=False))

    with op.batch_alter_table('reports', schema=None) as batch_op:
        batch_op.add_column(sa.Column('resolved_by_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column('resolution_note', sa.String(length=500), nullable=True))
        batch_op.create_foreign_key(batch_op.f('fk_reports_resolved_by_id_users'), 'users', ['resolved_by_id'], ['id'])

    # Data step for the new index: keep only the newest pending instant offer per passenger.
    op.execute(
        "UPDATE ride_requests SET status = 'cancelled' "
        "WHERE is_instant = " + ("true" if op.get_bind().dialect.name == "postgresql" else "1") + " "
        "AND status = 'pending' AND id NOT IN ("
        "  SELECT MAX(id) FROM ride_requests r2 WHERE r2.is_instant = ride_requests.is_instant "
        "  AND r2.status = 'pending' GROUP BY r2.passenger_id)"
    )
    with op.batch_alter_table('ride_requests', schema=None) as batch_op:
        batch_op.add_column(sa.Column('quote_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('confirmed_amount_piasters', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('detour_s', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('detour_status', sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column('pickup_pin', sa.String(length=8), nullable=True))
        batch_op.add_column(sa.Column('pin_attempts', sa.Integer(), server_default='0', nullable=False))
        batch_op.add_column(sa.Column('pin_verified_at', sa.DateTime(timezone=True), nullable=True))
        batch_op.create_check_constraint(op.f('ck_ride_requests_confirmed_amount_positive'),
                                         'confirmed_amount_piasters IS NULL OR confirmed_amount_piasters > 0')
        batch_op.create_check_constraint(op.f('ck_ride_requests_detour_status_valid'),
                                         "detour_status IS NULL OR detour_status IN ('ok', 'unverified')")
        batch_op.create_check_constraint(op.f('ck_ride_requests_pin_attempts_valid'), 'pin_attempts >= 0')
        batch_op.create_index('uq_ride_requests_one_pending_instant', ['passenger_id'], unique=True, sqlite_where=sa.text("is_instant = 1 AND status = 'pending'"), postgresql_where=sa.text("is_instant AND status = 'pending'"))
        batch_op.create_unique_constraint(batch_op.f('uq_ride_requests_quote_id'), ['quote_id'])
        batch_op.create_foreign_key(batch_op.f('fk_ride_requests_quote_id_fare_quotes'), 'fare_quotes', ['quote_id'], ['id'])

    with op.batch_alter_table('rides', schema=None) as batch_op:
        batch_op.add_column(sa.Column('conversation_style', sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column('preferred_field', sa.String(length=150), nullable=True))
        batch_op.add_column(sa.Column('trip_stage', sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column('en_route_at', sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column('arrived_at', sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column('started_at', sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True))
        batch_op.create_check_constraint(
            op.f('ck_rides_trip_stage_valid'),
            "trip_stage IS NULL OR trip_stage IN ('en_route', 'arrived', 'started', 'completed')")
        batch_op.create_check_constraint(
            op.f('ck_rides_conversation_style_valid'),
            "conversation_style IS NULL OR conversation_style IN ('talkative', 'quiet', 'depends')")

    # Completed rides from before trip stages: mark them completed so history reads consistently.
    op.execute("UPDATE rides SET trip_stage = 'completed' WHERE status = 'completed' AND trip_stage IS NULL")

    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('is_admin', sa.Boolean(), server_default=sa.false(), nullable=False))
        batch_op.add_column(sa.Column('onboarding_status', sa.String(length=20), nullable=True))



def downgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('onboarding_status')
        batch_op.drop_column('is_admin')

    with op.batch_alter_table('rides', schema=None) as batch_op:
        batch_op.drop_constraint(op.f('ck_rides_conversation_style_valid'), type_='check')
        batch_op.drop_constraint(op.f('ck_rides_trip_stage_valid'), type_='check')
        batch_op.drop_column('completed_at')
        batch_op.drop_column('started_at')
        batch_op.drop_column('arrived_at')
        batch_op.drop_column('en_route_at')
        batch_op.drop_column('trip_stage')
        batch_op.drop_column('preferred_field')
        batch_op.drop_column('conversation_style')

    with op.batch_alter_table('ride_requests', schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f('fk_ride_requests_quote_id_fare_quotes'), type_='foreignkey')
        batch_op.drop_constraint(batch_op.f('uq_ride_requests_quote_id'), type_='unique')
        batch_op.drop_constraint(op.f('ck_ride_requests_pin_attempts_valid'), type_='check')
        batch_op.drop_constraint(op.f('ck_ride_requests_detour_status_valid'), type_='check')
        batch_op.drop_constraint(op.f('ck_ride_requests_confirmed_amount_positive'), type_='check')
        batch_op.drop_index('uq_ride_requests_one_pending_instant', sqlite_where=sa.text("is_instant = 1 AND status = 'pending'"), postgresql_where=sa.text("is_instant AND status = 'pending'"))
        batch_op.drop_column('pin_verified_at')
        batch_op.drop_column('pin_attempts')
        batch_op.drop_column('pickup_pin')
        batch_op.drop_column('detour_status')
        batch_op.drop_column('detour_s')
        batch_op.drop_column('confirmed_amount_piasters')
        batch_op.drop_column('quote_id')

    with op.batch_alter_table('reports', schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f('fk_reports_resolved_by_id_users'), type_='foreignkey')
        batch_op.drop_column('resolution_note')
        batch_op.drop_column('resolved_at')
        batch_op.drop_column('resolved_by_id')

    with op.batch_alter_table('interests', schema=None) as batch_op:
        batch_op.drop_column('is_custom')

    op.drop_table('ride_preferred_interests')
    with op.batch_alter_table('fare_quotes', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_fare_quotes_user_id'))
        batch_op.drop_index(batch_op.f('ix_fare_quotes_ride_id'))

    op.drop_table('fare_quotes')
    with op.batch_alter_table('zone_routes', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_zone_routes_from_zone_id'))

    op.drop_table('zone_routes')
    with op.batch_alter_table('onboarding_answers', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_onboarding_answers_user_id'))

    op.drop_table('onboarding_answers')
    with op.batch_alter_table('interest_suggestions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_interest_suggestions_user_id'))

    op.drop_table('interest_suggestions')
    op.drop_table('zones')
