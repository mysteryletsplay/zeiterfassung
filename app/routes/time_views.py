from __future__ import annotations

import calendar
import re
from datetime import date, datetime, timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select

from app.absences import KIND_LABELS as ABSENCE_LABELS
from app.absences import vacation_account
from app import corrections, mailer
from app.models import Absence, CorrectionRequest, TimeEvent, User
from app.services import (
    ALLOWED_NEXT,
    TZ,
    KIND_LABELS,
    StampError,
    balance,
    can_correct,
    can_view,
    current_status,
    day_results,
    load_events,
    local_today,
    now_utc,
    stamp,
    team_of,
    visible_users,
    add_correction,
    void_event,
)
from app.web import Ctx, Forbidden, client_ip, csrf_protected, current, render

router = APIRouter()


def _get_user(ctx: Ctx, user_id: int) -> User:
    target = ctx.db.get(User, user_id)
    if target is None or not can_view(ctx.db, ctx.user, target):
        raise Forbidden()
    return target


def _setup_progress(db, me):
    """Für Administratoren: Fortschritt der Einrichtung, solange sie nicht abgeschlossen ist."""
    from app import setup, sysconfig
    if not me.is_admin or sysconfig.marker(db, sysconfig.MARK_SETUP_DONE):
        return None
    return setup.progress(db, me)


@router.get("/")
def dashboard(request: Request, ctx: Ctx = Depends(current)):
    db, me = ctx.db, ctx.user
    now = now_utc()
    today = local_today(now)
    monday = today - timedelta(days=today.weekday())
    week = day_results(db, me, monday, monday + timedelta(days=6), now)
    today_r = next(r for r in week if r.day == today)
    bal_yesterday = balance(db, me, today - timedelta(days=1), now).minutes
    status = today_r.status
    team = []
    if me.role != "employee":
        members = visible_users(db, me) if me.sees_all else team_of(db, me)
        for u in members:
            if u.id == me.id or not u.is_active:
                continue
            team.append({"user": u, "status": current_status(db, u, now)})
    return render(
        request, "dashboard.html", ctx,
        today=today, today_r=today_r, week=week, status=status,
        allowed=ALLOWED_NEXT[status], labels=KIND_LABELS,
        balance_yesterday=bal_yesterday,
        remaining_today=today_r.target_minutes - today_r.net_minutes,
        break_today=today_r.break_minutes + sum(
            s.seconds // 60 for s in today_r.segments if s.kind == "break" and s.running),
        week_net=sum(r.net_minutes for r in week),
        week_target=sum(r.target_minutes for r in week),
        team=team,
        setup_progress=_setup_progress(db, me),
        error=request.query_params.get("err") == "1",
        vacation=vacation_account(db, me, today.year, today=today),
        absence_labels=ABSENCE_LABELS,
        upcoming=list(db.scalars(select(Absence).where(
            Absence.user_id == me.id, Absence.status.in_(("requested", "approved")),
            Absence.end_date >= today).order_by(Absence.start_date).limit(5))),
    )


@router.post("/stempeln")
def do_stamp(request: Request, kind: str = Form(..., max_length=20), ctx: Ctx = Depends(csrf_protected)):
    try:
        stamp(ctx.db, ctx.user, kind, ip=client_ip(request))
        ctx.db.commit()
    except StampError:
        ctx.db.rollback()
        return RedirectResponse("/?err=1", status_code=303)
    return RedirectResponse("/?ok=stamped", status_code=303)


def _month_params(request: Request) -> tuple[int, int]:
    today = local_today()
    try:
        y = int(request.query_params.get("jahr", today.year))
        m = int(request.query_params.get("monat", today.month))
        if not (2000 <= y <= 2100 and 1 <= m <= 12):
            raise ValueError
    except ValueError:
        y, m = today.year, today.month
    return y, m


@router.get("/monat")
def month_own(request: Request, ctx: Ctx = Depends(current)):
    return _month(request, ctx, ctx.user)


@router.get("/mitarbeiter/{user_id}/monat")
def month_other(request: Request, user_id: int, ctx: Ctx = Depends(current)):
    return _month(request, ctx, _get_user(ctx, user_id))


def _month(request: Request, ctx: Ctx, target: User):
    y, m = _month_params(request)
    first = date(y, m, 1)
    last = date(y, m, calendar.monthrange(y, m)[1])
    now = now_utc()
    days = day_results(ctx.db, target, first, last, now)
    prev_m = (first - timedelta(days=1)).replace(day=1)
    next_m = last + timedelta(days=1)
    return render(
        request, "month.html", ctx,
        target=target, year=y, month=m, days=days,
        sum_net=sum(r.net_minutes for r in days),
        sum_target=sum(r.target_minutes for r in days),
        sum_diff=sum(r.diff_minutes for r in days if r.day < local_today(now)),
        balance_start=balance(ctx.db, target, first - timedelta(days=1), now).minutes,
        balance_end=balance(ctx.db, target, last, now).minutes,
        prev_m=prev_m, next_m=next_m,
        others=visible_users(ctx.db, ctx.user) if ctx.user.role != "employee" else [],
        absence_labels=ABSENCE_LABELS,
        can_correct=can_correct(ctx.user, target),
        today=local_today(now),
    )


def _parse_day(s: str) -> date:
    try:
        return date.fromisoformat(s)
    except ValueError:
        raise Forbidden()


@router.get("/mitarbeiter/{user_id}/tag/{day}")
def day_detail(request: Request, user_id: int, day: str, ctx: Ctx = Depends(current)):
    target = _get_user(ctx, user_id)
    d = _parse_day(day)
    return _render_day(request, ctx, target, d)


def _render_day(request, ctx, target, d, errors=None, status_code=200):
    events = load_events(ctx.db, target.id, d, d, include_voided=True)
    names = {u.id: u.full_name for u in ctx.db.scalars(
        select(User).where(User.id.in_({e.created_by_id for e in events} | {e.voided_by_id for e in events}))
    )}
    result = day_results(ctx.db, target, d, d)[0]
    requests = list(ctx.db.scalars(select(CorrectionRequest).where(
        CorrectionRequest.user_id == target.id, CorrectionRequest.day == d).order_by(CorrectionRequest.id)))
    pending_events = {r.event_id for r in requests if r.status == "requested" and r.event_id}
    own = target.id == ctx.user.id
    return render(request, "day.html", ctx, target=target, day=d, events=events, result=result,
                  labels=KIND_LABELS, names=names, can_correct=can_correct(ctx.user, target),
                  can_request=own and not can_correct(ctx.user, target) and d <= local_today(),
                  requests=requests, pending_events=pending_events, describe=corrections.describe,
                  errors=errors or [], status_code=status_code)


TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


@router.post("/mitarbeiter/{user_id}/tag/{day}/korrektur")
def day_add(
    request: Request, user_id: int, day: str,
    kind: str = Form(..., max_length=20),
    uhrzeit: str = Form(..., max_length=5),
    grund: str = Form(..., max_length=500),
    ctx: Ctx = Depends(csrf_protected),
):
    target = _get_user(ctx, user_id)
    if not can_correct(ctx.user, target):
        raise Forbidden()
    d = _parse_day(day)
    mt = TIME_RE.match(uhrzeit.strip())
    if not mt:
        return _render_day(request, ctx, target, d, ["Uhrzeit im Format HH:MM angeben"], 400)
    local_dt = datetime(d.year, d.month, d.day, int(mt.group(1)), int(mt.group(2)))
    try:
        add_correction(ctx.db, actor=ctx.user, target=target, kind=kind, local_dt=local_dt,
                       reason=grund, ip=client_ip(request))
        ctx.db.commit()
    except StampError as e:
        ctx.db.rollback()
        return _render_day(request, ctx, target, d, [str(e)], 400)
    return RedirectResponse(f"/mitarbeiter/{target.id}/tag/{d.isoformat()}?ok=corr", status_code=303)


@router.post("/mitarbeiter/{user_id}/tag/{day}/storno/{event_id}")
def day_void(
    request: Request, user_id: int, day: str, event_id: int,
    grund: str = Form(..., max_length=500),
    ctx: Ctx = Depends(csrf_protected),
):
    target = _get_user(ctx, user_id)
    if not can_correct(ctx.user, target):
        raise Forbidden()
    d = _parse_day(day)
    ev = ctx.db.get(TimeEvent, event_id)
    if ev is None or ev.user_id != target.id:
        raise Forbidden()
    try:
        void_event(ctx.db, actor=ctx.user, event=ev, reason=grund, ip=client_ip(request))
        ctx.db.commit()
    except StampError as e:
        ctx.db.rollback()
        return _render_day(request, ctx, target, d, [str(e)], 400)
    return RedirectResponse(f"/mitarbeiter/{target.id}/tag/{d.isoformat()}?ok=void", status_code=303)


@router.post("/mitarbeiter/{user_id}/tag/{day}/antrag")
def day_request(
    request: Request, background: BackgroundTasks, user_id: int, day: str,
    aktion: str = Form(..., max_length=8),
    kind: str = Form("", max_length=20),
    uhrzeit: str = Form("", max_length=5),
    event_id: int | None = Form(None),
    grund: str = Form("", max_length=500),
    ctx: Ctx = Depends(csrf_protected),
):
    """Mitarbeiter beantragt eine Korrektur am eigenen Tag."""
    if user_id != ctx.user.id:
        raise Forbidden()
    d = _parse_day(day)
    me = ctx.user
    try:
        if aktion == "add":
            mt = TIME_RE.match(uhrzeit.strip())
            if not mt:
                raise corrections.CorrectionError("Uhrzeit im Format HH:MM angeben")
            corrections.request_add(ctx.db, user=me, day=d, kind=kind, hour=int(mt.group(1)),
                                    minute=int(mt.group(2)), reason=grund, ip=client_ip(request))
        elif aktion == "void":
            ev = ctx.db.get(TimeEvent, event_id) if event_id else None
            if ev is None or ev.user_id != me.id or ev.ts.astimezone(TZ).date() != d:
                raise Forbidden()
            corrections.request_void(ctx.db, user=me, event=ev, reason=grund, ip=client_ip(request))
        else:
            raise Forbidden()
    except corrections.CorrectionError as e:
        ctx.db.rollback()
        return _render_day(request, ctx, me, d, [str(e)], 400)
    ctx.db.commit()
    background.add_task(mailer.send, mailer.take(ctx.db))
    return RedirectResponse(f"/mitarbeiter/{me.id}/tag/{d.isoformat()}?ok=corr_requested", status_code=303)


@router.post("/korrekturantrag/{req_id}/zurueckziehen")
def request_withdraw(request: Request, req_id: int, ctx: Ctx = Depends(csrf_protected)):
    req = ctx.db.get(CorrectionRequest, req_id)
    if req is None or req.user_id != ctx.user.id:
        raise Forbidden()
    try:
        corrections.cancel(ctx.db, actor=ctx.user, req=req, ip=client_ip(request))
    except corrections.CorrectionError as e:
        return _render_day(request, ctx, ctx.user, req.day, [str(e)], 400)
    ctx.db.commit()
    return RedirectResponse(f"/mitarbeiter/{ctx.user.id}/tag/{req.day.isoformat()}?ok=cancelled", status_code=303)


@router.get("/monat/wechseln")
def month_switch(request: Request, ctx: Ctx = Depends(current)):
    try:
        uid = int(request.query_params.get("u", ""))
    except ValueError:
        raise Forbidden()
    target = _get_user(ctx, uid)
    y, m = _month_params(request)
    path = "/monat" if target.id == ctx.user.id else f"/mitarbeiter/{target.id}/monat"
    return RedirectResponse(f"{path}?jahr={y}&monat={m}", status_code=303)
