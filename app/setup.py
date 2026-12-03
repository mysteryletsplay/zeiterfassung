"""Ersteinrichtung und Einrichtungs-Assistent.

Ersteinrichtung: Solange es keinen Benutzer gibt, kann unter /einrichtung der erste Administrator angelegt
werden - aber nur mit dem Einrichtungscode. Den Code zeigt install.sh an (bzw. `docker compose logs app`
oder `python -m app.cli setup-code`). Gespeichert wird nur sein SHA-256-Hash; nach dem Anlegen des ersten
Admins wird er gelöscht und /einrichtung ist geschlossen.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import exists, func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app import sysconfig
from app.config import settings
from app.models import AuditLog, Holiday, SystemSetting, User, user_approvers

log = logging.getLogger("zeiterfassung.setup")
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_VALID_DAYS = 7


def needs_setup(db: Session) -> bool:
    return not db.scalar(select(exists().where(User.id.is_not(None))))


def _hash(code: str) -> str:
    return hashlib.sha256(code.strip().upper().replace(" ", "").replace("-", "").encode()).hexdigest()


def _new_code() -> str:
    raw = "".join(secrets.choice(CODE_ALPHABET) for _ in range(16))
    return "-".join(raw[i:i + 4] for i in range(0, 16, 4))


def new_code(db: Session) -> str:
    """Erzeugt (bzw. ersetzt) den Einrichtungscode."""
    code = _new_code()
    sysconfig.set_marker(db, sysconfig.SETUP_TOKEN, f"{_hash(code)}|{datetime.now(timezone.utc).isoformat()}")
    return code


def ensure_code_on_startup(db: Session) -> str | None:
    """Beim Start: gibt es noch keinen Benutzer und keinen Code, einen erzeugen. Nur der Prozess, der ihn
    tatsächlich angelegt hat, bekommt ihn zurück (mehrere Worker starten gleichzeitig)."""
    if not needs_setup(db):
        return None
    code = _new_code()
    value = f"{_hash(code)}|{datetime.now(timezone.utc).isoformat()}"
    created = db.scalar(insert(SystemSetting).values(key=sysconfig.SETUP_TOKEN, value=value, encrypted=False)
                        .on_conflict_do_nothing(index_elements=["key"]).returning(SystemSetting.key))
    db.commit()
    return code if created else None


def check_code(db: Session, code: str) -> bool:
    stored = sysconfig.marker(db, sysconfig.SETUP_TOKEN)
    if not stored or "|" not in stored or not code:
        hmac.compare_digest(_hash("x"), _hash(code or "y"))  # gleiche Laufzeit
        return False
    digest, created = stored.split("|", 1)
    try:
        if datetime.fromisoformat(created) < datetime.now(timezone.utc) - timedelta(days=CODE_VALID_DAYS):
            return False
    except ValueError:
        return False
    return hmac.compare_digest(digest, _hash(code))


def lock(db: Session) -> None:
    """Verhindert, dass zwei gleichzeitige Anfragen beide einen "ersten" Admin anlegen."""
    db.execute(text("SELECT pg_advisory_xact_lock(424242)"))


# ------------------------------------------------------------------ Assistent

@dataclass
class Step:
    key: str
    title: str
    text: str
    done: bool
    link: str
    link_label: str
    optional: bool = False
    warn: str = ""


def checklist(db: Session, me: User) -> list[Step]:
    from app.mfa import has_credentials
    year = date.today().year
    company = sysconfig.company_name(db)
    ad_cfg = sysconfig.ad(db)
    users = db.scalar(select(func.count()).select_from(User).where(User.is_active.is_(True)))
    hr = db.scalar(select(func.count()).select_from(User).where(User.role == "hr", User.is_active.is_(True)))
    with_approver = db.scalar(select(func.count(func.distinct(user_approvers.c.user_id))))
    local_admins = db.scalar(select(func.count()).select_from(User).where(
        User.role == "admin", User.is_active.is_(True), User.ad_upn.is_(None)))
    free_days = db.scalar(select(func.count()).select_from(Holiday).where(func.extract("year", Holiday.day) == year))
    excel = db.scalar(select(exists().where(AuditLog.action == "excel_import")))
    backup = sysconfig.marker(db, sysconfig.MARK_BACKUP)
    backup_warn, backup_label = "", "noch keins"
    if backup:
        try:
            ts = datetime.fromisoformat(backup)
            backup_label = ts.astimezone(settings.timezone).strftime("%d.%m.%Y %H:%M")
            if ts < datetime.now(timezone.utc) - timedelta(days=2):
                backup_warn = "Das letzte Backup ist älter als 2 Tage – bitte auf dem Server prüfen."
        except ValueError:
            pass
    return [
        Step("admin", "Administrator mit Sicherheitsschlüssel",
             "Dein Konto ist angelegt. Jetzt deinen YubiKey registrieren – für Administratoren Pflicht.",
             has_credentials(db, me.id), "/sicherheit", "Sicherheitsschlüssel"),
        Step("general", "Firmenname und Regeln",
             "Firmenname eintragen und Regeln prüfen: Pausenabzug, halbe Tage, Verfall von Resturlaub "
             "und Überstunden, Aufbewahrung von Attesten.",
             company not in ("Zeiterfassung", "Musterfirma GmbH", ""), "/admin/einstellungen#general",
             "Einstellungen → Allgemein"),
        Step("mail", "Mailserver",
             "Mailserver eintragen, speichern und eine Testmail schicken. Ohne Mailserver läuft alles, nur ohne "
             "Benachrichtigungen.",
             bool(sysconfig.marker(db, sysconfig.MARK_SMTP_OK)), "/admin/einstellungen#mail",
             "Einstellungen → Mailserver"),
        Step("ad", "Active Directory verbinden",
             "Domain-Controller, Domäne und AD-Gruppe eintragen, speichern, „AD-Verbindung testen“. Meldet der Test ein "
             "Zertifikatsproblem: Stammzertifikat der Firma hochladen. Meldet er „keine Antwort“: Firewall vom Server "
             "zum DC auf Port 636 öffnen.",
             bool(sysconfig.marker(db, sysconfig.MARK_AD_OK)), "/admin/einstellungen#ad",
             "Einstellungen → Active Directory", optional=True),
        Step("users", "Mitarbeiter anlegen",
             "Am schnellsten aus dem AD übernehmen (einmalig, mit Vorschau). Sonst von Hand anlegen.",
             users > 1, "/admin/ad-import" if ad_cfg.configured else "/admin/mitarbeiter/neu",
             "Aus AD übernehmen" if ad_cfg.configured else "Neuer Mitarbeiter"),
        Step("roles", "Personalabteilung und Vorgesetzte",
             "Mindestens eine Person mit der Rolle „Personal“ und für die Mitarbeiter Vorgesetzte (Genehmiger) festlegen.",
             bool(hr and with_approver), "/admin/mitarbeiter", "Mitarbeiter"),
        Step("excel", "Startwerte aus der bisherigen Excel",
             "Saldo und Resturlaub zum Stichtag je Mitarbeiter aus der Zeitsaldo-Datei übernehmen.",
             bool(excel), "/admin/import", "Excel-Import", optional=True),
        Step("free", f"Freie Tage {year}",
             "Tage, die die Firma freiwillig freigibt – z. B. 24.12. und 31.12. als halbe Tage.",
             bool(free_days), f"/admin/freie-tage?jahr={year}", "Freie Tage", optional=True),
        Step("login", "Anmeldung mit Windows-Passwort",
             "Empfohlen, sobald das AD verbunden ist: ein Passwort weniger, gesperrte AD-Konten kommen sofort nicht mehr rein.",
             ad_cfg.login_via_ad, "/admin/einstellungen#login", "Einstellungen → Anmeldung", optional=True,
             warn="" if local_admins else "Es gibt keinen Administrator ohne AD-Verknüpfung (Notfallzugang)."),
        Step("backup", "Tägliches Backup",
             "Richtet install.sh automatisch ein (täglich 2:15 Uhr, verschlüsselt). Hier steht, wann es zuletzt lief.",
             bool(backup) and not backup_warn, "/admin/einrichtung", f"Letztes Backup: {backup_label}",
             warn=backup_warn),
    ]


def progress(db: Session, me: User) -> tuple[int, int]:
    steps = [s for s in checklist(db, me) if not s.optional]
    return sum(1 for s in steps if s.done), len(steps)
