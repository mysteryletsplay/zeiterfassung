"""Ersteinrichtung im Browser, Einrichtungs-Assistent, Zertifikat-Upload, Regeln aus der Oberfläche."""
import datetime as dt

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from sqlalchemy import select

from app import ad, mailer, setup, sysconfig
from app.models import AuditLog, SystemSetting, User
from conftest import PASSWORD, Browser
from test_system import login, settings_form

GOOD = {"first_name": "Ida", "last_name": "Admin", "email": "it@firma.example", "username": "it.admin",
        "personnel_no": "1", "password": "Sehr-Sicheres-Pw-2026", "password2": "Sehr-Sicheres-Pw-2026"}


def ca_cert(name="Firmen-CA", is_ca=True):
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now).not_valid_after(now + dt.timedelta(days=365))
            .add_extension(x509.BasicConstraints(ca=is_ca, path_length=None), critical=True).sign(key, hashes.SHA256()))
    return cert


# ------------------------------------------------------------------ Ersteinrichtung

def test_first_admin_in_browser(db):
    b = Browser()
    r = b.get("/login")
    assert r.status_code == 303 and r.headers["location"] == "/einrichtung"
    assert b.get("/einrichtung").status_code == 200
    r = b.c.post("/einrichtung", data={**GOOD, "code": "FALSCH"})
    assert r.status_code == 400 and "Einrichtungscode falsch" in r.text
    code = setup.new_code(db)
    db.commit()
    r = b.c.post("/einrichtung", data={**GOOD, "code": code, "password2": "anders"})
    assert r.status_code == 400 and "stimmen nicht überein" in r.text
    r = b.c.post("/einrichtung", data={**GOOD, "code": code.lower().replace("-", " ")})
    assert r.status_code == 303 and r.headers["location"] == "/admin/einrichtung"
    u = db.scalar(select(User))
    assert u.role == "admin" and not u.must_change_password and u.username == "it.admin"
    assert b.get("/").status_code == 200  # gleich angemeldet (2FA-Pflicht ist in Tests aus)
    # danach ist die Ersteinrichtung geschlossen, der Code ist verbraucht
    db.expire_all()
    assert sysconfig.marker(db, sysconfig.SETUP_TOKEN) == ""
    assert Browser().get("/einrichtung").headers["location"] == "/login"
    r = Browser().c.post("/einrichtung", data={**GOOD, "code": code, "username": "zweiter"})
    assert r.status_code == 303 and db.scalar(select(User).where(User.username == "zweiter")) is None
    actions = [a.action for a in db.scalars(select(AuditLog))]
    assert "setup_code_failed" in actions and "user_create" in actions


def test_setup_code_once_and_expiry(db):
    first = setup.ensure_code_on_startup(db)
    assert first and len(first) == 19
    assert setup.ensure_code_on_startup(db) is None  # zweiter Worker bekommt keinen eigenen Code
    assert setup.check_code(db, first)
    row = db.get(SystemSetting, sysconfig.SETUP_TOKEN)
    assert first not in row.value  # nur der Hash steht in der Datenbank
    old = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=8)).isoformat()
    row.value = row.value.split("|")[0] + "|" + old
    db.commit()
    assert not setup.check_code(db, first)


def test_weak_password_rejected(db):
    code = setup.new_code(db)
    db.commit()
    r = Browser().c.post("/einrichtung", data={**GOOD, "code": code, "password": "kurz", "password2": "kurz"})
    assert r.status_code == 400 and "Mindestens" in r.text
    assert db.scalar(select(User)) is None


# ------------------------------------------------------------------ Assistent

def test_assistant_and_banner(make, db, monkeypatch):
    make("chef", role="admin")
    make("mia")
    b = login("chef")
    assert "Einrichtung noch nicht abgeschlossen" in b.get("/").text
    assert "Einrichtung noch nicht abgeschlossen" not in login("mia").get("/").text
    assert login("mia").get("/admin/einrichtung").status_code == 403
    page = b.get("/admin/einrichtung").text
    assert "Mailserver" in page and "Active Directory verbinden" in page
    me = db.scalar(select(User).where(User.username == "chef"))
    before = setup.progress(db, me)[0]
    # Testmail erfolgreich -> Schritt erledigt; Mail-Einstellung ändern -> wieder offen
    settings_form(b, smtp_host="mail.firma.local")
    monkeypatch.setattr(mailer, "deliver", lambda cfg, mails: None)
    b.post("/admin/einstellungen/testmail", {}, csrf_from="/admin/einstellungen")
    db.expire_all()
    assert setup.progress(db, me)[0] == before + 2  # Firmenname + Mail
    settings_form(b, smtp_host="mail2.firma.local")
    db.expire_all()
    assert not sysconfig.marker(db, sysconfig.MARK_SMTP_OK)
    # AD-Verbindungstest
    monkeypatch.setattr(ad, "check_connection", lambda c: (_ for _ in ()).throw(ad.AdError("Keine Antwort vom Domain-Controller")))
    r = b.post("/admin/einstellungen/ad-test", {}, csrf_from="/admin/einstellungen")
    assert r.status_code == 400 and "Keine Antwort" in r.text
    monkeypatch.setattr(ad, "check_connection", lambda c: "Verbindung steht")
    r = b.post("/admin/einstellungen/ad-test", {}, csrf_from="/admin/einstellungen")
    assert r.status_code == 200 and "Verbindung steht" in r.text
    db.expire_all()
    assert sysconfig.marker(db, sysconfig.MARK_AD_OK)
    # abschließen -> Hinweis weg
    assert b.post("/admin/einrichtung/abschliessen", {}, csrf_from="/admin/einrichtung").status_code == 303
    assert "Einrichtung noch nicht abgeschlossen" not in b.get("/").text


def test_backup_marker_shown(make, db):
    from app import cli
    make("chef", role="admin")
    assert cli.main(["backup-ok"]) == 0
    assert "Letztes Backup: " in login("chef").get("/admin/einrichtung").text
    assert "noch keins" not in login("chef").get("/admin/einrichtung").text


# ------------------------------------------------------------------ Zertifikat

def upload(b, **files_or_data):
    token = b.csrf("/admin/einstellungen")
    files = files_or_data.pop("files", None)
    return b.c.post("/admin/einstellungen/zertifikat", data={"csrf_token": token, **files_or_data}, files=files)


def test_ca_upload_pem_der_and_rejects(make, db):
    make("chef", role="admin")
    b = login("chef")
    cert = ca_cert()
    der = cert.public_bytes(serialization.Encoding.DER)
    r = upload(b, files={"file": ("firma-ca.cer", der, "application/octet-stream")})
    assert r.status_code == 303
    pem = sysconfig.ca_pem(db)
    assert pem.startswith("-----BEGIN CERTIFICATE-----")
    assert "CN=Firmen-CA" in b.get("/admin/einstellungen").text
    assert sysconfig.ad(db).ca_pem == pem and sysconfig.smtp(db).ca_pem == pem
    # Text einfügen geht auch
    r = upload(b, pem=ca_cert("Andere CA").public_bytes(serialization.Encoding.PEM).decode())
    assert r.status_code == 303
    db.expire_all()
    assert "Andere CA" in sysconfig.describe_ca(sysconfig.ca_pem(db))[0]["subject"]
    # Unsinn / privater Schlüssel werden abgelehnt
    key_pem = ec.generate_private_key(ec.SECP256R1()).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    for bad in (b"hallo", key_pem):
        r = upload(b, files={"file": ("x.pem", bad, "application/octet-stream")})
        assert r.status_code == 400 and "Kein gültiges Zertifikat" in r.text
    assert b.post("/admin/einstellungen/zertifikat/entfernen", {}, csrf_from="/admin/einstellungen").status_code == 303
    db.expire_all()
    assert sysconfig.ca_pem(db) == ""


def test_mailer_trusts_uploaded_ca(monkeypatch):
    import ssl
    seen = {}

    class FakeSMTP:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self, context):
            seen["ctx"] = context

        def send_message(self, msg):
            pass

    monkeypatch.setattr(mailer.smtplib, "SMTP", FakeSMTP)
    pem = ca_cert().public_bytes(serialization.Encoding.PEM).decode()
    cfg = sysconfig.SmtpConfig(host="mail", port=587, starttls=True, user="", password="", sender="a@b.de", ca_pem=pem)
    mailer.deliver(cfg, [mailer.Mail(["x@y.de"], "s", "b")])
    ctx = seen["ctx"]
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname
    assert any("Firmen-CA" in str(c.get("subject")) for c in ctx.get_ca_certs())


# ------------------------------------------------------------------ Regeln aus der Oberfläche

def test_rules_from_ui(make, db):
    from datetime import date, timedelta

    from app.absences import _carry_expiry
    from app.services import day_results
    from app.models import TimeEvent
    from app.config import settings
    make("chef", role="admin")
    emp = make("mia")
    b = login("chef")
    assert _carry_expiry(db, 2030) == date(2030, 3, 31)
    assert settings_form(b, vacation_carryover_until="", company_name="Holzbau Muster GmbH",
                         auto_break_deduction="", allow_half_days="").status_code == 303
    db.expire_all()
    assert _carry_expiry(db, 2030) is None
    assert "Holzbau Muster GmbH" in Browser().get("/login").text
    # Pausenabzug aus: 7 Stunden ohne Pause werden voll gezählt
    d = date.today() - timedelta(days=3)
    for h, kind in ((7, "in"), (14, "out")):
        db.add(TimeEvent(user_id=emp.id, kind=kind, source="web", created_by_id=emp.id,
                         ts=dt.datetime.combine(d, dt.time(h), settings.timezone)))
    db.commit()
    assert day_results(db, emp, d, d)[0].net_minutes == 420
    # halbe Tage aus
    r = login("mia").post("/abwesenheiten/antrag", {"kind": "vacation", "start": "2031-03-03", "end": "2031-03-03",
                                                    "half_day": "on"}, csrf_from="/abwesenheiten")
    assert "Halbe Tage sind hier nicht möglich" in r.text
    # Einstellungsseite zeigt das Datum wieder als TT.MM.
    settings_form(b, vacation_carryover_until="30.4")
    assert 'value="30.04."' in b.get("/admin/einstellungen").text
