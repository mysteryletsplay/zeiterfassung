"""Eigene Sicherheitsschlüssel (FIDO2) verwalten."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from sqlalchemy import select

from app.audit import write_audit
from app.mfa import (
    MfaError,
    credentials_of,
    parse_json_body,
    register,
    registration_options,
    requires_2fa,
)
from app.models import WebAuthnCredential
from app.security import verify_password
from app.web import (
    Ctx,
    check_csrf_header,
    client_ip,
    csrf_protected_setup,
    current_allow_mfa_setup,
    render,
)

router = APIRouter(prefix="/sicherheit")


@router.get("")
def overview(request: Request, ctx: Ctx = Depends(current_allow_mfa_setup)):
    keys = credentials_of(ctx.db, ctx.user.id)
    return render(request, "security.html", ctx, keys=keys, required=requires_2fa(ctx.user),
                  setup_needed=requires_2fa(ctx.user) and not keys,
                  error=request.query_params.get("err") == "1")


@router.post("/fido/optionen")
def fido_options(request: Request, ctx: Ctx = Depends(current_allow_mfa_setup)):
    check_csrf_header(request, ctx)
    options = registration_options(ctx.db, request, ctx.session, ctx.user)
    ctx.db.commit()
    return Response(options, media_type="application/json")


@router.post("/fido/registrieren")
async def fido_register(request: Request, ctx: Ctx = Depends(current_allow_mfa_setup)):
    check_csrf_header(request, ctx)
    try:
        body = parse_json_body(await request.body())
        cred = register(ctx.db, request, ctx.session, ctx.user, body.get("credential") or {},
                        str(body.get("name") or ""))
    except MfaError as e:
        ctx.db.commit()  # verbrauchte Challenge speichern
        return JSONResponse({"error": str(e)}, status_code=400)
    write_audit(ctx.db, "webauthn_register", actor_id=ctx.user.id, entity_type="user", entity_id=ctx.user.id,
                ip=client_ip(request), details={"key": cred.name, "key_id": cred.id})
    ctx.db.commit()
    return JSONResponse({"redirect": "/sicherheit?ok=key_added"})


@router.post("/fido/{key_id}/entfernen")
def fido_remove(
    request: Request, key_id: int,
    password: str = Form(..., max_length=256),
    ctx: Ctx = Depends(csrf_protected_setup),
):
    key = ctx.db.scalar(select(WebAuthnCredential).where(
        WebAuthnCredential.id == key_id, WebAuthnCredential.user_id == ctx.user.id))
    keys = credentials_of(ctx.db, ctx.user.id)
    if key is None or not verify_password(ctx.user, password):
        return RedirectResponse("/sicherheit?err=1", status_code=303)
    if requires_2fa(ctx.user) and len(keys) <= 1:
        return render(request, "error.html", ctx, status_code=400, title="Nicht möglich",
                      message="Für deine Rolle ist ein Sicherheitsschlüssel Pflicht. Registriere zuerst "
                              "einen weiteren Schlüssel, bevor du diesen entfernst.", back="/sicherheit")
    ctx.db.delete(key)
    write_audit(ctx.db, "webauthn_remove", actor_id=ctx.user.id, entity_type="user", entity_id=ctx.user.id,
                ip=client_ip(request), details={"key": key.name, "key_id": key.id})
    ctx.db.commit()
    return RedirectResponse("/sicherheit?ok=key_removed", status_code=303)
