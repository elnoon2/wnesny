"""Admin dashboard for reports: admin rights are checked on the server."""

import pytest
from click.testing import CliRunner
from sqlalchemy import select

from app.exceptions import BusinessRuleError
from app.extensions import db
from app.models import Notification, Report
from app.services import admin_service, safety_service
from tests.factories import make_request, make_ride, make_user


@pytest.fixture
def report(app):
    reporter, reported = make_user(), make_user()
    make_request(make_ride(reported), reporter, status="accepted")
    db.session.commit()
    return safety_service.report_user(reporter, reported.id, "no_show", "Did not come.")


def test_normal_user_gets_403_on_list_and_resolve(app, client_for, report):
    c = client_for(make_user())
    assert c.get("/admin/reports").status_code == 403
    assert c.post(f"/admin/reports/{report.id}/resolve",
                  data={"csrf_token": c.csrf_token, "status": "closed"}).status_code == 403
    db.session.expire_all()
    assert db.session.get(Report, report.id).status == "open"


def test_visitor_is_sent_to_login(app, client, report):
    response = client.get("/admin/reports")
    assert response.status_code == 302 and "/login" in response.headers["Location"]


def test_admin_lists_and_resolves(app, client_for, report):
    admin = make_user(is_admin=True)
    db.session.commit()
    c = client_for(admin)
    page = c.get("/admin/reports").get_data(as_text=True)
    assert "Did not come." in page and "Open (1)" in page
    assert c.post(f"/admin/reports/{report.id}/resolve",
                  data={"csrf_token": c.csrf_token, "status": "reviewed", "note": "Talked to both."}).status_code == 302
    db.session.expire_all()
    stored = db.session.get(Report, report.id)
    assert (stored.status, stored.resolved_by_id, stored.resolution_note) == ("reviewed", admin.id, "Talked to both.")
    # The reporter gets a neutral note; the reported user is never told.
    kinds = {(n.user_id, n.type) for n in db.session.scalars(select(Notification))}
    assert (report.reporter_id, "report_reviewed") in kinds
    assert not any(uid == report.reported_id for uid, t in kinds if t == "report_reviewed")


def test_service_rules(app, report):
    admin = make_user(is_admin=True)
    with pytest.raises(admin_service.AdminOnly):
        admin_service.resolve_report(make_user(), report.id, "closed")
    with pytest.raises(BusinessRuleError, match="Reviewed or Closed"):
        admin_service.resolve_report(admin, report.id, "deleted")
    admin_service.resolve_report(admin, report.id, "closed")
    with pytest.raises(BusinessRuleError, match="already closed"):
        admin_service.resolve_report(admin, report.id, "reviewed")
    assert admin_service.counts(admin) == {"open": 0, "reviewed": 0, "closed": 1}


def test_make_admin_command(app):
    user = make_user(email="boss@example.com")
    db.session.commit()
    runner = CliRunner()
    result = runner.invoke(app.cli, ["make-admin", "Boss@Example.com"], obj=None)
    assert result.exit_code == 0, result.output
    db.session.expire_all()
    assert db.session.get(type(user), user.id).is_admin
    result = runner.invoke(app.cli, ["make-admin", "boss@example.com", "--revoke"])
    db.session.expire_all()
    assert not db.session.get(type(user), user.id).is_admin
    assert runner.invoke(app.cli, ["make-admin", "nobody@example.com"]).exit_code != 0
