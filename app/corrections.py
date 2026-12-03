"""Korrekturanträge: Mitarbeiter beantragen das Nachtragen oder Stornieren eines Stempels."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import mailer
from app.audit import write_audit
from app.models import CorrectionRequest, TimeEvent, User
from app.services import (
    KIND_LABELS,
    TZ,
    StampError,
    add_correction,
    can_correct,
    local_today,
    now_utc,
    void_event,
)

# so weit zurück darf ein Mitarbeiter eine Korrektur beantragen
MAX_AGE_DAYS = 90


class CorrectionError(Exception):
    pass


def can_decide(actor: User, req: CorrectionRequest) -> bool:
    return actor.id != req.user_id and can_correct(actor, req.user)


def pending_for(db: Session, actor: User) -> list[CorrectionRequest]:
    q = select(CorrectionRequest).where(CorrectionRequest.status == "requested").order_by(
        CorrectionRequest.day, CorrectionRequest.id)
    return [r for r in db.scalars(q) if can_decide(actor, r)]


def describe(req: CorrectionRequest) -> str:
    d = f"{req.day.day:02d}.{req.day.month:02d}.{req.day.year}"
    if req.action == "add":
        return f"{KIND_LABELS[req.kind]} um {req.ts.astimezone(TZ).strftime('%H:%M')} am {d} nachtragen"
    ev = req.event
    return f"{KIND_LABELS[ev.kind]} von {ev.ts.astimezone(TZ).strftime('%H:%M')} am {d} stornieren"


def _approvers(db: Session, user: User) -> list[User]:
    found = [u for u in user.approvers if u.is_active]
    if not found:
        found = list(db.scalars(select(User).where(User.role == "hr", User.is_active.is_(True))))
    return found


def _check_day(user: User, day: date) -> None:
    today = local_today()
    if day > today:
        raise CorrectionError("Korrekturen für die Zukunft sind nicht möglich")
    if day < today - timedelta(days=MAX_AGE_DAYS):
        raise CorrectionError(f"Nur für die letzten {MAX_AGE_DAYS} Tage möglich - bitte an Vorgesetzte wenden")
    if day < user.entry_date:
        raise CorrectionError("Tag liegt vor dem Eintritt")


def _reason(reason: str) -> str:
    reason = (reason or "").strip()
    if len(reason) < 3:
        raise CorrectionError("Bitte einen Grund angeben")
    return reason[:500]


def request_add(db: Session, *, user: User, day: date, kind: str, hour: int, minute: int, reason: str,
                ip: str | None) -> CorrectionRequest:
    if kind not in KIND_LABELS:
        raise CorrectionError("Unbekannte Stempelart")
    _check_day(user, day)
    ts = datetime(day.year, day.month, day.day, hour, minute, tzinfo=TZ).astimezone(timezone.utc)
    if ts > now_utc():
        raise CorrectionError("Die Uhrzeit liegt in der Zukunft")
    req = CorrectionRequest(user_id=user.id, action="add", day=day, kind=kind, ts=ts, reason=_reason(reason))
    return _save(db, user, req, ip)


def request_void(db: Session, *, user: User, event: TimeEvent, reason: str, ip: str | None) -> CorrectionRequest:
    if event.user_id != user.id:
        raise CorrectionError("Keine Berechtigung")
    if event.voided_at is not None:
        raise CorrectionError("Der Stempel ist bereits storniert")
    day = event.ts.astimezone(TZ).date()
    _check_day(user, day)
    dup = db.scalar(select(CorrectionRequest).where(CorrectionRequest.event_id == event.id,
                                                    CorrectionRequest.status == "requested"))
    if dup:
        raise CorrectionError("Für diesen Stempel gibt es bereits einen offenen Antrag")
    req = CorrectionRequest(user_id=user.id, action="void", day=day, event_id=event.id, reason=_reason(reason))
    req.event = event
    return _save(db, user, req, ip)


def _save(db: Session, user: User, req: CorrectionRequest, ip: str | None) -> CorrectionRequest:
    open_count = len(db.scalars(select(CorrectionRequest.id).where(
        CorrectionRequest.user_id == user.id, CorrectionRequest.status == "requested")).all())
    if open_count >= 50:
        raise CorrectionError("Zu viele offene Anträge")
    req.user = user
    db.add(req)
    db.flush()
    write_audit(db, "correction_request", actor_id=user.id, entity_type="correction_request", entity_id=req.id,
                ip=ip, details={"action": req.action, "day": req.day.isoformat(), "kind": req.kind,
                                "ts": req.ts.isoformat() if req.ts else None, "event_id": req.event_id,
                                "reason": req.reason})
    mailer.queue(db, [u.email for u in _approvers(db, user)], f"Korrekturantrag: {user.full_name}",
                 f"{user.full_name} beantragt eine Korrektur:\n\n{describe(req)}\nGrund: {req.reason}\n\n"
                 "Bitte in der Zeiterfassung unter \"Anträge\" genehmigen oder ablehnen.")
    return req


def decide(db: Session, *, actor: User, req: CorrectionRequest, approve: bool, note: str, ip: str | None) -> None:
    if not can_decide(actor, req):
        raise CorrectionError("Keine Berechtigung")
    db.refresh(req, with_for_update=True)
    if req.status != "requested":
        raise CorrectionError("Der Antrag wurde bereits bearbeitet")
    note = (note or "").strip()[:500]
    if not approve and len(note) < 3:
        raise CorrectionError("Bitte bei einer Ablehnung einen Grund angeben")
    if approve:
        text = f"Antrag von {req.user.full_name}: {req.reason}"
        try:
            if req.action == "add":
                local = req.ts.astimezone(TZ).replace(tzinfo=None)
                ev = add_correction(db, actor=actor, target=req.user, kind=req.kind, local_dt=local,
                                    reason=text, ip=ip)
                req.result_event_id = ev.id
            else:
                void_event(db, actor=actor, event=req.event, reason=text, ip=ip)
        except StampError as e:
            raise CorrectionError(str(e))
    req.status = "approved" if approve else "rejected"
    req.decided_by_id = actor.id
    req.decided_at = now_utc()
    req.decision_note = note or None
    write_audit(db, "correction_approve" if approve else "correction_reject", actor_id=actor.id,
                entity_type="correction_request", entity_id=req.id, ip=ip,
                details={"user_id": req.user_id, "note": note})
    word = "genehmigt" if approve else "abgelehnt"
    body = f"Dein Korrekturantrag wurde {word}:\n\n{describe(req)}\nEntschieden von: {actor.full_name}\n"
    if note:
        body += f"Bemerkung: {note}\n"
    mailer.queue(db, [req.user.email], f"Korrekturantrag {word}", body)


def cancel(db: Session, *, actor: User, req: CorrectionRequest, ip: str | None) -> None:
    if actor.id != req.user_id or req.status != "requested":
        raise CorrectionError("Stornieren nicht möglich")
    req.status = "cancelled"
    write_audit(db, "correction_request_cancel", actor_id=actor.id, entity_type="correction_request",
                entity_id=req.id, ip=ip, details={})
