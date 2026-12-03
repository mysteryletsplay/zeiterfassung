from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from app import ad, sysconfig
from app.audit import write_audit
from app.config import settings
from app.db import get_db
from app.security import (
    COOKIE_NAME,
    create_session,
    csrf_valid,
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
from app.mfa import MfaError, authenticate, authentication_options, has_credentials, parse_json_body
from app.web import (
    CsrfFailed,
    Ctx,
    check_csrf_header,
    client_ip,
    csrf_protected_pw,
    current_allow_pw_change,
    pending_mfa,
    render,
)

router = APIRouter()

def uses_ad_login(db: Session, user) -> bool:
    """Meldet sich dieser Benutzer mit dem Windows-Passwort an?"""
    return bool(user.ad_upn) and sysconfig.ad(db).login_via_ad


GENERIC_FAIL = "Anmeldung fehlgeschlagen. Benutzername/Passwort falsch oder Konto vorübergehend gesperrt."


def _set_cookie(resp, token: str) -> None:
    resp.set_cookie(
        COOKIE_NAME, token,
        max_age=settings.session_max_hours * 3600,
        httponly=True, secure=settings.cookie_secure, samesite="lax", path="/",
    )


@router.get("/login")
def login_form(request: Request, db: Session = Depends(get_db)):
    from app import setup
    if setup.needs_setup(db):
        return RedirectResponse("/einrichtung", status_code=303)
    sess = load_session(db, request.cookies.get(COOKIE_NAME))
    if sess is not None:
        return RedirectResponse("/login/2fa" if sess.mfa_pending else "/", status_code=303)
    return render(request, "login.html", db=db)


@router.post("/login")
def login(
    request: Request,
    username: str = Form(..., max_length=254),
    password: str = Form(..., max_length=256),
    db: Session = Depends(get_db),
):
    ip = client_ip(request) or "?"
    if not login_limiter.allow(ip):
        return render(request, "login.html", db=db, error="Zu viele Versuche. Bitte einige Minuten warten.",
                      status_code=429)

    user = find_user_for_login(db, username)
    now = utcnow()
    locked = bool(user and user.locked_until and user.locked_until > now)
    via_ad = bool(user is not None and user.ad_upn and not locked and user.is_active and uses_ad_login(db, user))
    if via_ad:
        # Windows-Passwort am Domain-Controller prüfen (das Passwort wird hier nie gespeichert)
        try:
            ok = ad.authenticate(sysconfig.ad(db), user.ad_upn, password)
        except ad.AdUnavailable:
            write_audit(db, "login_ad_unavailable", actor_id=None, entity_type="user", entity_id=user.id, ip=ip)
            db.commit()
            return render(request, "login.html", db=db, username=username[:64], status_code=503,
                          error="Der Anmeldeserver (Domain-Controller) ist gerade nicht erreichbar. Bitte später "
                                "erneut versuchen oder die IT informieren.")
    else:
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
        return render(request, "login.html", db=db, error=GENERIC_FAIL, username=username[:64], status_code=401)

    if via_ad:
        user.must_change_password = False  # Passwort wird in Windows verwaltet
    elif needs_rehash(user):
        user.password_hash = hash_password(password)
    purge_expired_sessions(db)
    # Altes Cookie (falls vorhanden) ungültig machen -> keine Session-Fixation
    destroy_session(db, request.cookies.get(COOKIE_NAME))
    if has_credentials(db, user.id):
        # Passwort stimmt – jetzt noch der Sicherheitsschlüssel
        token = create_session(db, user, ip, request.headers.get("user-agent"), mfa_pending=True)
        write_audit(db, "login_password_ok", actor_id=user.id, entity_type="user", entity_id=user.id, ip=ip)
        db.commit()
        resp = RedirectResponse("/login/2fa", status_code=303)
        _set_cookie(resp, token)
        return resp
    # Fehlerzähler erst nach VOLLSTÄNDIGER Anmeldung zurücksetzen (sonst endlose 2FA-Versuche möglich)
    user.failed_logins = 0
    user.locked_until = None
    token = create_session(db, user, ip, request.headers.get("user-agent"))
    write_audit(db, "login", actor_id=user.id, entity_type="user", entity_id=user.id, ip=ip)
    db.commit()
    resp = RedirectResponse("/passwort" if user.must_change_password and not via_ad else "/", status_code=303)
    _set_cookie(resp, token)
    return resp


@router.post("/logout")
async def logout(request: Request, db: Session = Depends(get_db)):
    token = request.cookies.get(COOKIE_NAME)
    sess = load_session(db, token)
    if sess is not None:
        form = await request.form()
        if not csrf_valid(sess, form.get("csrf_token")):
            raise CsrfFailed()
        destroy_session(db, token)
        write_audit(db, "logout", actor_id=sess.user_id, entity_type="user", entity_id=sess.user_id,
                    ip=client_ip(request))
        db.commit()
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie(COOKIE_NAME, path="/", secure=settings.cookie_secure, httponly=True, samesite="lax")
    return resp


# ------------------------------------------------------------------ 2. Faktor beim Login

@router.get("/login/2fa")
def login_2fa(request: Request, ctx: Ctx = Depends(pending_mfa)):
    return render(request, "login_2fa.html", None, db=ctx.db, csrf=ctx.csrf, pending_user=ctx.user)


@router.post("/login/2fa/optionen")
def login_2fa_options(request: Request, ctx: Ctx = Depends(pending_mfa)):
    check_csrf_header(request, ctx)
    options = authentication_options(ctx.db, request, ctx.session, ctx.user)
    ctx.db.commit()
    return Response(options, media_type="application/json")


@router.post("/login/2fa/pruefen")
async def login_2fa_verify(request: Request, ctx: Ctx = Depends(pending_mfa)):
    check_csrf_header(request, ctx)
    db, user, ip = ctx.db, ctx.user, client_ip(request)
    now = utcnow()
    try:
        if user.locked_until and user.locked_until > now:
            raise MfaError("Konto vorübergehend gesperrt")
        cred = authenticate(db, request, ctx.session, user, parse_json_body(await request.body()))
    except MfaError as e:
        user.failed_logins += 1
        if user.failed_logins >= settings.login_max_failures:
            user.locked_until = now + timedelta(minutes=settings.login_lock_minutes)
            user.failed_logins = 0
            destroy_session(db, request.cookies.get(COOKIE_NAME))
            write_audit(db, "account_locked", actor_id=None, entity_type="user", entity_id=user.id, ip=ip)
        write_audit(db, "login_2fa_failed", actor_id=user.id, entity_type="user", entity_id=user.id, ip=ip,
                    details={"reason": str(e)})
        db.commit()
        return JSONResponse({"error": str(e)}, status_code=400)

    user.failed_logins, user.locked_until = 0, None
    destroy_session(db, request.cookies.get(COOKIE_NAME))
    token = create_session(db, user, ip, request.headers.get("user-agent"))
    write_audit(db, "login", actor_id=user.id, entity_type="user", entity_id=user.id, ip=ip,
                details={"mfa": "webauthn", "key": cred.name})
    db.commit()
    resp = JSONResponse({"redirect": "/passwort" if user.must_change_password and not uses_ad_login(db, user)
                         else "/"})
    _set_cookie(resp, token)
    return resp


@router.get("/passwort")
def pw_form(request: Request, ctx: Ctx = Depends(current_allow_pw_change)):
    if uses_ad_login(ctx.db, ctx.user):
        return render(request, "password.html", ctx, ad_login=True, forced=False)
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
    if uses_ad_login(ctx.db, ctx.user):
        return RedirectResponse("/passwort", status_code=303)  # Windows-Passwort wird in Windows geändert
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
