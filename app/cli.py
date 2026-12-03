"""Kommandozeile für die Ersteinrichtung.

  python -m app.cli create-admin --username admin --email it@firma.de \
      --first-name Max --last-name Muster --personnel-no 1
"""
from __future__ import annotations

import argparse
import sys
from datetime import date

from sqlalchemy import select

from app.audit import verify_chain, write_audit
from app.db import SessionLocal
from app.models import User, WorkSchedule
from app.security import generate_initial_password, hash_password


def create_admin(args) -> int:
    with SessionLocal() as db:
        if db.scalar(select(User).where((User.username == args.username.lower())
                                        | (User.email == args.email.lower()))):
            print("Benutzer existiert bereits.", file=sys.stderr)
            return 1
        pw = generate_initial_password()
        today = date.today()
        u = User(
            username=args.username.lower(), email=args.email.lower(), first_name=args.first_name,
            last_name=args.last_name, personnel_no=args.personnel_no, role="admin",
            entry_date=today, balance_start_date=today, password_hash=hash_password(pw),
            must_change_password=True,
        )
        u.schedules = [WorkSchedule(valid_from=today)]
        db.add(u)
        db.flush()
        write_audit(db, "user_create", actor_id=None, entity_type="user", entity_id=u.id,
                    details={"via": "cli", "role": "admin", "username": u.username})
        db.commit()
        print(f"Admin '{u.username}' angelegt. Einmal-Passwort (wird nur jetzt angezeigt): {pw}")
        return 0


def reset_2fa(args) -> int:
    """Notfall: z. B. Admin hat alle Schlüssel verloren."""
    from sqlalchemy import delete

    from app.models import WebAuthnCredential
    from app.security import destroy_all_sessions

    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == args.username.lower()))
        if u is None:
            print("Benutzer nicht gefunden.", file=sys.stderr)
            return 1
        n = db.execute(delete(WebAuthnCredential).where(WebAuthnCredential.user_id == u.id)).rowcount
        destroy_all_sessions(db, u.id)
        write_audit(db, "webauthn_reset", actor_id=None, entity_type="user", entity_id=u.id,
                    details={"via": "cli", "removed": n})
        db.commit()
    print(f"{n} Schlüssel von '{args.username}' entfernt. Beim nächsten Login neu registrieren.")
    return 0


def check_audit(_args) -> int:
    with SessionLocal() as db:
        ok, count, bad = verify_chain(db)
    print(f"{'OK' if ok else 'FEHLER'}: {count} Einträge geprüft" + ("" if ok else f", Bruch bei #{bad}"))
    return 0 if ok else 2


def purge_attests(_args) -> int:
    from app import attest
    from app.services import local_today

    with SessionLocal() as db:
        n = attest.purge(db, local_today())
        db.commit()
    print(f"{n} Attest(e) nach Ablauf der Aufbewahrungsfrist gelöscht.")
    return 0


def setup_code(_args) -> int:
    from app import setup
    with SessionLocal() as db:
        if not setup.needs_setup(db):
            print("Die Ersteinrichtung ist abgeschlossen (es gibt schon Benutzer).", file=sys.stderr)
            return 1
        code = setup.new_code(db)
        db.commit()
    print(code)
    return 0


def backup_ok(_args) -> int:
    """Vom Backup-Skript aufgerufen: Zeitpunkt des letzten erfolgreichen Backups vermerken."""
    from datetime import datetime, timezone

    from app import sysconfig
    with SessionLocal() as db:
        sysconfig.set_marker(db, sysconfig.MARK_BACKUP, datetime.now(timezone.utc).isoformat())
        db.commit()
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m app.cli")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("create-admin", help="Ersten Administrator anlegen")
    a.add_argument("--username", required=True)
    a.add_argument("--email", required=True)
    a.add_argument("--first-name", required=True)
    a.add_argument("--last-name", required=True)
    a.add_argument("--personnel-no", required=True)
    a.set_defaults(func=create_admin)
    r = sub.add_parser("reset-2fa", help="Sicherheitsschlüssel eines Benutzers entfernen (Notfall)")
    r.add_argument("--username", required=True)
    r.set_defaults(func=reset_2fa)
    c = sub.add_parser("check-audit", help="Hash-Kette des Protokolls prüfen")
    c.set_defaults(func=check_audit)
    pa = sub.add_parser("purge-attests", help="Atteste nach Ablauf der Frist löschen (läuft auch automatisch)")
    pa.set_defaults(func=purge_attests)
    sc = sub.add_parser("setup-code", help="Neuen Einrichtungscode für /einrichtung erzeugen (nur ohne Benutzer)")
    sc.set_defaults(func=setup_code)
    bo = sub.add_parser("backup-ok", help="Erfolgreiches Backup vermerken (ruft scripts/backup.sh auf)")
    bo.set_defaults(func=backup_ok)
    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
