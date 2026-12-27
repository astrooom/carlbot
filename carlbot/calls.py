"""Runs the one active call: feeds the conversation, times it, asks the owner and saves the result."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable

from .config import Settings
from .engine import Conversation, Hangup, Keys, Say
from .limits import CallGuard
from .llm import Spend
from .offers import Offer, OwnerDesk
from .planner import Planner, Summary, make_report
from .store import Store

log = logging.getLogger("carlbot")


class LiveCall:
    def __init__(self, call_id: str, talk: Conversation, spend: Spend, task: str):
        self.id, self.talk, self.spend, self.task = call_id, talk, spend, task
        self.started = time.time()
        self.lock = asyncio.Lock()  # one turn at a time
        self.timers: list[asyncio.Task] = []
        self.waiting: dict[str, asyncio.Task] = {}  # offers sent to the owner


class CallManager:
    """`make_model` and `make_judge` take a Spend, so tests can pass scripted stand-ins."""

    def __init__(self, settings: Settings, store: Store, desk: OwnerDesk, planner_for: Callable[[Spend], Planner],
                 make_model, make_judge):
        self.settings, self.store, self.desk = settings, store, desk
        self.planner_for, self.make_model, self.make_judge = planner_for, make_model, make_judge
        self.guard = CallGuard(store, settings)
        self.live: LiveCall | None = None
        self.background: set[asyncio.Task] = set()

    def recover(self) -> None:
        """After a crash or restart no call can still be running, so free the slot."""
        if stuck := self.store.active_call():
            self.store.end_call(stuck, time.time(), 0, "interrupted")

    def charge(self, spend: Spend) -> float:
        sek = spend.usd * self.settings.sek_per_usd
        self.store.add_spending(time.time(), sek)
        return sek

    async def start_practice(self, brief_id: str, offer_id: str | None = None) -> str:
        found = self.store.brief(brief_id)
        if not found:
            raise ValueError("Unknown brief.")
        brief, task, _ = found
        approved = None
        if offer_id:
            approved = self.desk.reader().offer(offer_id)
            if not approved or approved.brief_id != brief.id or approved.status != "approved":
                raise ValueError("That offer is not approved.")
        spend = Spend()
        self.guard.authorise_practice(brief)
        call_id = self.store.active_call()
        try:
            talk = Conversation(brief, self.settings.owner_name, self.make_model(spend), self.desk.reader(),
                                self.make_judge(spend), self._offer_sent,
                                lambda who, text: self.store.add_line(call_id, who, text), approved=approved)
        except Exception:
            self.store.end_call(call_id, time.time(), 0, "error")
            raise
        self.live = LiveCall(call_id, talk, spend, task)
        self.live.timers.append(asyncio.create_task(self._time_limit(self.live)))
        return call_id

    async def _run(self, call: LiveCall, actions) -> None:
        async with call.lock:
            async for action in actions:
                # The phone transport will speak these. In practice calls the transcript is the output.
                assert isinstance(action, Say | Keys | Hangup)
        if call.talk.ended:
            await self._finish(call)

    async def hear(self, text: str) -> None:
        call = self._current()
        await self._run(call, call.talk.hear(text))

    async def silence(self) -> None:
        call = self._current()
        await self._run(call, call.talk.silence())

    async def hang_up(self) -> None:
        """The owner's button. Ends at once, without waiting for a turn to finish."""
        call = self._current()
        call.talk.ended = call.talk.ended or "owner_hung_up"
        await self._finish(call)

    async def decide(self, offer_id: str, decision: str, counter: int | None = None) -> None:
        if decision == "countered" and not (self.live and counter and counter > 0):
            raise ValueError("A counter-offer needs an amount and an ongoing call.")
        offer = self.desk.decide(offer_id, decision)
        call = self.live
        if call and offer.brief_id == call.talk.brief.id:
            if timer := call.waiting.pop(offer_id, None):
                timer.cancel()
            await self._run(call, call.talk.owner_decided(offer, counter))

    def _current(self) -> LiveCall:
        if not self.live:
            raise ValueError("No call is in progress.")
        return self.live

    async def _offer_sent(self, offer: Offer) -> None:
        call = self._current()
        for timer in call.waiting.values():  # a newer offer replaces the wait for an older one
            timer.cancel()
        call.waiting = {offer.id: asyncio.create_task(self._owner_timeout(call, offer.id))}

    async def _owner_timeout(self, call: LiveCall, offer_id: str) -> None:
        await asyncio.sleep(self.settings.owner_reply_seconds)
        call.waiting.pop(offer_id, None)
        await self._run(call, call.talk.owner_silent())

    async def _time_limit(self, call: LiveCall) -> None:
        await asyncio.sleep(self.settings.max_call_seconds)
        await self._run(call, call.talk.time_up())

    async def _finish(self, call: LiveCall) -> None:
        if self.live is not call:
            return
        self.live = None
        me = asyncio.current_task()
        for timer in [*call.timers, *call.waiting.values()]:
            if timer is not me:
                timer.cancel()
        self.store.end_call(call.id, time.time(), call.spend.usd * self.settings.sek_per_usd, call.talk.ended)
        task = asyncio.create_task(self._summarise(call))
        self.background.add(task)
        task.add_done_callback(self.background.discard)

    async def _summarise(self, call: LiveCall) -> None:
        spend = Spend()
        try:
            report = await self.planner_for(spend).summarise(call.talk, call.task)
        except Exception as error:  # the records are still worth showing
            log.warning("summary failed: %s", type(error).__name__)
            report = make_report(call.talk, Summary(outcome="The summary could not be written. See the transcript.",
                                                    promises=call.talk.notes.promises,
                                                    open_questions=call.talk.notes.open_questions, next_step=""))
        self.charge(spend)
        self.store.save_summary(call.id, report.model_dump())
