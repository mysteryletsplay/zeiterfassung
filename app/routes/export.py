from __future__ import annotations

import calendar
import csv
import io
from datetime import date, timedelta

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import select

from app.audit import write_audit
from app.models import User
from app.routes.time_views import _get_user, _month_params
from app.services import balance, day_results, local_today, now_utc
from app.timecalc import DayResult, fmt_minutes
from app.absences import KIND_LABELS as ABSENCE_LABELS
from app.web import MONTHS, WEEKDAYS, Ctx, client_ip, current, staff

router = APIRouter(prefix="/export")

FORMULA_CHARS = ("=", "+", "-", "@", "\t", "\r")


def safe_text(value) -> str:
    """Verhindert Formel-Injection in Excel/CSV (z. B. ein Name '=HYPERLINK(...)')."""
    s = "" if value is None else str(value)
    return "'" + s if s.startswith(FORMULA_CHARS) else s


def _set_text(ws, row: int, col: int, value):
    c = ws.cell(row=row, column=col)
    c.value = "" if value is None else str(value)
    c.data_type = "s"  # niemals als Formel interpretieren
    return c


def _segments_text(r: DayResult) -> str:
    return ", ".join(
        f"{s.start.astimezone(_tz()).strftime('%H:%M')}–{s.end.astimezone(_tz()).strftime('%H:%M')}"
        for s in r.segments if s.kind == "work"
    )


def _notes(r: DayResult) -> list[str]:
    notes = [r.holiday] if r.holiday else []
    if r.half_free:
        notes.append(f"{r.half_free} (halber Tag frei)")
    if r.absence:
        notes.append(ABSENCE_LABELS[r.absence] + (" (halber Tag)" if r.absence_half else ""))
    return notes + r.warnings


def _tz():
    from app.config import settings
    return settings.timezone


def _month_data(ctx: Ctx, target: User, y: int, m: int):
    first = date(y, m, 1)
    last = date(y, m, calendar.monthrange(y, m)[1])
    now = now_utc()
    days = day_results(ctx.db, target, first, last, now)
    start_bal = balance(ctx.db, target, first - timedelta(days=1), now).minutes
    return first, last, days, start_bal


def _closed_diff(days: list[DayResult]) -> int:
    """Differenz nur für abgeschlossene Tage (vor heute)."""
    today = local_today()
    return sum(r.diff_minutes for r in days if r.day < today)


def _filename(target: User, y: int, m: int, ext: str) -> str:
    base = f"Zeitnachweis_{target.personnel_no}_{y}-{m:02d}"
    return "".join(ch for ch in base if ch.isalnum() or ch in "_-") + "." + ext


def _audit_export(ctx: Ctx, request: Request, target_id, kind: str, y: int, m: int):
    write_audit(ctx.db, "export", actor_id=ctx.user.id, entity_type="user", entity_id=target_id,
                ip=client_ip(request), details={"format": kind, "year": y, "month": m})
    ctx.db.commit()


@router.get("/mitarbeiter/{user_id}/monat.xlsx")
def month_xlsx(request: Request, user_id: int, ctx: Ctx = Depends(current)):
    target = _get_user(ctx, user_id)
    y, m = _month_params(request)
    first, last, days, start_bal = _month_data(ctx, target, y, m)

    wb = Workbook()
    ws = wb.active
    ws.title = f"{MONTHS[m - 1]} {y}"
    bold = Font(bold=True)
    _set_text(ws, 1, 1, "Zeitnachweis").font = Font(bold=True, size=14)
    meta = [("Name", target.full_name), ("Personalnummer", target.personnel_no),
            ("Monat", f"{MONTHS[m - 1]} {y}"), ("Übertrag Vormonat", fmt_minutes(start_bal))]
    for i, (k, v) in enumerate(meta, start=2):
        _set_text(ws, i, 1, k).font = bold
        _set_text(ws, i, 2, v)

    header = ["Datum", "Tag", "Arbeitszeiten", "Gearbeitet", "Pause", "Pausenabzug",
              "IST", "SOLL", "Differenz", "Bemerkung"]
    hr = 7
    fill = PatternFill("solid", fgColor="DDE7F0")
    for col, h in enumerate(header, start=1):
        c = _set_text(ws, hr, col, h)
        c.font, c.fill = bold, fill
    row = hr + 1
    for r in days:
        notes = _notes(r)
        vals = [r.day.strftime("%d.%m.%Y"), WEEKDAYS[r.day.weekday()], _segments_text(r),
                fmt_minutes(r.work_minutes), fmt_minutes(r.break_minutes), fmt_minutes(r.deduction_minutes),
                fmt_minutes(r.net_minutes), fmt_minutes(r.target_minutes), fmt_minutes(r.diff_minutes, True),
                "; ".join(n for n in notes if n)]
        for col, v in enumerate(vals, start=1):
            _set_text(ws, row, col, v)
        row += 1
    row += 1
    totals = [("Summe IST", sum(r.net_minutes for r in days)),
              ("Summe SOLL", sum(r.target_minutes for r in days)),
              ("Differenz (abgeschlossene Tage)", _closed_diff(days)),
              ("Saldo", start_bal + _closed_diff(days))]
    for k, v in totals:
        _set_text(ws, row, 1, k).font = bold
        _set_text(ws, row, 2, fmt_minutes(v, signed=not k.startswith("Summe")))
        row += 1
    widths = [12, 5, 34, 11, 9, 12, 9, 9, 10, 50]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    for r in ws.iter_rows(min_row=hr):
        for c in r:
            c.alignment = Alignment(vertical="top")
    ws.freeze_panes = ws.cell(row=hr + 1, column=1)

    buf = io.BytesIO()
    wb.save(buf)
    _audit_export(ctx, request, target.id, "xlsx", y, m)
    return Response(
        buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{_filename(target, y, m, "xlsx")}"'},
    )


def _count(days: list[DayResult], kind: str) -> str:
    """Abwesenheitstage an Arbeitstagen (halbe Tage = 0,5)."""
    n = sum(0.5 if r.absence_half else 1.0 for r in days if r.absence == kind and r.scheduled_minutes > 0)
    return f"{n:g}".replace(".", ",")


def _dec_hours(minutes: int) -> str:
    return f"{minutes / 60:.2f}".replace(".", ",")


@router.get("/mitarbeiter/{user_id}/monat.csv")
def month_csv(request: Request, user_id: int, ctx: Ctx = Depends(current)):
    target = _get_user(ctx, user_id)
    y, m = _month_params(request)
    first, last, days, start_bal = _month_data(ctx, target, y, m)
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["Personalnummer", "Name", "Datum", "Arbeitszeiten", "IST_Std", "SOLL_Std",
                "Differenz_Std", "Pausenabzug_Min", "Bemerkung"])
    for r in days:
        notes = _notes(r)
        w.writerow([safe_text(target.personnel_no), safe_text(target.full_name), r.day.strftime("%d.%m.%Y"),
                    _segments_text(r), _dec_hours(r.net_minutes), _dec_hours(r.target_minutes),
                    _dec_hours(r.diff_minutes), r.deduction_minutes, safe_text("; ".join(notes))])
    _audit_export(ctx, request, target.id, "csv", y, m)
    return Response(
        "﻿" + buf.getvalue(),  # BOM, damit Excel Umlaute korrekt liest
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{_filename(target, y, m, "csv")}"'},
    )


@router.get("/monatsuebersicht.xlsx")
def overview_xlsx(request: Request, ctx: Ctx = Depends(staff)):
    """Alle Mitarbeiter eines Monats – z. B. für die Lohnbuchhaltung."""
    y, m = _month_params(request)
    first = date(y, m, 1)
    last = date(y, m, calendar.monthrange(y, m)[1])
    now = now_utc()
    wb = Workbook()
    ws = wb.active
    ws.title = f"{MONTHS[m - 1]} {y}"
    header = ["Personalnummer", "Nachname", "Vorname", "Abteilung", "SOLL", "IST", "Differenz",
              "Saldo", "Urlaub (Tage)", "Krank (Tage)", "Gleitzeittage", "Tage mit Hinweisen"]
    for col, h in enumerate(header, start=1):
        _set_text(ws, 1, col, h).font = Font(bold=True)
    row = 2
    users = ctx.db.scalars(select(User).order_by(User.last_name, User.first_name))
    for u in users:
        if u.entry_date > last or (u.exit_date and u.exit_date < first):
            continue
        days = day_results(ctx.db, u, first, last, now)
        start_bal = balance(ctx.db, u, first - timedelta(days=1), now).minutes
        diff = _closed_diff(days)
        vals = [u.personnel_no, u.last_name, u.first_name, u.department.name if u.department else "",
                fmt_minutes(sum(r.target_minutes for r in days)), fmt_minutes(sum(r.net_minutes for r in days)),
                fmt_minutes(diff, True), fmt_minutes(start_bal + diff, True),
                _count(days, "vacation"), _count(days, "sick"), _count(days, "flextime"),
                str(sum(1 for r in days if r.warnings))]
        for col, v in enumerate(vals, start=1):
            _set_text(ws, row, col, v)
        row += 1
    for i, w in enumerate([15, 18, 15, 18, 9, 9, 10, 10, 13, 12, 13, 18], start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    buf = io.BytesIO()
    wb.save(buf)
    _audit_export(ctx, request, None, "overview_xlsx", y, m)
    return Response(
        buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="Monatsuebersicht_{y}-{m:02d}.xlsx"'},
    )
