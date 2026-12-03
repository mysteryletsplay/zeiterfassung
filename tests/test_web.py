import io
from datetime import date, datetime, timedelta, timezone

import pytest
from openpyxl import load_workbook
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.audit import verify_chain
from app.config import settings
from app.db import engine
from app.models import AuditLog, TimeEvent, User
from conftest import PASSWORD, Browser


# ---------------------------------------------------------------- Login & Sitzungen

def test_requires_login(browser):
    r = browser.get("/")
    assert r.status_code == 303 and r.headers["location"] == "/login"


def test_login_success_and_logout(browser, make):
    make("anna")
    r = browser.login("anna")
    assert r.status_code == 303 and r.headers["location"] == "/"
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    assert browser.get("/").status_code == 200
    r = browser.post("/logout")
    assert r.status_code == 303
    assert browser.get("/").status_code == 303


def test_login_by_email_case_insensitive(browser, make):
    make("anna")
    assert browser.login("ANNA@example.test").headers["location"] == "/"


def test_wrong_password_generic_message_and_lockout(browser, make, db):
    make("bob")
    for _ in range(settings.login_max_failures):
        r = browser.login("bob", "falsch")
        assert r.status_code == 401
        assert "Anmeldung fehlgeschlagen" in r.text
    # jetzt gesperrt – auch mit richtigem Passwort
    r = browser.login("bob")
    assert r.status_code == 401
    db.expire_all()
    assert db.scalar(select(User).where(User.username == "bob")).locked_until is not None
    # unbekannter Benutzer bekommt dieselbe Meldung
    assert "Anmeldung fehlgeschlagen" in browser.login("gibtsnicht").text


def test_ip_rate_limit(browser, make):
    make("carl")
    codes = [browser.login("niemand", "x").status_code for _ in range(21)]
    assert codes[-1] == 429


def test_forced_password_change(browser, make):
    make("dora", must_change=True)
    r = browser.login("dora")
    assert r.headers["location"] == "/passwort"
    assert browser.get("/").headers["location"] == "/passwort"
    # zu schwaches Passwort
    r = browser.post("/passwort", {"current_password": PASSWORD, "new_password": "kurz",
                                   "new_password2": "kurz"}, csrf_from="/passwort")
    assert r.status_code == 400
    new = "Ganz-Neues-Passwort-9"
    r = browser.post("/passwort", {"current_password": PASSWORD, "new_password": new,
                                   "new_password2": new}, csrf_from="/passwort")
    assert r.status_code == 303
    assert browser.get("/").status_code == 200
    b2 = Browser()
    assert b2.login("dora", new).headers["location"] == "/"


# ---------------------------------------------------------------- CSRF / Origin / Header

def test_csrf_token_required(browser, make):
    make("emil")
    browser.login("emil")
    r = browser.post("/stempeln", {"kind": "in"}, with_csrf=False)
    assert r.status_code == 403
    r = browser.post("/stempeln", {"kind": "in", "csrf_token": "falsch"}, with_csrf=False)
    assert r.status_code == 403


def test_foreign_origin_rejected(browser, make):
    make("emil")
    browser.login("emil")
    token = browser.csrf("/")
    r = browser.c.post("/stempeln", data={"kind": "in", "csrf_token": token},
                       headers={"origin": "https://boese.example"})
    assert r.status_code == 403
    r = browser.c.post("/stempeln", data={"kind": "in", "csrf_token": token}, headers={"origin": ""})
    assert r.status_code == 403


def test_security_headers(browser):
    r = browser.get("/login")
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["cache-control"] == "no-store"


def test_no_api_docs_exposed(browser):
    for p in ("/docs", "/redoc", "/openapi.json"):
        assert browser.get(p).status_code == 404


# ---------------------------------------------------------------- Stempeln

def test_stamp_flow_with_multiple_breaks(browser, make, db):
    u = make("fritz")
    browser.login("fritz")
    for kind in ["in", "break_start", "break_end", "break_start", "break_end", "out"]:
        r = browser.post("/stempeln", {"kind": kind})
        assert r.headers["location"] == "/?ok=stamped", kind
    events = db.scalars(select(TimeEvent).where(TimeEvent.user_id == u.id)).all()
    assert [e.kind for e in events] == ["in", "break_start", "break_end", "break_start", "break_end", "out"]
    assert all(e.source == "web" for e in events)
    # nach "Gehen" erneut kommen ist erlaubt (z. B. Arzttermin)
    assert browser.post("/stempeln", {"kind": "in"}).headers["location"] == "/?ok=stamped"


def test_invalid_stamp_rejected(browser, make, db):
    make("gina")
    browser.login("gina")
    assert browser.post("/stempeln", {"kind": "out"}).headers["location"] == "/?err=1"
    assert browser.post("/stempeln", {"kind": "break_end"}).headers["location"] == "/?err=1"
    browser.post("/stempeln", {"kind": "in"})
    assert browser.post("/stempeln", {"kind": "in"}).headers["location"] == "/?err=1"
    assert browser.post("/stempeln", {"kind": "hack"}).headers["location"] == "/?err=1"
    assert db.scalar(select(TimeEvent).where(TimeEvent.kind == "out")) is None


def test_client_cannot_choose_timestamp(browser, make, db):
    make("hans")
    browser.login("hans")
    browser.post("/stempeln", {"kind": "in", "ts": "2020-01-01T08:00:00Z"})
    ev = db.scalar(select(TimeEvent))
    assert abs((ev.ts - datetime.now(timezone.utc)).total_seconds()) < 60


# ---------------------------------------------------------------- Rechte

def test_employee_cannot_see_others_or_admin(browser, make):
    make("ida")
    other = make("jan")
    browser.login("ida")
    assert browser.get(f"/mitarbeiter/{other.id}/monat").status_code == 403
    assert browser.get("/admin/mitarbeiter").status_code == 403
    assert browser.get("/admin/protokoll").status_code == 403
    assert browser.get(f"/export/mitarbeiter/{other.id}/monat.xlsx").status_code == 403
    assert browser.get("/export/monatsuebersicht.xlsx").status_code == 403


def test_two_managers_both_see_and_correct(browser, make, db):
    m1 = make("chefin", role="manager")
    m2 = make("chef", role="manager")
    emp = make("kai", approvers=[m1, m2])
    day = (date.today() - timedelta(days=1)).isoformat()
    for name in ("chefin", "chef"):
        b = Browser()
        b.login(name)
        assert b.get(f"/mitarbeiter/{emp.id}/monat").status_code == 200
        r = b.post(f"/mitarbeiter/{emp.id}/tag/{day}/korrektur",
                   {"kind": "in", "uhrzeit": "08:00", "grund": f"Nachtrag {name}"},
                   csrf_from=f"/mitarbeiter/{emp.id}/tag/{day}")
        assert r.status_code == 303
    assert len(db.scalars(select(TimeEvent).where(TimeEvent.user_id == emp.id)).all()) == 2


def test_manager_cannot_correct_self_or_foreign_team(browser, make):
    m = make("lea", role="manager")
    foreign = make("max")
    browser.login("lea")
    day = date.today().isoformat()
    r = browser.post(f"/mitarbeiter/{m.id}/tag/{day}/korrektur",
                     {"kind": "in", "uhrzeit": "06:00", "grund": "selbst"}, csrf_from="/")
    assert r.status_code == 403
    assert browser.get(f"/mitarbeiter/{foreign.id}/tag/{day}").status_code == 403


# ---------------------------------------------------------------- Korrekturen & Manipulationsschutz

def test_correction_and_void_are_audited(browser, make, db):
    make("admin", role="admin")
    emp = make("nina")
    browser.login("admin")
    d = (date.today() - timedelta(days=1)).isoformat()
    page = f"/mitarbeiter/{emp.id}/tag/{d}"
    browser.post(f"{page}/korrektur", {"kind": "in", "uhrzeit": "08:00", "grund": "vergessen"}, csrf_from=page)
    browser.post(f"{page}/korrektur", {"kind": "out", "uhrzeit": "16:30", "grund": "vergessen"}, csrf_from=page)
    r = browser.post(f"{page}/korrektur", {"kind": "out", "uhrzeit": "16:30", "grund": ""}, csrf_from=page)
    assert r.status_code == 422 or r.status_code == 400
    ev = db.scalars(select(TimeEvent).where(TimeEvent.user_id == emp.id, TimeEvent.kind == "out")).one()
    r = browser.post(f"{page}/storno/{ev.id}", {"grund": "falsche Uhrzeit"}, csrf_from=page)
    assert r.status_code == 303
    db.expire_all()
    assert db.get(TimeEvent, ev.id).voided_at is not None
    actions = [a.action for a in db.scalars(select(AuditLog).order_by(AuditLog.id))]
    assert actions.count("correction_add") == 2 and "correction_void" in actions
    # stornierter Stempel bleibt sichtbar
    assert "falsche Uhrzeit" in browser.get(page).text


def test_future_correction_rejected(browser, make):
    make("admin", role="admin")
    emp = make("olaf")
    browser.login("admin")
    d = (date.today() + timedelta(days=2)).isoformat()
    page = f"/mitarbeiter/{emp.id}/tag/{d}"
    r = browser.post(f"{page}/korrektur", {"kind": "in", "uhrzeit": "08:00", "grund": "test"}, csrf_from=page)
    assert r.status_code == 400


def test_db_blocks_deleting_or_editing_stamps(make, db):
    u = make("paul")
    db.add(TimeEvent(user_id=u.id, kind="in", ts=datetime.now(timezone.utc)))
    db.commit()
    with pytest.raises(DBAPIError):
        with engine.begin() as c:
            c.execute(text("DELETE FROM time_events"))
    with pytest.raises(DBAPIError):
        with engine.begin() as c:
            c.execute(text("UPDATE time_events SET ts = ts - interval '1 hour'"))


def test_audit_chain_detects_tampering(browser, make, db):
    make("quinn")
    browser.login("quinn")
    browser.post("/stempeln", {"kind": "in"})
    browser.post("/stempeln", {"kind": "break_start"})
    assert verify_chain(db)[0]
    with pytest.raises(DBAPIError):
        with engine.begin() as c:
            c.execute(text("UPDATE audit_log SET details = '{}'::jsonb"))
    # Angreifer mit Besitzerrechten schaltet Trigger ab und manipuliert -> Kette bricht
    with engine.begin() as c:
        c.execute(text("ALTER TABLE audit_log DISABLE TRIGGER USER"))
        c.execute(text("UPDATE audit_log SET details = '{\"kind\":\"out\"}'::jsonb WHERE id = 2"))
        c.execute(text("ALTER TABLE audit_log ENABLE TRIGGER USER"))
    ok, _, bad = verify_chain(db)
    assert not ok and bad == 2


# ---------------------------------------------------------------- Admin & Export

def test_admin_creates_user_with_two_approvers(browser, make, db):
    make("admin", role="admin")
    m1 = make("rita", role="manager")
    m2 = make("sven", role="manager")
    browser.login("admin")
    form = {
        "first_name": "Tina", "last_name": "Neu", "personnel_no": "1042", "email": "Tina.Neu@example.test",
        "username": "tneu", "role": "employee", "department": "Vertrieb",
        "entry_date": "2026-11-01", "balance_start_date": "2026-11-01", "vacation_days_per_year": "30",
        "opening_balance": "-3:15", "opening_vacation_days": "2,5",
        "s_mon": "8:00", "s_tue": "8:00", "s_wed": "8:00", "s_thu": "8:00", "s_fri": "6:00",
        "s_sat": "0:00", "s_sun": "0:00",
    }
    r = browser.c.post("/admin/mitarbeiter/neu",
                       data={**form, "approvers": [str(m1.id), str(m2.id)],
                             "csrf_token": browser.csrf("/admin/mitarbeiter/neu")})
    assert r.status_code == 200
    assert "Einmal-Passwort" in r.text
    u = db.scalar(select(User).where(User.username == "tneu"))
    assert u.email == "tina.neu@example.test"
    assert {a.username for a in u.approvers} == {"rita", "sven"}
    assert u.opening_balance_minutes == -195
    assert u.schedules[0].fri == 360 and u.must_change_password
    # doppelte Personalnummer
    r = browser.c.post("/admin/mitarbeiter/neu",
                       data={**form, "username": "tneu2", "email": "x@example.test",
                             "csrf_token": browser.csrf("/admin/mitarbeiter/neu")})
    assert r.status_code == 400 and "schon vergeben" in r.text


def test_admin_cannot_demote_self(browser, make):
    a = make("admin", role="admin")
    browser.login("admin")
    page = f"/admin/mitarbeiter/{a.id}"
    r = browser.post(page, {"first_name": "A", "last_name": "B", "personnel_no": "1", "email": "a@example.test",
                            "username": "admin", "role": "employee", "entry_date": "2026-01-01",
                            "balance_start_date": "2026-01-01", "is_active": "on"}, csrf_from=page)
    assert r.status_code == 400


def test_export_xlsx_and_formula_injection(browser, make, db):
    make("admin", role="admin")
    u = make("uwe")
    u.first_name = "=HYPERLINK(\"http://x\",\"klick\")"
    db.commit()
    browser.login("admin")
    r = browser.get(f"/export/mitarbeiter/{u.id}/monat.xlsx")
    assert r.status_code == 200
    wb = load_workbook(io.BytesIO(r.content))
    ws = wb.active
    for row in ws.iter_rows():
        for c in row:
            assert c.data_type != "f", c.coordinate
    r = browser.get(f"/export/mitarbeiter/{u.id}/monat.csv")
    assert "'=HYPERLINK" in r.text
    r = browser.get("/export/monatsuebersicht.xlsx")
    assert r.status_code == 200


def test_audit_page_shows_chain_ok(browser, make):
    make("admin", role="admin")
    browser.login("admin")
    r = browser.get("/admin/protokoll")
    assert "Integritätsprüfung bestanden" in r.text


def test_pages_render(browser, make):
    a = make("admin", role="admin")
    browser.login("admin")
    browser.post("/stempeln", {"kind": "in"})
    for p in ["/", "/monat", "/monat?jahr=2026&monat=2", f"/mitarbeiter/{a.id}/tag/{date.today()}",
              "/admin/mitarbeiter", "/admin/mitarbeiter/neu", f"/admin/mitarbeiter/{a.id}", "/passwort"]:
        r = browser.get(p)
        assert r.status_code == 200, p
        assert "style=" not in r.text, f"Inline-Style auf {p} (CSP)"
        assert "<script>" not in r.text, f"Inline-Script auf {p} (CSP)"


def test_balance_ignores_today_and_future(make, db):
    from app.services import balance, local_today
    u = make("vera")
    today = local_today()
    b_future = balance(db, u, today + timedelta(days=40)).minutes
    b_yesterday = balance(db, u, today - timedelta(days=1)).minutes
    assert b_future == b_yesterday
    # 60 Tage ohne Stempel -> nur vergangene Werktage zählen
    assert b_yesterday < 0
