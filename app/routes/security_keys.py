"""Eigenen Sicherheitsschlüssel (FIDO2) einrichten.

Firmenregel: genau ein Schlüssel pro Person. Entfernen/Ersetzen nur durch die Verwaltung
(Admin -> Mitarbeiter -> Sicherheitsschlüssel zurücksetzen), damit niemand mit einem
erbeuteten Passwort einen eigenen Schlüssel unterschieben kann.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response

from app.audit import write_audit
from app.mfa import (
    MfaError,
    can_add_key,
    credentials_of,
    parse_json_body,
    register,
    registration_options,
    requires_2fa,
)
from app.web import Ctx, check_csrf_header, client_ip, current_allow_mfa_setup, render

router = APIRouter(prefix="/sicherheit")


@router.get("")
def overview(request: Request, ctx: Ctx = Depends(current_allow_mfa_setup)):
    keys = credentials_of(ctx.db, ctx.user.id)
    return render(request, "security.html", ctx, keys=keys, required=requires_2fa(ctx.user),
                  setup_needed=requires_2fa(ctx.user) and not keys,
                  can_add=can_add_key(ctx.db, ctx.user.id))


@router.post("/fido/optionen")
def fido_options(request: Request, ctx: Ctx = Depends(current_allow_mfa_setup)):
    check_csrf_header(request, ctx)
    try:
        options = registration_options(ctx.db, request, ctx.session, ctx.user)
    except MfaError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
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
