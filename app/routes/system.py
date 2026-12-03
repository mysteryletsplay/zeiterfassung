"""Admin: Einstellungen (AD, Mailserver, Anmeldung) und einmaliger Import der Mitarbeiter aus dem AD."""
from __future__ import annotations

import json
from datetime import date

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select

from app import ad, mailer, sysconfig
from app.audit import write_audit
from app.models import Department, User, WorkSchedule
from app.routes.admin import EMAIL_RE, ROLE_LABELS, USERNAME_RE
from app.security import generate_initial_password, hash_password
from app.services import local_today, now_utc
from app.web import Ctx, admin, admin_csrf, client_ip, render

router = APIRouter(prefix="/admin")

IMPORT_ROLES = ("employee", "manager", "hr")


# ------------------------------------------------------------------ Einstellungen

def _settings_page(request: Request, ctx: Ctx, *, values=None, errors=None, info=None, status_code=200):
    db = ctx.db
    cfg = sysconfig.ad(db)
    rows = sysconfig.stored(db)
    eff = sysconfig.raw_values(db)
    secret_set = {f.key: bool(eff.get(f.key)) for f in sysconfig.FIELDS if f.kind == "secret"}
    shown = {k: ("" if sysconfig.BY_KEY[k].kind == "secret" else v) for k, v in eff.items()}
    if values:
        shown.update(values)
    shown = {k: sysconfig.display_value(sysconfig.BY_KEY[k], v) for k, v in shown.items()}
    local_admins = db.scalar(select(func.count()).select_from(User).where(
        User.role == "admin", User.is_active.is_(True), User.ad_upn.is_(None)))
    return render(request, "admin/settings.html", ctx, status_code=status_code, fields=sysconfig.FIELDS,
                  sections=sysconfig.SECTIONS, values=shown, source=sysconfig.source_of(db), secret_set=secret_set,
                  secrets_possible=sysconfig.secrets_possible(), errors=errors or [], info=info,
                  ad_cfg=cfg, local_admins=local_admins, ca=sysconfig.describe_ca(cfg.ca_pem),
                  smtp_ok=sysconfig.marker(db, sysconfig.MARK_SMTP_OK), ad_ok=sysconfig.marker(db, sysconfig.MARK_AD_OK),
                  ad_users=db.scalar(select(func.count()).select_from(User).where(User.ad_upn.is_not(None))),
                  last_change=max((r.updated_at for r in rows.values()), default=None))


@router.get("/einstellungen")
def settings_page(request: Request, ctx: Ctx = Depends(admin)):
    return _settings_page(request, ctx)


@router.post("/einstellungen")
async def settings_save(request: Request, ctx: Ctx = Depends(admin_csrf)):
    form = await request.form()
    data = {k: str(v) for k, v in form.items() if k != "csrf_token"}
    clean, errors = sysconfig.validate(data)
    secrets: dict[str, str | None] = {}
    for f in sysconfig.FIELDS:
        if f.kind != "secret":
            continue
        if data.get(f"{f.key}__clear") == "on":
            secrets[f.key] = None
        else:
            val = data.get(f.key, "")
            if len(val) > 256 or any(ord(c) < 32 for c in val):
                errors.append(f"{f.label}: ungültige Eingabe")
            elif val and not sysconfig.secrets_possible():
                errors.append("Passwörter können nur gespeichert werden, wenn ATTEST_KEY in der .env gesetzt ist")
            secrets[f.key] = val
    if errors:
        return _settings_page(request, ctx, values=clean, errors=errors, status_code=400)
    changed = sysconfig.save(ctx.db, clean, user_id=ctx.user.id, secrets=secrets)
    if changed:
        write_audit(ctx.db, "settings_change", actor_id=ctx.user.id, entity_type="settings", ip=client_ip(request),
                    details={"changed": changed,
                             "values": {k: clean[k] for k in changed if k in clean}})  # ohne Passwörter
    ctx.db.commit()
    return RedirectResponse("/admin/einstellungen?ok=saved", status_code=303)


@router.post("/einstellungen/testmail")
def settings_testmail(request: Request, ctx: Ctx = Depends(admin_csrf)):
    cfg = sysconfig.smtp(ctx.db)
    if not cfg.host:
        return _settings_page(request, ctx, errors=["Kein Mailserver eingetragen"], status_code=400)
    mail = mailer.Mail([ctx.user.email], "Testmail der Zeiterfassung",
                       "Wenn diese Mail ankommt, sind die Mail-Einstellungen richtig.")
    try:
        mailer.deliver(cfg, [mail])
    except Exception as e:  # Fehlermeldung des Servers anzeigen (enthält keine Passwörter)
        msg = f"{type(e).__name__}: {str(e)[:300]}"
        write_audit(ctx.db, "settings_testmail", actor_id=ctx.user.id, entity_type="settings",
                    ip=client_ip(request), details={"ok": False})
        ctx.db.commit()
        return _settings_page(request, ctx, errors=[f"Testmail fehlgeschlagen – {msg}"], status_code=400)
    write_audit(ctx.db, "settings_testmail", actor_id=ctx.user.id, entity_type="settings",
                ip=client_ip(request), details={"ok": True})
    sysconfig.set_marker(ctx.db, sysconfig.MARK_SMTP_OK, now_utc().isoformat(), ctx.user.id)
    ctx.db.commit()
    return _settings_page(request, ctx, info=f"Testmail an {ctx.user.email} verschickt.")


@router.post("/einstellungen/ad-test")
def settings_ad_test(request: Request, ctx: Ctx = Depends(admin_csrf)):
    cfg = sysconfig.ad(ctx.db)
    try:
        msg = ad.check_connection(cfg)
    except ad.AdError as e:
        write_audit(ctx.db, "settings_ad_test", actor_id=ctx.user.id, entity_type="settings",
                    ip=client_ip(request), details={"ok": False})
        ctx.db.commit()
        return _settings_page(request, ctx, errors=[f"AD-Verbindung fehlgeschlagen: {e}"], status_code=400)
    write_audit(ctx.db, "settings_ad_test", actor_id=ctx.user.id, entity_type="settings",
                ip=client_ip(request), details={"ok": True})
    sysconfig.set_marker(ctx.db, sysconfig.MARK_AD_OK, now_utc().isoformat(), ctx.user.id)
    ctx.db.commit()
    return _settings_page(request, ctx, info=msg)


@router.post("/einstellungen/zertifikat")
async def settings_ca_upload(request: Request, file: UploadFile | None = File(None), pem: str = Form(""),
                             ctx: Ctx = Depends(admin_csrf)):
    data = b""
    if file is not None and file.filename:
        data = await file.read(64 * 1024 + 1)
    elif pem.strip():
        data = pem.strip().encode()[: 64 * 1024 + 1]
    if not data:
        return _settings_page(request, ctx, errors=["Bitte eine Zertifikatsdatei wählen oder den Text einfügen"],
                              status_code=400)
    try:
        pem_text, info = sysconfig.parse_ca(data)
    except sysconfig.SettingsError as e:
        return _settings_page(request, ctx, errors=[str(e)], status_code=400)
    sysconfig.save_ca(ctx.db, pem_text, user_id=ctx.user.id)
    write_audit(ctx.db, "settings_ca_upload", actor_id=ctx.user.id, entity_type="settings", ip=client_ip(request),
                details={"certificates": [{"subject": c["subject"], "until": c["until"].isoformat()} for c in info]})
    ctx.db.commit()
    return RedirectResponse("/admin/einstellungen?ok=saved#zertifikat", status_code=303)


@router.post("/einstellungen/zertifikat/entfernen")
def settings_ca_remove(request: Request, ctx: Ctx = Depends(admin_csrf)):
    sysconfig.save_ca(ctx.db, None, user_id=ctx.user.id)
    write_audit(ctx.db, "settings_ca_remove", actor_id=ctx.user.id, entity_type="settings", ip=client_ip(request))
    ctx.db.commit()
    return RedirectResponse("/admin/einstellungen?ok=saved#zertifikat", status_code=303)


# ------------------------------------------------------------------ AD-Import (einmalig)

def _existing(db) -> dict[str, set[str]]:
    rows = db.execute(select(User.username, User.email, User.personnel_no, User.ad_upn)).all()
    return {"username": {r[0] for r in rows}, "email": {r[1] for r in rows},
            "personnel_no": {r[2] for r in rows}, "upn": {(r[3] or "").lower() for r in rows if r[3]}}


def _status(p: ad.AdPerson, ex: dict[str, set[str]]) -> str:
    if p.username in ex["username"] or p.upn.lower() in ex["upn"]:
        return "exists"
    if p.disabled:
        return "disabled"
    if not p.complete:
        return "incomplete"
    if not USERNAME_RE.match(p.username):
        p.missing.append("Windows-Benutzername enthält Zeichen, die hier nicht erlaubt sind")
        return "incomplete"
    if not EMAIL_RE.match(p.email):
        p.missing.append("E-Mail ungültig")
        return "incomplete"
    if p.email in ex["email"]:
        p.missing.append("E-Mail ist schon bei einem anderen Mitarbeiter eingetragen")
        return "conflict"
    if p.personnel_no in ex["personnel_no"]:
        p.missing.append("Personalnummer ist schon vergeben")
        return "conflict"
    return "new"


@router.get("/ad-import")
def ad_import_form(request: Request, ctx: Ctx = Depends(admin)):
    return render(request, "admin/ad_import.html", ctx, cfg=sysconfig.ad(ctx.db), required=ad.REQUIRED,
                  people=None, today=local_today())


@router.post("/ad-import/vorschau")
def ad_import_preview(request: Request, ad_login: str = Form(..., max_length=254),
                      ad_password: str = Form(..., max_length=256), ctx: Ctx = Depends(admin_csrf)):
    cfg = sysconfig.ad(ctx.db)
    error = None
    people: list[ad.AdPerson] = []
    try:
        people = ad.fetch_group(cfg, ad_login, ad_password)
    except ad.AdError as e:
        error = str(e)
    write_audit(ctx.db, "ad_import_preview", actor_id=ctx.user.id, entity_type="settings", ip=client_ip(request),
                details={"ad_login": ad_login.strip()[:64], "ok": error is None, "count": len(people)})
    if error is None:
        sysconfig.set_marker(ctx.db, sysconfig.MARK_AD_OK, now_utc().isoformat(), ctx.user.id)
    ctx.db.commit()
    if error:
        return render(request, "admin/ad_import.html", ctx, status_code=400, cfg=cfg, required=ad.REQUIRED,
                      people=None, error=error, today=local_today(), ad_login=ad_login[:64])
    ex = _existing(ctx.db)
    managers = {p.manager_username for p in people if p.manager_username}
    rows = []
    for p in people:
        status = _status(p, ex)
        data = {"username": p.username, "upn": p.upn, "first_name": p.first_name, "last_name": p.last_name,
                "email": p.email, "personnel_no": p.personnel_no, "department": p.department,
                "manager": p.manager_username}
        rows.append({"p": p, "status": status, "data": json.dumps(data, ensure_ascii=False),
                     "role": "manager" if p.username in managers else "employee"})
    return render(request, "admin/ad_import.html", ctx, cfg=cfg, required=ad.REQUIRED, people=rows,
                  today=local_today(), roles={r: ROLE_LABELS[r] for r in IMPORT_ROLES},
                  new_count=sum(1 for r in rows if r["status"] == "new"))


def _parse_person(raw: str) -> dict | None:
    try:
        d = json.loads(raw)
    except (ValueError, TypeError):
        return None
    keys = ("username", "upn", "first_name", "last_name", "email", "personnel_no", "department", "manager")
    if not isinstance(d, dict) or any(not isinstance(d.get(k, ""), str) for k in keys):
        return None
    d = {k: d.get(k, "").strip() for k in keys}
    ok = (USERNAME_RE.match(d["username"].lower()) and EMAIL_RE.match(d["email"].lower())
          and 0 < len(d["first_name"]) <= 100 and 0 < len(d["last_name"]) <= 100
          and 0 < len(d["personnel_no"]) <= 32 and "@" in d["upn"] and len(d["upn"]) <= 254
          and len(d["department"]) <= 120 and len(d["manager"]) <= 64)
    if not ok:
        return None
    d["username"], d["email"], d["manager"] = d["username"].lower(), d["email"].lower(), d["manager"].lower()
    return d


@router.post("/ad-import/anlegen")
async def ad_import_create(request: Request, ctx: Ctx = Depends(admin_csrf)):
    form = await request.form()
    db = ctx.db
    cfg = sysconfig.ad(db)
    errors: list[str] = []
    selected = []
    for idx in form.getlist("sel"):
        if not str(idx).isdigit() or int(idx) > 5000:
            continue
        i = int(idx)
        d = _parse_person(str(form.get(f"p_{i}", "")))
        if d is None:
            errors.append(f"Zeile {i + 1}: Daten unvollständig oder ungültig")
            continue
        try:
            d["entry"] = date.fromisoformat(str(form.get(f"entry_{i}", "")))
        except ValueError:
            errors.append(f"{d['first_name']} {d['last_name']}: Eintrittsdatum fehlt")
            continue
        role = str(form.get(f"role_{i}", "employee"))
        d["role"] = role if role in IMPORT_ROLES else "employee"
        selected.append(d)
    if not selected and not errors:
        errors.append("Niemand ausgewählt")
    if errors:
        return render(request, "error.html", ctx, status_code=400, title="Nichts angelegt",
                      message=" · ".join(errors[:10]), back="/admin/ad-import")

    ex = _existing(db)
    created: list[tuple[User, str | None]] = []
    skipped: list[str] = []
    seen: set[str] = set()
    depts = {d.name.lower(): d for d in db.scalars(select(Department))}
    for d in selected:
        name = f"{d['first_name']} {d['last_name']}"
        if (d["username"] in ex["username"] or d["username"] in seen or d["email"] in ex["email"]
                or d["personnel_no"] in ex["personnel_no"] or d["upn"].lower() in ex["upn"]):
            skipped.append(f"{name} (schon vorhanden – wird nicht überschrieben)")
            continue
        seen.add(d["username"])
        ex["email"].add(d["email"])
        ex["personnel_no"].add(d["personnel_no"])
        ex["upn"].add(d["upn"].lower())
        dept = None
        if d["department"]:
            dept = depts.get(d["department"].lower())
            if dept is None:
                dept = Department(name=d["department"][:120])
                db.add(dept)
                depts[d["department"].lower()] = dept
        u = User(username=d["username"], email=d["email"], first_name=d["first_name"], last_name=d["last_name"],
                 personnel_no=d["personnel_no"], ad_upn=d["upn"], role=d["role"], department=dept,
                 entry_date=d["entry"], balance_start_date=d["entry"])
        u.schedules = [WorkSchedule(valid_from=d["entry"])]  # Standard Mo–Fr 8 Std., bei Bedarf anpassen
        password = None
        if cfg.login_via_ad:
            u.password_hash, u.must_change_password = None, False
        else:
            password = generate_initial_password()
            u.password_hash, u.must_change_password = hash_password(password), True
        db.add(u)
        created.append((u, password))
        d["user"] = u
    db.flush()
    # Vorgesetzte aus dem AD-Feld "manager" als Genehmiger eintragen (falls hier vorhanden)
    by_name = {u.username: u for u in db.scalars(select(User))}
    for d in selected:
        u = d.get("user")
        boss = by_name.get(d["manager"]) if d["manager"] else None
        if u is not None and boss is not None and boss.id != u.id:
            u.approvers = [boss]
    ip = client_ip(request)
    for u, _ in created:
        write_audit(db, "user_create", actor_id=ctx.user.id, entity_type="user", entity_id=u.id, ip=ip,
                    details={"source": "ad", "username": u.username, "personnel_no": u.personnel_no,
                             "role": u.role, "approvers": [a.username for a in u.approvers]})
    write_audit(db, "ad_import", actor_id=ctx.user.id, entity_type="settings", ip=ip,
                details={"created": [u.username for u, _ in created], "skipped": len(skipped)})
    db.commit()
    return render(request, "admin/ad_import_done.html", ctx, created=created, skipped=skipped,
                  login_via_ad=cfg.login_via_ad)
