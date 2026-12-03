"""E-Mail-Benachrichtigungen (Anträge, Genehmigungen, Krankmeldungen).

Mails werden während einer Anfrage gesammelt (queue) und erst NACH erfolgreichem Commit im
Hintergrund verschickt (flush). Ohne SMTP_HOST wird nichts verschickt; die Mails landen nur im
Log und in einer kleinen In-Memory-Liste (für Tests und zur Kontrolle).
"""
from __future__ import annotations

import logging
import smtplib
import ssl
from collections import deque
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from sqlalchemy.orm import Session

from app.config import settings

log = logging.getLogger("zeiterfassung.mail")

# zuletzt "verschickte" Mails, wenn kein SMTP-Server eingetragen ist
outbox: deque["Mail"] = deque(maxlen=200)


@dataclass
class Mail:
    to: list[str]
    subject: str
    body: str


def _clean(text: str) -> str:
    return " ".join((text or "").split())  # keine Zeilenumbrüche in Kopfzeilen


def queue(db: Session, to: list[str], subject: str, body: str) -> None:
    recipients = sorted({_clean(t) for t in to if t and "@" in t})
    if not recipients:
        return
    footer = "\n\n--\nAutomatische Nachricht der Zeiterfassung. Bitte nicht antworten."
    if settings.public_origin:
        footer = f"\n\n{settings.public_origin}" + footer
    db.info.setdefault("mail_queue", []).append(Mail(recipients, _clean(subject)[:200], body + footer))


def take(db: Session) -> list[Mail]:
    """Gesammelte Mails entnehmen (nach dem Commit aufrufen)."""
    return db.info.pop("mail_queue", [])


def _smtp_config():
    from app import sysconfig
    from app.db import SessionLocal
    with SessionLocal() as db:
        return sysconfig.smtp(db)


def deliver(cfg, mails: list[Mail]) -> None:
    """Verschickt Mails über den angegebenen SMTP-Server. Fehler werden weitergereicht."""
    ctx = ssl.create_default_context(cafile=cfg.ca_file or None)
    if cfg.ca_pem:  # Zertifikat der eigenen Firma zusätzlich zu den üblichen vertrauen
        ctx.load_verify_locations(cadata=cfg.ca_pem)
    if cfg.port == 465:
        smtp = smtplib.SMTP_SSL(cfg.host, cfg.port, context=ctx, timeout=20)
    else:
        smtp = smtplib.SMTP(cfg.host, cfg.port, timeout=20)
    with smtp:
        if cfg.port != 465 and cfg.starttls:
            smtp.starttls(context=ctx)
        if cfg.user:
            smtp.login(cfg.user, cfg.password)
        sender = cfg.sender
        for m in mails:
            msg = EmailMessage()
            msg["From"] = sender
            msg["To"] = ", ".join(m.to)
            msg["Subject"] = m.subject
            msg["Date"] = formatdate(localtime=True)
            msg["Message-ID"] = make_msgid(domain=sender.rsplit("@", 1)[-1].strip("> ") or None)
            msg.set_content(m.body)
            smtp.send_message(msg)


def send(mails: list[Mail]) -> None:
    if not mails:
        return
    try:
        cfg = _smtp_config()
    except Exception:
        log.exception("Mail-Einstellungen nicht lesbar - %d Nachrichten nicht verschickt", len(mails))
        return
    if not cfg.host:
        for m in mails:
            log.info("Kein Mailserver eingetragen - Mail nicht verschickt: %s an %s", m.subject, ", ".join(m.to))
            outbox.append(m)
        return
    try:
        deliver(cfg, mails)
    except Exception:  # Mailprobleme dürfen die Anwendung nicht stören
        log.exception("E-Mail-Versand fehlgeschlagen (%d Nachrichten)", len(mails))
