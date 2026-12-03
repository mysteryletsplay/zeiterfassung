"""Excel-Import der bisherigen Zeitsaldo-Dateien und betriebliche freie Tage (Admin/Personal)."""
from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.absences import KIND_LABELS
from app.audit import write_audit
from app.config import settings
from app.excel_import import MAX_BYTES, MONTH_NAMES, ImportError_, parse
from app.import_service import apply, parse_absence_token, propose
from app.models import Holiday, User
from app.routes.admin import parse_hm
from app.services import local_today
from app.web import Ctx, Forbidden, client_ip, render, staff, staff_csrf

router = APIRouter(prefix="/admin")


def _users(ctx: Ctx) -> list[User]:
    return list(ctx.db.scalars(select(User).order_by(User.last_name, User.first_name)))


def _match(users: list[User], name: str, pno: str) -> User | None:
    if pno:
        for u in users:
            if u.personnel_no == pno:
                return u
    key = " ".join(name.lower().split())
    for u in users:
        if key and key in (f"{u.first_name} {u.last_name}".lower(), f"{u.last_name} {u.first_name}".lower(),
                           f"{u.last_name}, {u.first_name}".lower()):
            return u
    return None


@router.get("/import")
def import_form(request: Request, ctx: Ctx = Depends(staff)):
    return render(request, "admin/import.html", ctx, step="upload", months=MONTH_NAMES)


@router.post("/import/vorschau")
def import_preview(request: Request, file: UploadFile = File(...), stichtag: int = Form(0),
                   ctx: Ctx = Depends(staff_csrf)):
    data = file.file.read(MAX_BYTES + 1)
    try:
        pf = parse(data)
    except ImportError_ as e:
        return render(request, "admin/import.html", ctx, step="upload", months=MONTH_NAMES, error=str(e),
                      status_code=400)
    last = pf.last_month_with_entries() or 1
    today = local_today()
    if not 1 <= stichtag <= 12:
        # Standard: letzter abgeschlossener Monat (bzw. letzter Monat mit Einträgen)
        stichtag = min(last, today.month - 1) if pf.year == today.year and today.month > 1 else last
    prop = propose(pf, stichtag)
    users = _users(ctx)
    match = _match(users, pf.name, pf.personnel_no)
    absences = pf.absences(settings.default_state)
    months = [{"name": MONTH_NAMES[m - 1], "m": m, "md": md, "end": pf.saldo_end(m)}
              for m, md in sorted(pf.months.items())]
    write_audit(ctx.db, "excel_import_preview", actor_id=ctx.user.id, entity_type="file", entity_id=None,
                ip=client_ip(request), details={"year": pf.year, "months": len(pf.months)})
    ctx.db.commit()
    return render(request, "admin/import.html", ctx, step="preview", pf=pf, prop=prop, users=users, match=match,
                  absences=absences, months=months, stichtag=stichtag, month_names=MONTH_NAMES,
                  kind_labels=KIND_LABELS, filename=(file.filename or "")[:120])


def _dec(value: str, label: str, errors: list[str]) -> Decimal | None:
    v = (value or "").strip().replace(",", ".")
    if not v:
        return None
    try:
        d = Decimal(v)
    except InvalidOperation:
        errors.append(f"{label}: keine Zahl")
        return None
    if not Decimal("-100") <= d <= Decimal("400") or d * 2 != int(d * 2):
        errors.append(f"{label}: nur ganze oder halbe Tage")
        return None
    return d


@router.post("/import/uebernehmen")
async def import_apply(request: Request, ctx: Ctx = Depends(staff_csrf)):
    form = await request.form()
    errors: list[str] = []
    try:
        user = ctx.db.get(User, int(str(form.get("user_id", ""))))
    except ValueError:
        user = None
    if user is None:
        errors.append("Bitte einen Mitarbeiter auswählen")
    try:
        start = date.fromisoformat(str(form.get("start_date", "")))
    except ValueError:
        start = None
        errors.append("Stichtag ungültig")
    try:
        opening = parse_hm(str(form.get("opening_balance", "")), signed=True)
    except ValueError:
        opening = 0
        errors.append("Saldo im Format H:MM angeben, z. B. -1:15")
    vac = _dec(str(form.get("opening_vacation", "")), "Resturlaub", errors)
    if vac is None and not errors:
        errors.append("Resturlaub zum Stichtag fehlt")
    per_year = _dec(str(form.get("vacation_per_year", "")), "Urlaubstage pro Jahr", errors)
    schedule = None
    if form.get("apply_schedule"):
        try:
            schedule = [parse_hm(str(form.get(f"s{i}", "0"))) for i in range(7)]
        except ValueError:
            errors.append("Arbeitszeitmodell: Werte im Format H:MM")
    absences = []
    for token in form.getlist("abs")[:500]:
        try:
            absences.append(parse_absence_token(str(token)))
        except ValueError:
            errors.append("Ungültige Abwesenheit in der Liste")
            break
    if user and start and start < user.entry_date:
        errors.append(f"Stichtag liegt vor dem Eintritt ({user.entry_date.strftime('%d.%m.%Y')})")
    if errors:
        return render(request, "error.html", ctx, status_code=400, title="Import nicht übernommen",
                      message="; ".join(errors), back="/admin/import")
    summary = apply(ctx.db, actor=ctx.user, user=user, start_date=start, opening_balance=opening,
                    opening_vacation=vac, vacation_per_year=per_year, schedule=schedule, absences=absences,
                    source=str(form.get("filename", ""))[:120], ip=client_ip(request))
    ctx.db.commit()
    return render(request, "admin/import.html", ctx, step="done", user=user, summary=summary)


# ---------------------------------------------------------------- Betriebliche freie Tage

@router.get("/freie-tage")
def free_days(request: Request, ctx: Ctx = Depends(staff)):
    year = request.query_params.get("jahr", "")
    year = int(year) if year.isdigit() and 2000 <= int(year) <= 2100 else local_today().year
    days = list(ctx.db.scalars(select(Holiday).where(
        Holiday.state == settings.default_state, func.extract("year", Holiday.day) == year).order_by(Holiday.day)))
    from app.holidays import public_holidays
    return render(request, "admin/free_days.html", ctx, year=year, days=days,
                  legal=sorted(public_holidays(settings.default_state, year).items()))


def _add_free_day(request: Request, ctx: Ctx, d: date, name: str, half: bool) -> str | None:
    """Legt einen betrieblich freien Tag an. Gibt eine Fehlermeldung zurück oder None."""
    from app.holidays import public_holidays
    if d in public_holidays(settings.default_state, d.year):
        return f"{d.strftime('%d.%m.%Y')} ist ohnehin ein gesetzlicher Feiertag."
    exists = ctx.db.scalar(select(Holiday).where(Holiday.state == settings.default_state, Holiday.day == d))
    if exists is not None:
        return f"Für den {d.strftime('%d.%m.%Y')} gibt es schon einen Eintrag."
    h = Holiday(state=settings.default_state, day=d, name=name, half_day=half)
    ctx.db.add(h)
    ctx.db.flush()
    write_audit(ctx.db, "free_day_add", actor_id=ctx.user.id, entity_type="holiday", entity_id=h.id,
                ip=client_ip(request), details={"day": d.isoformat(), "name": name, "half_day": half})
    return None


@router.post("/freie-tage")
def free_day_add(request: Request, day: str = Form(...), name: str = Form(..., max_length=100),
                 umfang: str = Form("ganz"), ctx: Ctx = Depends(staff_csrf)):
    try:
        d = date.fromisoformat(day)
    except ValueError:
        raise Forbidden()
    if umfang not in ("ganz", "halb"):
        raise Forbidden()
    name = name.strip()[:100] or "Betrieblich frei"
    try:
        err = _add_free_day(request, ctx, d, name, umfang == "halb")
    except IntegrityError:
        ctx.db.rollback()
        err = "Für diesen Tag gibt es schon einen Eintrag."
    if err:
        ctx.db.rollback()
        return render(request, "error.html", ctx, status_code=400, title="Nicht gespeichert",
                      message=err, back=f"/admin/freie-tage?jahr={d.year}")
    ctx.db.commit()
    return RedirectResponse(f"/admin/freie-tage?jahr={d.year}&ok=saved", status_code=303)


@router.post("/freie-tage/weihnachten")
def free_day_christmas(request: Request, jahr: int = Form(...), ctx: Ctx = Depends(staff_csrf)):
    """Schnellauswahl: Heiligabend und Silvester als halbe freie Tage (sofern Arbeitstag und noch nicht eingetragen)."""
    if not 2000 <= jahr <= 2100:
        raise Forbidden()
    for d, name in ((date(jahr, 12, 24), "Heiligabend"), (date(jahr, 12, 31), "Silvester")):
        if d.weekday() < 5:
            _add_free_day(request, ctx, d, name, True)  # schon vorhanden -> übersprungen
    ctx.db.commit()
    return RedirectResponse(f"/admin/freie-tage?jahr={jahr}&ok=saved", status_code=303)


@router.post("/freie-tage/{holiday_id}/entfernen")
def free_day_remove(request: Request, holiday_id: int, ctx: Ctx = Depends(staff_csrf)):
    h = ctx.db.get(Holiday, holiday_id)
    if h is None:
        raise Forbidden()
    write_audit(ctx.db, "free_day_remove", actor_id=ctx.user.id, entity_type="holiday", entity_id=h.id,
                ip=client_ip(request), details={"day": h.day.isoformat(), "name": h.name, "half_day": h.half_day})
    year = h.day.year
    ctx.db.delete(h)
    ctx.db.commit()
    return RedirectResponse(f"/admin/freie-tage?jahr={year}&ok=saved", status_code=303)
