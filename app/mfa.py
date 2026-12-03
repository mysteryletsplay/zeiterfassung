"""Zweiter Faktor mit FIDO2/WebAuthn (z. B. YubiKey).

Ablauf Anmeldung: Passwort korrekt -> Sitzung mit mfa_pending=True -> Schlüssel antippen
-> Prüfung hier -> neue, vollwertige Sitzung.
"""
from __future__ import annotations

import json
from datetime import timedelta
from urllib.parse import urlsplit

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    AuthenticatorTransport,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from app import sysconfig
from app.config import settings
from app.models import AuthSession, User, WebAuthnCredential
from app.security import utcnow

CHALLENGE_TTL = timedelta(minutes=5)
# Firmenregel: genau ein Sicherheitsschlüssel pro Person
MAX_KEYS_PER_USER = 1


class MfaError(Exception):
    pass


def expected_origin(request: Request) -> str:
    if settings.public_origin:
        return settings.public_origin
    # Nur Entwicklung/Tests: im Betrieb ist PUBLIC_ORIGIN immer gesetzt
    return f"{request.url.scheme}://{request.headers.get('host', '')}"


def rp_id(request: Request) -> str:
    if settings.webauthn_rp_id:
        return settings.webauthn_rp_id
    return urlsplit(expected_origin(request)).hostname or "localhost"


def credentials_of(db: Session, user_id: int) -> list[WebAuthnCredential]:
    return list(db.scalars(select(WebAuthnCredential).where(WebAuthnCredential.user_id == user_id)
                           .order_by(WebAuthnCredential.created_at)))


def has_credentials(db: Session, user_id: int) -> bool:
    return bool(db.scalar(select(func.count()).select_from(WebAuthnCredential)
                          .where(WebAuthnCredential.user_id == user_id)))


def requires_2fa(user: User) -> bool:
    return user.role in settings.require_2fa_roles


def _descriptors(creds: list[WebAuthnCredential]) -> list[PublicKeyCredentialDescriptor]:
    out = []
    for c in creds:
        transports = []
        for t in (c.transports or "").split(","):
            try:
                transports.append(AuthenticatorTransport(t))
            except ValueError:
                pass
        out.append(PublicKeyCredentialDescriptor(id=c.credential_id, transports=transports or None))
    return out


def _store_challenge(sess: AuthSession, challenge: bytes) -> None:
    sess.challenge = bytes_to_base64url(challenge)
    sess.challenge_expires = utcnow() + CHALLENGE_TTL


def _take_challenge(sess: AuthSession) -> bytes:
    """Challenge genau einmal verwenden (Schutz vor Wiederholung)."""
    ch, exp = sess.challenge, sess.challenge_expires
    sess.challenge, sess.challenge_expires = None, None
    if not ch or not exp or exp < utcnow():
        raise MfaError("Anfrage abgelaufen – bitte erneut versuchen")
    return base64url_to_bytes(ch)


# ------------------------------------------------------------------ Registrierung

def can_add_key(db: Session, user_id: int) -> bool:
    return len(credentials_of(db, user_id)) < MAX_KEYS_PER_USER


def registration_options(db: Session, request: Request, sess: AuthSession, user: User) -> str:
    if not can_add_key(db, user.id):
        raise MfaError("Es ist bereits ein Sicherheitsschlüssel registriert")
    opts = generate_registration_options(
        rp_id=rp_id(request),
        rp_name=sysconfig.company_name(db),
        user_id=user.id.to_bytes(8, "big"),
        user_name=user.username,
        user_display_name=user.full_name,
        exclude_credentials=_descriptors(credentials_of(db, user.id)),
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.DISCOURAGED,
            user_verification=UserVerificationRequirement.DISCOURAGED,
        ),
        timeout=120_000,
    )
    _store_challenge(sess, opts.challenge)
    return options_to_json(opts)


def register(db: Session, request: Request, sess: AuthSession, user: User, credential: dict, name: str
             ) -> WebAuthnCredential:
    name = (name or "").strip()[:64] or "Sicherheitsschlüssel"
    challenge = _take_challenge(sess)
    if not can_add_key(db, user.id):
        raise MfaError("Es ist bereits ein Sicherheitsschlüssel registriert")
    try:
        v = verify_registration_response(
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=rp_id(request),
            expected_origin=expected_origin(request),
        )
    except Exception as exc:  # Bibliothek wirft verschiedene Fehlertypen
        raise MfaError("Schlüssel konnte nicht registriert werden") from exc
    if db.scalar(select(WebAuthnCredential).where(WebAuthnCredential.credential_id == v.credential_id)):
        raise MfaError("Dieser Schlüssel ist bereits registriert")
    transports = credential.get("response", {}).get("transports") or []
    cred = WebAuthnCredential(
        user_id=user.id, credential_id=v.credential_id, public_key=v.credential_public_key,
        sign_count=v.sign_count, name=name,
        transports=",".join(str(t) for t in transports if isinstance(t, str))[:100] or None,
    )
    db.add(cred)
    db.flush()
    return cred


# ------------------------------------------------------------------ Anmeldung

def authentication_options(db: Session, request: Request, sess: AuthSession, user: User) -> str:
    opts = generate_authentication_options(
        rp_id=rp_id(request),
        allow_credentials=_descriptors(credentials_of(db, user.id)),
        user_verification=UserVerificationRequirement.DISCOURAGED,
        timeout=120_000,
    )
    _store_challenge(sess, opts.challenge)
    return options_to_json(opts)


def authenticate(db: Session, request: Request, sess: AuthSession, user: User, credential: dict
                 ) -> WebAuthnCredential:
    challenge = _take_challenge(sess)
    raw_id = credential.get("rawId") or credential.get("id") or ""
    try:
        cred_id = base64url_to_bytes(str(raw_id))
    except Exception as exc:
        raise MfaError("Ungültige Antwort") from exc
    cred = db.scalar(select(WebAuthnCredential).where(
        WebAuthnCredential.credential_id == cred_id, WebAuthnCredential.user_id == user.id))
    if cred is None:
        raise MfaError("Unbekannter Schlüssel")
    try:
        v = verify_authentication_response(
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=rp_id(request),
            expected_origin=expected_origin(request),
            credential_public_key=cred.public_key,
            credential_current_sign_count=cred.sign_count,
        )
    except Exception as exc:
        raise MfaError("Schlüssel-Prüfung fehlgeschlagen") from exc
    cred.sign_count = v.new_sign_count
    cred.last_used_at = utcnow()
    return cred


def parse_json_body(raw: bytes, limit: int = 32_000) -> dict:
    if len(raw) > limit:
        raise MfaError("Anfrage zu groß")
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise MfaError("Ungültige Anfrage") from exc
    if not isinstance(data, dict):
        raise MfaError("Ungültige Anfrage")
    return data
