from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from app.holidays import easter_sunday, public_holidays
from app.timecalc import (
    Event,
    auto_deduction,
    build_day,
    compute_days,
    fmt_minutes,
    required_break,
)

TZ = ZoneInfo("Europe/Berlin")


def t(day: str, hm: str) -> datetime:
    h, m = map(int, hm.split(":"))
    y, mo, d = map(int, day.split("-"))
    return datetime(y, mo, d, h, m, tzinfo=TZ)


def evs(day: str, *pairs):
    return [Event(kind, t(day, hm)) for kind, hm in pairs]


@dataclass
class Sched:
    valid_from: date
    minutes: tuple = (480, 480, 480, 480, 480, 0, 0)

    def minutes_for_weekday(self, wd: int) -> int:
        return self.minutes[wd]


# ---------- Feiertage ----------

def test_easter():
    assert easter_sunday(2026) == date(2026, 4, 5)
    assert easter_sunday(2027) == date(2027, 3, 28)
    assert easter_sunday(2024) == date(2024, 3, 31)


def test_bw_holidays_2026():
    h = public_holidays("BW", 2026)
    assert len(h) == 12
    for d in ["2026-01-01", "2026-01-06", "2026-04-03", "2026-04-06", "2026-05-01",
              "2026-05-14", "2026-05-25", "2026-06-04", "2026-10-03", "2026-11-01",
              "2026-12-25", "2026-12-26"]:
        assert date.fromisoformat(d) in h, d


# ---------- Pausenregeln ----------

@pytest.mark.parametrize("work,brk,expected", [
    (360, 0, 0),      # genau 6 h: keine Pause nötig
    (370, 0, 10),     # 6:10 ohne Pause -> auf 6:00 kappen
    (400, 0, 30),     # 6:40 ohne Pause -> 30 Min
    (400, 30, 0),
    (545, 30, 0),     # 9:05 mit 30 Min -> nach Regel ok? 9:05 > 9h braucht 45 -> 5 Min
])
def test_auto_deduction(work, brk, expected):
    if (work, brk) == (545, 30):
        expected = 5
    assert auto_deduction(work, brk) == expected
    # nach Abzug ist die Regel immer erfüllt
    assert brk + auto_deduction(work, brk) >= required_break(work - auto_deduction(work, brk))


def test_multiple_breaks_and_minute_precision():
    day = "2026-12-01"
    e = evs(day, ("in", "07:31"), ("break_start", "09:30"), ("break_end", "09:45"),
            ("break_start", "12:00"), ("break_end", "12:30"), ("out", "16:17"))
    r = build_day(e, tz=TZ)
    # Arbeit: 7:31-9:30 (119) + 9:45-12:00 (135) + 12:30-16:17 (227) = 481
    assert r.work_minutes == 481
    assert r.break_minutes == 45
    assert r.legal_break_minutes == 45
    assert r.deduction_minutes == 0
    assert r.net_minutes == 481


def test_out_and_in_counts_as_break():
    e = evs("2026-12-01", ("in", "08:00"), ("out", "12:00"), ("in", "12:45"), ("out", "17:00"))
    r = build_day(e, tz=TZ)
    assert r.work_minutes == 495
    assert r.legal_break_minutes == 45
    assert r.deduction_minutes == 0


def test_short_breaks_do_not_count():
    e = evs("2026-12-01", ("in", "08:00"), ("break_start", "10:00"), ("break_end", "10:10"),
            ("break_start", "12:00"), ("break_end", "12:10"), ("out", "16:00"))
    r = build_day(e, tz=TZ)
    assert r.work_minutes == 460
    assert r.legal_break_minutes == 0
    assert r.deduction_minutes == 30
    assert r.net_minutes == 430
    assert any("15 Min" in w for w in r.warnings)


def test_no_auto_break_only_warns():
    e = evs("2026-12-01", ("in", "08:00"), ("out", "16:00"))
    r = build_day(e, tz=TZ, auto_break=False)
    assert r.net_minutes == 480
    assert any("nicht eingehalten" in w for w in r.warnings)


def test_missing_out_in_past_counts_nothing_open():
    e = evs("2026-12-01", ("in", "08:00"), ("break_start", "12:00"), ("break_end", "12:30"))
    r = build_day(e, tz=TZ, now=t("2026-12-02", "08:00"))
    assert r.missing_out
    assert r.work_minutes == 240  # nur der geschlossene Abschnitt
    assert r.status == "off"


def test_running_today_counts_until_now_without_deduction():
    e = evs("2026-12-01", ("in", "08:00"))
    r = build_day(e, tz=TZ, now=t("2026-12-01", "15:00"))
    assert r.status == "working"
    assert r.work_minutes == 420
    assert r.deduction_minutes == 0  # erst nach Feierabend


def test_running_break_status():
    e = evs("2026-12-01", ("in", "08:00"), ("break_start", "12:00"))
    r = build_day(e, tz=TZ, now=t("2026-12-01", "12:20"))
    assert r.status == "break"
    assert r.work_minutes == 240


def test_invalid_sequences_are_ignored_with_warning():
    e = evs("2026-12-01", ("break_end", "07:00"), ("in", "08:00"), ("in", "08:01"), ("out", "12:00"))
    r = build_day(e, tz=TZ)
    assert r.work_minutes == 240
    assert len(r.warnings) == 2


def test_over_10h_warning():
    e = evs("2026-12-01", ("in", "06:00"), ("break_start", "12:00"), ("break_end", "12:45"),
            ("out", "17:00"))
    r = build_day(e, tz=TZ)
    assert r.net_minutes == 615
    assert any("10 Stunden" in w for w in r.warnings)


# ---------- Tage, Soll, Saldo ----------

def test_compute_days_targets_and_holidays():
    events = (
        evs("2026-12-21", ("in", "08:00"), ("break_start", "12:00"), ("break_end", "12:30"), ("out", "16:45"))
        + evs("2026-12-22", ("in", "08:00"), ("out", "14:00"))
    )
    res = compute_days(
        date(2026, 12, 21), date(2026, 12, 27), events,
        schedules=[Sched(date(2026, 1, 1))], holidays=public_holidays("BW", 2026),
        tz=TZ, entry_date=date(2026, 1, 1),
    )
    by = {r.day: r for r in res}
    assert by[date(2026, 12, 21)].diff_minutes == 15
    assert by[date(2026, 12, 22)].diff_minutes == -120
    assert by[date(2026, 12, 25)].target_minutes == 0
    assert by[date(2026, 12, 25)].holiday == "1. Weihnachtsfeiertag"
    assert by[date(2026, 12, 26)].target_minutes == 0  # Samstag + Feiertag
    assert by[date(2026, 12, 23)].target_minutes == 480
    assert sum(r.diff_minutes for r in res) == 15 - 120 - 480 * 2  # 23. und 24. ohne Stempel


def test_schedule_change_and_entry_date():
    s = [Sched(date(2026, 1, 1)), Sched(date(2026, 12, 2), (240, 240, 240, 240, 240, 0, 0))]
    res = compute_days(date(2026, 11, 30), date(2026, 12, 3), [], schedules=s, holidays={},
                       tz=TZ, entry_date=date(2026, 12, 1))
    assert [r.target_minutes for r in res] == [0, 480, 240, 240]


def test_rest_period_warning():
    events = (evs("2026-12-01", ("in", "08:00"), ("out", "22:00"))
              + evs("2026-12-02", ("in", "06:00"), ("out", "10:00")))
    res = compute_days(date(2026, 12, 1), date(2026, 12, 2), events, schedules=[], holidays={},
                       tz=TZ, entry_date=date(2026, 1, 1))
    assert any("Ruhezeit" in w for w in res[1].warnings)


def test_dst_day_is_correct():
    # Zeitumstellung 25.10.2026: 02:00-03:00 doppelt; 01:00 -> 05:00 sind 5 echte Stunden
    e = [Event("in", datetime(2026, 10, 25, 1, 0, tzinfo=TZ)),
         Event("out", datetime(2026, 10, 25, 5, 0, tzinfo=TZ))]
    r = build_day(e, tz=TZ)
    assert r.work_minutes == 300


def test_fmt():
    assert fmt_minutes(0) == "0:00"
    assert fmt_minutes(-75) == "-1:15"
    assert fmt_minutes(75, signed=True) == "+1:15"
