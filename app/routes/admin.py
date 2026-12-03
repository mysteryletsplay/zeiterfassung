from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from app.audit import verify_chain, write_audit
from app.mfa import credentials_of
from app.models import ROLES, AuditLog, Department, User, WebAuthnCredential, WorkSchedule
from app.security import destroy_all_sessions, generate_initial_password, hash_password
from app.services import balance, local_today
from app.timecalc import fmt_minutes
from app.web import WEEKDAYS, Ctx, Forbidden, admin, admin_csrf, client_ip, render

router = APIRouter(prefix="/admin")

DAY_KEYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
ROLE_LABELS = {"employee": "Mitarbeiter", "manager": "Vorgesetzter", "hr": "Personal", "admin": "Administrator"}
USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,63}$")
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{2,}$")
HM_RE = re.compile(r"^([+-])?(\d{1,4})(?::([0-5]\d))?$")


def parse_hm(value: str, *, signed: bool = False) -> int:
    """'8:00' / '8' / '7,5' / '-1:15' -> Minuten."""
    v = (value or "").strip().replace(" ", "")
    if v == "":
        return 0
    if "," in v or "." in v:
        try:
            dec = Decimal(v.replace(",", "."))
        except InvalidOperation:
            raise ValueError(value)
        if dec < 0 and not signed:
            raise ValueError(value)
        return int((dec * 60).to_integral_value())
    m = HM_RE.match(v)
    if not m or (m.group(1) and not signed):
        raise ValueError(value)
    minutes = int(m.group(2)) * 60 + int(m.group(3) or 0)
    return -minutes if m.group(1) == "-" else minutes


def _date(value: str, label: str, errors: list[str], required=True) -> date | None:
    v = (value or "").strip()
    if not v:
        if required:
            errors.append(f"{label} fehlt")
        return None
    try:
        return date.fromisoformat(v)
    except ValueError:
        errors.append(f"{label}: ungültiges Datum")
        return None


def _decimal(value: str, label: str, errors: list[str]) -> Decimal:
    try:
        d = Decimal((value or "0").strip().replace(",", "."))
        if d < 0 or d > 365 or d.as_tuple().exponent < -1:
            raise InvalidOperation
        return d
    except InvalidOperation:
        errors.append(f"{label}: ungültige Zahl (z. B. 30 oder 2,5)")
        return Decimal("0")


def _schedule_from_form(form, errors: list[str]) -> dict[str, int]:
    out = {}
    for i, key in enumerate(DAY_KEYS):
        try:
            mins = parse_hm(str(form.get(f"s_{key}", "0")))
            if not 0 <= mins <= 12 * 60:
                raise ValueError
            out[key] = mins
        except ValueError:
            errors.append(f"Sollzeit {WEEKDAYS[i]}: Format H:MM (z. B. 8:00)")
            out[key] = 0
    return out


def _departments(db):
    return list(db.scalars(select(Department).order_by(Department.name)))


def _all_users(db):
    return list(db.scalars(select(User).order_by(User.last_name, User.first_name)))


def _form_context(ctx: Ctx, **kw):
    return dict(roles=ROLE_LABELS, departments=_departments(ctx.db), candidates=_all_users(ctx.db),
                day_keys=DAY_KEYS, **kw)


@router.get("/mitarbeiter")
def users_list(request: Request, ctx: Ctx = Depends(admin)):
    today = local_today()
    with_key = set(ctx.db.scalars(select(WebAuthnCredential.user_id).distinct()))
    rows = []
    for u in _all_users(ctx.db):
        rows.append({"user": u, "balance": balance(ctx.db, u, today).minutes if u.is_active else None,
                     "has_key": u.id in with_key})
    return render(request, "admin/users.html", ctx, rows=rows, roles=ROLE_LABELS, now=local_today())


@router.get("/mitarbeiter/neu")
def user_new_form(request: Request, ctx: Ctx = Depends(admin)):
    today = local_today()
    defaults = {"entry_date": today.isoformat(), "balance_start_date": today.isoformat(),
                "vacation_days_per_year": "30", "opening_vacation_days": "0", "opening_balance": "0:00",
                "role": "employee", "s_mon": "8:00", "s_tue": "8:00", "s_wed": "8:00", "s_thu": "8:00",
                "s_fri": "8:00", "s_sat": "0:00", "s_sun": "0:00"}
    return render(request, "admin/user_form.html", ctx, **_form_context(ctx, user=None, v=defaults,
                                                                         approver_ids=set()))


def _apply_user_form(ctx: Ctx, user: User | None, form) -> tuple[User | None, list[str], dict]:
    errors: list[str] = []
    v = {k: str(form.get(k, "")).strip() for k in (
        "first_name", "last_name", "email", "username", "personnel_no", "ad_upn", "role", "department",
        "entry_date", "exit_date", "vacation_days_per_year", "balance_start_date", "opening_balance",
        "opening_vacation_days", "s_mon", "s_tue", "s_wed", "s_thu", "s_fri", "s_sat", "s_sun")}
    v["is_active"] = form.get("is_active") == "on" if user else True
    for k, label in (("first_name", "Vorname"), ("last_name", "Nachname"), ("personnel_no", "Personalnummer")):
        if not v[k] or len(v[k]) > 100:
            errors.append(f"{label} fehlt oder ist zu lang")
    email = v["email"].lower()
    if not EMAIL_RE.match(email):
        errors.append("E-Mail ungültig")
    username = v["username"].lower()
    if not USERNAME_RE.match(username):
        errors.append("Benutzername: 2–64 Zeichen, nur a–z, 0–9, Punkt, Minus, Unterstrich")
    ad_upn = v["ad_upn"].lower() or None
    if ad_upn and (len(ad_upn) > 254 or not EMAIL_RE.match(ad_upn)):
        errors.append("AD-Anmeldename: Format benutzer@firma.local")
    if v["role"] not in ROLES:
        errors.append("Rolle ungültig")
    entry = _date(v["entry_date"], "Eintrittsdatum", errors)
    exit_ = _date(v["exit_date"], "Austrittsdatum", errors, required=False)
    start = _date(v["balance_start_date"], "Saldo-Startdatum", errors)
    vac = _decimal(v["vacation_days_per_year"], "Urlaubstage/Jahr", errors)
    vac_open = _decimal(v["opening_vacation_days"], "Resturlaub Start", errors)
    try:
        opening = parse_hm(v["opening_balance"], signed=True)
    except ValueError:
        errors.append("Start-Saldo: Format z. B. 12:30 oder -3:15")
        opening = 0
    sched = _schedule_from_form(form, errors) if user is None else None

    approver_ids = set()
    for raw in form.getlist("approvers"):
        try:
            approver_ids.add(int(raw))
        except ValueError:
            errors.append("Vorgesetzter ungültig")
    if user is not None and user.id in approver_ids:
        errors.append("Ein Mitarbeiter kann nicht sein eigener Vorgesetzter sein")
    approvers = list(ctx.db.scalars(select(User).where(User.id.in_(approver_ids)))) if approver_ids else []
    if len(approvers) != len(approver_ids):
        errors.append("Vorgesetzter nicht gefunden")
    v["approver_ids"] = approver_ids
    if errors:
        return None, errors, v

    dept = None
    if v["department"]:
        dept = ctx.db.scalar(select(Department).where(func.lower(Department.name) == v["department"].lower()))
        if dept is None:
            dept = Department(name=v["department"][:120])
            ctx.db.add(dept)

    creating = user is None
    if creating:
        user = User(must_change_password=True)
        ctx.db.add(user)
    user.first_name, user.last_name = v["first_name"], v["last_name"]
    user.email, user.username, user.personnel_no = email, username, v["personnel_no"]
    user.ad_upn = ad_upn
    user.role, user.department = v["role"], dept
    user.entry_date, user.exit_date = entry, exit_
    user.vacation_days_per_year, user.opening_vacation_days = vac, vac_open
    user.balance_start_date, user.opening_balance_minutes = start, opening
    user.is_active = v["is_active"]
    user.approvers = approvers
    if sched is not None:
        user.schedules = [WorkSchedule(valid_from=entry, **sched)]
    return user, [], v


@router.post("/mitarbeiter/neu")
async def user_create(request: Request, ctx: Ctx = Depends(admin_csrf)):
    form = await request.form()
    user, errors, v = _apply_user_form(ctx, None, form)
    if not errors:
        initial = generate_initial_password()
        user.password_hash = hash_password(initial)
        try:
            ctx.db.flush()
        except IntegrityError:
            ctx.db.rollback()
            errors = ["Benutzername, E-Mail, Personalnummer oder AD-Anmeldename ist schon vergeben"]
    if errors:
        return render(request, "admin/user_form.html", ctx, status_code=400, errors=errors,
                      **_form_context(ctx, user=None, v=v, approver_ids=v.get("approver_ids", set())))
    write_audit(ctx.db, "user_create", actor_id=ctx.user.id, entity_type="user", entity_id=user.id,
                ip=client_ip(request), details=_user_snapshot(user))
    ctx.db.commit()
    return render(request, "admin/password_shown.html", ctx, target=user, password=initial, created=True)


def _user_snapshot(u: User) -> dict:
    return {
        "name": u.full_name, "username": u.username, "email": u.email, "personnel_no": u.personnel_no,
        "ad_upn": u.ad_upn,
        "role": u.role, "department": u.department.name if u.department else None,
        "entry_date": u.entry_date, "exit_date": u.exit_date, "active": u.is_active,
        "vacation_days_per_year": u.vacation_days_per_year, "balance_start_date": u.balance_start_date,
        "opening_balance": fmt_minutes(u.opening_balance_minutes),
        "opening_vacation_days": u.opening_vacation_days,
        "approvers": sorted(a.id for a in u.approvers),
    }


def _load_target(ctx: Ctx, user_id: int) -> User:
    u = ctx.db.get(User, user_id)
    if u is None:
        raise Forbidden()
    return u


@router.get("/mitarbeiter/{user_id}")
def user_edit_form(request: Request, user_id: int, ctx: Ctx = Depends(admin)):
    u = _load_target(ctx, user_id)
    v = {
        "first_name": u.first_name, "last_name": u.last_name, "email": u.email, "username": u.username, "ad_upn": u.ad_upn or "",
        "personnel_no": u.personnel_no, "role": u.role,
        "department": u.department.name if u.department else "",
        "entry_date": u.entry_date.isoformat(), "exit_date": u.exit_date.isoformat() if u.exit_date else "",
        "vacation_days_per_year": str(u.vacation_days_per_year).replace(".", ","),
        "balance_start_date": u.balance_start_date.isoformat(),
        "opening_balance": fmt_minutes(u.opening_balance_minutes),
        "opening_vacation_days": str(u.opening_vacation_days).replace(".", ","),
        "is_active": u.is_active,
    }
    return render(request, "admin/user_form.html", ctx, keys=credentials_of(ctx.db, u.id),
                  **_form_context(ctx, user=u, v=v, approver_ids={a.id for a in u.approvers}))


@router.post("/mitarbeiter/{user_id}")
async def user_update(request: Request, user_id: int, ctx: Ctx = Depends(admin_csrf)):
    u = _load_target(ctx, user_id)
    before = _user_snapshot(u)
    form = await request.form()
    if u.id == ctx.user.id and (form.get("role") != "admin" or form.get("is_active") != "on"):
        errors, v = ["Du kannst dir nicht selbst die Admin-Rechte entziehen oder dich deaktivieren"], None
    else:
        _, errors, v = _apply_user_form(ctx, u, form)
    if not errors:
        try:
            ctx.db.flush()
        except IntegrityError:
            ctx.db.rollback()
            errors = ["Benutzername, E-Mail, Personalnummer oder AD-Anmeldename ist schon vergeben"]
    if errors:
        ctx.db.rollback()
        u = _load_target(ctx, user_id)
        v = v or {k: str(form.get(k, "")) for k in form.keys()}
        return render(request, "admin/user_form.html", ctx, status_code=400, errors=errors,
                      **_form_context(ctx, user=u, v=v, approver_ids=v.get("approver_ids", set())))
    after = _user_snapshot(u)
    changes = {k: {"vorher": before[k], "nachher": after[k]} for k in after if before[k] != after[k]}
    if not u.is_active:
        destroy_all_sessions(ctx.db, u.id)
    write_audit(ctx.db, "user_update", actor_id=ctx.user.id, entity_type="user", entity_id=u.id,
                ip=client_ip(request), details=changes)
    ctx.db.commit()
    return RedirectResponse(f"/admin/mitarbeiter/{u.id}?ok=saved", status_code=303)


@router.post("/mitarbeiter/{user_id}/arbeitszeit")
async def schedule_add(request: Request, user_id: int, ctx: Ctx = Depends(admin_csrf)):
    u = _load_target(ctx, user_id)
    form = await request.form()
    errors: list[str] = []
    valid_from = _date(str(form.get("valid_from", "")), "Gültig ab", errors)
    sched = _schedule_from_form(form, errors)
    if valid_from and any(s.valid_from == valid_from for s in u.schedules):
        errors.append("Für dieses Datum gibt es schon ein Arbeitszeitmodell")
    if errors:
        return render(request, "error.html", ctx, status_code=400, title="Arbeitszeitmodell nicht gespeichert",
                      message="; ".join(errors), back=f"/admin/mitarbeiter/{u.id}")
    u.schedules.append(WorkSchedule(valid_from=valid_from, **sched))
    write_audit(ctx.db, "schedule_add", actor_id=ctx.user.id, entity_type="user", entity_id=u.id,
                ip=client_ip(request), details={"valid_from": valid_from, **sched})
    ctx.db.commit()
    return RedirectResponse(f"/admin/mitarbeiter/{u.id}?ok=saved", status_code=303)


@router.post("/mitarbeiter/{user_id}/passwort-reset")
def password_reset(request: Request, user_id: int, ctx: Ctx = Depends(admin_csrf)):
    u = _load_target(ctx, user_id)
    initial = generate_initial_password()
    u.password_hash = hash_password(initial)
    u.must_change_password = True
    u.failed_logins, u.locked_until = 0, None
    destroy_all_sessions(ctx.db, u.id)
    write_audit(ctx.db, "password_reset", actor_id=ctx.user.id, entity_type="user", entity_id=u.id,
                ip=client_ip(request))
    ctx.db.commit()
    return render(request, "admin/password_shown.html", ctx, target=u, password=initial, created=False)


@router.post("/mitarbeiter/{user_id}/fido-reset")
def fido_reset(request: Request, user_id: int, ctx: Ctx = Depends(admin_csrf)):
    """Schlüssel verloren/defekt: Schlüssel sperren und Einmal-Passwort vergeben.

    Das neue Passwort verhindert, dass jemand mit einem erbeuteten alten Passwort
    in der Zwischenzeit einen eigenen Schlüssel registriert."""
    u = _load_target(ctx, user_id)
    if u.id == ctx.user.id:
        raise Forbidden()  # eigener Schlüssel: anderer Admin oder CLI
    n = ctx.db.execute(delete(WebAuthnCredential).where(WebAuthnCredential.user_id == u.id)).rowcount
    initial = generate_initial_password()
    u.password_hash = hash_password(initial)
    u.must_change_password = True
    u.failed_logins, u.locked_until = 0, None
    destroy_all_sessions(ctx.db, u.id)
    write_audit(ctx.db, "webauthn_reset", actor_id=ctx.user.id, entity_type="user", entity_id=u.id,
                ip=client_ip(request), details={"removed": n, "password_reset": True})
    ctx.db.commit()
    return render(request, "admin/password_shown.html", ctx, target=u, password=initial, created=False,
                  key_reset=True)


@router.post("/mitarbeiter/{user_id}/entsperren")
def unlock(request: Request, user_id: int, ctx: Ctx = Depends(admin_csrf)):
    u = _load_target(ctx, user_id)
    u.failed_logins, u.locked_until = 0, None
    write_audit(ctx.db, "account_unlock", actor_id=ctx.user.id, entity_type="user", entity_id=u.id,
                ip=client_ip(request))
    ctx.db.commit()
    return RedirectResponse(f"/admin/mitarbeiter/{u.id}?ok=unlocked", status_code=303)


@router.get("/protokoll")
def audit_view(request: Request, ctx: Ctx = Depends(admin)):
    entries = list(ctx.db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(300)))
    names = {u.id: u.full_name for u in _all_users(ctx.db)}
    ok, count, bad_id = verify_chain(ctx.db)
    return render(request, "admin/audit.html", ctx, entries=entries, names=names,
                  chain_ok=ok, chain_count=count, chain_bad=bad_id)
