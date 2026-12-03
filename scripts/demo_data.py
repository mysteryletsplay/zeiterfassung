"""Legt Demo-Daten an (NUR für Test-/Vorführsysteme, nie in Produktion ausführen)."""
import random
import sys
from datetime import date, datetime, time, timedelta, timezone

from app.config import settings
from app.db import SessionLocal
from app.models import Department, TimeEvent, User, WorkSchedule
from app.security import hash_password
from app.holidays import public_holidays

PW = sys.argv[1] if len(sys.argv) > 1 else "Demo-Passwort-2026!"
TZ = settings.timezone
random.seed(7)

with SessionLocal() as db:
    start = date(2026, 11, 2)
    dept = Department(name="Technik")
    db.add(dept)

    def user(username, first, last, role, no, approvers=(), sched=(480,) * 5 + (0, 0)):
        u = User(username=username, email=f"{username}@firma.example", first_name=first, last_name=last,
                 personnel_no=no, role=role, department=dept, entry_date=start, balance_start_date=start,
                 password_hash=hash_password(PW), must_change_password=False)
        u.schedules = [WorkSchedule(valid_from=start, mon=sched[0], tue=sched[1], wed=sched[2], thu=sched[3],
                                    fri=sched[4], sat=sched[5], sun=sched[6])]
        u.approvers = list(approvers)
        db.add(u)
        return u

    admin = user("admin", "Alex", "Admin", "admin", "1")
    m1 = user("s.berger", "Sandra", "Berger", "manager", "10")
    m2 = user("t.kraus", "Thomas", "Kraus", "manager", "11")
    emps = [user("j.weber", "Julia", "Weber", "employee", "101", [m1, m2]),
            user("l.fischer", "Lukas", "Fischer", "employee", "102", [m1]),
            user("m.yilmaz", "Mehmet", "Yilmaz", "employee", "103", [m1, m2], (360,) * 4 + (240, 0, 0))]
    db.flush()
    hol = public_holidays("BW", 2026)
    today = datetime.now(TZ).date()

    def ev(u, d, hm, kind):
        h, m = hm
        db.add(TimeEvent(user_id=u.id, kind=kind, ts=datetime.combine(d, time(h, m), TZ).astimezone(timezone.utc),
                         source="web", created_by_id=u.id))

    # Gestern bei Mehmet "Gehen" vergessen
    y = today - timedelta(days=1)
    while y.weekday() >= 5 or y in hol:
        y -= timedelta(days=1)

    for u in [m1, m2] + emps:
        d = start
        while d < today:
            if d.weekday() < 5 and d not in hol:
                s = (7, random.randint(15, 59))
                ev(u, d, s, "in")
                ev(u, d, (9, 30), "break_start"); ev(u, d, (9, 45), "break_end")
                ev(u, d, (12, random.randint(0, 15)), "break_start"); ev(u, d, (12, 45), "break_end")
                end_h = 15 if u.schedules[0].mon == 360 else 16
                if not (u is emps[2] and d == y):
                    ev(u, d, (end_h, random.randint(0, 59)), "out")
            d += timedelta(days=1)
    # Heute: Julia arbeitet, Lukas in Pause
    now = datetime.now(TZ)
    ev(emps[0], today, (7, 40), "in")
    ev(emps[1], today, (7, 55), "in"); ev(emps[1], today, (max(8, now.hour - 1), 0), "break_start")
    db.commit()
    print("Demo-Daten angelegt. Benutzer: admin, s.berger, j.weber, ... Passwort:", PW)
