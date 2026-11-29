"""Fresh setup and upgrade from the previous release (b7c2d4e8f901, the last committed head) keep existing data."""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

UPGRADE_SCRIPT = r'''
import sqlalchemy as sa
from flask_migrate import upgrade, downgrade
from app import create_app
from app.extensions import db

app = create_app("development")
with app.app_context():
    upgrade(revision="b7c2d4e8f901")                     # the previous release's schema
    with db.engine.begin() as c:
        c.exec_driver_sql("INSERT INTO users (id, name, email, password_hash, conversation_preference, "
                          "education_visibility, created_at) VALUES "
                          "(1,'Driver','d@x.test','h','talkative','private','2026-01-01'),"
                          "(2,'Passenger','p@x.test','h','quiet','public','2026-01-01'),"
                          "(3,'Other','o@x.test','h','depends','private','2026-01-01')")
        c.exec_driver_sql("INSERT INTO rides (id, driver_id, origin, destination, departure_time, status, mode, "
                          "created_at) VALUES "
                          "(1,1,'A','B','2026-02-01 08:00','completed','scheduled','2026-01-01'),"
                          "(2,1,'C','D','2030-02-01 08:00','open','instant','2026-01-01'),"
                          "(3,3,'E','F','2030-02-01 08:00','open','instant','2026-01-01')")
        c.exec_driver_sql("INSERT INTO ride_requests (id, ride_id, passenger_id, status, created_at, is_instant, "
                          "offer_expires_at) VALUES "
                          "(1,1,2,'accepted','2026-01-01',0,NULL),"
                          "(2,2,2,'pending','2026-01-01',1,'2026-01-01 00:00:30'),"
                          "(3,3,2,'pending','2026-01-01',1,'2026-01-01 00:01:30')")
        c.exec_driver_sql("INSERT INTO reviews (id, ride_id, reviewer_id, reviewee_id, rating, created_at) "
                          "VALUES (1,1,2,1,5,'2026-01-02')")
        c.exec_driver_sql("INSERT INTO reports (id, reporter_id, reported_id, reason, status, created_at) "
                          "VALUES (1,2,1,'other','open','2026-01-03')")
    upgrade()                                            # to head: payments, then this release
    with db.engine.connect() as c:
        q = lambda sql: c.exec_driver_sql(sql).all()
        print("users", q("SELECT count(*), sum(is_admin) FROM users")[0])
        print("stage", q("SELECT trip_stage FROM rides WHERE id = 1")[0][0])
        print("pending", q("SELECT id, status FROM ride_requests WHERE is_instant = 1 ORDER BY id"))
        print("review", q("SELECT rating FROM reviews")[0][0])
        print("report", q("SELECT status, resolved_by_id FROM reports")[0])
        tables = set(sa.inspect(db.engine).get_table_names())
        print("tables", sorted({"zones", "zone_routes", "fare_quotes", "onboarding_answers",
                                "interest_suggestions", "ride_preferred_interests"} - tables))
    downgrade(revision="c4e1a9d27b30")
    upgrade()
    print("roundtrip ok")
'''

FRESH_SCRIPT = r'''
from flask_migrate import upgrade
from app import create_app
from app.extensions import db
from app.services import zone_service
from alembic.migration import MigrationContext
app = create_app("development")
with app.app_context():
    upgrade()
    print("head", MigrationContext.configure(db.engine.connect()).get_current_revision())
    print("zones", zone_service.load_zones())
'''


def _run(tmp_path, script, name):
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{(tmp_path / name).as_posix()}"}
    result = subprocess.run([sys.executable, "-c", script], cwd=ROOT, env=env, capture_output=True, text=True,
                            timeout=180)
    assert result.returncode == 0, result.stderr[-3000:]
    return dict(line.split(" ", 1) for line in result.stdout.strip().splitlines())


def test_upgrade_from_previous_release_keeps_data(tmp_path):
    out = _run(tmp_path, UPGRADE_SCRIPT, "upgrade.db")
    assert out["users"] == "(3, 0)"                 # nobody becomes admin
    assert out["stage"] == "completed"              # old completed rides read as completed trips
    assert out["pending"] == "[(2, 'cancelled'), (3, 'pending')]"  # only the newest pending offer stays pending
    assert out["review"] == "5"
    assert out["report"] == "('open', None)"
    assert out["tables"] == "[]"
    assert "roundtrip" in out


def test_fresh_database_setup(tmp_path):
    out = _run(tmp_path, FRESH_SCRIPT, "fresh.db")
    assert out["head"] == "e3a1f5c7d920"
    assert "'zones': 14" in out["zones"]
