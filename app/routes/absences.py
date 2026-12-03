"""Abwesenheiten: eigene Übersicht, Anträge, Krankmeldung mit Attest, Genehmigung, Team-Kalender."""
from __future__ import annotations

import calendar
from datetime import date, timedelta
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Request, UploadFile
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import select

from app import attest, corrections, mailer, sysconfig
from app.absences import (
    KIND_LABELS,
    REQUEST_KINDS,
    STATUS_LABELS,
    AbsenceError,
    calendar_rows,
    can_cancel,
    can_decide,
    can_manage,
    cancel,
    day_count,
    decide,
    pending_for,
    record_absence,
    recordable_kinds,
    request_absence,
    vacation_account,
)
from app.attest import AttestError
from app.config import settings
from app.models import Absence, AbsenceDocument, User
from app.services import half_days_for, holidays_for, is_approver_of, local_today, team_of
from app.web import Ctx, Forbidden, client_ip, csrf_protected, current, render

router = APIRouter()


def _date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise AbsenceError("Ungültiges Datum")


def _year(request: Request) -> int:
    try:
        y = int(request.query_params.get("jahr", local_today().year))
    except ValueError:
        y = local_today().year
    return min(max(y, 2000), 2100)


def _target(ctx: Ctx, user_id: int) -> User:
    target = ctx.db.get(User, user_id)
    if target is None or not (target.id == ctx.user.id or can_manage(ctx.user, target)):
        raise Forbidden()
    return target


def _finish(ctx: Ctx, background: BackgroundTasks, url: str) -> RedirectResponse:
    """Speichern und Mails erst nach erfolgreichem Commit verschicken."""
    ctx.db.commit()
    background.add_task(mailer.send, mailer.take(ctx.db))
    return RedirectResponse(url, status_code=303)


def _page_url(ctx: Ctx, target: User, year: int | None = None) -> str:
    base = "/abwesenheiten" if target.id == ctx.user.id else f"/mitarbeiter/{target.id}/abwesenheiten"
    return f"{base}?jahr={year}" if year else base


def _page(request: Request, ctx: Ctx, target: User, year: int, *, error: str | None = None,
          form: dict | None = None, status_code: int = 200):
    db = ctx.db
    absences = list(db.scalars(
        select(Absence).where(Absence.user_id == target.id, Absence.start_date <= date(year, 12, 31),
                              Absence.end_date >= date(year, 1, 1))
        .order_by(Absence.start_date.desc(), Absence.id.desc())))
    docs: dict[int, list[AbsenceDocument]] = {}
    if absences:
        for d in db.scalars(select(AbsenceDocument).where(
                AbsenceDocument.absence_id.in_([a.id for a in absences])).order_by(AbsenceDocument.id)):
            docs.setdefault(d.absence_id, []).append(d)
    rows = [{
        "a": a,
        "days": day_count(db, a) if a.status in ("requested", "approved") else None,
        "can_cancel": can_cancel(ctx.user, a),
        "can_upload": attest.can_upload(ctx.user, a),
        "docs": docs.get(a.id, []),
    } for a in absences]
    return render(
        request, "absences.html", ctx, status_code=status_code,
        target=target, own=target.id == ctx.user.id, year=year, rows=rows,
        account=vacation_account(db, target, year),
        kind_labels=KIND_LABELS, status_labels=STATUS_LABELS,
        request_kinds=REQUEST_KINDS if target.id == ctx.user.id else (),
        record_kinds=recordable_kinds(ctx.user, target),
        half_days=sysconfig.rule(db, "allow_half_days", settings.allow_half_days), attest_enabled=attest.enabled(),
        can_read_attest=attest.can_read(ctx.user),
        max_mb=settings.attest_max_bytes // (1024 * 1024),
        error=error, form=form or {}, today=local_today(),
    )


@router.get("/abwesenheiten")
def own_absences(request: Request, ctx: Ctx = Depends(current)):
    return _page(request, ctx, ctx.user, _year(request))


@router.get("/mitarbeiter/{user_id}/abwesenheiten")
def user_absences(request: Request, user_id: int, ctx: Ctx = Depends(current)):
    return _page(request, ctx, _target(ctx, user_id), _year(request))


@router.post("/abwesenheiten/antrag")
def create_request(
    request: Request, background: BackgroundTasks,
    kind: str = Form(..., max_length=16), start: str = Form(..., max_length=10),
    end: str = Form("", max_length=10), half_day: str | None = Form(None, max_length=5),
    note: str = Form("", max_length=500), ctx: Ctx = Depends(csrf_protected),
):
    form = {"kind": kind, "start": start, "end": end, "half_day": bool(half_day), "note": note}
    try:
        s = _date(start)
        a = request_absence(ctx.db, actor=ctx.user, kind=kind, start=s, end=_date(end) if end else s,
                            half=bool(half_day), note=note, ip=client_ip(request))
    except AbsenceError as e:
        ctx.db.rollback()
        return _page(request, ctx, ctx.user, _year(request), error=str(e), form=form, status_code=400)
    return _finish(ctx, background, f"/abwesenheiten?jahr={a.start_date.year}&ok=requested")


@router.post("/abwesenheiten/eintragen")
def create_record(
    request: Request, background: BackgroundTasks,
    user_id: int = Form(...), kind: str = Form(..., max_length=16), start: str = Form(..., max_length=10),
    end: str = Form("", max_length=10), half_day: str | None = Form(None, max_length=5),
    note: str = Form("", max_length=500), file: UploadFile | None = File(None),
    ctx: Ctx = Depends(csrf_protected),
):
    target = _target(ctx, user_id)
    form = {"kind": kind, "start": start, "end": end, "half_day": bool(half_day), "note": note}
    try:
        s = _date(start)
        a = record_absence(ctx.db, actor=ctx.user, target=target, kind=kind, start=s,
                           end=_date(end) if end else s, half=bool(half_day), note=note, ip=client_ip(request))
        if file is not None and file.filename:
            attest.store(ctx.db, actor=ctx.user, absence=a, data=file.file.read(settings.attest_max_bytes + 1),
                         filename=file.filename, ip=client_ip(request))
    except (AbsenceError, AttestError) as e:
        ctx.db.rollback()
        return _page(request, ctx, target, _year(request), error=str(e), form=form, status_code=400)
    ok = "sick" if kind == "sick" else "recorded"
    return _finish(ctx, background, _page_url(ctx, target, a.start_date.year) + f"&ok={ok}")


def _absence(ctx: Ctx, absence_id: int) -> Absence:
    a = ctx.db.get(Absence, absence_id)
    if a is None:
        raise Forbidden()
    if not (a.user_id == ctx.user.id or can_manage(ctx.user, a.user)):
        raise Forbidden()
    return a


@router.post("/abwesenheiten/{absence_id}/attest")
def upload_attest(request: Request, absence_id: int, file: UploadFile = File(...),
                  ctx: Ctx = Depends(csrf_protected)):
    a = _absence(ctx, absence_id)
    try:
        attest.store(ctx.db, actor=ctx.user, absence=a, data=file.file.read(settings.attest_max_bytes + 1),
                     filename=file.filename or "", ip=client_ip(request))
    except AttestError as e:
        ctx.db.rollback()
        return _page(request, ctx, a.user, a.start_date.year, error=str(e), status_code=400)
    ctx.db.commit()
    return RedirectResponse(_page_url(ctx, a.user, a.start_date.year) + "&ok=attest", status_code=303)


@router.get("/abwesenheiten/attest/{doc_id}")
def download_attest(request: Request, doc_id: int, ctx: Ctx = Depends(current)):
    if not attest.can_read(ctx.user):
        raise Forbidden()
    doc = ctx.db.get(AbsenceDocument, doc_id)
    if doc is None:
        raise Forbidden()
    try:
        data = attest.read(ctx.db, actor=ctx.user, doc=doc, ip=client_ip(request))
    except AttestError as e:
        return render(request, "error.html", ctx, status_code=410, title="Attest", message=str(e))
    ctx.db.commit()
    return Response(data, media_type=doc.content_type, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(doc.filename)}",
        "Content-Security-Policy": "default-src 'none'; sandbox",
    })


@router.post("/abwesenheiten/{absence_id}/stornieren")
def cancel_absence(request: Request, background: BackgroundTasks, absence_id: int,
                   reason: str = Form("", max_length=500), ctx: Ctx = Depends(csrf_protected)):
    a = _absence(ctx, absence_id)
    try:
        cancel(ctx.db, actor=ctx.user, absence=a, reason=reason, ip=client_ip(request))
    except AbsenceError as e:
        ctx.db.rollback()
        return _page(request, ctx, a.user, a.start_date.year, error=str(e), status_code=400)
    return _finish(ctx, background, _page_url(ctx, a.user, a.start_date.year) + "&ok=cancelled")


# ---------------------------------------------------------------- Genehmigungen

@router.get("/antraege")
def inbox(request: Request, ctx: Ctx = Depends(current)):
    return _inbox(request, ctx)


def _inbox(request: Request, ctx: Ctx, error: str | None = None, status_code: int = 200):
    items = []
    for a in pending_for(ctx.db, ctx.user):
        acc = vacation_account(ctx.db, a.user, a.start_date.year) if a.kind == "vacation" else None
        items.append({"a": a, "days": day_count(ctx.db, a), "account": acc})
    corr = corrections.pending_for(ctx.db, ctx.user)
    return render(request, "inbox.html", ctx, status_code=status_code, items=items, corrections=corr,
                  describe=corrections.describe, kind_labels=KIND_LABELS, error=error)


@router.post("/antraege/{absence_id}")
def decide_request(request: Request, background: BackgroundTasks, absence_id: int,
                   decision: str = Form(..., max_length=10), note: str = Form("", max_length=500),
                   ctx: Ctx = Depends(csrf_protected)):
    a = ctx.db.get(Absence, absence_id)
    if a is None or not can_decide(ctx.user, a):
        raise Forbidden()
    if decision not in ("approve", "reject"):
        raise Forbidden()
    try:
        decide(ctx.db, actor=ctx.user, absence=a, approve=decision == "approve", note=note,
               ip=client_ip(request))
    except AbsenceError as e:
        ctx.db.rollback()
        return _inbox(request, ctx, error=f"{a.user.full_name}: {e}", status_code=400)
    return _finish(ctx, background, "/antraege?ok=" + ("approved" if decision == "approve" else "rejected"))


@router.post("/antraege/korrektur/{req_id}")
def decide_correction(request: Request, background: BackgroundTasks, req_id: int,
                      decision: str = Form(..., max_length=10), note: str = Form("", max_length=500),
                      ctx: Ctx = Depends(csrf_protected)):
    from app.models import CorrectionRequest

    req = ctx.db.get(CorrectionRequest, req_id)
    if req is None or not corrections.can_decide(ctx.user, req) or decision not in ("approve", "reject"):
        raise Forbidden()
    try:
        corrections.decide(ctx.db, actor=ctx.user, req=req, approve=decision == "approve", note=note,
                           ip=client_ip(request))
    except corrections.CorrectionError as e:
        ctx.db.rollback()
        return _inbox(request, ctx, error=f"{req.user.full_name}: {e}", status_code=400)
    return _finish(ctx, background, "/antraege?ok=" + ("approved" if decision == "approve" else "rejected"))


# ---------------------------------------------------------------- Team-Kalender

def calendar_users(ctx: Ctx) -> list[User]:
    """Admin/Personal: alle. Sonst: eigene Abteilung, eigenes Team und man selbst."""
    me, db = ctx.user, ctx.db
    if me.sees_all:
        users = list(db.scalars(select(User).where(User.is_active.is_(True))))
    else:
        found = {me.id: me}
        if me.department_id:
            for u in db.scalars(select(User).where(User.department_id == me.department_id,
                                                   User.is_active.is_(True))):
                found[u.id] = u
        for u in team_of(db, me):
            if u.is_active:
                found[u.id] = u
        users = list(found.values())
    return sorted(users, key=lambda u: (u.id != me.id, u.last_name, u.first_name))


@router.get("/kalender")
def team_calendar(request: Request, ctx: Ctx = Depends(current)):
    today = local_today()
    try:
        y = int(request.query_params.get("jahr", today.year))
        m = int(request.query_params.get("monat", today.month))
        first = date(y, m, 1)
    except ValueError:
        first = today.replace(day=1)
    last = date(first.year, first.month, calendar.monthrange(first.year, first.month)[1])
    days = [first + timedelta(days=i) for i in range((last - first).days + 1)]
    users = calendar_users(ctx)
    rows = calendar_rows(ctx.db, ctx.user, users, first, last)
    holidays = holidays_for(ctx.db, settings.default_state, first, last)
    half_free = half_days_for(ctx.db, settings.default_state, first, last)
    return render(
        request, "calendar.html", ctx, days=days, rows=rows, holidays=holidays, half_free=half_free, first=first, today=today,
        prev_m=(first - timedelta(days=1)).replace(day=1), next_m=last + timedelta(days=1),
        kind_labels=KIND_LABELS,
        manage={u.id for u in users if can_manage(ctx.user, u) or is_approver_of(ctx.user, u)},
    )
