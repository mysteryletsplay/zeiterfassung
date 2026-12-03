"""Übernahme der Excel-Daten: Startwerte, Arbeitszeitmodell und Abwesenheiten."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy.orm import Session

from app.absences import KIND_LABELS
from app.audit import write_audit
from app.excel_import import ParsedFile
from app.models import Absence, User, WorkSchedule
from app.services import load_absences
from app.timecalc import schedule_for

DAY_KEYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


@dataclass
class Proposal:
    start_date: date
    opening_balance: int
    opening_vacation: float | None
    vacation_per_year: float | None
    excel_saldo: int | None
    used_vacation: float


def propose(pf: ParsedFile, cutoff_month: int) -> Proposal:
    """Startwerte, wenn die Excel bis Ende 'cutoff_month' gilt und das System ab dem Folgetag zählt."""
    nxt = date(pf.year + (cutoff_month == 12), cutoff_month % 12 + 1, 1)
    last_day = nxt - timedelta(days=1)
    used = pf.vacation_days_until(last_day)
    opening_vac = None
    if pf.vacation_year is not None:
        rest = (pf.vacation_carry or 0) + pf.vacation_year - used
        opening_vac = rest if nxt.year == pf.year else rest + pf.vacation_year
    md = pf.months.get(cutoff_month)
    return Proposal(start_date=nxt, opening_balance=pf.saldo_end(cutoff_month), opening_vacation=opening_vac,
                    vacation_per_year=pf.vacation_year, excel_saldo=md.cached_saldo if md else None,
                    used_vacation=used)


def parse_absence_token(token: str) -> tuple[str, date, date]:
    kind, a, b = token.split("|")
    if kind not in KIND_LABELS:
        raise ValueError(kind)
    start, end = date.fromisoformat(a), date.fromisoformat(b)
    if end < start or (end - start).days > 400:
        raise ValueError(token)
    return kind, start, end


def apply(db: Session, *, actor: User, user: User, start_date: date, opening_balance: int,
          opening_vacation: Decimal, vacation_per_year: Decimal | None, schedule: list[int] | None,
          absences: list[tuple[str, date, date]], source: str, ip: str | None) -> dict:
    before = {"balance_start_date": user.balance_start_date.isoformat(),
              "opening_balance_minutes": user.opening_balance_minutes,
              "opening_vacation_days": str(user.opening_vacation_days),
              "vacation_days_per_year": str(user.vacation_days_per_year)}
    user.balance_start_date = start_date
    user.opening_balance_minutes = opening_balance
    user.opening_vacation_days = opening_vacation
    if vacation_per_year is not None:
        user.vacation_days_per_year = vacation_per_year

    schedule_changed = False
    if schedule is not None:
        current = schedule_for(start_date, user.schedules)
        cur = [current.minutes_for_weekday(i) for i in range(7)] if current else None
        if cur != schedule:
            same_day = next((s for s in user.schedules if s.valid_from == start_date), None)
            values = dict(zip(DAY_KEYS, schedule))
            if same_day:
                for k, v in values.items():
                    setattr(same_day, k, v)
            else:
                user.schedules.append(WorkSchedule(valid_from=start_date, **values))
            schedule_changed = True

    created, skipped = 0, []
    for kind, a, b in absences:
        a = max(a, user.entry_date)
        if b < a:
            continue
        clash = load_absences(db, user.id, a, b, ("requested", "approved"))
        if clash:
            skipped.append(f"{KIND_LABELS[kind]} {a.strftime('%d.%m.%Y')}-{b.strftime('%d.%m.%Y')}")
            continue
        db.add(Absence(user_id=user.id, kind=kind, start_date=a, end_date=b, status="approved",
                       note="Import aus Excel", created_by_id=actor.id, decided_by_id=actor.id))
        db.flush()
        created += 1

    summary = {"source": source, "before": before, "start_date": start_date.isoformat(),
               "opening_balance_minutes": opening_balance, "opening_vacation_days": str(opening_vacation),
               "vacation_days_per_year": str(vacation_per_year) if vacation_per_year is not None else None,
               "schedule_changed": schedule_changed, "absences_created": created, "absences_skipped": skipped}
    write_audit(db, "excel_import", actor_id=actor.id, entity_type="user", entity_id=user.id, ip=ip,
                details=summary)
    return summary
