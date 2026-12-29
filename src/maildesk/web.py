"""The private site. It reads the database only: it has no mailbox password, no AI key and no way to send anything."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import auth
from .config import Settings, database_path, load
from .domains import owned
from .store import Store, who_for

HERE = Path(__file__).parent
COOKIE, TICKET = "maildesk", "maildesk_ticket"
OPEN = ("/signin", "/setup", "/static/", "/healthz")
MAX_BODY = 20_000


def create_app(settings: Settings | None = None, store: Store | None = None) -> FastAPI:
    settings = settings or load()
    store = store or Store(database_path())
    keys = auth.Passkeys(store, settings.site_url)
    secure = settings.site_url.startswith("https://")
    site = urlsplit(settings.site_url)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=HERE / "static"))
    pages = Jinja2Templates(directory=HERE / "templates")
    pages.env.filters["reasons"] = json.loads
    pages.env.filters["when"] = lambda s: datetime.fromisoformat(s).astimezone(settings.tz).strftime("%a %d %b, %H:%M")

    @app.middleware("http")
    async def guard(request: Request, call_next) -> Response:
        """Every page is private unless listed in OPEN, and every change must come from the site itself."""
        path = request.url.path
        if request.method not in {"GET", "HEAD"}:
            if request.headers.get("origin") != f"{site.scheme}://{site.netloc}":
                return PlainTextResponse("Refused.", 403)
            if not request.headers.get("content-length", "").isdigit() or int(request.headers["content-length"]) > MAX_BODY:
                return PlainTextResponse("Refused.", 413)
        if not path.startswith(OPEN) and not auth.signed_in(store, request.cookies.get(COOKIE)):
            response: Response = RedirectResponse("/signin", 303)
        else:
            response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; "
            "form-action 'self'; base-uri 'none'; frame-ancestors 'none'")
        response.headers["Referrer-Policy"] = "same-origin"      # "no-referrer" makes browsers hide Origin
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Robots-Tag"] = "noindex"
        if not path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def set_cookie(response: Response, name: str, value: str, seconds: int) -> None:
        response.set_cookie(name, value, max_age=seconds, httponly=True, secure=secure, samesite="lax")

    @app.exception_handler(auth.Refused)
    async def refused(request: Request, error: auth.Refused) -> JSONResponse:
        return JSONResponse({"error": str(error)}, 400)

    @app.get("/healthz")
    def health() -> dict:
        store.one("SELECT 1")
        return {"ok": True}

    # ---------- signing in ----------

    @app.get("/signin", response_class=HTMLResponse)
    def signin(request: Request):
        return pages.TemplateResponse(request, "signin.html", {"setup": False})

    @app.get("/setup", response_class=HTMLResponse)
    def setup(request: Request):
        return pages.TemplateResponse(request, "signin.html", {"setup": True})

    def begin(options: dict, ticket: str) -> JSONResponse:
        response = JSONResponse(options)
        set_cookie(response, TICKET, ticket, int(auth.CHALLENGE.total_seconds()))
        return response

    def finish(body: dict) -> JSONResponse:
        response = JSONResponse(body)
        set_cookie(response, COOKIE, auth.open_session(store), int(auth.SESSION.total_seconds()))
        response.delete_cookie(TICKET)
        return response

    @app.post("/signin/begin")
    def signin_begin():
        return begin(*keys.begin_signin())

    @app.post("/signin/finish")
    def signin_finish(request: Request, credential: dict):
        keys.finish_signin(request.cookies.get(TICKET, ""), credential)
        return finish({"ok": True})

    @app.post("/setup/begin")
    def setup_begin(body: dict):
        return begin(*keys.begin_setup(str(body.get("code", ""))))

    @app.post("/setup/finish")
    def setup_finish(request: Request, credential: dict):
        return finish({"ok": True, "recovery": keys.finish_setup(request.cookies.get(TICKET, ""), credential)})

    @app.post("/signout")
    def signout(request: Request):
        auth.close_session(store, request.cookies.get(COOKIE))
        response = RedirectResponse("/signin", 303)
        response.delete_cookie(COOKIE)
        return response

    # ---------- the mail check ----------

    brand_domains = {owned(d) for domains in settings.protected_brands.values() for d in domains}

    def can_block(row) -> bool:
        """A forged email shows somebody else's address. Blocking that would silence the real sender."""
        who = row["who"]
        return bool(who) and (row["verified"] or not (who in brand_domains or store.replied_to(row["from_addr"])))

    @app.get("/", response_class=HTMLResponse)
    def home():
        return RedirectResponse("/check", 303)

    @app.get("/check", response_class=HTMLResponse)
    def check(request: Request):
        flagged = store.all("SELECT * FROM mail WHERE result IN ('bad','suspicious') AND settled IS NULL "
                            "ORDER BY received_at DESC LIMIT 100")
        return pages.TemplateResponse(request, "check.html", {
            "flagged": [{**dict(r), "can_block": can_block(r)} for r in flagged],
            "cleared": store.all("SELECT * FROM mail WHERE result='safe' AND ai LIKE 'safe:%' AND settled IS NULL "
                                 "ORDER BY received_at DESC LIMIT 20"),
            "suggestions": [{**dict(r), "who": who_for(r["addr"])} for r in store.suggestions()],
            "rules": store.all("SELECT * FROM rules ORDER BY decision DESC, who"),
            "last": store.one("SELECT * FROM runs WHERE kind='full' ORDER BY finished_at DESC LIMIT 1"),
            "spent": store.spent(), "cap": settings.ai.monthly_cap_usd})

    @app.post("/check/mail")
    def settle(mail_id: str = Form(alias="id"), decision: str = Form()):
        """Safe on a verified sender is remembered. On an unverified one it settles this email only,
        because anyone could write under that address."""
        row = store.one("SELECT * FROM mail WHERE id=? AND from_addr IS NOT NULL", mail_id)
        if row and decision in {"safe", "block", "seen"}:
            if (decision == "safe" and row["verified"]) or (decision == "block" and can_block(row)):
                store.decide(row["who"], decision)
                store.run("UPDATE mail SET settled=? WHERE who=? AND settled IS NULL AND verified=?", decision, row["who"],
                          row["verified"])
            store.run("UPDATE mail SET settled=? WHERE id=?", decision, mail_id)
        return RedirectResponse("/check", 303)

    @app.post("/check/sender")
    def sender(addr: str = Form(), decision: str = Form()):
        """Answers a suggestion: only senders the desk itself proposed can be added here."""
        if decision in {"safe", "block", "skip"} and store.one("SELECT 1 FROM senders WHERE addr=?", addr):
            store.decide(who_for(addr) if decision != "skip" else addr, decision)
        return RedirectResponse("/check", 303)

    @app.post("/check/forget")
    def forget(who: str = Form()):
        store.run("DELETE FROM rules WHERE who=?", who)
        return RedirectResponse("/check", 303)

    return app
