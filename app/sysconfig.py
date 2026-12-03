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
    kind: str = "text"  # text | int | bool | choice | secret
    env: str | None = None  # Rückfall auf diesen .env-Wert
    default: str = ""
    choices: tuple[tuple[str, str], ...] = ()
    help: str = ""
    placeholder: str = ""


FIELDS: tuple[Field, ...] = (
    # --- Active Directory
    Field("ad_server", "Domain-Controller", "ad", placeholder="dc01.firma.local",
          help="Name oder IP-Adresse des Domain-Controllers."),
    Field("ad_port", "Port", "ad", "int", default="636"),
    Field("ad_security", "Verschlüsselung", "ad", "choice", default="ldaps",
          choices=(("ldaps", "LDAPS (Port 636, empfohlen)"), ("starttls", "StartTLS (Port 389)")),
          help="Unverschlüsseltes LDAP ist absichtlich nicht möglich - sonst gingen Passwörter im Klartext durchs Netz."),
    Field("ad_ca_file", "CA-Zertifikat (Pfad im Container)", "ad", placeholder="/ca/firma-ca.pem",
          help="Nur nötig, wenn das Zertifikat des DC von einer internen Zertifizierungsstelle stammt."),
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
    Field("smtp_host", "Mailserver", "mail", env="SMTP_HOST", placeholder="mail.firma.local",
          help="Leer = es werden keine Mails verschickt (nur im Protokoll vermerkt)."),
    Field("smtp_port", "Port", "mail", "int", env="SMTP_PORT", default="587",
          help="587 = StartTLS, 465 = SSL/TLS."),
    Field("smtp_starttls", "StartTLS verwenden", "mail", "bool", env="SMTP_STARTTLS", default="true"),
    Field("smtp_user", "Benutzer", "mail", env="SMTP_USER", placeholder="zeiterfassung@firma.de"),
    Field("smtp_password", "Passwort", "mail", "secret", env="SMTP_PASSWORD"),
    Field("smtp_from", "Absender", "mail", env="SMTP_FROM", placeholder="Zeiterfassung <zeiterfassung@firma.de>"),
    Field("smtp_ca_file", "CA-Zertifikat (Pfad im Container)", "mail", env="SMTP_CA_FILE",
          placeholder="/ca/firma-ca.pem"),
)
BY_KEY = {f.key: f for f in FIELDS}
SECTIONS = (("ad", "Active Directory"), ("login", "Anmeldung"), ("mail", "Mailserver (SMTP)"))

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


def raw_values(db: Session) -> dict[str, str]:
    """Wirksame Werte (Oberfläche > .env > Standard). Geheimnisse entschlüsselt - nur serverseitig verwenden!"""
    rows = stored(db)
    out = {}
    for f in FIELDS:
        row = rows.get(f.key)
        if row is not None and row.value != "":
            out[f.key] = _decrypt(f.key, row.value) if row.encrypted else row.value
        elif f.env and os.environ.get(f.env, "") != "":
            out[f.key] = os.environ[f.env]
        else:
            out[f.key] = f.default
    return out


def source_of(db: Session) -> dict[str, str]:
    """Woher kommt der wirksame Wert: 'ui', 'env' oder 'default' (für die Anzeige)."""
    rows = stored(db)
    out = {}
    for f in FIELDS:
        row = rows.get(f.key)
        if row is not None and row.value != "":
            out[f.key] = "ui"
        elif f.env and os.environ.get(f.env, "") != "":
            out[f.key] = "env"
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


@dataclass(frozen=True)
class SmtpConfig:
    host: str
    port: int
    starttls: bool
    user: str
    password: str
    sender: str
    ca_file: str


@dataclass(frozen=True)
class AdConfig:
    server: str
    port: int
    security: str
    ca_file: str
    domain: str
    base_dn: str
    group: str
    login_mode: str

    @property
    def configured(self) -> bool:
        return bool(self.server and self.domain and self.base_dn)

    @property
    def login_via_ad(self) -> bool:
        return self.login_mode == "ad" and self.configured


def smtp(db: Session) -> SmtpConfig:
    v = raw_values(db)
    return SmtpConfig(host=v["smtp_host"].strip(), port=_int(v["smtp_port"], 587), starttls=_bool(v["smtp_starttls"]),
                      user=v["smtp_user"], password=v["smtp_password"], sender=v["smtp_from"] or v["smtp_user"],
                      ca_file=v["smtp_ca_file"])


def base_dn_for(domain: str) -> str:
    return ",".join(f"DC={p}" for p in domain.split(".") if p)


def ad(db: Session) -> AdConfig:
    v = raw_values(db)
    domain = v["ad_domain"].strip().lower()
    return AdConfig(server=v["ad_server"].strip(), port=_int(v["ad_port"], 636), security=v["ad_security"],
                    ca_file=v["ad_ca_file"].strip(), domain=domain,
                    base_dn=v["ad_base_dn"].strip() or base_dn_for(domain), group=v["ad_group"].strip(),
                    login_mode=v["login_mode"])


# ------------------------------------------------------------------ Schreiben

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
            if not val.isdigit() or not 1 <= int(val) <= 65535:
                errors.append(f"{f.label}: Port muss zwischen 1 und 65535 liegen")
        elif f.kind == "choice" and val and val not in {c for c, _ in f.choices}:
            errors.append(f"{f.label}: ungültige Auswahl")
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
    for k in ("ad_ca_file", "smtp_ca_file"):
        if clean[k] and not os.path.isfile(clean[k]):
            errors.append(f"{BY_KEY[k].label}: Datei {clean[k]} gibt es im Container nicht")
    if clean.get("login_mode") == "ad" and not (clean["ad_server"] and clean["ad_domain"]):
        errors.append("Windows-Anmeldung geht erst, wenn Domain-Controller und Domäne eingetragen sind")
    if clean["smtp_from"] and "@" not in clean["smtp_from"]:
        errors.append("Absender: muss eine E-Mail-Adresse enthalten")
    return clean, errors


def save(db: Session, clean: dict[str, str], *, user_id: int, secrets: dict[str, str | None]) -> list[str]:
    """Speichert Werte. secrets: key -> neues Geheimnis, "" = unverändert, None = löschen.
    Gibt die Liste der geänderten Schlüssel zurück (für das Protokoll, ohne Werte von Geheimnissen)."""
    rows = stored(db)
    changed = []
    for key, val in clean.items():
        row = rows.get(key)
        old = row.value if row is not None else ""
        if val != old:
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
    return changed
