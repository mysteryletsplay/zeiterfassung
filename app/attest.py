"""Atteste / AU-Bescheinigungen: verschlüsselt speichern, nur für Personal lesbar, automatisch löschen.

- Erlaubt sind PDF, JPG und PNG (geprüft am Dateiinhalt, nicht an der Endung).
- Verschlüsselung: AES-256-GCM. Der Schlüssel (ATTEST_KEY) steht nur in der .env des Servers,
  nicht in der Datenbank. Ein Datenbank-Dump allein reicht also nicht, um Atteste zu lesen.
  Die Dokument-ID ist als "associated data" gebunden: verschlüsselte Inhalte lassen sich
  nicht unbemerkt zwischen Einträgen vertauschen.
- Nach ATTEST_RETENTION_MONTHS (Standard 12) Monaten nach Ende der Krankmeldung wird der Inhalt
  gelöscht; der Eintrag (wer, wann, Dateiname, Prüfsumme) bleibt als Nachweis stehen.
"""
from __future__ import annotations

import base64
import hashlib
import os
import re
from datetime import date

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import write_audit
from app.config import settings
from app.models import Absence, AbsenceDocument, User

MAGIC = (
    (b"%PDF-", "application/pdf", "pdf"),
    (b"\xff\xd8\xff", "image/jpeg", "jpg"),
    (b"\x89PNG\r\n\x1a\n", "image/png", "png"),
)


class AttestError(Exception):
    pass


def _key() -> bytes | None:
    if not settings.attest_key:
        return None
    try:
        key = base64.b64decode(settings.attest_key, validate=True)
    except ValueError:
        return None
    return key if len(key) == 32 else None


def enabled() -> bool:
    return _key() is not None


def _aad(doc_id: int) -> bytes:
    return f"zeiterfassung-attest:{doc_id}".encode()


def detect_type(data: bytes) -> tuple[str, str] | None:
    for magic, ctype, ext in MAGIC:
        if data.startswith(magic):
            return ctype, ext
    return None


def safe_filename(name: str, ext: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", (name or "").rsplit(".", 1)[0]).strip("._")[:80] or "attest"
    return f"{stem}.{ext}"


def can_read(user: User) -> bool:
    """Atteste darf ausschließlich die Rolle Personal öffnen."""
    return user.is_hr


def can_upload(actor: User, absence: Absence) -> bool:
    return absence.kind == "sick" and absence.status == "approved" and (
        actor.id == absence.user_id or actor.is_hr)


def store(db: Session, *, actor: User, absence: Absence, data: bytes, filename: str,
          ip: str | None) -> AbsenceDocument:
    key = _key()
    if key is None:
        raise AttestError("Attest-Upload ist nicht eingerichtet (ATTEST_KEY fehlt). Bitte an Personal wenden.")
    if not can_upload(actor, absence):
        raise AttestError("Keine Berechtigung")
    if not data:
        raise AttestError("Die Datei ist leer")
    if len(data) > settings.attest_max_bytes:
        raise AttestError(f"Die Datei ist zu groß (max. {settings.attest_max_bytes // (1024 * 1024)} MB)")
    kind = detect_type(data)
    if kind is None:
        raise AttestError("Nur PDF, JPG oder PNG erlaubt")
    ctype, ext = kind
    doc = AbsenceDocument(absence_id=absence.id, filename=safe_filename(filename, ext), content_type=ctype,
                          size=len(data), sha256=hashlib.sha256(data).hexdigest(), uploaded_by_id=actor.id)
    db.add(doc)
    db.flush()  # ID für die AAD
    nonce = os.urandom(12)
    doc.data = nonce + AESGCM(key).encrypt(nonce, data, _aad(doc.id))
    write_audit(db, "attest_upload", actor_id=actor.id, entity_type="absence_document", entity_id=doc.id,
                ip=ip, details={"absence_id": absence.id, "user_id": absence.user_id, "size": len(data),
                                "sha256": doc.sha256})
    return doc


def read(db: Session, *, actor: User, doc: AbsenceDocument, ip: str | None) -> bytes:
    if not can_read(actor):
        raise AttestError("Keine Berechtigung")
    if doc.data is None:
        raise AttestError("Das Attest wurde nach Ablauf der Aufbewahrungsfrist gelöscht")
    key = _key()
    if key is None:
        raise AttestError("ATTEST_KEY fehlt - Attest kann nicht entschlüsselt werden")
    data = AESGCM(key).decrypt(doc.data[:12], doc.data[12:], _aad(doc.id))
    if hashlib.sha256(data).hexdigest() != doc.sha256:
        raise AttestError("Prüfsumme stimmt nicht")
    write_audit(db, "attest_download", actor_id=actor.id, entity_type="absence_document", entity_id=doc.id,
                ip=ip, details={"absence_id": doc.absence_id})
    return data


def _months_back(d: date, months: int) -> date:
    y, m = divmod(d.year * 12 + d.month - 1 - months, 12)
    m += 1
    last = [31, 29 if (y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)) else 28, 31, 30, 31, 30, 31, 31,
            30, 31, 30, 31][m - 1]
    return date(y, m, min(d.day, last))


def purge(db: Session, today: date) -> int:
    """Löscht Attest-Inhalte, deren Aufbewahrungsfrist abgelaufen ist. Gibt die Anzahl zurück."""
    from app.services import now_utc

    from app import sysconfig
    months = sysconfig.rule(db, "attest_retention_months", settings.attest_retention_months)
    cutoff = _months_back(today, months)
    q = (select(AbsenceDocument).join(Absence, Absence.id == AbsenceDocument.absence_id)
         .where(AbsenceDocument.data.is_not(None), Absence.end_date < cutoff))
    n = 0
    for doc in db.scalars(q):
        doc.data = None
        doc.deleted_at = now_utc()
        write_audit(db, "attest_purge", actor_id=None, entity_type="absence_document", entity_id=doc.id,
                    ip=None, details={"absence_id": doc.absence_id,
                                      "retention_months": months})
        n += 1
    return n
