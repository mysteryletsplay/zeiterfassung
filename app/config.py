"""Zentrale Konfiguration. Alle Werte kommen aus Umgebungsvariablen (.env)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from zoneinfo import ZoneInfo


def _bool(name: str, default: bool) -> bool:
    val = os.environ.get(name)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "ja", "on"}


def _int(name: str, default: int) -> int:
    val = os.environ.get(name)
    return int(val) if val not in (None, "") else default


@dataclass(frozen=True)
class Settings:
    database_url: str
    timezone: ZoneInfo
    # Cookies nur über HTTPS senden. Im Betrieb IMMER true (Caddy terminiert TLS).
    cookie_secure: bool
    # Sitzung endet nach so vielen Minuten Inaktivität bzw. spätestens nach max_hours.
    session_idle_minutes: int
    session_max_hours: int
    # Konto-Sperre nach Fehlversuchen
    login_max_failures: int
    login_lock_minutes: int
    # Erlaubter Origin für POST-Anfragen (z. B. https://zeit.firma.local). Leer = Host-Header.
    public_origin: str
    password_min_length: int
    # Bundesland für Feiertage (aktuell implementiert: BW)
    default_state: str
    # Gesetzliche Pause automatisch abziehen, wenn zu wenig gestempelt wurde
    auto_break_deduction: bool
    company_name: str
    # FIDO2/WebAuthn: Domain des Servers (z. B. zeit.firma.local). Leer = aus PUBLIC_ORIGIN.
    webauthn_rp_id: str
    # Rollen, für die ein Sicherheitsschlüssel Pflicht ist
    require_2fa_roles: tuple[str, ...]
    # E-Mail (leer = kein Versand, Mails werden nur protokolliert)
    smtp_host: str
    smtp_port: int
    smtp_starttls: bool
    smtp_user: str
    smtp_password: str
    smtp_from: str
    smtp_ca_file: str
    # Urlaub
    allow_half_days: bool
    # Resturlaub aus dem Vorjahr verfällt nach diesem Tag (MM-TT); leer = verfällt nicht
    vacation_carryover_until: str
    # Überstunden verfallen am Jahresende (nur Plusstunden)
    overtime_expires_year_end: bool
    # Atteste: Schlüssel (32 Byte, base64) und Aufbewahrung in Monaten nach Ende der Krankmeldung
    attest_key: str
    attest_retention_months: int
    attest_max_bytes: int


def load_settings() -> Settings:
    return Settings(
        database_url=os.environ.get(
            "DATABASE_URL", "postgresql+psycopg://zeit:devpass@localhost:5432/zeit"
        ),
        timezone=ZoneInfo(os.environ.get("APP_TIMEZONE", "Europe/Berlin")),
        cookie_secure=_bool("COOKIE_SECURE", True),
        session_idle_minutes=_int("SESSION_IDLE_MINUTES", 60),
        session_max_hours=_int("SESSION_MAX_HOURS", 12),
        login_max_failures=_int("LOGIN_MAX_FAILURES", 5),
        login_lock_minutes=_int("LOGIN_LOCK_MINUTES", 15),
        public_origin=os.environ.get("PUBLIC_ORIGIN", "").rstrip("/"),
        password_min_length=_int("PASSWORD_MIN_LENGTH", 12),
        default_state=os.environ.get("DEFAULT_STATE", "BW"),
        auto_break_deduction=_bool("AUTO_BREAK_DEDUCTION", True),
        company_name=os.environ.get("COMPANY_NAME", "Zeiterfassung"),
        webauthn_rp_id=os.environ.get("WEBAUTHN_RP_ID", ""),
        require_2fa_roles=tuple(
            r.strip() for r in os.environ.get("REQUIRE_2FA_ROLES", "admin,manager,hr,employee").split(",") if r.strip()
        ),
        smtp_host=os.environ.get("SMTP_HOST", "").strip(),
        smtp_port=_int("SMTP_PORT", 587),
        smtp_starttls=_bool("SMTP_STARTTLS", True),
        smtp_user=os.environ.get("SMTP_USER", ""),
        smtp_password=os.environ.get("SMTP_PASSWORD", ""),
        smtp_from=os.environ.get("SMTP_FROM", ""),
        smtp_ca_file=os.environ.get("SMTP_CA_FILE", ""),
        allow_half_days=_bool("ALLOW_HALF_DAYS", True),
        vacation_carryover_until=os.environ.get("VACATION_CARRYOVER_UNTIL", "03-31").strip(),
        overtime_expires_year_end=_bool("OVERTIME_EXPIRES_YEAR_END", False),
        attest_key=os.environ.get("ATTEST_KEY", "").strip(),
        attest_retention_months=_int("ATTEST_RETENTION_MONTHS", 12),
        attest_max_bytes=_int("ATTEST_MAX_MB", 5) * 1024 * 1024,
    )


settings = load_settings()
