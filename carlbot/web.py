"""The web app. One user, one password, everything behind login.

Run with: python -m carlbot.web      (listens on 127.0.0.1 only; put HTTPS in front of it)
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import secrets
import time
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from .brief import CallBrief, Language
from .calls import CallManager
from .config import Settings
from .limits import CallRefused, check_number
from .llm import Claude, ClaudeJudge, Spend
from .offers import ApprovalError, OwnerDesk
from .phrases import describe
from .planner import Planner
from .store import Store

STATIC = Path(__file__).parent / "static"
SESSION_SECONDS = 30 * 86400
COOKIE = "carlbot"
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
                               "img-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
    "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store",
}


class Sessions:
    """Signed cookies. Changing the password or the secret signs everybody out."""

    def __init__(self, password: str, secret: bytes, clock=time.time):
        self._password, self._clock = password.encode(), clock
        self._key = hashlib.sha256(b"session" + secret + self._password).digest()
        self._failures: list[float] = []

    def login(self, password: str) -> str | None:
        """Returns a token. After five wrong tries in five minutes all tries are refused for a while."""
        now = self._clock()
        self._failures = [t for t in self._failures if now - t < 300]
        if len(self._failures) >= 5:
            raise HTTPException(429, "Too many attempts. Wait five minutes.")
        if not hmac.compare_digest(password.encode(), self._password):
            self._failures.append(now)
            return None
        body = f"{int(now + SESSION_SECONDS)}.{secrets.token_hex(8)}"
        return f"{body}.{self._sign(body)}"

    def valid(self, token: str) -> bool:
        body, _, signature = token.rpartition(".")
        if not hmac.compare_digest(self._sign(body).encode(), signature.encode()):
            return False
        return int(body.split(".")[0]) > self._clock()

    def _sign(self, body: str) -> str:
        return hmac.new(self._key, body.encode(), hashlib.sha256).hexdigest()


class Login(BaseModel):
    password: str = Field(max_length=200)


class NewBrief(BaseModel):
    task: str = Field(min_length=3, max_length=4000)
    number: str = Field("", max_length=40)
    name: str = Field("", max_length=100)
    type: Literal["friend", "other"] = "other"
    language: Language = "sv"
    answers: str = Field("", max_length=4000)


class StartCall(BaseModel):
    brief_id: str
    offer_id: str | None = None


class Heard(BaseModel):
    text: str = Field(max_length=2000)


class Decide(BaseModel):
    decision: Literal["approved", "rejected", "countered"]
    counter: int | None = None


class Contact(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    number: str = Field(max_length=40)
    type: Literal["friend", "other"] = "other"
    language: Language = "sv"


def create_app(settings: Settings, planner_for=None, make_model=None, make_judge=None) -> FastAPI:
    secret = settings.require_approval_secret()
    sessions = Sessions(settings.require_password(), secret)
    store = Store(settings.data_dir / "carlbot.db")
    desk = OwnerDesk(secret, db=store.db)
    calls = CallManager(settings, store, desk,
                        planner_for or (lambda spend: Planner(settings.planning_model, spend)),
                        make_model or (lambda spend: Claude(settings.conversation_model, spend)),
                        make_judge or (lambda spend: ClaudeJudge(settings.judge_model, spend)))

    def purge() -> None:
        store.purge(time.time(), settings.retention_days)
        kept = {r[0] for r in store.db.execute("SELECT id FROM briefs")}
        for brief_id in {o.brief_id for o in desk.offers()} - kept:
            desk.forget(brief_id)

    async def purge_hourly() -> None:
        while True:
            await asyncio.sleep(3600)
            purge()

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI):
        calls.recover()
        purge()
        task = asyncio.create_task(purge_hourly())
        yield
        task.cancel()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.calls = calls

    @app.middleware("http")
    async def guard(request: Request, call_next):
        # Another site cannot add this header without permission, so it cannot act as the owner.
        if request.method != "GET" and request.headers.get("x-carlbot") != "1":
            response: Response = JSONResponse({"detail": "Missing header."}, 403)
        else:
            response = await call_next(request)
        response.headers.update(HEADERS)
        return response

    @app.exception_handler(CallRefused)
    @app.exception_handler(ApprovalError)
    @app.exception_handler(ValueError)
    async def refused(_: Request, error: Exception):
        return JSONResponse({"detail": str(error)}, 409)

    async def owner(request: Request) -> None:
        if not sessions.valid(request.cookies.get(COOKIE, "")):
            raise HTTPException(401, "Log in first.")

    @app.get("/")
    async def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/{name}.{kind}")
    async def static(name: Literal["app", "style"], kind: Literal["js", "css"]):
        if not (path := STATIC / f"{name}.{kind}").exists():
            raise HTTPException(404)
        return FileResponse(path)

    @app.post("/api/login")
    async def login(data: Login):
        token = sessions.login(data.password)
        if not token:
            await asyncio.sleep(0.5)
            raise HTTPException(401, "Wrong password.")
        response = JSONResponse({"ok": True})
        response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, httponly=True, secure=True, samesite="strict")
        return response

    @app.post("/api/logout")
    async def logout():
        response = JSONResponse({"ok": True})
        response.delete_cookie(COOKIE)
        return response

    def offer_view(offer) -> dict:
        found = store.brief(offer.brief_id)
        return {"id": offer.id, "brief_id": offer.brief_id, "status": offer.status, "amount": offer.terms.amount,
                "text": describe(offer.terms, found[0].language if found else "sv")}

    def brief_view(brief_id: str) -> dict:
        if not (found := store.brief(brief_id)):
            raise HTTPException(404, "Unknown brief.")
        brief, task, number = found
        return {"brief": brief.model_dump(), "task": task, "number": number, "problems": brief.problems(),
                "approved": store.brief_approved(brief)}

    @app.get("/api/state", dependencies=[Depends(owner)])
    async def state():
        live = calls.live
        return {
            "owner": settings.owner_name, "contacts": store.contacts(), "calls": store.calls(),
            "spent": round(store.spent(time.time() - 86400), 2), "cap": settings.daily_cap_sek,
            "live": live and {"id": live.id, "seconds": int(time.time() - live.started), "language": live.talk.lang,
                              "transcript": live.talk.transcript, "busy": live.lock.locked(),
                              "offers": [offer_view(o) for o in live.talk.offers]},
        }

    @app.post("/api/briefs", dependencies=[Depends(owner)])
    async def new_brief(data: NewBrief):
        if data.number:
            check_number(data.number)
        if store.spent(time.time() - 86400) >= settings.daily_cap_sek:
            raise CallRefused("The daily spending cap is reached.")
        spend = Spend()
        try:
            brief = await calls.planner_for(spend).make_brief(data.task, data.name, data.type, data.language, data.answers)
        except Exception as error:
            raise HTTPException(502, f"The brief could not be written ({type(error).__name__}). "
                                     "Is the API key set?") from error
        finally:
            calls.charge(spend)
        store.save_brief(brief, data.task, data.number)
        return brief_view(brief.id)

    @app.post("/api/briefs/{brief_id}/approve", dependencies=[Depends(owner)])
    async def approve_brief(brief_id: str, seen: CallBrief):
        """The page sends back the brief it showed, so what gets approved is what the owner read."""
        brief_view(brief_id)
        if store.brief(brief_id)[0] != seen:
            raise CallRefused("The brief has changed. Read it again.")
        store.approve_brief(seen)
        return brief_view(brief_id)

    @app.post("/api/calls", dependencies=[Depends(owner)])
    async def start(data: StartCall):
        return {"id": await calls.start_practice(data.brief_id, data.offer_id)}

    @app.post("/api/live/hear", dependencies=[Depends(owner)])
    async def hear(data: Heard):
        await calls.hear(data.text)

    @app.post("/api/live/silence", dependencies=[Depends(owner)])
    async def silence():
        await calls.silence()

    @app.post("/api/live/hangup", dependencies=[Depends(owner)])
    async def hang_up():
        await calls.hang_up()

    @app.post("/api/offers/{offer_id}", dependencies=[Depends(owner)])
    async def decide(offer_id: str, data: Decide):
        await calls.decide(offer_id, data.decision, data.counter)

    @app.get("/api/calls/{call_id}", dependencies=[Depends(owner)])
    async def call(call_id: str):
        found = next((c for c in store.calls() if c["id"] == call_id), None)
        if not found:
            raise HTTPException(404, "Unknown call.")
        return found | {"transcript": store.transcript(call_id),
                        "offers": [offer_view(o) for o in desk.offers() if o.brief_id == found["brief_id"]]}

    @app.delete("/api/calls/{call_id}", dependencies=[Depends(owner)])
    async def delete_call(call_id: str):
        if store.active_call() == call_id:
            raise CallRefused("Hang up before deleting the call.")
        store.delete_call(call_id)
        purge()

    @app.post("/api/contacts", dependencies=[Depends(owner)])
    async def add_contact(data: Contact):
        store.save_contact(data.name, check_number(data.number).e164, data.type, data.language)

    @app.delete("/api/contacts/{contact_id}", dependencies=[Depends(owner)])
    async def delete_contact(contact_id: int):
        store.delete_contact(contact_id)

    return app


def main() -> None:
    import os

    import uvicorn

    app = create_app(Settings.from_env())
    # Request logs would hold ids and addresses, so they stay off.
    uvicorn.run(app, host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8420")), access_log=False)


if __name__ == "__main__":
    main()
