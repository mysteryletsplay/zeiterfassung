"""Phase 3: Korrekturanträge durch Mitarbeiter."""
from datetime import datetime, time, timedelta, timezone

from sqlalchemy import select

from app import mailer
from app.models import AuditLog, CorrectionRequest, TimeEvent
from app.services import TZ, day_results, local_today
from conftest import Browser


def login(name):
    b = Browser()
    assert b.login(name).status_code == 303
    return b


def setup(make):
    chef = make("chef", role="manager")
    emp = make("ida", approvers=[chef])
    return chef, emp


def stamp_at(db, user, d, hh, mm, kind):
    ev = TimeEvent(user_id=user.id, kind=kind, ts=datetime.combine(d, time(hh, mm), TZ).astimezone(timezone.utc),
                   source="web", created_by_id=user.id)
    db.add(ev)
    db.commit()
    return ev


def test_forgotten_out_request_and_approve(make, db):
    chef, emp = setup(make)
    d = local_today() - timedelta(days=1)
    stamp_at(db, emp, d, 8, 0, "in")
    page = f"/mitarbeiter/{emp.id}/tag/{d.isoformat()}"
    b = login("ida")
    assert "Korrektur beantragen" in b.get(page).text
    r = b.post(f"{page}/antrag", {"aktion": "add", "kind": "out", "uhrzeit": "16:30", "grund": "Gehen vergessen"},
               csrf_from=page)
    assert r.status_code == 303
    req = db.scalar(select(CorrectionRequest))
    assert req.status == "requested" and req.kind == "out"
    assert mailer.outbox[-1].to == ["chef@example.test"] and "16:30" in mailer.outbox[-1].body
    # noch keine Änderung an den Zeiten
    assert day_results(db, emp, d, d)[0].missing_out

    c = login("chef")
    assert "Gehen um 16:30" in c.get("/antraege").text
    r = c.post(f"/antraege/korrektur/{req.id}", {"decision": "approve"}, csrf_from="/antraege")
    assert r.status_code == 303
    db.expire_all()
    req = db.get(CorrectionRequest, req.id)
    assert req.status == "approved" and req.result_event_id
    ev = db.get(TimeEvent, req.result_event_id)
    assert ev.source == "correction" and ev.created_by_id == chef.id and "Gehen vergessen" in ev.note
    res = day_results(db, emp, d, d)[0]
    assert not res.missing_out and res.work_minutes == 510
    assert mailer.outbox[-1].to == ["ida@example.test"]
    actions = [a.action for a in db.scalars(select(AuditLog))]
    assert {"correction_request", "correction_add", "correction_approve"} <= set(actions)


def test_void_request_and_reject(make, db):
    chef, emp = setup(make)
    d = local_today() - timedelta(days=2)
    ev = stamp_at(db, emp, d, 7, 0, "in")
    page = f"/mitarbeiter/{emp.id}/tag/{d.isoformat()}"
    b = login("ida")
    r = b.post(f"{page}/antrag", {"aktion": "void", "event_id": ev.id, "grund": "doppelt gestempelt"},
               csrf_from=page)
    assert r.status_code == 303
    # zweiter Antrag für denselben Stempel nicht möglich
    r = b.post(f"{page}/antrag", {"aktion": "void", "event_id": ev.id, "grund": "nochmal"}, csrf_from=page)
    assert r.status_code == 400 and "bereits einen offenen" in r.text
    req = db.scalar(select(CorrectionRequest))
    c = login("chef")
    r = c.post(f"/antraege/korrektur/{req.id}", {"decision": "reject", "note": ""}, csrf_from="/antraege")
    assert r.status_code == 400
    r = c.post(f"/antraege/korrektur/{req.id}", {"decision": "reject", "note": "Stempel war richtig"},
               csrf_from="/antraege")
    assert r.status_code == 303
    db.expire_all()
    assert db.get(TimeEvent, ev.id).voided_at is None
    assert db.get(CorrectionRequest, req.id).status == "rejected"
    assert "Stempel war richtig" in b.get(page).text


def test_approve_void_request(make, db):
    chef, emp = setup(make)
    d = local_today() - timedelta(days=1)
    ev = stamp_at(db, emp, d, 7, 0, "in")
    page = f"/mitarbeiter/{emp.id}/tag/{d.isoformat()}"
    login("ida").post(f"{page}/antrag", {"aktion": "void", "event_id": ev.id, "grund": "falsch"}, csrf_from=page)
    req = db.scalar(select(CorrectionRequest))
    login("chef").post(f"/antraege/korrektur/{req.id}", {"decision": "approve"}, csrf_from="/antraege")
    db.expire_all()
    assert db.get(TimeEvent, ev.id).voided_by_id == chef.id


def test_request_rules(make, db):
    chef, emp = setup(make)
    other = make("ole")
    b = login("ida")
    today = local_today()
    # Zukunft
    fut = (today + timedelta(days=1)).isoformat()
    r = b.post(f"/mitarbeiter/{emp.id}/tag/{fut}/antrag", {"aktion": "add", "kind": "in", "uhrzeit": "08:00",
                                                            "grund": "test"}, csrf_from="/")
    assert r.status_code == 400 and "Zukunft" in r.text
    # zu alt
    old = (today - timedelta(days=200)).isoformat()
    r = b.post(f"/mitarbeiter/{emp.id}/tag/{old}/antrag", {"aktion": "add", "kind": "in", "uhrzeit": "08:00",
                                                            "grund": "test"}, csrf_from="/")
    assert r.status_code == 400
    # für andere nicht
    d = (today - timedelta(days=1)).isoformat()
    r = b.post(f"/mitarbeiter/{other.id}/tag/{d}/antrag", {"aktion": "add", "kind": "in", "uhrzeit": "08:00",
                                                            "grund": "test"}, csrf_from="/")
    assert r.status_code == 403
    # fremden Stempel stornieren lassen geht nicht
    ev = stamp_at(db, other, today - timedelta(days=1), 8, 0, "in")
    r = b.post(f"/mitarbeiter/{emp.id}/tag/{d}/antrag", {"aktion": "void", "event_id": ev.id, "grund": "weg"},
               csrf_from="/")
    assert r.status_code == 403
    assert db.scalar(select(CorrectionRequest)) is None


def test_only_approvers_decide_and_withdraw(make, db):
    chef, emp = setup(make)
    make("fremd", role="manager")
    d = local_today() - timedelta(days=1)
    page = f"/mitarbeiter/{emp.id}/tag/{d.isoformat()}"
    b = login("ida")
    b.post(f"{page}/antrag", {"aktion": "add", "kind": "in", "uhrzeit": "08:00", "grund": "vergessen"},
           csrf_from=page)
    req = db.scalar(select(CorrectionRequest))
    f = login("fremd")
    assert f.post(f"/antraege/korrektur/{req.id}", {"decision": "approve"}, csrf_from="/").status_code == 403
    assert b.post(f"/antraege/korrektur/{req.id}", {"decision": "approve"}, csrf_from="/").status_code == 403
    assert b.post(f"/korrekturantrag/{req.id}/zurueckziehen", {}, csrf_from=page).status_code == 303
    db.expire_all()
    assert db.get(CorrectionRequest, req.id).status == "cancelled"
    r = login("chef").post(f"/antraege/korrektur/{req.id}", {"decision": "approve"}, csrf_from="/antraege")
    assert r.status_code == 400


def test_hr_can_correct_directly(make, db):
    make("perso", role="hr")
    emp = make("uwe")
    d = (local_today() - timedelta(days=1)).isoformat()
    page = f"/mitarbeiter/{emp.id}/tag/{d}"
    r = login("perso").post(f"{page}/korrektur", {"kind": "in", "uhrzeit": "08:00", "grund": "Nachtrag"},
                            csrf_from=page)
    assert r.status_code == 303
