"""App-Fabrik: Middleware, Fehlerbehandlung, Routen."""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware

from app.config import settings
from app.routes import absences, admin, auth, export, importer, reports, security_keys, setup, system, time_views
from app.web import (
    BASE_DIR,
    CsrfFailed,
    Forbidden,
    LoginRequired,
    MfaSetupRequired,
    PasswordChangeRequired,
    render,
)

SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "font-src 'self'; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; "
        "base-uri 'none'; object-src 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
}
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


class SecurityMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        # 1) Origin-Prüfung für alle schreibenden Anfragen (zusätzlich zum CSRF-Token)
        if request.method in UNSAFE_METHODS and not _same_origin(request):
            return PlainTextResponse("Ungültige Herkunft der Anfrage", status_code=403)
        response = await call_next(request)
        for k, v in SECURITY_HEADERS.items():
            response.headers.setdefault(k, v)
        if not request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store"
        if settings.cookie_secure:
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        return response


def _same_origin(request: Request) -> bool:
    origin = request.headers.get("origin")
    if not origin or origin == "null":
        ref = request.headers.get("referer")
        if not ref:
            return False
        parts = urlsplit(ref)
        origin = f"{parts.scheme}://{parts.netloc}"
    if settings.public_origin:
        return origin == settings.public_origin
    return urlsplit(origin).netloc == request.headers.get("host")


log = logging.getLogger("zeiterfassung")


def housekeeping() -> None:
    """Abgelaufene Sitzungen und Atteste nach Ablauf der Aufbewahrungsfrist entfernen."""
    from app import attest
    from app.db import SessionLocal
    from app.security import purge_expired_sessions
    from app.services import local_today

    try:
        with SessionLocal() as db:
            n = attest.purge(db, local_today())
            purge_expired_sessions(db)
            db.commit()
        if n:
            log.info("%d Attest(e) nach Ablauf der Aufbewahrungsfrist gelöscht", n)
    except Exception:
        log.exception("Aufräumen fehlgeschlagen")


def first_run_code() -> None:
    """Noch kein Benutzer? Dann Einrichtungscode erzeugen und ins Log schreiben (install.sh zeigt ihn an)."""
    from app import setup
    from app.db import SessionLocal

    try:
        with SessionLocal() as db:
            code = setup.ensure_code_on_startup(db)
        if code:
            log.warning("ERSTEINRICHTUNG: Im Browser /einrichtung öffnen, Einrichtungscode: %s", code)
    except Exception:
        log.exception("Einrichtungscode konnte nicht erzeugt werden")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await asyncio.to_thread(first_run_code)

    async def loop():
        while True:
            await asyncio.to_thread(housekeeping)
            await asyncio.sleep(6 * 3600)

    task = asyncio.create_task(loop())
    try:
        yield
    finally:
        task.cancel()


def create_app() -> FastAPI:
    app = FastAPI(title="Zeiterfassung", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.add_middleware(SecurityMiddleware)
    app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")

    @app.exception_handler(LoginRequired)
    async def _login(request: Request, exc):
        return RedirectResponse("/login", status_code=303)

    @app.exception_handler(PasswordChangeRequired)
    async def _pw(request: Request, exc):
        return RedirectResponse("/passwort", status_code=303)

    @app.exception_handler(MfaSetupRequired)
    async def _mfa_setup(request: Request, exc):
        return RedirectResponse("/sicherheit", status_code=303)

    @app.exception_handler(Forbidden)
    async def _forbidden(request: Request, exc):
        return render(request, "error.html", None, status_code=403,
                      title="Keine Berechtigung", message="Für diese Seite fehlen dir die Rechte.")

    @app.exception_handler(CsrfFailed)
    async def _csrf(request: Request, exc):
        return render(request, "error.html", None, status_code=403, title="Sitzung abgelaufen",
                      message="Das Formular ist abgelaufen. Bitte Seite neu laden und erneut versuchen.")

    @app.exception_handler(404)
    async def _404(request: Request, exc):
        return render(request, "error.html", None, status_code=404, title="Nicht gefunden",
                      message="Diese Seite gibt es nicht.")

    @app.get("/healthz", include_in_schema=False)
    def healthz():
        return PlainTextResponse("ok")

    app.include_router(auth.router)
    app.include_router(time_views.router)
    app.include_router(admin.router)
    app.include_router(system.router)
    app.include_router(setup.router)
    app.include_router(export.router)
    app.include_router(security_keys.router)
    app.include_router(absences.router)
    app.include_router(importer.router)
    app.include_router(reports.router)
    return app


app = create_app()
