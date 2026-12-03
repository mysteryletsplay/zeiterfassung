"""Einstellungen aus der Oberfläche (Admin → Einstellungen): Active Directory, Mailserver, Anmeldung.

- Ein Wert aus der Oberfläche hat Vorrang vor dem gleichnamigen Wert aus der .env.
  Leer gelassene Felder fallen auf die .env zurück (bisherige Installationen laufen unverändert).
- Geheimnisse (SMTP-Passwort) werden mit AES-256-GCM verschlüsselt gespeichert. Der Schlüssel wird
  aus ATTEST_KEY abgeleitet (HKDF, eigener Zweck) und liegt damit nur in der .env, nie in der Datenbank.
- Es wird nie ein Passwort an die Oberfläche zurückgegeben, nur "gespeichert ja/nein".
"""
from __future__ import annotations

import base64
import os
import re
from dataclasses import dataclass
from datetime import date

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import SystemSetting


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    section: str
    kind: str = "text"  # text | int | bool | choice | secret | daymonth
    attr: str | None = None  # Rückfall auf diesen Wert aus der .env (app.config.settings)
    default: str = ""
    choices: tuple[tuple[str, str], ...] = ()
    help: str = ""
    placeholder: str = ""
    min: int = 1
    max: int = 65535


FIELDS: tuple[Field, ...] = (
    # --- Allgemein / Regeln
    Field("company_name", "Firmenname", "general", attr="company_name", placeholder="Musterfirma GmbH",
          help="Erscheint oben links, in Mails und beim Sicherheitsschlüssel."),
    Field("auto_break_deduction", "Gesetzliche Pause automatisch abziehen", "rules", "bool",
          attr="auto_break_deduction", help="Wer ab 6 bzw. 9 Stunden zu wenig Pause stempelt, bekommt die "
          "fehlende Zeit abgezogen (§ 4 ArbZG)."),
    Field("allow_half_days", "Halbe Urlaubs-/Gleitzeittage erlauben", "rules", "bool", attr="allow_half_days"),
    Field("vacation_carryover_until", "Resturlaub aus dem Vorjahr verfällt nach dem", "rules", "daymonth",
          attr="vacation_carryover_until", placeholder="31.03.", help="TT.MM. – leer = verfällt nie."),
    Field("overtime_expires_year_end", "Plusstunden verfallen zum Jahreswechsel", "rules", "bool",
          attr="overtime_expires_year_end", help="Minusstunden bleiben immer stehen."),
    Field("attest_retention_months", "Atteste löschen nach (Monaten)", "rules", "int",
          attr="attest_retention_months", min=1, max=120,
          help="Gezählt ab Ende der Krankmeldung. Mit dem Datenschutzbeauftragten abstimmen."),
    # --- Active Directory
    Field("ad_server", "Domain-Controller", "ad", placeholder="dc01.firma.local",
          help="Name des Domain-Controllers, so wie er im Zertifikat steht."),
    Field("ad_port", "Port", "ad", "int", default="636"),
    Field("ad_security", "Verschlüsselung", "ad", "choice", default="ldaps",
          choices=(("ldaps", "LDAPS (Port 636, empfohlen)"), ("starttls", "StartTLS (Port 389)")),
          help="Unverschlüsseltes LDAP ist absichtlich nicht möglich - sonst gingen Passwörter im Klartext durchs Netz."),
    Field("ad_domain", "Domäne", "ad", placeholder="firma.local",
          help="Wird an den Windows-Benutzernamen angehängt (benutzer@firma.local)."),
    Field("ad_base_dn", "Suchbasis (Base DN)", "ad", placeholder="DC=firma,DC=local",
          help="Leer = aus der Domäne abgeleitet."),
    Field("ad_group", "AD-Gruppe der Mitarbeiter", "ad", placeholder="Zeiterfassung",
          help="Name oder vollständiger DN. Verschachtelte Gruppen werden mitgelesen."),
    # --- Anmeldung
    Field("login_mode", "Passwort bei der Anmeldung", "login", "choice", default="local",
          choices=(("local", "Eigenes Passwort der Zeiterfassung"),
                   ("ad", "Windows-Passwort (Prüfung am Domain-Controller)"))),
    # --- Mail
    Field("smtp_host", "Mailserver", "mail", attr="smtp_host", placeholder="mail.firma.local",
          help="Leer = es werden keine Mails verschickt (nur im Protokoll vermerkt)."),
    Field("smtp_port", "Port", "mail", "int", attr="smtp_port", help="587 = StartTLS, 465 = SSL/TLS."),
    Field("smtp_starttls", "StartTLS verwenden", "mail", "bool", attr="smtp_starttls"),
    Field("smtp_user", "Benutzer", "mail", attr="smtp_user", placeholder="zeiterfassung@firma.de",
          help="Leer = Versand ohne Anmeldung (internes Relay)."),
    Field("smtp_password", "Passwort", "mail", "secret", attr="smtp_password"),
    Field("smtp_from", "Absender", "mail", attr="smtp_from", placeholder="Zeiterfassung <zeiterfassung@firma.de>"),
)
BY_KEY = {f.key: f for f in FIELDS}
SECTIONS = (("general", "Allgemein"), ("rules", "Regeln"), ("mail", "Mailserver (SMTP)"),
            ("ad", "Active Directory"), ("login", "Anmeldung"))
# interne Schlüssel (nicht im Formular)
CA_KEY = "ca_pem"
MARK_SMTP_OK = "check_smtp_ok"
MARK_AD_OK = "check_ad_ok"
MARK_SETUP_DONE = "setup_done"
MARK_BACKUP = "last_backup"
SETUP_TOKEN = "setup_token_hash"
# wird eines dieser Felder geändert, gilt der jeweilige Test als nicht mehr bestanden
RESET_MARK = {MARK_SMTP_OK: {"smtp_host", "smtp_port", "smtp_starttls", "smtp_user", "smtp_password", "smtp_from",
                             CA_KEY},
              MARK_AD_OK: {"ad_server", "ad_port", "ad_security", "ad_domain", "ad_base_dn", "ad_group", CA_KEY}}

HOST_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$|^\[?[0-9A-Fa-f:.]+\]?$")
DOMAIN_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?)+$")


class SettingsError(Exception):
    pass


# ------------------------------------------------------------------ Verschlüsselung

def _key() -> bytes | None:
    if not settings.attest_key:
        return None
    try:
        master = base64.b64decode(settings.attest_key, validate=True)
    except ValueError:
        return None
    if len(master) != 32:
        return None
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
                info=b"zeiterfassung-system-settings").derive(master)


def secrets_possible() -> bool:
    return _key() is not None


def _encrypt(key: str, plain: str) -> str:
    k = _key()
    if k is None:
        raise SettingsError("Passwörter können nur gespeichert werden, wenn ATTEST_KEY in der .env gesetzt ist.")
    nonce = os.urandom(12)
    return base64.b64encode(nonce + AESGCM(k).encrypt(nonce, plain.encode(), key.encode())).decode()


def _decrypt(key: str, value: str) -> str:
    k = _key()
    if k is None or not value:
        return ""
    try:
        raw = base64.b64decode(value)
        return AESGCM(k).decrypt(raw[:12], raw[12:], key.encode()).decode()
    except Exception:
        return ""  # falscher Schlüssel / beschädigt -> wie nicht gesetzt


# ------------------------------------------------------------------ Lesen

def stored(db: Session) -> dict[str, SystemSetting]:
    return {s.key: s for s in db.scalars(select(SystemSetting))}


def _to_str(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    return "" if v is None else str(v)


def _fallback(f: Field) -> str:
    from app import config  # zur Laufzeit lesen (Tests ersetzen settings)
    return _to_str(getattr(config.settings, f.attr)) if f.attr else f.default


def _value(f: Field, row: SystemSetting | None) -> str:
    """Ein in der Oberfläche gespeicherter Wert gilt (auch leer); sonst .env bzw. Standard."""
    if row is None:
        return _fallback(f)
    return _decrypt(f.key, row.value) if row.encrypted else row.value


def raw_values(db: Session) -> dict[str, str]:
    """Wirksame Werte. Geheimnisse entschlüsselt - nur serverseitig verwenden!"""
    rows = stored(db)
    return {f.key: _value(f, rows.get(f.key)) for f in FIELDS}


def source_of(db: Session) -> dict[str, str]:
    """Woher kommt der wirksame Wert: 'ui', 'env' oder 'default' (für die Anzeige)."""
    rows = stored(db)
    out = {}
    for f in FIELDS:
        if f.key in rows:
            out[f.key] = "ui"
        elif f.attr and os.environ.get(f.attr.upper(), "") != "":
            out[f.key] = "env"  # Variablenname in der .env = Feldname in Großbuchstaben
        else:
            out[f.key] = "default"
    return out


def _bool(v: str) -> bool:
    return str(v).strip().lower() in {"1", "true", "yes", "ja", "on"}


def _int(v: str, default: int) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def rule(db: Session, key: str, fallback):
    """Wert einer Regel (Allgemein/Regeln). fallback = Wert aus der .env (vom Aufrufer, damit Tests ihn ersetzen
    können). Gilt nur, solange in der Oberfläche nichts gespeichert ist."""
    row = db.get(SystemSetting, key)
    if row is None:
        return fallback
    f = BY_KEY[key]
    if f.kind == "bool":
        return _bool(row.value)
    if f.kind == "int":
        return _int(row.value, fallback)
    return row.value


def company_name(db: Session | None) -> str:
    from app import config
    if db is None:
        return config.settings.company_name
    return rule(db, "company_name", config.settings.company_name) or "Zeiterfassung"


@dataclass(frozen=True)
class SmtpConfig:
    host: str
    port: int
    starttls: bool
    user: str
    password: str
    sender: str
    ca_file: str = ""
    ca_pem: str = ""


@dataclass(frozen=True)
class AdConfig:
    server: str
    port: int
    security: str
    domain: str
    base_dn: str
    group: str
    login_mode: str
    ca_pem: str = ""

    @property
    def configured(self) -> bool:
        return bool(self.server and self.domain and self.base_dn)

    @property
    def login_via_ad(self) -> bool:
        return self.login_mode == "ad" and self.configured


def ca_pem(db: Session) -> str:
    row = db.get(SystemSetting, CA_KEY)
    return row.value if row is not None else ""


def smtp(db: Session) -> SmtpConfig:
    from app import config
    v = raw_values(db)
    return SmtpConfig(host=v["smtp_host"].strip(), port=_int(v["smtp_port"], 587), starttls=_bool(v["smtp_starttls"]),
                      user=v["smtp_user"], password=v["smtp_password"], sender=v["smtp_from"] or v["smtp_user"],
                      ca_file=config.settings.smtp_ca_file, ca_pem=ca_pem(db))


def base_dn_for(domain: str) -> str:
    return ",".join(f"DC={p}" for p in domain.split(".") if p)


def ad(db: Session) -> AdConfig:
    v = raw_values(db)
    domain = v["ad_domain"].strip().lower()
    return AdConfig(server=v["ad_server"].strip(), port=_int(v["ad_port"], 636), security=v["ad_security"],
                    domain=domain, base_dn=v["ad_base_dn"].strip() or base_dn_for(domain), group=v["ad_group"].strip(),
                    login_mode=v["login_mode"], ca_pem=ca_pem(db))


def marker(db: Session, key: str) -> str:
    row = db.get(SystemSetting, key)
    return row.value if row is not None else ""


def set_marker(db: Session, key: str, value: str | None, user_id: int | None = None) -> None:
    row = db.get(SystemSetting, key)
    if value is None:
        if row is not None:
            db.delete(row)
        return
    if row is None:
        row = SystemSetting(key=key)
        db.add(row)
    row.value, row.encrypted, row.updated_by_id = value, False, user_id


# ------------------------------------------------------------------ Zertifikat der eigenen CA

def parse_ca(data: bytes) -> tuple[str, list[dict]]:
    """Nimmt PEM oder DER (.cer aus Windows) an, gibt PEM und eine Beschreibung zurück."""
    from cryptography import x509
    from cryptography.hazmat.primitives.serialization import Encoding
    if len(data) > 64 * 1024:
        raise SettingsError("Datei zu groß (max. 64 KB)")
    certs = []
    try:
        if b"-----BEGIN CERTIFICATE-----" in data:
            certs = x509.load_pem_x509_certificates(data)
        else:
            certs = [x509.load_der_x509_certificate(data)]
    except ValueError:
        raise SettingsError("Kein gültiges Zertifikat (erwartet .cer, .crt oder .pem)") from None
    if not certs or len(certs) > 10:
        raise SettingsError("Kein gültiges Zertifikat")
    pem = "".join(c.public_bytes(Encoding.PEM).decode() for c in certs)
    return pem, describe_ca(pem)


def describe_ca(pem: str) -> list[dict]:
    from cryptography import x509
    if not pem:
        return []
    try:
        certs = x509.load_pem_x509_certificates(pem.encode())
    except ValueError:
        return []
    return [{"subject": c.subject.rfc4514_string(), "until": c.not_valid_after_utc.date(),
             "ca": _is_ca(c)} for c in certs]


def _is_ca(cert) -> bool:
    from cryptography import x509
    try:
        return cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
    except x509.ExtensionNotFound:
        return False


# ------------------------------------------------------------------ Schreiben

def _daymonth(val: str) -> str | None:
    """'31.03.' / '31.3' / '03-31' -> '03-31'; '' -> ''; ungültig -> None."""
    val = val.strip().rstrip(".")
    if not val:
        return ""
    m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})", val) or None
    if m:
        d, mo = int(m.group(1)), int(m.group(2))
    else:
        m = re.fullmatch(r"(\d{2})-(\d{2})", val)
        if not m:
            return None
        mo, d = int(m.group(1)), int(m.group(2))
    try:
        date(2024, mo, d)
    except ValueError:
        return None
    return f"{mo:02d}-{d:02d}"


def display_value(f: Field, val: str) -> str:
    if f.kind == "daymonth" and re.fullmatch(r"\d{2}-\d{2}", val or ""):
        return f"{val[3:]}.{val[:2]}."
    return val


def validate(form: dict[str, str]) -> tuple[dict[str, str], list[str]]:
    """Prüft die Eingaben der Einstellungsseite. Gibt bereinigte Werte (ohne Geheimnisse) zurück."""
    errors: list[str] = []
    clean: dict[str, str] = {}
    for f in FIELDS:
        if f.kind == "secret":
            continue
        val = (form.get(f.key) or "").strip()
        if f.kind == "bool":
            val = "true" if val in ("on", "true", "1") else "false"
        elif f.kind == "int" and val:
            if not val.isdigit() or not f.min <= int(val) <= f.max:
                errors.append(f"{f.label}: Zahl zwischen {f.min} und {f.max}")
        elif f.kind == "int" and not val and f.attr == "attest_retention_months":
            errors.append(f"{f.label}: bitte angeben")
        elif f.kind == "choice" and val not in {c for c, _ in f.choices}:
            errors.append(f"{f.label}: ungültige Auswahl")
        elif f.kind == "daymonth":
            dm = _daymonth(val)
            if dm is None:
                errors.append(f"{f.label}: Datum als TT.MM. angeben, z. B. 31.03.")
            else:
                val = dm
        if len(val) > 500 or any(ord(c) < 32 for c in val):
            errors.append(f"{f.label}: ungültige Eingabe")
        clean[f.key] = val
    for k in ("ad_server", "smtp_host"):
        if clean[k] and not HOST_RE.match(clean[k]):
            errors.append(f"{BY_KEY[k].label}: nur Servername oder IP-Adresse angeben (ohne ldap:// bzw. smtp://)")
    if clean["ad_domain"] and not DOMAIN_RE.match(clean["ad_domain"]):
        errors.append("Domäne: z. B. firma.local")
    if clean["ad_base_dn"] and "=" not in clean["ad_base_dn"]:
        errors.append("Suchbasis: z. B. DC=firma,DC=local")
    if clean.get("login_mode") == "ad" and not (clean["ad_server"] and clean["ad_domain"]):
        errors.append("Windows-Anmeldung geht erst, wenn Domain-Controller und Domäne eingetragen sind")
    if clean["smtp_from"] and "@" not in clean["smtp_from"]:
        errors.append("Absender: muss eine E-Mail-Adresse enthalten")
    if len(clean["company_name"]) > 100:
        errors.append("Firmenname: höchstens 100 Zeichen")
    return clean, errors


def _reset_marks(db: Session, changed: list[str]) -> None:
    for mark, keys in RESET_MARK.items():
        if keys & set(changed):
            set_marker(db, mark, None)


def save(db: Session, clean: dict[str, str], *, user_id: int, secrets: dict[str, str | None]) -> list[str]:
    """Speichert Werte. secrets: key -> neues Geheimnis, "" = unverändert, None = löschen.
    Gibt die Liste der geänderten Schlüssel zurück (für das Protokoll, ohne Werte von Geheimnissen)."""
    rows = stored(db)
    changed = []
    for key, val in clean.items():
        row = rows.get(key)
        if row is None and val == _fallback(BY_KEY[key]):
            continue  # entspricht dem bisherigen Wert aus .env/Standard -> nichts festschreiben
        if row is not None and row.value == val and not row.encrypted:
            continue
        if row is None:
            row = SystemSetting(key=key)
            db.add(row)
        row.value, row.encrypted, row.updated_by_id = val, False, user_id
        changed.append(key)
    for key, val in secrets.items():
        if val == "":
            continue
        row = rows.get(key)
        if row is None:
            row = SystemSetting(key=key)
            db.add(row)
        row.value = "" if val is None else _encrypt(key, val)
        row.encrypted, row.updated_by_id = val is not None, user_id
        changed.append(key)
    _reset_marks(db, changed)
    return changed


def save_ca(db: Session, pem: str | None, *, user_id: int) -> None:
    set_marker(db, CA_KEY, pem or None, user_id)
    _reset_marks(db, [CA_KEY])
