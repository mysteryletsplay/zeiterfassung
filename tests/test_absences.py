"""Phase 2: Abwesenheiten, Urlaubskonto, Krankmeldung mit Attest, Genehmigungen."""
import dataclasses
import re
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

import app.absences
import app.services
from app import attest, mailer
from app.absences import AbsenceError, request_absence, vacation_account
from app.config import settings
from app.models import Absence, AbsenceDocument, AuditLog, Department, User
from app.services import day_results, local_today
from conftest import Browser

TODAY = local_today()
Y = TODAY.year + 1  # nächstes Jahr: alle Termine liegen sicher in der Zukunft
PDF = b"%PDF-1.4\n% Testattest\n1 0 obj << >> endobj\ntrailer << >>\n%%EOF\n"


def monday(year: int, month: int, nth: int = 2) -> date:
    d = date(year, month, 1)
    d += timedelta(days=(7 - d.weekday()) % 7)
    return d + timedelta(weeks=nth - 1)


def setup_team(make, db):
    chef = make("chef", role="manager")
    hr = make("perso", role="hr")
    dep = Department(name="Technik")
    db.add(dep)
    db.commit()
    emp = make("mia", approvers=[chef], department_id=dep.id, opening_vacation_days=Decimal("5"))
    kollege = make("ben", department_id=dep.id)
    return chef, hr, emp, kollege


def login(name: str) -> Browser:
    b = Browser()
    assert b.login(name).status_code == 303
    return b


def request_vacation(b: Browser, start: date, end: date | None = None, kind="vacation", **extra):
    data = {"kind": kind, "start": start.isoformat(), "end": (end or start).isoformat(), **extra}
    return b.post("/abwesenheiten/antrag", data, csrf_from="/abwesenheiten")


def report_sick(b: Browser, user_id: int, start: date, end: date | None = None, file=None, kind="sick",
                note=""):
    token = b.csrf("/abwesenheiten")
    files = {"file": file} if file else None
    return b.c.post("/abwesenheiten/eintragen", data={
        "csrf_token": token, "user_id": str(user_id), "kind": kind, "start": start.isoformat(),
        "end": (end or start).isoformat(), "note": note}, files=files)


# ---------------------------------------------------------------- Antrag & Genehmigung

def test_request_and_approve_with_mails(make, db):
    chef, hr, emp, _ = setup_team(make, db)
    b = login("mia")
    start = monday(Y, 2)
    r = request_vacation(b, start, start + timedelta(days=4), note="Skiurlaub")
    assert r.status_code == 303, r.text
    a = db.scalar(select(Absence))
    assert a.status == "requested" and a.kind == "vacation"
    # Mail an die Vorgesetzte
    assert [m.to for m in mailer.outbox] == [["chef@example.test"]]
    assert "5" in mailer.outbox[0].body and "Skiurlaub" in mailer.outbox[0].body

    acc = vacation_account(db, emp, Y)
    assert acc.entitlement == 30 and acc.requested == 5 and acc.available == 30 + acc.carryover - 5

    c = login("chef")
    page = c.get("/antraege")
    assert "Mia Test" in page.text and "Genehmigen" in page.text
    mailer.outbox.clear()
    r = c.post(f"/antraege/{a.id}", {"decision": "approve", "note": "Viel Spaß"}, csrf_from="/antraege")
    assert r.status_code == 303
    db.expire_all()
    assert db.get(Absence, a.id).status == "approved"
    assert mailer.outbox[0].to == ["mia@example.test"] and "genehmigt" in mailer.outbox[0].subject
    acc = vacation_account(db, emp, Y)
    assert acc.planned == 5 and acc.requested == 0
    actions = [x.action for x in db.scalars(select(AuditLog))]
    assert "absence_request" in actions and "absence_approve" in actions


def test_any_of_two_approvers_may_decide(make, db):
    a1 = make("chefin1", role="manager")
    a2 = make("chef2", role="manager")
    make("emil", approvers=[a1, a2])
    request_vacation(login("emil"), monday(Y, 3))
    assert sorted(mailer.outbox[0].to) == ["chef2@example.test", "chefin1@example.test"]
    a = db.scalar(select(Absence))
    c = login("chef2")
    assert c.post(f"/antraege/{a.id}", {"decision": "approve"}, csrf_from="/antraege").status_code == 303
    # der zweite kann nicht mehr entscheiden
    c1 = login("chefin1")
    r = c1.post(f"/antraege/{a.id}", {"decision": "reject", "note": "zu spät"}, csrf_from="/antraege")
    assert r.status_code == 400 and "bereits genehmigt" in r.text


def test_reject_needs_reason(make, db):
    setup_team(make, db)
    request_vacation(login("mia"), monday(Y, 2))
    a = db.scalar(select(Absence))
    c = login("chef")
    r = c.post(f"/antraege/{a.id}", {"decision": "reject", "note": ""}, csrf_from="/antraege")
    assert r.status_code == 400 and "Grund" in r.text
    r = c.post(f"/antraege/{a.id}", {"decision": "reject", "note": "Messe in der Woche"}, csrf_from="/antraege")
    assert r.status_code == 303
    db.expire_all()
    assert db.get(Absence, a.id).status == "rejected"
    assert vacation_account(db, db.get(User, a.user_id), Y).requested == 0


def test_no_self_approval_and_no_foreign_approval(make, db):
    setup_team(make, db)
    hr_b = login("perso")
    request_vacation(hr_b, monday(Y, 4))
    own = db.scalar(select(Absence))
    # Personal darf grundsätzlich entscheiden - aber nicht über den eigenen Antrag
    assert hr_b.post(f"/antraege/{own.id}", {"decision": "approve"}, csrf_from="/antraege").status_code == 403
    request_vacation(login("mia"), monday(Y, 2))
    mia_req = db.scalar(select(Absence).where(Absence.id != own.id))
    # Kollege ohne Vorgesetzten-Rolle
    ben = login("ben")
    assert ben.post(f"/antraege/{mia_req.id}", {"decision": "approve"}, csrf_from="/").status_code == 403
    db.expire_all()
    assert db.get(Absence, mia_req.id).status == "requested"


def test_overlap_and_weekend_only_rejected(make, db):
    setup_team(make, db)
    b = login("mia")
    start = monday(Y, 2)
    assert request_vacation(b, start, start + timedelta(days=2)).status_code == 303
    r = request_vacation(b, start + timedelta(days=1), kind="flextime")
    assert r.status_code == 400 and "Überschneidet" in r.text
    sat = start + timedelta(days=5)
    r = request_vacation(b, sat, sat + timedelta(days=1))
    assert r.status_code == 400 and "keine Arbeitstage" in r.text


def test_not_enough_vacation_blocked(make, db):
    setup_team(make, db)
    b = login("mia")
    start = monday(Y, 7, 1)
    r = request_vacation(b, start, start + timedelta(weeks=8))  # 40+ Arbeitstage
    assert r.status_code == 400 and "Nicht genug Urlaub" in r.text
    assert db.scalar(select(Absence)) is None


def test_half_day_and_holidays_not_counted(make, db):
    _, _, emp, _ = setup_team(make, db)
    b = login("mia")
    d = monday(Y, 2)
    assert request_vacation(b, d, half_day="on").status_code == 303
    assert vacation_account(db, emp, Y).requested == 0.5
    # 24.12.-02.01.: Feiertage (25./26.12., 01.01.) und Wochenenden zählen nicht
    a = Absence(user_id=emp.id, kind="vacation", start_date=date(Y, 12, 21), end_date=date(Y, 12, 31))
    a.user = emp
    days = [x for x, _ in app.absences.charged_days(db, a)]
    assert date(Y, 12, 25) not in days and date(Y, 12, 26) not in days
    assert all(x.weekday() < 5 for x in days)


def test_carryover_expires_after_march(make, db):
    emp = make("lea", opening_vacation_days=Decimal("10"),
               entry=date(TODAY.year, 1, 1) if TODAY.month > 1 else TODAY - timedelta(days=60))
    acc = vacation_account(db, emp, Y, today=date(Y, 1, 10))
    assert acc.carryover == 10 and acc.carryover_at_risk == 10 and acc.carryover_expires == date(Y, 3, 31)
    # 35 Tage im Sommer: der Resturlaub ist dann verfallen -> nur 30 verfügbar
    with pytest.raises(AbsenceError, match="nur bis 31.03"):
        request_absence(db, actor=emp, kind="vacation", start=monday(Y, 7, 1),
                        end=monday(Y, 7, 1) + timedelta(days=7 * 7 - 3), half=False, note="", ip=None)
    db.rollback()
    # Resturlaub im Februar genommen -> zählt
    request_absence(db, actor=emp, kind="vacation", start=monday(Y, 2), end=monday(Y, 2) + timedelta(days=11),
                    half=False, note="", ip=None)
    acc = vacation_account(db, emp, Y, today=date(Y, 1, 10))
    assert acc.requested == 10 and acc.carryover_at_risk == 0
    after = vacation_account(db, emp, Y, today=date(Y, 4, 2))
    assert after.carryover_expired == 0


def test_carryover_without_expiry(make, db, monkeypatch):
    monkeypatch.setattr(app.absences, "settings", dataclasses.replace(settings, vacation_carryover_until=""))
    emp = make("lea", opening_vacation_days=Decimal("10"))
    acc = vacation_account(db, emp, Y, today=date(Y, 6, 1))
    assert acc.carryover == 10 and acc.carryover_expired == 0 and acc.available == 40


def test_half_days_can_be_disabled(make, db, monkeypatch):
    monkeypatch.setattr(app.absences, "settings", dataclasses.replace(settings, allow_half_days=False))
    emp = make("lea")
    with pytest.raises(AbsenceError, match="Halbe Tage"):
        request_absence(db, actor=emp, kind="vacation", start=monday(Y, 2), end=monday(Y, 2), half=True,
                        note="", ip=None)


# ---------------------------------------------------------------- Auswirkung auf Soll und Saldo

def test_absences_change_target(make, db):
    emp = make("tom")
    d = monday(Y, 2)
    for kind, day, half in (("vacation", d, False), ("flextime", d + timedelta(days=1), False),
                            ("sick", d + timedelta(days=2), False), ("vacation", d + timedelta(days=3), True)):
        db.add(Absence(user_id=emp.id, kind=kind, start_date=day, end_date=day, half_day=half, status="approved"))
    db.add(Absence(user_id=emp.id, kind="vacation", start_date=d + timedelta(days=4),
                   end_date=d + timedelta(days=4), status="requested"))
    db.commit()
    r = {x.day: x for x in day_results(db, emp, d, d + timedelta(days=4))}
    assert r[d].target_minutes == 0 and r[d].absence == "vacation"
    assert r[d + timedelta(days=1)].target_minutes == 480 and r[d + timedelta(days=1)].diff_minutes == -480
    assert r[d + timedelta(days=2)].target_minutes == 0 and r[d + timedelta(days=2)].absence == "sick"
    assert r[d + timedelta(days=3)].target_minutes == 240 and r[d + timedelta(days=3)].absence_half
    assert r[d + timedelta(days=4)].target_minutes == 480  # nur beantragt -> zählt noch nicht


def test_sick_during_vacation_gives_days_back(make, db):
    chef, _, emp, _ = setup_team(make, db)
    d = monday(Y, 2)
    db.add(Absence(user_id=emp.id, kind="vacation", start_date=d, end_date=d + timedelta(days=4),
                   status="approved"))
    db.commit()
    assert vacation_account(db, emp, Y).planned == 5
    # Krankmeldung während des Urlaubs ist erlaubt; der Tag zählt nicht als Urlaub (§ 9 BUrlG)
    r = report_sick(login("mia"), emp.id, d + timedelta(days=2))
    assert r.status_code == 303, r.text
    assert vacation_account(db, emp, Y).planned == 4
    res = {x.day: x for x in day_results(db, emp, d, d + timedelta(days=4))}
    assert res[d + timedelta(days=2)].absence == "sick"


def test_overtime_expiry_switch(make, db, monkeypatch):
    start = date(TODAY.year - 1, 12, 30)
    u = make("otto", entry=start, opening_balance_minutes=600)
    for s in u.schedules:
        s.mon = s.tue = s.wed = s.thu = s.fri = 0
    db.commit()
    assert app.services.balance(db, u, TODAY).minutes == 600
    monkeypatch.setattr(app.services, "settings", dataclasses.replace(settings, overtime_expires_year_end=True))
    assert app.services.balance(db, u, TODAY).minutes == 0


# ---------------------------------------------------------------- Krankmeldung & Attest

def test_sick_report_with_attest_only_hr_can_open(make, db):
    chef, hr, emp, _ = setup_team(make, db)
    make("admin", role="admin")
    b = login("mia")
    r = report_sick(b, emp.id, TODAY, TODAY + timedelta(days=2), file=("AU scan.pdf", PDF, "application/pdf"),
                    note="Grippe")
    assert r.status_code == 303, r.text
    a = db.scalar(select(Absence))
    assert a.kind == "sick" and a.status == "approved"
    doc = db.scalar(select(AbsenceDocument))
    assert doc.filename == "AU_scan.pdf" and doc.size == len(PDF)
    assert b"%PDF" not in doc.data and b"Testattest" not in doc.data  # verschlüsselt gespeichert
    # Mail an Vorgesetzte und Personal - ohne die Bemerkung (Gesundheitsdaten)
    assert sorted(mailer.outbox[0].to) == ["chef@example.test", "perso@example.test"]
    assert "Grippe" not in mailer.outbox[0].body

    url = f"/abwesenheiten/attest/{doc.id}"
    for name in ("mia", "chef", "admin"):
        assert login(name).get(url).status_code == 403, name
    p = login("perso")
    r = p.get(url)
    assert r.status_code == 200 and r.content == PDF
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"].startswith("attachment")
    assert "sandbox" in r.headers["content-security-policy"]
    assert db.scalar(select(AuditLog).where(AuditLog.action == "attest_download")).actor_id == hr.id
    # Personal sieht den Link, Vorgesetzte nur "vorhanden"
    assert url in p.get(f"/mitarbeiter/{emp.id}/abwesenheiten?jahr={TODAY.year}").text
    page = login("chef").get(f"/mitarbeiter/{emp.id}/abwesenheiten?jahr={TODAY.year}").text
    assert url not in page and "vorhanden" in page


def test_attest_upload_later_and_type_check(make, db):
    _, _, emp, _ = setup_team(make, db)
    b = login("mia")
    assert report_sick(b, emp.id, TODAY).status_code == 303
    a = db.scalar(select(Absence))
    token = b.csrf("/abwesenheiten")
    r = b.c.post(f"/abwesenheiten/{a.id}/attest", data={"csrf_token": token},
                 files={"file": ("virus.pdf", b"MZ\x90\x00fake exe", "application/pdf")})
    assert r.status_code == 400 and "Nur PDF, JPG oder PNG" in r.text
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 50
    r = b.c.post(f"/abwesenheiten/{a.id}/attest", data={"csrf_token": token},
                 files={"file": ("foto.png", png, "image/png")})
    assert r.status_code == 303
    assert db.scalar(select(AbsenceDocument)).content_type == "image/png"
    # ohne CSRF-Token kein Upload
    r = b.c.post(f"/abwesenheiten/{a.id}/attest", files={"file": ("x.png", png, "image/png")})
    assert r.status_code == 403
    # ein fremder Mitarbeiter darf nichts hochladen
    ben = login("ben")
    r = ben.c.post(f"/abwesenheiten/{a.id}/attest", data={"csrf_token": ben.csrf("/")},
                   files={"file": ("x.png", png, "image/png")})
    assert r.status_code == 403


def test_attest_too_large(make, db, monkeypatch):
    monkeypatch.setattr(attest, "settings", dataclasses.replace(settings, attest_max_bytes=100))
    _, _, emp, _ = setup_team(make, db)
    r = report_sick(login("mia"), emp.id, TODAY, file=("a.pdf", PDF + b"x" * 200, "application/pdf"))
    assert r.status_code == 400 and "zu groß" in r.text
    assert db.scalar(select(Absence)) is None  # alles oder nichts


def test_attest_purged_after_retention(make, db):
    _, hr, emp, _ = setup_team(make, db)
    old = Absence(user_id=emp.id, kind="sick", start_date=TODAY - timedelta(days=420),
                  end_date=TODAY - timedelta(days=400), status="approved")
    new = Absence(user_id=emp.id, kind="sick", start_date=TODAY - timedelta(days=40),
                  end_date=TODAY - timedelta(days=38), status="approved")
    db.add_all([old, new])
    db.flush()
    for a in (old, new):
        a.user = emp
        attest.store(db, actor=emp, absence=a, data=PDF, filename="a.pdf", ip=None)
    db.commit()
    assert attest.purge(db, TODAY) == 1
    db.commit()
    docs = {d.absence_id: d for d in db.scalars(select(AbsenceDocument))}
    assert docs[old.id].data is None and docs[old.id].deleted_at is not None
    assert docs[new.id].data is not None
    r = login("perso").get(f"/abwesenheiten/attest/{docs[old.id].id}")
    assert r.status_code == 410 and "gelöscht" in r.text


def test_attest_disabled_without_key(make, db, monkeypatch):
    monkeypatch.setattr(attest, "settings", dataclasses.replace(settings, attest_key=""))
    _, _, emp, _ = setup_team(make, db)
    r = report_sick(login("mia"), emp.id, TODAY, file=("a.pdf", PDF, "application/pdf"))
    assert r.status_code == 400 and "ATTEST_KEY" in r.text


# ---------------------------------------------------------------- Rechte & Stornieren

def test_who_may_record_what(make, db):
    chef, hr, emp, kollege = setup_team(make, db)
    d = monday(Y, 3)
    # Mitarbeiter: nur Krank für sich selbst
    r = report_sick(login("mia"), emp.id, d, kind="school")
    assert r.status_code == 400 and "Keine Berechtigung" in r.text
    assert report_sick(login("mia"), kollege.id, d).status_code == 403
    # Vorgesetzte: Krank für das Team, aber keine Elternzeit
    assert report_sick(login("chef"), emp.id, d, kind="parental").status_code == 400
    assert report_sick(login("chef"), emp.id, d).status_code == 303
    # Personal: alles, z. B. Elternzeit
    r = report_sick(login("perso"), emp.id, monday(Y, 9), monday(Y, 9) + timedelta(days=60), kind="parental")
    assert r.status_code == 303
    kinds = sorted(a.kind for a in db.scalars(select(Absence)))
    assert kinds == ["parental", "sick"]
    assert any("Elternzeit eingetragen" in m.subject for m in mailer.outbox)


def test_cancel_rules(make, db):
    chef, hr, emp, _ = setup_team(make, db)
    b = login("mia")
    d = monday(Y, 2)
    request_vacation(b, d)
    req = db.scalar(select(Absence))
    assert b.post(f"/abwesenheiten/{req.id}/stornieren", {}, csrf_from="/abwesenheiten").status_code == 303
    db.expire_all()
    assert db.get(Absence, req.id).status == "cancelled"
    # eigene Krankmeldung kann man nicht selbst stornieren
    report_sick(b, emp.id, TODAY)
    sick = db.scalar(select(Absence).where(Absence.kind == "sick"))
    r = b.post(f"/abwesenheiten/{sick.id}/stornieren", {}, csrf_from="/abwesenheiten")
    assert r.status_code == 400
    # Vorgesetzte schon - mit Grund
    c = login("chef")
    page = f"/mitarbeiter/{emp.id}/abwesenheiten"
    assert c.post(f"/abwesenheiten/{sick.id}/stornieren", {}, csrf_from=page).status_code == 400
    r = c.post(f"/abwesenheiten/{sick.id}/stornieren", {"reason": "falsch erfasst"}, csrf_from=page)
    assert r.status_code == 303
    assert mailer.outbox[-1].to == ["mia@example.test"]


def test_employee_cannot_see_foreign_absence_pages(make, db):
    _, _, emp, kollege = setup_team(make, db)
    b = login("ben")
    assert b.get(f"/mitarbeiter/{emp.id}/abwesenheiten").status_code == 403
    assert b.get("/antraege").status_code == 200  # leer, kein Fehler
    assert "Mia" not in b.get("/antraege").text


def test_calendar_hides_reason_from_colleagues(make, db):
    chef, hr, emp, kollege = setup_team(make, db)
    report_sick(login("mia"), emp.id, TODAY)
    url = f"/kalender?jahr={TODAY.year}&monat={TODAY.month}"
    colleague_view = login("ben").get(url).text
    row = re.search(r"Mia Test.*?</tr>", colleague_view, re.S).group(0)
    assert 'title="abwesend"' in row and "Krank" not in row
    chef_row = re.search(r"Mia Test.*?</tr>", login("chef").get(url).text, re.S).group(0)
    assert 'title="Krank"' in chef_row


def test_dashboard_and_month_show_absences(make, db):
    _, _, emp, _ = setup_team(make, db)
    report_sick(login("mia"), emp.id, TODAY)
    b = login("mia")
    assert "Urlaub " + str(TODAY.year) in b.get("/").text
    month = b.get("/monat").text
    assert "cal-sick" in month
    c = login("chef")
    request_vacation(b, monday(Y, 2))
    assert 'class="nav-count">1<' in c.get("/").text


def test_hr_overview_export(make, db):
    _, hr, emp, _ = setup_team(make, db)
    r = login("perso").get(f"/export/monatsuebersicht.xlsx?jahr={TODAY.year}&monat={TODAY.month}")
    assert r.status_code == 200
    assert login("chef").get("/export/monatsuebersicht.xlsx").status_code == 403


def test_mailer_without_smtp_only_logs():
    mailer.send([mailer.Mail(["a@example.test"], "Betreff", "Text")])
    assert mailer.outbox[-1].subject == "Betreff"


def test_mail_header_newlines_removed(db):
    mailer.queue(db, ["x@example.test\nBcc: evil@example.test"], "Hallo\r\nBcc: evil@example.test", "Text")
    m = mailer.take(db)[0]
    assert "\n" not in m.subject and "\n" not in m.to[0]


def test_hr_role_requires_key_by_default(monkeypatch):
    from app.config import load_settings
    monkeypatch.delenv("REQUIRE_2FA_ROLES")
    assert load_settings().require_2fa_roles == ("admin", "manager", "hr", "employee")
