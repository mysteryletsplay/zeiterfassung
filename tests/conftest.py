import os
import re

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://zeit:devpass@localhost:5432/zeit_test")
os.environ["COOKIE_SECURE"] = "false"
os.environ["PUBLIC_ORIGIN"] = ""
os.environ["REQUIRE_2FA_ROLES"] = ""  # einzelne Tests schalten die Pflicht gezielt ein
os.environ["ATTEST_KEY"] = "bnVyLWZ1ZXItdGVzdHMtMzItYnl0ZXMtc2NobHVlc2w="  # nur für Tests
os.environ["SMTP_HOST"] = ""
os.environ["VACATION_CARRYOVER_UNTIL"] = "03-31"

from datetime import date, timedelta  # noqa: E402

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.db import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import User, WorkSchedule  # noqa: E402
from app.security import hash_password, login_limiter  # noqa: E402

PASSWORD = "Sicheres-Passwort-123"
TABLES = ["system_settings", "correction_requests", "absence_documents", "absences", "auth_sessions", "webauthn_credentials", "audit_log", "time_events", "work_schedules", "user_approvers",
          "holidays", "users", "departments"]


@pytest.fixture(scope="session", autouse=True)
def migrated():
    with engine.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    os.environ["MIGRATION_DATABASE_URL"] = os.environ["DATABASE_URL"]
    command.upgrade(Config("alembic.ini"), "head")
    yield


@pytest.fixture(autouse=True)
def clean_db():
    with engine.begin() as c:
        for t in ("audit_log", "time_events"):
            c.execute(text(f"ALTER TABLE {t} DISABLE TRIGGER USER"))
        c.execute(text(f"TRUNCATE {', '.join(TABLES)} RESTART IDENTITY CASCADE"))
        for t in ("audit_log", "time_events"):
            c.execute(text(f"ALTER TABLE {t} ENABLE TRIGGER USER"))
    login_limiter.reset()
    from app import mailer
    mailer.outbox.clear()
    yield


@pytest.fixture
def db():
    s = SessionLocal()
    yield s
    s.close()


def make_user(db, username, role="employee", approvers=(), must_change=False, entry=None, **kw):
    entry = entry or date.today() - timedelta(days=60)
    u = User(
        username=username, email=f"{username}@example.test", first_name=username.capitalize(),
        last_name="Test", personnel_no=kw.pop("personnel_no", username), role=role,
        entry_date=entry, balance_start_date=entry, password_hash=hash_password(PASSWORD),
        must_change_password=must_change, **kw,
    )
    u.schedules = [WorkSchedule(valid_from=entry)]
    u.approvers = list(approvers)
    db.add(u)
    db.commit()
    return u


class Browser:
    """TestClient mit Origin-Header und CSRF-Helfer."""

    def __init__(self):
        self.c = TestClient(app, base_url="http://testserver", headers={"origin": "http://testserver"},
                            follow_redirects=False)

    def get(self, url, **kw):
        return self.c.get(url, **kw)

    def csrf(self, url="/"):
        r = self.c.get(url, follow_redirects=True)
        m = re.search(r'name="csrf_token" value="([^"]+)"', r.text)
        assert m, f"kein CSRF-Token auf {url}"
        return m.group(1)

    def post(self, url, data=None, csrf_from="/", with_csrf=True, **kw):
        data = dict(data or {})
        if with_csrf:
            data["csrf_token"] = self.csrf(csrf_from)
        return self.c.post(url, data=data, **kw)

    def login(self, username, password=PASSWORD):
        return self.c.post("/login", data={"username": username, "password": password})


@pytest.fixture
def browser():
    return Browser()


@pytest.fixture
def make(db):
    def _make(*a, **kw):
        return make_user(db, *a, **kw)
    return _make
