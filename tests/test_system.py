"""Einstellungen (AD, Mail, Anmeldung), einmaliger AD-Import, Windows-Anmeldung."""
import re

import pytest
from ldap3 import MOCK_SYNC, OFFLINE_AD_2012_R2, Connection, Server
from sqlalchemy import select

from app import ad, mailer, sysconfig
from app.models import AuditLog, SystemSetting, User
from conftest import PASSWORD, Browser

BASE = "DC=firma,DC=local"
GROUP = f"CN=Zeiterfassung,OU=Gruppen,{BASE}"


def login(name, password=PASSWORD):
    b = Browser()
    assert b.login(name, password).status_code == 303
    return b


def settings_form(b, **over):
    data = {"company_name": "Testfirma GmbH", "auto_break_deduction": "on", "allow_half_days": "on",
            "vacation_carryover_until": "31.03.", "attest_retention_months": "12",
            "ad_server": "dc01.firma.local", "ad_port": "636", "ad_security": "ldaps",
            "ad_domain": "firma.local", "ad_base_dn": "", "ad_group": "Zeiterfassung", "login_mode": "local",
            "smtp_host": "", "smtp_port": "587", "smtp_starttls": "on", "smtp_user": "", "smtp_password": "",
            "smtp_from": ""}
    data.update(over)
    return b.post("/admin/einstellungen", data, csrf_from="/admin/einstellungen")


def person(username, first, last, pno, manager="", disabled=False, **kw):
    p = ad.AdPerson(dn=f"CN={first} {last},OU=Benutzer,{BASE}", username=username, upn=f"{username}@firma.local",
                    first_name=first, last_name=last, email=f"{username}@firma.de", personnel_no=pno,
                    department=kw.pop("department", "Technik"), manager_dn="", disabled=disabled,
                    manager_username=manager)
    for k, v in kw.items():
        setattr(p, k, v)
    return p


# ------------------------------------------------------------------ Einstellungen

def test_settings_only_admin_and_secret_encrypted(make, db):
    make("chef", role="admin")
    make("perso", role="hr")
    assert login("perso").get("/admin/einstellungen").status_code == 403
    b = login("chef")
    r = settings_form(b, smtp_host="mail.firma.local", smtp_user="zeit@firma.de", smtp_password="Geheim-SMTP-123",
                      smtp_from="Zeiterfassung <zeit@firma.de>")
    assert r.status_code == 303
    row = db.get(SystemSetting, "smtp_password")
    assert row.encrypted and "Geheim" not in row.value
    cfg = sysconfig.smtp(db)
    assert cfg.host == "mail.firma.local" and cfg.password == "Geheim-SMTP-123" and cfg.starttls
    page = b.get("/admin/einstellungen").text
    assert "Geheim-SMTP-123" not in page and "gespeichert" in page
    assert sysconfig.ad(db).base_dn == BASE  # aus der Domäne abgeleitet
    # leeres Passwortfeld = unverändert, Häkchen = löschen
    settings_form(b, smtp_host="mail.firma.local")
    db.expire_all()
    assert sysconfig.smtp(db).password == "Geheim-SMTP-123"
    settings_form(b, smtp_host="mail.firma.local", smtp_password__clear="on")
    db.expire_all()
    assert sysconfig.smtp(db).password == ""
    logs = list(db.scalars(select(AuditLog).where(AuditLog.action == "settings_change")))
    assert logs and all("Geheim" not in str(a.details) for a in logs)


def test_settings_validation(make, db):
    make("chef", role="admin")
    b = login("chef")
    r = settings_form(b, ad_server="ldap://dc01", ad_port="99999", ad_domain="firma", vacation_carryover_until="31.02.",
                      attest_retention_months="0")
    assert r.status_code == 400
    for msg in ("ohne ldap://", "65535", "firma.local", "TT.MM.", "zwischen 1 und 120"):
        assert msg in r.text
    r = settings_form(b, ad_server="", login_mode="ad")
    assert r.status_code == 400 and "Windows-Anmeldung geht erst" in r.text
    assert db.scalar(select(SystemSetting)) is None


def test_mailer_uses_settings_from_ui(make, db, monkeypatch):
    make("chef", role="admin")
    sent = []
    monkeypatch.setattr(mailer, "deliver", lambda cfg, mails: sent.append((cfg, mails)))
    mailer.send([mailer.Mail(["a@example.test"], "x", "y")])
    assert not sent and mailer.outbox  # ohne Mailserver nur protokolliert
    settings_form(login("chef"), smtp_host="mail.firma.local", smtp_port="465")
    mailer.send([mailer.Mail(["a@example.test"], "x", "y")])
    assert sent and sent[0][0].host == "mail.firma.local" and sent[0][0].port == 465


def test_testmail_shows_server_error(make, db, monkeypatch):
    make("chef", role="admin")
    b = login("chef")
    r = b.post("/admin/einstellungen/testmail", {}, csrf_from="/admin/einstellungen")
    assert r.status_code == 400 and "Kein Mailserver" in r.text
    settings_form(b, smtp_host="mail.firma.local")

    def boom(cfg, mails):
        raise ConnectionRefusedError("Verbindung abgelehnt")
    monkeypatch.setattr(mailer, "deliver", boom)
    r = b.post("/admin/einstellungen/testmail", {}, csrf_from="/admin/einstellungen")
    assert r.status_code == 400 and "Verbindung abgelehnt" in r.text
    monkeypatch.setattr(mailer, "deliver", lambda cfg, mails: None)
    r = b.post("/admin/einstellungen/testmail", {}, csrf_from="/admin/einstellungen")
    assert r.status_code == 200 and "Testmail an chef@example.test verschickt" in r.text


# ------------------------------------------------------------------ AD-Modul

def cfg(**kw):
    base = dict(server="dc01.firma.local", port=636, security="ldaps", domain="firma.local",
                base_dn=BASE, group="Zeiterfassung", login_mode="local")
    base.update(kw)
    return sysconfig.AdConfig(**base)


def test_empty_password_and_plain_ldap_refused(monkeypatch):
    def no_network(*a, **kw):
        raise AssertionError("darf keine Verbindung aufbauen")
    monkeypatch.setattr(ad, "Connection", no_network)
    assert ad.authenticate(cfg(), "anna@firma.local", "") is False
    with pytest.raises(ad.AdError):
        ad._server(cfg(security="plain"))
    assert ad.bind_name(cfg(), "FIRMA\\anna") == "anna@firma.local"
    assert ad.bind_name(cfg(), "anna") == "anna@firma.local"
    assert ad.bind_name(cfg(), "anna@firma.de") == "anna@firma.de"


def mock_ad():
    conn = Connection(Server("fake", get_info=OFFLINE_AD_2012_R2), user=f"CN=admin,{BASE}", password="x",
                      client_strategy=MOCK_SYNC)
    add = conn.strategy.add_entry
    add(f"CN=admin,{BASE}", {"userPassword": "x", "sAMAccountName": "admin", "objectClass": ["top", "user"]})
    add(GROUP, {"cn": "Zeiterfassung", "sAMAccountName": "Zeiterfassung", "objectClass": ["top", "group"]})
    user = {"objectClass": ["top", "person", "user"], "objectCategory": "person", "memberOf": [GROUP],
            "userAccountControl": "512"}
    add(f"CN=Chef,{BASE}", {"sAMAccountName": "chef", "objectClass": ["top", "user"]})  # nicht in der Gruppe
    add(f"CN=Sandra Berger,OU=Benutzer,{BASE}", {**user, "sAMAccountName": "S.Berger", "givenName": "Sandra",
        "sn": "Berger", "mail": "s.berger@firma.de", "employeeID": "10", "userPrincipalName": "s.berger@firma.local",
        "department": "Technik", "manager": f"CN=Chef,{BASE}"})
    add(f"CN=Julia Weber,OU=Benutzer,{BASE}", {**user, "sAMAccountName": "j.weber", "givenName": "Julia",
        "sn": "Weber", "mail": "j.weber@firma.de", "employeeNumber": "101", "userPrincipalName": "j.weber@firma.local",
        "manager": f"CN=Sandra Berger,OU=Benutzer,{BASE}"})
    add(f"CN=Ohne Nummer,OU=Benutzer,{BASE}", {**user, "sAMAccountName": "o.nummer", "givenName": "Ohne",
        "sn": "Nummer", "mail": "o.nummer@firma.de", "userPrincipalName": "o.nummer@firma.local"})
    add(f"CN=Alt Konto,OU=Benutzer,{BASE}", {**user, "sAMAccountName": "a.konto", "givenName": "Alt", "sn": "Konto",
        "mail": "a.konto@firma.de", "employeeID": "99", "userPrincipalName": "a.konto@firma.local",
        "userAccountControl": "514"})
    add(f"CN=Fremd,OU=Benutzer,{BASE}", {**user, "memberOf": [], "sAMAccountName": "fremd", "givenName": "F",
        "sn": "Remd", "mail": "f@firma.de", "employeeID": "5", "userPrincipalName": "fremd@firma.local"})
    conn.bind()
    return conn


def test_fetch_group_reads_members(monkeypatch):
    conn = mock_ad()
    seen = {}

    def fake_connect(c, user, password):
        seen["user"] = user
        return conn
    monkeypatch.setattr(ad, "_connect", fake_connect)
    # der Mock kennt die AD-Regel für verschachtelte Gruppen nicht -> einfacher Filter
    monkeypatch.setattr(ad, "_member_filter", lambda dn: f"(&(objectCategory=person)(memberOf={dn}))")
    people = {p.username: p for p in ad.fetch_group(cfg(), "FIRMA\\admin", "x")}
    assert seen["user"] == "admin@firma.local"
    assert set(people) == {"s.berger", "j.weber", "o.nummer", "a.konto"}  # "fremd" ist nicht in der Gruppe
    s = people["s.berger"]
    assert (s.first_name, s.last_name, s.personnel_no, s.department, s.manager_username) == \
        ("Sandra", "Berger", "10", "Technik", "chef")
    assert people["j.weber"].personnel_no == "101" and people["j.weber"].manager_username == "s.berger"
    assert people["o.nummer"].missing and not people["o.nummer"].complete
    assert people["a.konto"].disabled and s.complete


def test_group_not_found(monkeypatch):
    conn = mock_ad()
    monkeypatch.setattr(ad, "_connect", lambda c, u, p: conn)
    with pytest.raises(ad.AdError, match="nicht"):
        ad.fetch_group(cfg(group="Gibtsnicht"), "admin", "x")
    with pytest.raises(ad.AdError, match="Keine AD-Gruppe"):
        ad.fetch_group(cfg(group=""), "admin", "x")


# ------------------------------------------------------------------ Import

def ad_people():
    return [person("s.berger", "Sandra", "Berger", "10", manager="chef"),
            person("j.weber", "Julia", "Weber", "101", manager="s.berger"),
            person("l.fischer", "Lukas", "Fischer", "102", manager="s.berger", department="Lager"),
            person("o.nummer", "Ohne", "Nummer", "", missing=["Personalnummer"]),
            person("a.konto", "Alt", "Konto", "99", disabled=True),
            person("tom", "Tom", "Test", "500")]


def preview(b):
    return b.post("/admin/ad-import/vorschau", {"ad_login": "chef", "ad_password": "Geheim-Win-9"},
                  csrf_from="/admin/ad-import")


def test_ad_import_preview_and_create(make, db, monkeypatch):
    make("chef", role="admin")
    make("tom", personnel_no="500")  # gibt es schon
    calls = []
    monkeypatch.setattr(ad, "fetch_group", lambda c, l, p: calls.append((l, p)) or ad_people())
    b = login("chef")
    r = preview(b)
    assert r.status_code == 200 and calls == [("chef", "Geheim-Win-9")]
    assert "Geheim-Win-9" not in r.text
    for txt in ("schon vorhanden", "im AD deaktiviert", "fehlt: Personalnummer", "3 neu"):
        assert txt in r.text
    # Formular so abschicken, wie es der Browser täte
    token = re.search(r'name="csrf_token" value="([^"]+)"', r.text).group(1)
    form = {"csrf_token": token, "sel": [], }
    import html
    for i, raw in re.findall(r'name="p_(\d+)" value="([^"]+)"', r.text):
        form["sel"].append(i)
        form[f"p_{i}"] = html.unescape(raw)
        form[f"entry_{i}"] = "2026-01-01"
        form[f"role_{i}"] = "manager" if i == "0" else "employee"
    assert len(form["sel"]) == 3
    r = b.c.post("/admin/ad-import/anlegen", data=form)
    assert r.status_code == 200 and "3 Mitarbeiter angelegt" in r.text
    assert "Einmal-Passwort" in r.text  # Anmeldung noch mit eigenem Passwort
    db.expire_all()
    users = {u.username: u for u in db.scalars(select(User))}
    sb, jw, lf = users["s.berger"], users["j.weber"], users["l.fischer"]
    assert sb.ad_upn == "s.berger@firma.local" and sb.role == "manager" and sb.must_change_password
    assert [a.username for a in sb.approvers] == ["chef"]
    assert [a.username for a in jw.approvers] == ["s.berger"] and jw.department.name == "Technik"
    assert lf.department.name == "Lager" and str(lf.entry_date) == "2026-01-01"
    assert lf.schedules[0].mon == 480
    actions = [a.action for a in db.scalars(select(AuditLog))]
    assert "ad_import" in actions and actions.count("user_create") == 3
    # zweiter Import: nichts doppelt, nichts überschrieben
    r = b.c.post("/admin/ad-import/anlegen", data={**form, "csrf_token": b.csrf("/admin/ad-import")})
    assert "0 Mitarbeiter angelegt" in r.text and "schon vorhanden" in r.text
    assert len(list(db.scalars(select(User)))) == 5


def test_ad_import_rejects_tampered_rows_and_needs_admin(make, db, monkeypatch):
    make("chef", role="admin")
    make("perso", role="hr")
    assert login("perso").get("/admin/ad-import").status_code == 403
    b = login("chef")
    bad = '{"username": "x y", "email": "kein-mail", "first_name": "", "last_name": "B", "personnel_no": "1", "upn": "x"}'
    r = b.post("/admin/ad-import/anlegen", {"sel": "0", "p_0": bad, "entry_0": "2026-01-01"}, csrf_from="/admin/ad-import")
    assert r.status_code == 400
    monkeypatch.setattr(ad, "fetch_group", lambda c, l, p: (_ for _ in ()).throw(ad.AdError("Anmeldung am AD fehlgeschlagen")))
    r = preview(b)
    assert r.status_code == 400 and "Anmeldung am AD fehlgeschlagen" in r.text


# ------------------------------------------------------------------ Windows-Anmeldung

@pytest.fixture
def ad_login_on(make, db, monkeypatch):
    make("chef", role="admin")
    settings_form(login("chef"), login_mode="ad")
    tries = []

    def fake_auth(c, upn, pw):
        tries.append(upn)
        if pw == "unreachable":
            raise ad.AdUnavailable("weg")
        return pw == "Windows-Passwort-1"
    monkeypatch.setattr(ad, "authenticate", fake_auth)
    return tries


def test_windows_login(make, db, ad_login_on):
    make("anna", ad_upn="anna@firma.local", must_change=True)
    b = Browser()
    assert b.login("anna", PASSWORD).status_code == 401  # das lokale Passwort zählt nicht mehr
    r = b.login("FIRMA\\anna", "Windows-Passwort-1")
    assert r.status_code == 303 and r.headers["location"] == "/"  # kein Passwortwechsel nötig
    assert ad_login_on == ["anna@firma.local", "anna@firma.local"]
    page = b.get("/passwort").text
    assert "Windows-Passwort" in page and "new_password" not in page
    assert b.post("/passwort", {"current_password": "a", "new_password": "b", "new_password2": "b"},
                  csrf_from="/").status_code == 303
    # Notfall-Admin ohne AD-Verknüpfung meldet sich weiter lokal an
    assert Browser().login("chef", PASSWORD).status_code == 303


def test_windows_login_failures(make, db, ad_login_on):
    u = make("anna", ad_upn="anna@firma.local")
    b = Browser()
    assert b.login("anna", "falsch").status_code == 401
    db.refresh(u)
    assert u.failed_logins == 1
    r = b.login("anna", "unreachable")
    assert r.status_code == 503 and "nicht erreichbar" in r.text
    db.refresh(u)
    assert u.failed_logins == 1  # DC-Ausfall zählt nicht als Fehlversuch
    for _ in range(5):
        b.login("anna", "falsch")
    n = len(ad_login_on)
    assert b.login("anna", "Windows-Passwort-1").status_code == 401  # gesperrt
    assert len(ad_login_on) == n  # gesperrt -> DC wird gar nicht erst gefragt


def test_ad_import_in_windows_mode_creates_no_passwords(make, db, ad_login_on, monkeypatch):
    monkeypatch.setattr(ad, "fetch_group", lambda c, l, p: [person("j.weber", "Julia", "Weber", "101")])
    b = login("chef")
    r = preview(b)
    import html
    raw = html.unescape(re.search(r'name="p_0" value="([^"]+)"', r.text).group(1))
    r = b.post("/admin/ad-import/anlegen", {"sel": "0", "p_0": raw, "entry_0": "2026-01-01", "role_0": "employee"},
               csrf_from="/admin/ad-import")
    assert r.status_code == 200 and "Windows-Benutzernamen und Windows-Passwort" in r.text
    u = db.scalar(select(User).where(User.username == "j.weber"))
    assert u.password_hash is None and not u.must_change_password
    assert Browser().login("j.weber", "Windows-Passwort-1").status_code == 303


def test_settings_warns_without_local_admin(make, db, ad_login_on):
    u = db.scalar(select(User).where(User.username == "chef"))
    u.ad_upn = "chef@firma.local"
    db.commit()
    b = Browser()
    assert b.login("chef", "Windows-Passwort-1").status_code == 303
    assert "keinen aktiven Administrator ohne AD-Verknüpfung" in b.get("/admin/einstellungen").text
