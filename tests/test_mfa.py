"""FIDO2/WebAuthn als zweiter Faktor."""
import dataclasses
import json
import re

import pytest
from sqlalchemy import select

import app.mfa
from app.config import settings
from app.models import AuditLog, User, WebAuthnCredential
from conftest import PASSWORD, Browser
from softkey import SoftKey


def _csrf_from(browser: Browser, url: str) -> str:
    r = browser.get(url)
    m = re.search(r'data-csrf="([^"]+)"', r.text) or re.search(r'name="csrf_token" value="([^"]+)"', r.text)
    assert m, url
    return m.group(1)


def jpost(browser: Browser, url: str, csrf: str, body=None):
    return browser.c.post(url, content=json.dumps(body or {}),
                          headers={"content-type": "application/json", "x-csrf-token": csrf})


def register_key(browser: Browser, key: SoftKey, name="YubiKey 1"):
    csrf = _csrf_from(browser, "/sicherheit")
    opts = jpost(browser, "/sicherheit/fido/optionen", csrf).json()
    return jpost(browser, "/sicherheit/fido/registrieren", csrf, {"name": name, "credential": key.register(opts)})


def login_with_key(browser: Browser, username: str, key: SoftKey, **sign_kw):
    r = browser.login(username)
    assert r.headers["location"] == "/login/2fa"
    csrf = _csrf_from(browser, "/login/2fa")
    opts = jpost(browser, "/login/2fa/optionen", csrf).json()
    return jpost(browser, "/login/2fa/pruefen", csrf, key.sign(opts, **sign_kw)), csrf, opts


@pytest.fixture
def require_2fa(monkeypatch):
    monkeypatch.setattr(app.mfa, "settings", dataclasses.replace(settings, require_2fa_roles=("admin", "manager", "employee")))


def test_register_and_login_with_key(browser, make, db):
    make("anna")
    key = SoftKey()
    browser.login("anna")
    r = register_key(browser, key)
    assert r.status_code == 200 and r.json()["redirect"].startswith("/sicherheit")
    assert db.scalar(select(WebAuthnCredential)).name == "YubiKey 1"

    b2 = Browser()
    r, _, _ = login_with_key(b2, "anna", key)
    assert r.status_code == 200 and r.json()["redirect"] == "/"
    assert b2.get("/").status_code == 200
    actions = [a.action for a in db.scalars(select(AuditLog).order_by(AuditLog.id))]
    assert "webauthn_register" in actions and actions[-1] == "login"


def test_password_alone_is_not_enough(browser, make):
    make("bert")
    key = SoftKey()
    browser.login("bert")
    register_key(browser, key)
    b2 = Browser()
    assert b2.login("bert").headers["location"] == "/login/2fa"
    # halbe Sitzung darf nichts außer der 2FA-Seite
    assert b2.get("/").status_code == 303
    assert b2.get("/monat").status_code == 303
    assert b2.get("/sicherheit").status_code == 303
    token = _csrf_from(b2, "/login/2fa")
    assert b2.c.post("/stempeln", data={"kind": "in", "csrf_token": token}).status_code == 303
    assert b2.get("/login").headers["location"] == "/login/2fa"


def test_wrong_key_replay_and_origin_rejected(browser, make, db):
    make("cora")
    key = SoftKey()
    browser.login("cora")
    register_key(browser, key)

    # fremder Schlüssel mit gleicher ID, aber anderem privaten Schlüssel
    fake = SoftKey()
    fake.cred_id = key.cred_id
    r, _, _ = login_with_key(Browser(), "cora", fake)
    assert r.status_code == 400

    # falscher Origin (Phishing-Seite)
    r, _, _ = login_with_key(Browser(), "cora", key, origin="https://zeit-firma.phish")
    assert r.status_code == 400

    # Wiederholung einer gültigen Antwort
    b = Browser()
    r, csrf, opts = login_with_key(b, "cora", key)
    assert r.status_code == 200
    b3 = Browser()
    b3.login("cora")
    csrf3 = _csrf_from(b3, "/login/2fa")
    jpost(b3, "/login/2fa/optionen", csrf3)
    replay = key.sign(opts, bump=False)
    assert jpost(b3, "/login/2fa/pruefen", csrf3, replay).status_code == 400
    db.expire_all()
    assert db.scalar(select(User).where(User.username == "cora")).failed_logins >= 1


def test_cloned_key_detected_by_counter(browser, make):
    make("dirk")
    key = SoftKey()
    browser.login("dirk")
    register_key(browser, key)
    assert login_with_key(Browser(), "dirk", key)[0].status_code == 200
    key.count = 0  # Klon mit altem Zählerstand
    assert login_with_key(Browser(), "dirk", key)[0].status_code == 400


def test_2fa_failures_lock_account(browser, make, db):
    make("eva")
    key = SoftKey()
    browser.login("eva")
    register_key(browser, key)
    fake = SoftKey()
    fake.cred_id = key.cred_id
    for _ in range(settings.login_max_failures):
        b = Browser()
        b.login("eva")
        csrf = _csrf_from(b, "/login/2fa")
        opts = jpost(b, "/login/2fa/optionen", csrf).json()
        jpost(b, "/login/2fa/pruefen", csrf, fake.sign(opts))
    db.expire_all()
    assert db.scalar(select(User).where(User.username == "eva")).locked_until is not None
    assert Browser().login("eva").status_code == 401


def test_json_endpoints_need_csrf_header(browser, make):
    make("finn")
    browser.login("finn")
    r = browser.c.post("/sicherheit/fido/optionen", content="{}", headers={"content-type": "application/json"})
    assert r.status_code == 403
    csrf = _csrf_from(browser, "/sicherheit")
    r = browser.c.post("/sicherheit/fido/optionen", data={"x": "1"}, headers={"x-csrf-token": csrf})
    assert r.status_code == 403  # kein JSON


def test_challenge_single_use(browser, make):
    make("gabi")
    browser.login("gabi")
    key = SoftKey()
    csrf = _csrf_from(browser, "/sicherheit")
    opts = jpost(browser, "/sicherheit/fido/optionen", csrf).json()
    resp = key.register(opts)
    assert jpost(browser, "/sicherheit/fido/registrieren", csrf, {"credential": resp}).status_code == 200
    assert jpost(browser, "/sicherheit/fido/registrieren", csrf, {"credential": resp}).status_code == 400


def test_every_role_must_register(make, require_2fa):
    for name, role in (("chef", "manager"), ("mia", "employee"), ("root", "admin")):
        make(name, role=role)
        b = Browser()
        b.login(name)
        assert b.get("/").headers["location"] == "/sicherheit", role
        assert b.get("/monat").headers["location"] == "/sicherheit", role
        assert register_key(b, SoftKey()).status_code == 200
        assert b.get("/").status_code == 200


def test_only_one_key_per_person(browser, make, db):
    make("nora")
    browser.login("nora")
    assert register_key(browser, SoftKey()).status_code == 200
    csrf = _csrf_from(browser, "/sicherheit")
    r = jpost(browser, "/sicherheit/fido/optionen", csrf)
    assert r.status_code == 400 and "bereits" in r.json()["error"]
    assert "Schlüssel registrieren" not in browser.get("/sicherheit").text
    assert len(db.scalars(select(WebAuthnCredential)).all()) == 1


def test_user_cannot_remove_own_key(browser, make, db):
    make("otto")
    browser.login("otto")
    register_key(browser, SoftKey())
    k = db.scalar(select(WebAuthnCredential))
    r = browser.post(f"/sicherheit/fido/{k.id}/entfernen", {"password": PASSWORD}, csrf_from="/sicherheit")
    assert r.status_code in (404, 405)
    assert db.scalar(select(WebAuthnCredential)) is not None


def test_admin_resets_lost_key_with_new_password(browser, make, db, require_2fa):
    make("admin", role="admin")
    emp = make("jana")
    b = Browser()
    b.login("jana")
    register_key(b, SoftKey())
    a = Browser()
    a.login("admin")
    register_key(a, SoftKey())
    page = f"/admin/mitarbeiter/{emp.id}"
    assert "YubiKey 1" in a.get(page).text
    r = a.post(f"{page}/fido-reset", csrf_from=page)
    assert r.status_code == 200 and "Sicherheitsschlüssel zurückgesetzt" in r.text
    new_pw = re.search(r'class="secret">([^<]+)<', r.text).group(1)
    assert db.scalar(select(WebAuthnCredential).where(WebAuthnCredential.user_id == emp.id)) is None
    assert b.get("/").status_code == 303  # alte Sitzung beendet
    # altes Passwort reicht NICHT mehr, um einen neuen Schlüssel unterzuschieben
    assert Browser().login("jana").status_code == 401
    n = Browser()
    assert n.login("jana", new_pw).headers["location"] == "/passwort"
    pw = "Komplett-Neues-Passwort-7"
    n.post("/passwort", {"current_password": new_pw, "new_password": pw, "new_password2": pw},
           csrf_from="/passwort")
    assert n.get("/").headers["location"] == "/sicherheit"
    assert register_key(n, SoftKey()).status_code == 200


def test_admin_cannot_reset_own_key(browser, make):
    a = make("admin", role="admin")
    browser.login("admin")
    register_key(browser, SoftKey())
    page = f"/admin/mitarbeiter/{a.id}"
    assert browser.post(f"{page}/fido-reset", csrf_from=page).status_code == 403


def test_logout_from_pending_session(browser, make):
    make("kurt")
    b = Browser()
    b.login("kurt")
    register_key(b, SoftKey())
    browser.login("kurt")
    csrf = _csrf_from(browser, "/login/2fa")
    r = browser.c.post("/logout", data={"csrf_token": csrf})
    assert r.headers["location"] == "/login"
    assert browser.get("/login/2fa").status_code == 303
