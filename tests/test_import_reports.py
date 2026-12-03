"""Phase 3: Excel-Import, betriebliche freie Tage, Jahresauswertung."""
import io
import re
from datetime import date
from decimal import Decimal

from openpyxl import Workbook, load_workbook
from sqlalchemy import select

from app.excel_import import parse
from app.models import Absence, AuditLog, User
from app.services import day_results
from conftest import Browser

Y = 2025


def login(name):
    b = Browser()
    assert b.login(name).status_code == 303
    return b


def day_row(ws, day, c=None, d=None, e=None, f=None, g=None, h=None):
    row = 16 + day
    for col, v in zip("BCDEFGH", (f"{day:02d}", c, d, e, f, g, h)):
        if v is not None:
            ws[f"{col}{row}"] = v


def template_file() -> bytes:
    """Nachbau der Zeitsaldo-Vorlage mit erfundenen Daten."""
    wb = Workbook()
    wb.active.title = "Anleitung"
    jan = wb.create_sheet("Januar")
    jan["G2"], jan["G3"], jan["G4"], jan["G5"] = 1, Y, "Erika Muster", 4711
    jan["G6"], jan["I6"] = 2, 30  # Übertrag +2:30
    for r in range(7, 11):
        jan[f"G{r}"], jan[f"I{r}"] = 8, 0
    jan["G11"], jan["I11"] = 6, 0  # Freitag 6 h
    for d in range(1, 32):
        jan[f"B{16 + d}"] = f"{d:02d}"
    day_row(jan, 1, "f")
    day_row(jan, 2, 7, 30, 16, 30, 0, 30)  # Do: 8:30 Ist -> +0:30
    day_row(jan, 3, "g")  # Fr: Gleitzeit -> -6:00
    day_row(jan, 6, "u")
    day_row(jan, 7, "u")
    day_row(jan, 8, "k")
    day_row(jan, 9, "f")  # kein Feiertag -> Warnung
    day_row(jan, 10, 8, 0, 14, 0)  # ohne Pause -> zählt in der Vorlage nicht
    feb = wb.create_sheet("Februar")
    feb["G2"], feb["G3"] = 2, "=Januar!G3:J3"
    feb["G6"], feb["I6"] = "=Januar!G12", "=Januar!I12"
    for r in range(7, 12):
        feb[f"G{r}"], feb[f"I{r}"] = f"=Januar!G{r}", f"=Januar!I{r}"
    for d in range(1, 29):
        feb[f"B{16 + d}"] = f"{d:02d}"
    day_row(feb, 3, "u")
    day_row(feb, 4, 7, 0, 15, 0, 0, 30)  # Di: 7:30 -> -0:30
    u = wb.create_sheet(f"Urlaub {Y}")
    u["I5"], u["I6"] = 3, 30
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_parser_reproduces_template_math():
    pf = parse(template_file())
    assert (pf.year, pf.personnel_no, pf.name) == (Y, "4711", "Erika Muster")
    assert pf.schedule == [480, 480, 480, 480, 360, 0, 0]
    assert pf.months[1].carry_override == 150 and pf.months[2].carry_override is None
    assert pf.saldo_end(1) == 150 + 30 - 360
    assert pf.saldo_end(2) == 150 + 30 - 360 - 30
    assert pf.absences() == [("flextime", date(Y, 1, 3), date(Y, 1, 3)), ("vacation", date(Y, 1, 6), date(Y, 1, 7)),
                             ("sick", date(Y, 1, 8), date(Y, 1, 8)), ("vacation", date(Y, 2, 3), date(Y, 2, 3))]
    assert any("09.01." in w for w in pf.warnings)
    assert (pf.vacation_carry, pf.vacation_year) == (3, 30)


def test_parser_rejects_garbage():
    import pytest
    from app.excel_import import ImportError_
    with pytest.raises(ImportError_, match="Keine Excel"):
        parse(b"MZ not a zip")
    wb = Workbook()
    buf = io.BytesIO()
    wb.save(buf)
    with pytest.raises(ImportError_, match="Monatsblätter"):
        parse(buf.getvalue())


def _upload(b, data, stichtag="1"):
    token = b.csrf("/admin/import")
    return b.c.post("/admin/import/vorschau", data={"csrf_token": token, "stichtag": stichtag},
                    files={"file": ("zeitsaldo.xlsx", data, "application/vnd.ms-excel")})


def test_import_preview_and_apply(make, db):
    make("perso", role="hr")
    emp = make("erika", personnel_no="4711", entry=date(Y - 3, 1, 1))
    b = login("perso")
    r = _upload(b, template_file())
    assert r.status_code == 200, r.text
    page = r.text
    assert f'<option value="{emp.id}" selected' in page
    assert 'value="-3:00"' in page  # Saldo Ende Januar
    assert 'value="31"' in page  # 3 + 30 - 2 Urlaubstage im Januar
    assert f'value="{Y}-02-01"' in page
    tokens = re.findall(r'name="abs" value="([^"]+)"', page)
    assert len(tokens) == 4

    form = {"csrf_token": b.csrf("/admin/import"), "user_id": str(emp.id), "start_date": f"{Y}-02-01",
            "opening_balance": "-3:00", "opening_vacation": "31", "vacation_per_year": "30",
            "apply_schedule": "on", "filename": "zeitsaldo.xlsx",
            **{f"s{i}": v for i, v in enumerate(["8:00", "8:00", "8:00", "8:00", "6:00", "0:00", "0:00"])}}
    r = b.c.post("/admin/import/uebernehmen", data={**form, "abs": tokens})
    assert r.status_code == 200 and "Import übernommen" in r.text
    db.expire_all()
    u = db.get(User, emp.id)
    assert u.balance_start_date == date(Y, 2, 1) and u.opening_balance_minutes == -180
    assert u.opening_vacation_days == Decimal("31")
    assert u.schedules[-1].valid_from == date(Y, 2, 1) and u.schedules[-1].fri == 360
    abs_ = list(db.scalars(select(Absence).where(Absence.user_id == emp.id)))
    assert len(abs_) == 4 and all(a.status == "approved" and a.note == "Import aus Excel" for a in abs_)
    assert db.scalar(select(AuditLog).where(AuditLog.action == "excel_import")).details["absences_created"] == 4
    # erneuter Import: Abwesenheiten werden nicht doppelt angelegt
    r = b.c.post("/admin/import/uebernehmen", data={**form, "abs": tokens})
    assert "Übersprungen" in r.text
    assert len(db.scalars(select(Absence)).all()) == 4


def test_import_validation_and_rights(make, db):
    make("admin", role="admin")
    make("chef", role="manager")
    emp = make("erika", personnel_no="4711", entry=date(Y - 3, 1, 1))
    assert login("chef").get("/admin/import").status_code == 403
    b = login("admin")
    r = _upload(b, b"PK\x03\x04kaputt")
    assert r.status_code == 400
    form = {"csrf_token": b.csrf("/admin/import"), "user_id": str(emp.id), "start_date": f"{Y}-02-01",
            "opening_balance": "abc", "opening_vacation": "2,25", "abs": "vacation|2025-01-05|2024-01-01"}
    r = b.c.post("/admin/import/uebernehmen", data=form)
    assert r.status_code == 400 and "H:MM" in r.text and "halbe" in r.text
    db.expire_all()
    assert db.get(User, emp.id).opening_balance_minutes == 0


def test_free_days(make, db):
    make("perso", role="hr")
    emp = make("tom", entry=date(Y - 1, 1, 1))
    b = login("perso")
    d = date(Y, 12, 24)  # Mittwoch
    assert day_results(db, emp, d, d)[0].target_minutes == 480
    r = b.post("/admin/freie-tage", {"day": d.isoformat(), "name": "Heiligabend"}, csrf_from="/admin/freie-tage")
    assert r.status_code == 303
    res = day_results(db, emp, d, d)[0]
    assert res.target_minutes == 0 and res.holiday == "Heiligabend"
    page = b.get(f"/admin/freie-tage?jahr={Y}").text
    hid = re.search(r'/admin/freie-tage/(\d+)/entfernen', page).group(1)
    assert b.post(f"/admin/freie-tage/{hid}/entfernen", {}, csrf_from="/admin/freie-tage").status_code == 303
    assert day_results(db, emp, d, d)[0].target_minutes == 480
    actions = [a.action for a in db.scalars(select(AuditLog))]
    assert "free_day_add" in actions and "free_day_remove" in actions
    assert login("tom").get("/admin/freie-tage").status_code == 403


def test_report_visibility_and_export(make, db):
    chef = make("chef", role="manager")
    make("perso", role="hr")
    make("ina", approvers=[chef])
    make("fremd")
    page = login("chef").get("/auswertung").text
    assert "Ina" in page and "Fremd" not in page and "Krank-" not in page
    hr_page = login("perso").get("/auswertung").text
    assert "Fremd" in hr_page and "Krank-" in hr_page
    assert login("ina").get("/auswertung").status_code == 403
    r = login("perso").get("/auswertung.xlsx")
    assert r.status_code == 200
    ws = load_workbook(io.BytesIO(r.content)).active
    names = [ws.cell(i, 2).value for i in range(2, ws.max_row + 1)]
    assert "Test" in names and "Krankheitstage" in [c.value for c in ws[1]]


def _next_weekday_year(month: int, day: int) -> int:
    y = date.today().year + 1
    while date(y, month, day).weekday() >= 5:
        y += 1
    return y


def test_half_free_day_halves_target_and_vacation(make, db):
    from app.absences import charged_days
    from app.models import Absence
    make("perso", role="hr")
    emp = make("tom", entry=date(2020, 1, 1))
    yy = _next_weekday_year(12, 24)
    d = date(yy, 12, 24)
    b = login("perso")
    r = b.post("/admin/freie-tage", {"day": d.isoformat(), "name": "Heiligabend", "umfang": "halb"},
               csrf_from="/admin/freie-tage")
    assert r.status_code == 303
    res = day_results(db, emp, d, d)[0]
    assert res.target_minutes == 240 and res.half_free == "Heiligabend" and res.holiday is None
    # Urlaub an einem halb freien Tag kostet 0,5 Tage, halber Urlaub dort ebenfalls 0,5
    for half in (False, True):
        a = Absence(user_id=emp.id, kind="vacation", start_date=d, end_date=d, half_day=half)
        a.user = emp
        assert charged_days(db, a) == [(d, 0.5)]
    db.add(Absence(user_id=emp.id, kind="vacation", start_date=d, end_date=d, half_day=True, status="approved"))
    db.commit()
    assert day_results(db, emp, d, d)[0].target_minutes == 0  # Rest des Tages per Urlaub frei
    # doppelter Eintrag und gesetzlicher Feiertag werden abgelehnt
    assert b.post("/admin/freie-tage", {"day": d.isoformat(), "name": "x", "umfang": "ganz"},
                  csrf_from="/admin/freie-tage").status_code == 400
    assert b.post("/admin/freie-tage", {"day": f"{yy}-12-25", "name": "x"},
                  csrf_from="/admin/freie-tage").status_code == 400
    assert "halber Tag frei" in b.get(f"/admin/freie-tage?jahr={yy}").text


def test_christmas_quick_action(make, db):
    from app.models import Holiday
    make("perso", role="hr")
    b = login("perso")
    yy = 2027  # 24.12. Freitag, 31.12. Freitag
    assert b.post("/admin/freie-tage/weihnachten", {"jahr": str(yy)}, csrf_from="/admin/freie-tage").status_code == 303
    assert b.post("/admin/freie-tage/weihnachten", {"jahr": str(yy)}, csrf_from="/admin/freie-tage").status_code == 303
    days = {(h.day, h.half_day) for h in db.scalars(select(Holiday))}
    assert days == {(date(yy, 12, 24), True), (date(yy, 12, 31), True)}
    b2 = login("perso")
    assert b2.post("/admin/freie-tage/weihnachten", {"jahr": "2026"}, csrf_from="/admin/freie-tage").status_code == 303
    assert (date(2026, 12, 24), True) in {(h.day, h.half_day) for h in db.scalars(select(Holiday))}


def test_full_free_day_costs_no_vacation(make, db):
    from app.absences import charged_days
    from app.models import Absence, Holiday
    emp = make("tom", entry=date(2020, 1, 1))
    yy = _next_weekday_year(5, 15)
    d = date(yy, 5, 15)
    db.add(Holiday(state="BW", day=d, name="Brückentag", half_day=False))
    db.commit()
    a = Absence(user_id=emp.id, kind="vacation", start_date=d, end_date=d)
    a.user = emp
    assert charged_days(db, a) == []
    assert day_results(db, emp, d, d)[0].target_minutes == 0
