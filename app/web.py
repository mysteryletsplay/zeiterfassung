"""Gemeinsame Web-Bausteine: Templates, Login-Abhängigkeiten, CSRF, Hilfsfunktionen."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path

from fastapi import Depends, Request
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.mfa import has_credentials, requires_2fa
from app.models import AuthSession, User
from app.security import COOKIE_NAME, csrf_valid, load_session
from app.timecalc import fmt_minutes

BASE_DIR = Path(__file__).parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

WEEKDAYS = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
MONTHS = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August",
          "September", "Oktober", "November", "Dezember"]


def _hm(minutes) -> str:
    return fmt_minutes(minutes or 0)


def _hm_signed(minutes) -> str:
    return fmt_minutes(minutes or 0, signed=True)


def _clock(dt) -> str:
    return dt.astimezone(settings.timezone).strftime("%H:%M") if dt else ""


def _date_de(d: date) -> str:
    return f"{WEEKDAYS[d.weekday()]}, {d.day:02d}.{d.month:02d}.{d.year}"


def _days(x) -> str:
    return f"{float(x or 0):g}".replace(".", ",")


templates.env.filters.update(hm=_hm, hm_signed=_hm_signed, clock=_clock, date_de=_date_de, days=_days)
templates.env.globals.update(company_name=settings.company_name, MONTHS=MONTHS, WEEKDAYS=WEEKDAYS,
                             tz=settings.timezone)


class LoginRequired(Exception):
    pass


class PasswordChangeRequired(Exception):
    pass


class MfaSetupRequired(Exception):
    pass


class Forbidden(Exception):
    pass


class CsrfFailed(Exception):
    pass


@dataclass
class Ctx:
    user: User
    session: AuthSession
    db: Session

    @property
    def csrf(self) -> str:
        return self.session.csrf_token


def client_ip(request: Request) -> str | None:
    # Hinter Caddy: uvicorn --proxy-headers --forwarded-allow-ips setzt request.client korrekt
    return request.client.host if request.client else None


def _load(request: Request, db: Session, *, pending: bool = False) -> Ctx:
    """pending=False: nur vollwertige Sitzungen; pending=True: nur Sitzungen, die auf den Schlüssel warten."""
    sess = load_session(db, request.cookies.get(COOKIE_NAME))
    if sess is None or sess.mfa_pending != pending:
        raise LoginRequired()
    user = db.get(User, sess.user_id)
    if user is None or not user.is_active:
        raise LoginRequired()
    request.state.user = user
    return Ctx(user=user, session=sess, db=db)


def current(request: Request, db: Session = Depends(get_db)) -> Ctx:
    ctx = _load(request, db)
    if ctx.user.must_change_password:
        raise PasswordChangeRequired()
    if requires_2fa(ctx.user) and not has_credentials(db, ctx.user.id):
        raise MfaSetupRequired()
    return ctx


def current_allow_pw_change(request: Request, db: Session = Depends(get_db)) -> Ctx:
    return _load(request, db)


def current_allow_mfa_setup(request: Request, db: Session = Depends(get_db)) -> Ctx:
    ctx = _load(request, db)
    if ctx.user.must_change_password:
        raise PasswordChangeRequired()
    return ctx


def pending_mfa(request: Request, db: Session = Depends(get_db)) -> Ctx:
    return _load(request, db, pending=True)


def admin(ctx: Ctx = Depends(current)) -> Ctx:
    if not ctx.user.is_admin:
        raise Forbidden()
    return ctx


def staff(ctx: Ctx = Depends(current)) -> Ctx:
    """Administratoren und Personal."""
    if not ctx.user.sees_all:
        raise Forbidden()
    return ctx


async def check_csrf(request: Request, ctx: Ctx) -> None:
    form = await request.form()
    if not csrf_valid(ctx.session, form.get("csrf_token")):
        raise CsrfFailed()


def check_csrf_header(request: Request, ctx: Ctx) -> None:
    """Für JSON-Anfragen (FIDO2): Token im Header X-CSRF-Token."""
    if not csrf_valid(ctx.session, request.headers.get("x-csrf-token")):
        raise CsrfFailed()
    if not request.headers.get("content-type", "").startswith("application/json"):
        raise CsrfFailed()


async def csrf_protected(request: Request, ctx: Ctx = Depends(current)) -> Ctx:
    await check_csrf(request, ctx)
    return ctx


async def csrf_protected_pw(request: Request, ctx: Ctx = Depends(current_allow_pw_change)) -> Ctx:
    await check_csrf(request, ctx)
    return ctx


async def csrf_protected_setup(request: Request, ctx: Ctx = Depends(current_allow_mfa_setup)) -> Ctx:
    await check_csrf(request, ctx)
    return ctx


async def staff_csrf(request: Request, ctx: Ctx = Depends(staff)) -> Ctx:
    await check_csrf(request, ctx)
    return ctx


async def admin_csrf(request: Request, ctx: Ctx = Depends(admin)) -> Ctx:
    await check_csrf(request, ctx)
    return ctx


def render(request: Request, name: str, ctx: Ctx | None = None, status_code: int = 200, **kw):
    data = {"request": request, "me": ctx.user if ctx else None, "csrf": ctx.csrf if ctx else None}
    db = ctx.db if ctx else kw.pop("db", None)
    if db is not None:
        from app import sysconfig
        data["company_name"] = sysconfig.company_name(db)
    if ctx and ctx.user.role != "employee":
        from app import absences, corrections
        data["pending_count"] = (len(absences.pending_for(ctx.db, ctx.user))
                                 + len(corrections.pending_for(ctx.db, ctx.user)))
    flash = request.query_params.get("ok")
    if flash in FLASH_MESSAGES:
        data["flash"] = FLASH_MESSAGES[flash]
    data.update(kw)
    return templates.TemplateResponse(request, name, data, status_code=status_code)


# Feste Meldungen über ?ok=<key> (keine frei übergebbaren Texte -> kein Content-Spoofing)
FLASH_MESSAGES = {
    "stamped": "Gestempelt.",
    "saved": "Gespeichert.",
    "pw": "Passwort geändert.",
    "corr": "Korrektur gespeichert.",
    "void": "Stempel storniert.",
    "unlocked": "Konto entsperrt.",
    "key_added": "Sicherheitsschlüssel registriert.",
    "requested": "Antrag gestellt. Deine Vorgesetzten wurden per E-Mail informiert.",
    "sick": "Krankmeldung gespeichert. Vorgesetzte und Personal wurden informiert. Gute Besserung!",
    "recorded": "Abwesenheit eingetragen.",
    "attest": "Attest hochgeladen.",
    "cancelled": "Abwesenheit storniert.",
    "approved": "Antrag genehmigt.",
    "rejected": "Antrag abgelehnt.",
    "corr_requested": "Korrekturantrag gestellt. Deine Vorgesetzten wurden informiert.",
    "imported": "Excel-Daten übernommen.",
}
