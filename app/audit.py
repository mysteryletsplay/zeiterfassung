"""Hash-verkettetes Audit-Log.

Jeder Eintrag speichert sha256(vorheriger Hash + Inhalt). Wird ein alter Eintrag
nachträglich in der Datenbank geändert oder gelöscht, passt die Kette nicht mehr
und verify_chain() meldet die Stelle. Zusätzlich verhindert ein Datenbank-Trigger
UPDATE/DELETE auf der Tabelle.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models import AuditLog

GENESIS = "0" * 64
_LOCK_KEY = 4711_0001


def _canonical(ts: datetime, actor_id, action, entity_type, entity_id, ip, details) -> str:
    return json.dumps(
        {
            "ts": ts.astimezone(timezone.utc).isoformat(timespec="microseconds"),
            "actor": actor_id,
            "action": action,
            "type": entity_type,
            "id": entity_id,
            "ip": ip,
            "details": details,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )


def _digest(prev_hash: str, payload: str) -> str:
    return hashlib.sha256((prev_hash + payload).encode()).hexdigest()


def write_audit(
    db: Session,
    action: str,
    *,
    actor_id: int | None,
    entity_type: str | None = None,
    entity_id: object = None,
    ip: str | None = None,
    details: dict | None = None,
) -> AuditLog:
    """Hängt einen Eintrag an. Läuft in der Transaktion des Aufrufers."""
    # Serialisiert parallele Schreiber, damit die Kette nicht verzweigt
    db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _LOCK_KEY})
    prev = db.scalar(select(AuditLog.hash).order_by(AuditLog.id.desc()).limit(1)) or GENESIS
    ts = datetime.now(timezone.utc)
    details = json.loads(json.dumps(details or {}, default=str))
    eid = None if entity_id is None else str(entity_id)
    payload = _canonical(ts, actor_id, action, entity_type, eid, ip, details)
    entry = AuditLog(
        ts=ts, actor_id=actor_id, action=action, entity_type=entity_type, entity_id=eid,
        ip=ip, details=details, prev_hash=prev, hash=_digest(prev, payload),
    )
    db.add(entry)
    db.flush()
    return entry


def verify_chain(db: Session) -> tuple[bool, int, int | None]:
    """Prüft die gesamte Kette. Rückgabe: (ok, Anzahl geprüft, erste fehlerhafte ID)."""
    prev = GENESIS
    count = 0
    for e in db.scalars(select(AuditLog).order_by(AuditLog.id)).yield_per(1000):
        payload = _canonical(e.ts, e.actor_id, e.action, e.entity_type, e.entity_id, e.ip, e.details)
        if e.prev_hash != prev or e.hash != _digest(prev, payload):
            return False, count, e.id
        prev = e.hash
        count += 1
    return True, count, None
