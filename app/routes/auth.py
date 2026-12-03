from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.audit import write_audit
from app.config import settings
from app.db import get_db
from app.security import (
    COOKIE_NAME,
    create_session,
    destroy_all_sessions,
    destroy_session,
    find_user_for_login,
    hash_password,
    load_session,
    login_limiter,
    needs_rehash,
    password_problems,
    purge_expired_sessions,
    utcnow,
    verify_password,
)
from app.web import Ctx, client_ip, csrf_protected_pw, current_allow_pw_change, render

router = APIRouter()

GENERIC_FAIL = "Anmeldung fehlgeschlagen. Benutzername/Passwort falsch oder Konto vorübergehend gesperrt."


def _set_cookie(resp, token: str) -> None:
    resp.set_cookie(
        COOKIE_NAME, token,
        max_age=settings.session_max_hours * 3600,
        httponly=True, secure=settings.cookie_secure, samesite="lax", path="/",
    )


@router.get("/login")
def login_form(request: Request, db: Session = Depends(get_db)):
    if load_session(db, request.cookies.get(COOKIE_NAME)):
        return RedirectResponse("/", status_code=303)
    return render(request, "login.html")


@router.post("/login")
def login(
    request: Request,
    username: str = Form(..., max_length=254),
    password: str = Form(..., max_length=256),
    db: Session = Depends(get_db),
):
    ip = client_ip(request) or "?"
    if not login_limiter.allow(ip):
        return render(request, "login.html", error="Zu viele Versuche. Bitte einige Minuten warten.",
                      status_code=429)

    user = find_user_for_login(db, username)
    now = utcnow()
    locked = bool(user and user.locked_until and user.locked_until > now)
    ok = verify_password(user, password)  # immer prüfen (gleiche Laufzeit)

    if not ok or locked or user is None or not user.is_active:
        if user is not None and not locked:
            user.failed_logins += 1
            if user.failed_logins >= settings.login_max_failures:
                user.locked_until = now + timedelta(minutes=settings.login_lock_minutes)
                user.failed_logins = 0
                write_audit(db, "account_locked", actor_id=None, entity_type="user", entity_id=user.id, ip=ip)
        write_audit(db, "login_failed", actor_id=None, entity_type="user",
                    entity_id=user.id if user else None, ip=ip,
                    details={"login": username.strip().lower()[:64], "locked": locked})
        db.commit()
        return render(request, "login.html", error=GENERIC_FAIL, username=username[:64], status_code=401)

    user.failed_logins = 0
    user.locked_until = None
    if needs_rehash(user):
        user.password_hash = hash_password(password)
    purge_expired_sessions(db)
    # Altes Cookie (falls vorhanden) ungültig machen -> keine Session-Fixation
    destroy_session(db, request.cookies.get(COOKIE_NAME))
    token = create_session(db, user, ip, request.headers.get("user-agent"))
    write_audit(db, "login", actor_id=user.id, entity_type="user", entity_id=user.id, ip=ip)
    db.commit()
    resp = RedirectResponse("/passwort" if user.must_change_password else "/", status_code=303)
    _set_cookie(resp, token)
    return resp


@router.post("/logout")
def logout(request: Request, ctx: Ctx = Depends(csrf_protected_pw)):
    destroy_session(ctx.db, request.cookies.get(COOKIE_NAME))
    write_audit(ctx.db, "logout", actor_id=ctx.user.id, entity_type="user", entity_id=ctx.user.id,
                ip=client_ip(request))
    ctx.db.commit()
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie(COOKIE_NAME, path="/", secure=settings.cookie_secure, httponly=True, samesite="lax")
    return resp


@router.get("/passwort")
def pw_form(request: Request, ctx: Ctx = Depends(current_allow_pw_change)):
    return render(request, "password.html", ctx, forced=ctx.user.must_change_password,
                  min_len=settings.password_min_length)


@router.post("/passwort")
def pw_change(
    request: Request,
    current_password: str = Form(..., max_length=256),
    new_password: str = Form(..., max_length=256),
    new_password2: str = Form(..., max_length=256),
    ctx: Ctx = Depends(csrf_protected_pw),
):
    errors = []
    if not verify_password(ctx.user, current_password):
        errors.append("Aktuelles Passwort ist falsch")
    if new_password != new_password2:
        errors.append("Die neuen Passwörter stimmen nicht überein")
    if new_password == current_password:
        errors.append("Das neue Passwort muss sich vom alten unterscheiden")
    errors += password_problems(new_password, ctx.user)
    if errors:
        return render(request, "password.html", ctx, errors=errors, forced=ctx.user.must_change_password,
                      min_len=settings.password_min_length, status_code=400)
    ctx.user.password_hash = hash_password(new_password)
    ctx.user.must_change_password = False
    ctx.user.password_changed_at = utcnow()
    destroy_all_sessions(ctx.db, ctx.user.id, except_token=request.cookies.get(COOKIE_NAME))
    write_audit(ctx.db, "password_changed", actor_id=ctx.user.id, entity_type="user",
                entity_id=ctx.user.id, ip=client_ip(request))
    ctx.db.commit()
    return RedirectResponse("/?ok=pw", status_code=303)
