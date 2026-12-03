"""Datenmodell.

Grundsätze:
- Stempelzeiten setzt ausschließlich der Server (UTC, timestamptz).
- Nichts wird gelöscht: falsche Stempel werden "storniert" (voided_*) und
  bleiben mit Grund und Bearbeiter sichtbar. Jede Änderung landet zusätzlich
  im hash-verketteten Audit-Log.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Table,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

ROLES = ("employee", "manager", "hr", "admin")
ABSENCE_KINDS = ("vacation", "flextime", "sick", "school", "parental")
ABSENCE_STATUS = ("requested", "approved", "rejected", "cancelled")
EVENT_KINDS = ("in", "break_start", "break_end", "out")
EVENT_SOURCES = ("web", "terminal", "correction", "import")

user_approvers = Table(
    "user_approvers",
    Base.metadata,
    Column("user_id", ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("approver_id", ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    CheckConstraint("user_id <> approver_id", name="ck_approver_not_self"),
)


class Department(Base):
    __tablename__ = "departments"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(f"role IN {ROLES}", name="ck_users_role"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    personnel_no: Mapped[str] = mapped_column(String(32), unique=True)
    first_name: Mapped[str] = mapped_column(String(100))
    last_name: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(254), unique=True)
    # Login-Name (später identisch mit dem AD-sAMAccountName)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str | None] = mapped_column(String(255))
    # Anmeldename im Active Directory (userPrincipalName). Gesetzt + Anmeldung "AD" aktiv
    # -> Passwortprüfung gegen den Domain-Controller statt gegen password_hash.
    ad_upn: Mapped[str | None] = mapped_column(String(254), unique=True)
    role: Mapped[str] = mapped_column(String(16), default="employee")
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"))
    state: Mapped[str] = mapped_column(String(2), default="BW")
    entry_date: Mapped[date] = mapped_column(Date)
    exit_date: Mapped[date | None] = mapped_column(Date)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    vacation_days_per_year: Mapped[Decimal] = mapped_column(Numeric(4, 1), default=Decimal("30"))
    # Startwerte bei Übernahme aus Excel
    balance_start_date: Mapped[date] = mapped_column(Date)
    opening_balance_minutes: Mapped[int] = mapped_column(Integer, default=0)
    opening_vacation_days: Mapped[Decimal] = mapped_column(Numeric(4, 1), default=Decimal("0"))

    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=True)
    password_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    department: Mapped[Department | None] = relationship()
    approvers: Mapped[list["User"]] = relationship(
        secondary=user_approvers,
        primaryjoin=id == user_approvers.c.user_id,
        secondaryjoin=id == user_approvers.c.approver_id,
        order_by="User.last_name",
    )
    schedules: Mapped[list["WorkSchedule"]] = relationship(
        back_populates="user", order_by="WorkSchedule.valid_from", cascade="all, delete-orphan"
    )

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}"

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    @property
    def is_hr(self) -> bool:
        return self.role == "hr"

    @property
    def sees_all(self) -> bool:
        """Administratoren und Personal sehen alle Mitarbeiter."""
        return self.role in ("admin", "hr")


class WorkSchedule(Base):
    """Arbeitszeitmodell: Sollminuten je Wochentag, gültig ab Datum."""

    __tablename__ = "work_schedules"
    __table_args__ = (UniqueConstraint("user_id", "valid_from"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    valid_from: Mapped[date] = mapped_column(Date)
    mon: Mapped[int] = mapped_column(Integer, default=480)
    tue: Mapped[int] = mapped_column(Integer, default=480)
    wed: Mapped[int] = mapped_column(Integer, default=480)
    thu: Mapped[int] = mapped_column(Integer, default=480)
    fri: Mapped[int] = mapped_column(Integer, default=480)
    sat: Mapped[int] = mapped_column(Integer, default=0)
    sun: Mapped[int] = mapped_column(Integer, default=0)

    user: Mapped[User] = relationship(back_populates="schedules")

    def minutes_for_weekday(self, weekday: int) -> int:
        return (self.mon, self.tue, self.wed, self.thu, self.fri, self.sat, self.sun)[weekday]

    @property
    def weekly_minutes(self) -> int:
        return sum(self.minutes_for_weekday(i) for i in range(7))


class TimeEvent(Base):
    """Ein Stempel (Kommen, Pause Start/Ende, Gehen)."""

    __tablename__ = "time_events"
    __table_args__ = (
        CheckConstraint(f"kind IN {EVENT_KINDS}", name="ck_events_kind"),
        CheckConstraint(f"source IN {EVENT_SOURCES}", name="ck_events_source"),
        Index("ix_events_user_ts", "user_id", "ts"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    kind: Mapped[str] = mapped_column(String(16))
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    source: Mapped[str] = mapped_column(String(16), default="web")
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    voided_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    void_reason: Mapped[str | None] = mapped_column(Text)


class Holiday(Base):
    __tablename__ = "holidays"
    __table_args__ = (UniqueConstraint("state", "day"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    state: Mapped[str] = mapped_column(String(2))
    day: Mapped[date] = mapped_column(Date)
    name: Mapped[str] = mapped_column(String(100))
    # True = halber Tag frei (Soll halbiert), False = ganzer Tag frei
    half_day: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")


class WebAuthnCredential(Base):
    """FIDO2-Sicherheitsschlüssel (z. B. YubiKey) als zweiter Faktor."""

    __tablename__ = "webauthn_credentials"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    credential_id: Mapped[bytes] = mapped_column(LargeBinary, unique=True)
    public_key: Mapped[bytes] = mapped_column(LargeBinary)
    sign_count: Mapped[int] = mapped_column(BigInteger, default=0)
    transports: Mapped[str | None] = mapped_column(String(100))
    name: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuthSession(Base):
    """Serverseitige Sitzung. Im Cookie steht nur ein Zufallstoken, hier nur dessen Hash.

    mfa_pending=True: Passwort ist geprüft, der Sicherheitsschlüssel aber noch nicht.
    Eine solche Sitzung darf nur die 2FA-Seiten aufrufen.
    """

    __tablename__ = "auth_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    csrf_token: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ip: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(255))
    mfa_pending: Mapped[bool] = mapped_column(Boolean, default=False)
    # Laufende WebAuthn-Challenge (base64url), nur kurz gültig
    challenge: Mapped[str | None] = mapped_column(String(128))
    challenge_expires: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuditLog(Base):
    """Manipulationssicheres Protokoll: jeder Eintrag enthält den Hash des vorherigen."""

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(64))
    entity_type: Mapped[str | None] = mapped_column(String(64))
    entity_id: Mapped[str | None] = mapped_column(String(64))
    ip: Mapped[str | None] = mapped_column(String(64))
    details: Mapped[dict] = mapped_column(JSONB, default=dict)
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64), unique=True)


class Absence(Base):
    """Abwesenheit: Urlaub, Gleitzeittag, Krank, Schule, Elternzeit.

    Urlaub/Gleitzeittag werden beantragt (requested) und genehmigt; Krank, Schule und
    Elternzeit werden direkt erfasst (approved). Nichts wird gelöscht, nur storniert.
    """

    __tablename__ = "absences"
    __table_args__ = (
        CheckConstraint(f"kind IN {ABSENCE_KINDS}", name="ck_absences_kind"),
        CheckConstraint(f"status IN {ABSENCE_STATUS}", name="ck_absences_status"),
        CheckConstraint("end_date >= start_date", name="ck_absences_dates"),
        CheckConstraint("NOT half_day OR start_date = end_date", name="ck_absences_half"),
        Index("ix_absences_user_dates", "user_id", "start_date", "end_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    kind: Mapped[str] = mapped_column(String(16))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    half_day: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(16), default="requested")
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decided_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str | None] = mapped_column(Text)

    user: Mapped[User] = relationship(foreign_keys=[user_id])


class AbsenceDocument(Base):
    """Attest/AU-Bescheinigung. Inhalt AES-256-GCM-verschlüsselt (Schlüssel nur in der Server-.env).

    Nur die Rolle 'Personal' (hr) darf herunterladen. Nach Ablauf der Frist wird der
    Inhalt gelöscht (data=NULL, deleted_at gesetzt), der Eintrag bleibt als Nachweis.
    """

    __tablename__ = "absence_documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    absence_id: Mapped[int] = mapped_column(ForeignKey("absences.id"), index=True)
    filename: Mapped[str] = mapped_column(String(120))
    content_type: Mapped[str] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    data: Mapped[bytes | None] = mapped_column(LargeBinary)
    uploaded_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CorrectionRequest(Base):
    """Antrag eines Mitarbeiters, einen Stempel nachzutragen (add) oder zu stornieren (void).

    Wird erst durch die Genehmigung eines Vorgesetzten (bzw. Personal/Admin) wirksam; dann
    entsteht eine normale Korrektur (TimeEvent source='correction' bzw. Stornierung).
    """

    __tablename__ = "correction_requests"
    __table_args__ = (
        CheckConstraint("action IN ('add', 'void')", name="ck_corr_action"),
        CheckConstraint(f"status IN {ABSENCE_STATUS}", name="ck_corr_status"),
        CheckConstraint(f"kind IS NULL OR kind IN {EVENT_KINDS}", name="ck_corr_kind"),
        CheckConstraint("(action = 'add' AND kind IS NOT NULL AND ts IS NOT NULL) OR "
                        "(action = 'void' AND event_id IS NOT NULL)", name="ck_corr_fields"),
        Index("ix_corr_user_status", "user_id", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(8))
    day: Mapped[date] = mapped_column(Date)
    kind: Mapped[str | None] = mapped_column(String(20))
    ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    event_id: Mapped[int | None] = mapped_column(ForeignKey("time_events.id"))
    reason: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="requested")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    decided_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str | None] = mapped_column(Text)
    result_event_id: Mapped[int | None] = mapped_column(ForeignKey("time_events.id"))

    user: Mapped[User] = relationship(foreign_keys=[user_id])
    event: Mapped[TimeEvent | None] = relationship(foreign_keys=[event_id])


class SystemSetting(Base):
    """Einstellungen, die der Administrator in der Oberfläche pflegt (AD, Mailserver, Anmeldung).
    Geheimnisse (z. B. SMTP-Passwort) stehen nur verschlüsselt in `value`."""
    __tablename__ = "system_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")
    encrypted: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now())
    updated_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
