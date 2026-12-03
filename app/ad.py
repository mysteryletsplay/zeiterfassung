"""Active Directory: Passwortprüfung bei der Anmeldung und einmaliges Einlesen der Mitarbeiter.

Sicherheit:
- Nur verschlüsselt (LDAPS oder StartTLS) mit Zertifikatsprüfung. Klartext-LDAP gibt es nicht.
- Kein Dienstkonto nötig: Beim Import meldet sich der Administrator mit seinem eigenen AD-Konto an.
  Das Passwort wird nur für diese eine Abfrage benutzt und nirgends gespeichert.
- Leere Passwörter werden abgelehnt (ein "simple bind" ohne Passwort wäre beim AD eine anonyme
  Anmeldung, die "erfolgreich" aussieht).
- Alle Werte in Suchfiltern werden maskiert (keine LDAP-Injection).
- Es wird nur gelesen, nie ins AD geschrieben.
"""
from __future__ import annotations

import logging
import ssl
from dataclasses import dataclass, field

from ldap3 import BASE, NONE, SIMPLE, SUBTREE, Connection, Server, Tls
from ldap3.core.exceptions import LDAPException
from ldap3.utils.conv import escape_filter_chars
from ldap3.utils.dn import parse_dn

from app.sysconfig import AdConfig

log = logging.getLogger("zeiterfassung.ad")

ATTRS = ["sAMAccountName", "userPrincipalName", "givenName", "sn", "mail", "employeeID", "employeeNumber",
         "department", "manager", "userAccountControl", "distinguishedName"]
# Pflichtfelder im AD (Anzeige im Import und in der README)
REQUIRED = (("sAMAccountName", "Windows-Benutzername"), ("userPrincipalName", "Anmeldename (UPN)"),
            ("givenName", "Vorname"), ("sn", "Nachname"), ("mail", "E-Mail"),
            ("employeeID", "Personalnummer"))
UAC_DISABLED = 0x2
IN_CHAIN = "1.2.840.113556.1.4.1941"  # LDAP_MATCHING_RULE_IN_CHAIN: auch verschachtelte Gruppen


class AdError(Exception):
    """Fehler, die dem Administrator angezeigt werden dürfen (ohne Passwörter)."""


class AdUnavailable(AdError):
    pass


@dataclass
class AdPerson:
    dn: str
    username: str
    upn: str
    first_name: str
    last_name: str
    email: str
    personnel_no: str
    department: str
    manager_dn: str
    disabled: bool
    manager_username: str = ""
    missing: list[str] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        return not self.missing


# ------------------------------------------------------------------ Verbindung

def _server(cfg: AdConfig) -> Server:
    if cfg.security not in ("ldaps", "starttls"):
        raise AdError("Unverschlüsseltes LDAP ist nicht erlaubt")
    # Standard-SSL-Kontext von Python (TLS >= 1.2) + Prüfung von Zertifikat und Servername
    tls = Tls(validate=ssl.CERT_REQUIRED, ca_certs_data=cfg.ca_pem or None)
    return Server(cfg.server, port=cfg.port, use_ssl=cfg.security == "ldaps", tls=tls, get_info=NONE,
                  connect_timeout=5)


def bind_name(cfg: AdConfig, login: str) -> str:
    """Windows-Benutzername -> UPN. 'benutzer', 'FIRMA\\benutzer' und 'benutzer@firma.local' gehen."""
    login = login.strip()
    if "@" in login:
        return login
    if "\\" in login:
        login = login.split("\\", 1)[1]
    return f"{login}@{cfg.domain}"


def _connect(cfg: AdConfig, user: str, password: str) -> Connection:
    """Öffnet eine verschlüsselte, angemeldete Verbindung. AdError bei falschem Passwort."""
    if not cfg.configured:
        raise AdError("Active Directory ist noch nicht eingerichtet (Admin → Einstellungen)")
    if not password or not user or len(password) > 256 or len(user) > 254:
        raise AdError("Anmeldung am AD fehlgeschlagen")
    conn = Connection(_server(cfg), user=user, password=password, authentication=SIMPLE, auto_bind=False,
                      raise_exceptions=False, receive_timeout=10, read_only=True)
    try:
        conn.open()  # wirft bei Netzwerk-/Zertifikatsfehlern, gibt sonst nichts zurück
        if conn.closed:
            raise AdUnavailable("Domain-Controller nicht erreichbar")
        if cfg.security == "starttls" and not conn.start_tls():
            raise AdUnavailable("StartTLS mit dem Domain-Controller fehlgeschlagen")
        if not conn.bind():
            conn.unbind()
            raise AdError("Anmeldung am AD fehlgeschlagen (Benutzername oder Passwort falsch?)")
    except LDAPException as e:
        log.warning("AD-Verbindung fehlgeschlagen: %s", type(e).__name__)
        raise AdUnavailable("Domain-Controller nicht erreichbar oder Zertifikat ungültig") from None
    return conn


def _explain(exc: Exception) -> str:
    text = str(exc).lower()
    if "certificate" in text or "ssl" in text or "tls" in text:
        return ("Das Zertifikat des Domain-Controllers wird nicht vertraut. Lade unter „Zertifikat der Firma“ das "
                "Stammzertifikat eurer Zertifizierungsstelle hoch und prüfe, ob der Servername genau so im Zertifikat steht.")
    if any(t in text for t in ("name or service not known", "getaddrinfo", "nodename", "invalid server address")):
        return "Der Servername ist unbekannt (DNS). Bitte Schreibweise prüfen oder die IP-Adresse eintragen."
    if "timed out" in text or "timeout" in text:
        return "Keine Antwort vom Domain-Controller. Vermutlich blockiert eine Firewall den Port."
    if "refused" in text:
        return "Der Domain-Controller lehnt die Verbindung auf diesem Port ab (Port oder Verschlüsselung falsch?)."
    return "Domain-Controller nicht erreichbar."


def check_connection(cfg: AdConfig) -> str:
    """Prüft Netzwerk und verschlüsselte Verbindung zum DC, ohne Anmeldung. Gibt eine Erfolgsmeldung zurück
    oder wirft AdError mit einer verständlichen Ursache."""
    if not cfg.server or not cfg.domain:
        raise AdError("Bitte zuerst Domain-Controller und Domäne eintragen und speichern.")
    conn = Connection(_server(cfg), auto_bind=False, raise_exceptions=False, receive_timeout=10, read_only=True)
    try:
        conn.open()
        if conn.closed:
            raise AdError(_explain(Exception(str(conn.last_error or ""))))
        if cfg.security == "starttls" and not conn.start_tls():
            raise AdError("StartTLS wurde vom Domain-Controller abgelehnt. LDAPS (Port 636) versuchen.")
    except LDAPException as e:
        raise AdError(_explain(e)) from None
    finally:
        try:
            conn.unbind()
        except Exception:
            pass
    return f"Verschlüsselte Verbindung zu {cfg.server}:{cfg.port} steht, Zertifikat ist gültig."


def authenticate(cfg: AdConfig, upn: str, password: str) -> bool:
    """Prüft ein Windows-Passwort. False bei falschem Passwort, AdUnavailable wenn der DC nicht antwortet."""
    try:
        conn = _connect(cfg, upn, password)
    except AdUnavailable:
        raise
    except AdError:
        return False
    conn.unbind()
    return True


# ------------------------------------------------------------------ Einlesen

def _first(entry, attr: str) -> str:
    val = entry.get("attributes", {}).get(attr)
    if isinstance(val, list):
        val = val[0] if val else ""
    return "" if val is None else str(val).strip()


def _member_filter(group_dn: str) -> str:
    return (f"(&(objectCategory=person)(objectClass=user)"
            f"(memberOf:{IN_CHAIN}:={escape_filter_chars(group_dn)}))")


def _find_group(conn: Connection, cfg: AdConfig) -> str:
    group = cfg.group
    if not group:
        raise AdError("Keine AD-Gruppe eingetragen (Admin → Einstellungen)")
    if "=" in group:
        try:
            parse_dn(group)
        except Exception:
            raise AdError("AD-Gruppe: ungültiger DN") from None
        conn.search(group, "(objectClass=group)", search_scope=BASE, attributes=["cn"])
    else:
        g = escape_filter_chars(group)
        conn.search(cfg.base_dn, f"(&(objectClass=group)(|(cn={g})(sAMAccountName={g})))",
                    search_scope=SUBTREE, attributes=["cn"], size_limit=2)
    hits = [e for e in conn.response or [] if e.get("type") == "searchResEntry"]
    if len(hits) != 1:
        raise AdError(f"AD-Gruppe „{group}“ nicht (eindeutig) gefunden")
    return hits[0]["dn"]


def _to_person(entry) -> AdPerson:
    uac = _first(entry, "userAccountControl")
    p = AdPerson(
        dn=entry["dn"], username=_first(entry, "sAMAccountName").lower(), upn=_first(entry, "userPrincipalName"),
        first_name=_first(entry, "givenName"), last_name=_first(entry, "sn"), email=_first(entry, "mail").lower(),
        personnel_no=_first(entry, "employeeID") or _first(entry, "employeeNumber"),
        department=_first(entry, "department"), manager_dn=_first(entry, "manager"),
        disabled=bool(uac.isdigit() and int(uac) & UAC_DISABLED),
    )
    values = {"sAMAccountName": p.username, "userPrincipalName": p.upn, "givenName": p.first_name,
              "sn": p.last_name, "mail": p.email, "employeeID": p.personnel_no}
    p.missing = [label for attr, label in REQUIRED if not values[attr]]
    if p.email and "@" not in p.email:
        p.missing.append("E-Mail ungültig")
    # Längen wie in der Datenbank
    for val, limit, label in ((p.username, 64, "Benutzername zu lang"), (p.personnel_no, 32, "Personalnummer zu lang"),
                              (p.first_name, 100, "Vorname zu lang"), (p.last_name, 100, "Nachname zu lang"),
                              (p.email, 254, "E-Mail zu lang"), (p.upn, 254, "UPN zu lang")):
        if len(val) > limit:
            p.missing.append(label)
    return p


def fetch_group(cfg: AdConfig, login: str, password: str) -> list[AdPerson]:
    """Liest alle Mitglieder der AD-Gruppe (auch verschachtelt). Anmeldung mit dem AD-Konto des Admins."""
    conn = _connect(cfg, bind_name(cfg, login), password)
    try:
        group_dn = _find_group(conn, cfg)
        entries = conn.extend.standard.paged_search(cfg.base_dn, _member_filter(group_dn), search_scope=SUBTREE,
                                                    attributes=ATTRS, paged_size=500, generator=False)
        people = [_to_person(e) for e in entries or [] if e.get("type") == "searchResEntry"]
        by_dn = {p.dn.lower(): p.username for p in people}
        unknown = {p.manager_dn for p in people if p.manager_dn and p.manager_dn.lower() not in by_dn}
        for dn in list(unknown)[:500]:  # Vorgesetzte außerhalb der Gruppe: nur den Benutzernamen nachschlagen
            conn.search(dn, "(objectClass=user)", search_scope=BASE, attributes=["sAMAccountName"])
            hit = next((e for e in conn.response or [] if e.get("type") == "searchResEntry"), None)
            if hit is not None:
                by_dn[dn.lower()] = _first(hit, "sAMAccountName").lower()
        for p in people:
            p.manager_username = by_dn.get(p.manager_dn.lower(), "") if p.manager_dn else ""
        return sorted(people, key=lambda p: (p.last_name.lower(), p.first_name.lower()))
    except LDAPException as e:
        log.warning("AD-Abfrage fehlgeschlagen: %s", type(e).__name__)
        raise AdError("Abfrage am AD fehlgeschlagen") from None
    finally:
        conn.unbind()
