"""Jahresauswertung je Mitarbeiter: Stunden, Saldo, Urlaub, Abwesenheiten, Hinweise nach ArbZG."""
from __future__ import annotations

import io
from dataclasses import dataclass, field
from datetime import date, timedelta

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
from sqlalchemy import select

from app.absences import VacationAccount, vacation_account
from app.audit import write_audit
from app.models import Absence, User
from app.routes.export import _set_text
from app.services import balance, day_results, local_today, now_utc, team_of
from app.timecalc import fmt_minutes
from app.web import Ctx, Forbidden, client_ip, current, render

router = APIRouter()

WARN_KEYS = {
    "pause": ("Pause", "Pause zu kurz"),
    "long": ("> 10 h", "Mehr als 10 Stunden"),
    "rest": ("Ruhezeit", "Ruhezeit nur"),
    "sunday": ("Sonn-/Feiertag", "Arbeit an Sonn-/Feiertag"),
    "missing": ("Gehen fehlt", "'Gehen' fehlt"),
}


@dataclass
class Row:
    user: User
    start: date | None
    end: date | None
    ist: int = 0
    soll: int = 0
    saldo: int = 0
    vacation: VacationAccount | None = None
    sick_days: float = 0
    sick_cases: int = 0
    flex_days: float = 0
    other_days: float = 0
    warnings: dict[str, int] = field(default_factory=dict)

    @property
    def diff(self) -> int:
        return self.ist - self.soll


def report_users(ctx: Ctx) -> list[User]:
    me = ctx.user
    if me.sees_all:
        return list(db_users(ctx))
    if me.role == "manager":
        return team_of(ctx.db, me)
    raise Forbidden()


def db_users(ctx: Ctx):
    return ctx.db.scalars(select(User).order_by(User.last_name, User.first_name))


def build_row(ctx: Ctx, u: User, year: int) -> Row:
    db = ctx.db
    now = now_utc()
    yesterday = local_today(now) - timedelta(days=1)
    start = max(date(year, 1, 1), u.entry_date, u.balance_start_date)
    end = min(date(year, 12, 31), yesterday, u.exit_date or date.max)
    row = Row(user=u, start=start if start <= end else None, end=end if start <= end else None)
    row.vacation = vacation_account(db, u, year)
    row.sick_cases = len([a for a in db.scalars(select(Absence).where(
        Absence.user_id == u.id, Absence.kind == "sick", Absence.status == "approved",
        Absence.start_date <= date(year, 12, 31), Absence.end_date >= date(year, 1, 1)))])
    if row.start is None:
        return row
    for r in day_results(db, u, start, end, now):
        row.ist += r.net_minutes
        row.soll += r.target_minutes
        if r.absence and r.scheduled_minutes > 0:
            value = 0.5 if r.absence_half else 1.0
            if r.absence == "sick":
                row.sick_days += value
            elif r.absence == "flextime":
                row.flex_days += value
            elif r.absence in ("school", "parental"):
                row.other_days += value
        for key, (_, prefix) in WARN_KEYS.items():
            if any(w.startswith(prefix) for w in r.warnings):
                row.warnings[key] = row.warnings.get(key, 0) + 1
    row.saldo = balance(db, u, end, now).minutes
    return row


def _year(request: Request) -> int:
    v = request.query_params.get("jahr", "")
    return int(v) if v.isdigit() and 2000 <= int(v) <= 2100 else local_today().year


def _rows(ctx: Ctx, year: int) -> list[Row]:
    out = []
    for u in report_users(ctx):
        if u.entry_date > date(year, 12, 31) or (u.exit_date and u.exit_date < date(year, 1, 1)):
            continue
        out.append(build_row(ctx, u, year))
    return out


@router.get("/auswertung")
def report(request: Request, ctx: Ctx = Depends(current)):
    year = _year(request)
    rows = _rows(ctx, year)
    return render(request, "report.html", ctx, year=year, rows=rows, warn_keys=WARN_KEYS,
                  show_sick=ctx.user.sees_all, today=local_today())


@router.get("/auswertung.xlsx")
def report_xlsx(request: Request, ctx: Ctx = Depends(current)):
    year = _year(request)
    rows = _rows(ctx, year)
    show_sick = ctx.user.sees_all
    wb = Workbook()
    ws = wb.active
    ws.title = f"Auswertung {year}"
    header = ["Personalnummer", "Nachname", "Vorname", "Zeitraum", "IST", "SOLL", "Differenz", "Saldo",
              "Urlaub Anspruch", "Urlaub genommen", "Urlaub geplant", "Urlaub beantragt", "Urlaub verfügbar",
              "Gleitzeittage"]
    if show_sick:
        header += ["Krankheitstage", "Krankmeldungen", "Schule/Elternzeit (Tage)"]
    header += [label for label, _ in WARN_KEYS.values()]
    for col, h in enumerate(header, start=1):
        _set_text(ws, 1, col, h).font = Font(bold=True)
    for i, r in enumerate(rows, start=2):
        v = r.vacation
        period = f"{r.start.strftime('%d.%m.%Y')}–{r.end.strftime('%d.%m.%Y')}" if r.start else ""
        vals = [r.user.personnel_no, r.user.last_name, r.user.first_name, period, fmt_minutes(r.ist),
                fmt_minutes(r.soll), fmt_minutes(r.diff, True), fmt_minutes(r.saldo, True)]
        if v and v.active:
            vals += [_d(v.entitlement + v.carryover), _d(v.taken), _d(v.planned), _d(v.requested), _d(v.available)]
        else:
            vals += [""] * 5
        vals.append(_d(r.flex_days))
        if show_sick:
            vals += [_d(r.sick_days), str(r.sick_cases), _d(r.other_days)]
        vals += [str(r.warnings.get(k, 0)) for k in WARN_KEYS]
        for col, val in enumerate(vals, start=1):
            _set_text(ws, i, col, val)
    for c in range(1, len(header) + 1):
        ws.column_dimensions[get_column_letter(c)].width = 14
    ws.freeze_panes = "D2"
    buf = io.BytesIO()
    wb.save(buf)
    write_audit(ctx.db, "export", actor_id=ctx.user.id, entity_type="report", entity_id=None,
                ip=client_ip(request), details={"format": "report_xlsx", "year": year})
    ctx.db.commit()
    return Response(buf.getvalue(),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="Auswertung_{year}.xlsx"'})


def _d(x: float) -> str:
    return f"{x:g}".replace(".", ",")
