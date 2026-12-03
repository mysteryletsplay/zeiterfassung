"""Ersteinrichtung im Browser (erster Administrator) und Einrichtungs-Assistent."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import setup, sysconfig
from app.audit import write_audit
from app.db import get_db
from app.models import User, WorkSchedule
from app.routes.admin import EMAIL_RE, USERNAME_RE
from app.routes.auth import _set_cookie
from app.security import create_session, hash_password, login_limiter, password_problems, utcnow
from app.services import local_today, now_utc
from app.web import Ctx, admin, admin_csrf, client_ip, render

router = APIRouter()

FIELDS = ("code", "first_name", "last_name", "email", "username", "personnel_no", "password", "password2")


@router.get("/einrichtung")
def first_admin_form(request: Request, db: Session = Depends(get_db)):
    if not setup.needs_setup(db):
        return RedirectResponse("/login", status_code=303)
    return render(request, "setup_first.html", db=db, v={"personnel_no": "1"})


@router.post("/einrichtung")
async def first_admin_create(request: Request, db: Session = Depends(get_db)):
    if not setup.needs_setup(db):
        return RedirectResponse("/login", status_code=303)
    ip = client_ip(request) or "?"
    form = await request.form()
    v = {k: str(form.get(k, ""))[:256].strip() if not k.startswith("password") else str(form.get(k, ""))[:256]
         for k in FIELDS}
    shown = {k: val for k, val in v.items() if k not in ("code", "password", "password2")}
    if not login_limiter.allow(ip):
        return render(request, "setup_first.html", db=db, v=shown, status_code=429,
                      errors=["Zu viele Versuche. Bitte einige Minuten warten."])
    errors = []
    if not setup.check_code(db, v["code"]):
        errors.append("Einrichtungscode falsch oder abgelaufen (neuen Code auf dem Server erzeugen: "
                      "docker compose exec app python -m app.cli setup-code)")
        write_audit(db, "setup_code_failed", actor_id=None, entity_type="settings", ip=ip)
        db.commit()
        return render(request, "setup_first.html", db=db, v=shown, errors=errors, status_code=400)
    for k, label in (("first_name", "Vorname"), ("last_name", "Nachname"), ("personnel_no", "Personalnummer")):
        if not v[k] or len(v[k]) > (32 if k == "personnel_no" else 100):
            errors.append(f"{label} fehlt oder ist zu lang")
    email, username = v["email"].lower(), v["username"].lower()
    if not EMAIL_RE.match(email):
        errors.append("E-Mail ungültig")
    if not USERNAME_RE.match(username):
        errors.append("Benutzername: 2–64 Zeichen, nur a–z, 0–9, Punkt, Minus, Unterstrich")
    if v["password"] != v["password2"]:
        errors.append("Die Passwörter stimmen nicht überein")
    probe = User(username=username, first_name=v["first_name"], last_name=v["last_name"])
    errors += password_problems(v["password"], probe)
    if errors:
        return render(request, "setup_first.html", db=db, v=shown, errors=errors, status_code=400)

    setup.lock(db)
    if not setup.needs_setup(db):  # jemand war schneller
        return RedirectResponse("/login", status_code=303)
    today = local_today()
    u = User(username=username, email=email, first_name=v["first_name"], last_name=v["last_name"],
             personnel_no=v["personnel_no"], role="admin", entry_date=today, balance_start_date=today,
             password_hash=hash_password(v["password"]), must_change_password=False,
             password_changed_at=utcnow())
    u.schedules = [WorkSchedule(valid_from=today)]
    db.add(u)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        return render(request, "setup_first.html", db=db, v=shown, errors=["Konnte nicht angelegt werden"],
                      status_code=400)
    sysconfig.set_marker(db, sysconfig.SETUP_TOKEN, None)
    write_audit(db, "user_create", actor_id=None, entity_type="user", entity_id=u.id, ip=ip,
                details={"via": "einrichtung", "role": "admin", "username": u.username})
    token = create_session(db, u, ip, request.headers.get("user-agent"))
    write_audit(db, "login", actor_id=u.id, entity_type="user", entity_id=u.id, ip=ip, details={"via": "einrichtung"})
    db.commit()
    resp = RedirectResponse("/admin/einrichtung", status_code=303)  # vorher: YubiKey registrieren
    _set_cookie(resp, token)
    return resp


# ------------------------------------------------------------------ Assistent

@router.get("/admin/einrichtung")
def assistant(request: Request, ctx: Ctx = Depends(admin)):
    steps = setup.checklist(ctx.db, ctx.user)
    done, total = setup.progress(ctx.db, ctx.user)
    return render(request, "admin/setup.html", ctx, steps=steps, done=done, total=total,
                  finished=bool(sysconfig.marker(ctx.db, sysconfig.MARK_SETUP_DONE)))


@router.post("/admin/einrichtung/abschliessen")
def assistant_finish(request: Request, ctx: Ctx = Depends(admin_csrf)):
    sysconfig.set_marker(ctx.db, sysconfig.MARK_SETUP_DONE, now_utc().isoformat(), ctx.user.id)
    write_audit(ctx.db, "setup_finished", actor_id=ctx.user.id, entity_type="settings", ip=client_ip(request))
    ctx.db.commit()
    return RedirectResponse("/", status_code=303)


@router.post("/admin/einrichtung/wieder-anzeigen")
def assistant_reopen(request: Request, ctx: Ctx = Depends(admin_csrf)):
    sysconfig.set_marker(ctx.db, sysconfig.MARK_SETUP_DONE, None)
    ctx.db.commit()
    return RedirectResponse("/admin/einrichtung", status_code=303)
