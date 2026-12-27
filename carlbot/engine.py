"""One conversation, independent of how the words arrive: the simulator and the phone both use this class.

Everything the other person says goes to `hear`. What comes back is a stream of Say, Keys and Hangup actions.
Nothing is spoken that has not passed the gate or been written by code.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field

from . import detect
from .brief import CallBrief, normalise
from .gate import Judge, SpeechGate
from .llm import ConversationModel, ToolCall, Turn
from .numbers import amounts
from .offers import ApprovalError, ApprovalReader, Offer, Terms
from .phrases import describe, line
from .prompts import TOOLS, conversation_prompt


@dataclass(frozen=True)
class Say:
    text: str
    lang: str


@dataclass(frozen=True)
class Keys:
    keys: str


@dataclass(frozen=True)
class Hangup:
    reason: str


Action = Say | Keys | Hangup
MAX_STEPS = 5  # model requests per turn, so a confused model cannot loop


@dataclass
class Notes:
    promises: list[str] = field(default_factory=list)
    facts: list[str] = field(default_factory=list)
    open_questions: list[str] = field(default_factory=list)
    blocked: list[tuple[str, str]] = field(default_factory=list)  # (sentence, reason), for review


_ABBREVIATIONS = ("kl.", "ca.", "t.ex.", "bl.a.", "osv.", "nr.", "mr.", "mrs.", "dr.", "a.m.", "p.m.")


def split_sentences(buffer: str, final: bool = False) -> tuple[list[str], str]:
    """Cut finished sentences off the front of the buffer. Figures such as 210.000 stay whole."""
    done, start = [], 0
    for m in re.finditer(r"[.!?]+(?=\s)|\n+", buffer):
        piece = buffer[start:m.end()].strip()
        if piece.lower().endswith(_ABBREVIATIONS):
            continue
        if piece:
            done.append(piece)
        start = m.end()
    rest = buffer[start:]
    if final and rest.strip():
        done.append(rest.strip())
        rest = ""
    return done, rest


class Conversation:
    def __init__(self, brief: CallBrief, owner: str, model: ConversationModel, approvals: ApprovalReader,
                 judge: Judge | None = None, notify_owner: Callable[[Offer], Awaitable[None]] | None = None,
                 log: Callable[[str, str], None] | None = None, introduce_as_ai: bool = False,
                 approved: Offer | None = None):
        if problems := brief.problems():
            raise ValueError(problems[0])
        self.brief, self.owner, self.model, self.approvals = brief, owner, model, approvals
        self.notify_owner = notify_owner
        self.introduce_as_ai = introduce_as_ai
        self.gate = SpeechGate(brief, owner, judge)
        self.lang = brief.language
        self.system = conversation_prompt(brief, owner)
        self.messages: list[dict] = []
        self.notes = Notes()
        self.offers: list[Offer] = []
        self.transcript: list[tuple[str, str]] = []
        self.ended: str | None = None
        self.accepted: Offer | None = None
        self._log = log
        self._system_notes: list[str] = []
        self._confirming: Offer | None = None  # approved offer that was just read back
        self._opened = False
        self._silences = 0
        self._approved = approved  # set when calling back to accept an offer the owner has approved since

    # ------------------------------------------------------------------ input

    async def hear(self, text: str, lang: str | None = None) -> AsyncIterator[Action]:
        text = text.strip()
        if self.ended or not text:
            return
        self._record("other", text)
        self._silences = 0
        self.gate.hear(text)

        if detect.is_voicemail(text) and len(self.transcript) < 6:
            async for action in self._close("voicemail", "voicemail"):
                yield action
            return
        if detect.is_hold(text):
            return  # stay quiet on the line; the call timer still runs
        if detect.is_wrong_number(text) and len(self.transcript) < 8:
            async for action in self._close("wrong_number", "wrong_number"):
                yield action
            return
        spoken = lang or detect.language_of(text)
        if spoken in ("sv", "en") and spoken != self.lang:
            self.lang = spoken
            self._system_notes.append(f"The other person now speaks {'Swedish' if spoken == 'sv' else 'English'}. "
                                      "Continue in that language.")

        if self._confirming:
            async for action in self._finish_confirmation(text):
                yield action
            if not self._system_notes:
                return
        menu = detect.is_menu(text)
        if menu:
            self._system_notes.append("This is an automated menu. Use press_keys with the best choice and say nothing.")
        elif not self._opened:
            self._opened = True
            opening = line("opening_ai" if self.introduce_as_ai else "opening", self.lang, self.owner)
            yield self._say(opening)
            self._system_notes.append(f"You have just said: \"{opening}\" Your words follow directly after that. Do not "
                                      "greet them or say who you are calling for again. Go straight to why you are calling.")
            if self._approved:
                self._system_notes.append(
                    f"You are calling back. Since the last call {self.owner} approved offer {self._approved.id}: "
                    f"{describe(self._approved.terms, self.lang)}. Say you are calling back about it, make sure you have "
                    "the right person, then call confirm_approved_offer with that id.")
        if not menu and detect.asks_if_ai(text):
            answer = line("is_ai", self.lang, self.owner)
            yield self._say(answer)
            self._system_notes.append(f"They asked if you are an AI and you have just answered: \"{answer}\" Do not answer "
                                      "that again. Carry on with the rest.")

        self.messages.append({"role": "user", "content": f"<other_person>{_plain(text)}</other_person>"})
        async for action in self._think(silent=menu):
            yield action

    async def silence(self) -> AsyncIterator[Action]:
        """Call after several seconds in which nobody spoke."""
        if self.ended:
            return
        self._silences += 1
        if self._silences >= 3:
            async for action in self._close("goodbye", "silence"):
                yield action
        elif self._opened:
            yield self._say(line("still_there", self.lang, self.owner))

    async def owner_decided(self, offer: Offer, counter: int | None = None) -> AsyncIterator[Action]:
        """The owner answered during the call. The offer's status was already set at the owner's desk."""
        if self.ended:
            return
        if offer.status == "approved":
            # Code does this alone: it is faster, and a model may distrust or misread the approval.
            result, actions = self._read_back(offer.id)
            for action in actions:
                yield action
            if actions:
                self._system_notes.append(f"{self.owner} approved offer {offer.id}. You have just read the terms back: "
                                          f"\"{actions[0].text}\"")
                return
            note = f"Offer {offer.id} could not be confirmed: {result} Tell them {self.owner} will be in touch."
        elif offer.status == "countered" and counter:
            self.gate.allow_amount(counter)
            note = (f"{self.owner} did not accept offer {offer.id} and suggests {counter} {offer.terms.currency}. "
                    f"Propose that amount. If they agree, report it as a new offer; {self.owner} still has to approve it.")
        else:
            note = f"{self.owner} said no to offer {offer.id}. Say so politely, and ask if they can do better."
        async for action in self._instruct(note):
            yield action

    async def owner_silent(self) -> AsyncIterator[Action]:
        """The owner did not answer in time: end politely."""
        async for action in self._close("goodbye", "needs_owner"):
            yield action

    async def time_up(self) -> AsyncIterator[Action]:
        async for action in self._close("goodbye", "time_limit"):
            yield action

    def interrupted(self, heard_part: str) -> None:
        """The other person talked over us. Tell the model how much of its reply was actually heard."""
        self._system_notes.append(f"You were interrupted. They only heard: \"{_plain(heard_part)}\"")

    # --------------------------------------------------------------- thinking

    async def _instruct(self, note: str) -> AsyncIterator[Action]:
        self.messages.append({"role": "user", "content": "(The other person is waiting on the line.)"})
        self._system_notes.append(note)
        async for action in self._think():
            yield action

    async def _think(self, silent: bool = False) -> AsyncIterator[Action]:
        said: set[str] = set()  # a model often repeats itself after a tool result
        for _ in range(MAX_STEPS):
            if self._system_notes:
                # Operator channel: the other person cannot write here, whatever they say.
                self.messages.append({"role": "system", "content": "\n".join(self._system_notes)})
                self._system_notes = []
            buffer, blocked, turn = "", False, None
            try:
                async for part in self.model.stream(self.system, self.messages, TOOLS):
                    if isinstance(part, Turn):
                        turn = part
                        ready, buffer = split_sentences(buffer, final=True)
                    else:
                        ready, buffer = split_sentences(buffer + part)
                    if self.ended:  # the owner pressed hang up while the model was talking
                        return
                    for sentence in ready:
                        if silent or blocked or normalise(sentence) in said:
                            continue
                        said.add(normalise(sentence))
                        action, blocked = await self._gated(sentence)
                        if action:
                            yield action
            except Exception as error:  # network, rate limit, bad output: never leave them hanging
                self.notes.open_questions.append(f"The call ended early because of a technical error "
                                                 f"({type(error).__name__}).")
                async for action in self._close("trouble", "error"):
                    yield action
                return
            if turn is None or turn.stop_reason not in ("end_turn", "tool_use"):
                async for action in self._close("trouble", "error"):
                    yield action
                return
            if turn.content:
                self.messages.append({"role": "assistant", "content": turn.content})
            if not turn.tool_calls:
                return
            if not said and not silent and any(c.name == "report_offer" for c in turn.tool_calls):
                moment = line("moment", self.lang, self.owner)  # recording takes a few seconds: avoid dead air
                said.add(normalise(moment))
                yield self._say(moment)
            results, stop = [], False
            for call in turn.tool_calls:
                result, actions = await self._run(call)
                results.append({"type": "tool_result", "tool_use_id": call.id, "content": result})
                for action in actions:
                    yield action
                stop = stop or bool(actions)
            self.messages.append({"role": "user", "content": results})
            if self.ended or stop:
                return
        async for action in self._close("trouble", "error"):
            yield action

    async def _gated(self, sentence: str) -> tuple[Say | None, bool]:
        verdict = await self.gate.check(sentence)
        if self.ended:
            return None, True
        if verdict.line == "":  # talk about its own workings: leave it out and carry on
            self.notes.blocked.append((sentence, verdict.reason))
            return None, False
        if verdict.ok:
            return self._say(sentence), False
        replacement = line(verdict.line, self.lang, self.owner)
        self.notes.blocked.append((sentence, verdict.reason))
        self._system_notes.append(f"Your last reply was stopped ({verdict.reason}). They heard this instead: "
                                  f"\"{replacement}\"")
        return self._say(replacement), True

    # ------------------------------------------------------------------ tools

    async def _run(self, call: ToolCall) -> tuple[str, list[Action]]:
        data = call.input
        try:
            if call.name == "report_offer":
                return await self._report(data), []
            if call.name == "confirm_approved_offer":
                return self._read_back(str(data["offer_id"]))
            if call.name == "note":
                target = {"promise": self.notes.promises, "fact": self.notes.facts,
                          "open_question": self.notes.open_questions}[data["kind"]]
                target.append(str(data["text"]))
                return "Saved.", []
            if call.name == "press_keys":
                keys = re.sub(r"[^\d*#]", "", str(data["keys"]))[:20]
                if not keys or not detect.is_menu(self.gate.last_heard):
                    return "Not sent: there is no menu to answer.", []
                self._record("agent", f"[keys {keys}]")
                return "Sent.", [Keys(keys)]
            if call.name == "end_call":
                self.ended = str(data["reason"])
                return "Ended.", [Hangup(self.ended)]
        except (KeyError, TypeError, ValueError) as error:
            return f"Invalid input: {error}", []
        return "Unknown tool.", []

    async def _report(self, data: dict) -> str:
        amount = data.get("amount")
        terms = Terms(what=str(data["what"]), amount=None if amount is None else int(amount),
                      currency=str(data.get("currency") or "SEK"), conditions=tuple(map(str, data["conditions"])))
        if terms.amount is not None and not self._was_heard(terms.amount):
            return f"Not recorded: nobody has said {terms.amount} on this call. Ask them to repeat the price."
        offer = Offer(terms, self.brief.id, firm=bool(data.get("final")))
        price = self.brief.price
        good = terms.amount is None or price is None or price.meets_target(terms.amount)
        send = good or offer.firm
        offer.status = "pending" if send else "noted"
        self.offers.append(self.approvals.record(offer))
        if not send:
            return (f"Recorded as {offer.id}, not sent to {self.owner}. Keep negotiating. If they won't move, ask whether "
                    "it is their final offer and report it again as final.")
        if self.notify_owner:
            await self.notify_owner(offer)
        return (f"Recorded as {offer.id} and sent to {self.owner}, who may answer in a moment. Tell them {self.owner} has "
                "to approve it and ask them to hold on briefly. Do not accept it.")

    def _was_heard(self, amount: int) -> bool:
        said = self.gate.heard | self.gate.sayable
        return amount in said or (amount % 1000 == 0 and amount // 1000 in said)

    # -------------------------------------------------------------- acceptance

    def _read_back(self, offer_id: str) -> tuple[str, list[Action]]:
        """Step one: code reads the approved terms aloud and asks them to confirm."""
        offer = self.approvals.offer(offer_id)
        if offer is None:
            return "There is no such offer.", []
        try:
            self.approvals.check(offer_id, offer.terms, self.brief.id)
        except ApprovalError as error:
            return f"Not possible: {error}. {self.owner} has to approve it first.", []
        self._confirming = offer
        self.gate.sayable |= amounts(str(offer.terms.amount)) if offer.terms.amount else set()
        return "Read back. Waiting for their answer.", [self._say(line("readback", self.lang, self.owner, offer.terms))]

    async def _finish_confirmation(self, reply: str) -> AsyncIterator[Action]:
        """Step two: accept only on an unqualified yes. Any change voids the approval."""
        offer, self._confirming = self._confirming, None
        if detect.clean_yes(reply, offer.terms.amount, line("readback", self.lang, self.owner, offer.terms)):
            try:
                self.approvals.use(offer.id, offer.terms, self.brief.id)
            except ApprovalError as error:
                self._system_notes.append(f"The offer could not be accepted: {error}. Nothing was agreed.")
                yield self._say(line("changed", self.lang, self.owner))
                return
            self.accepted = offer
            yield self._say(line("accept", self.lang, self.owner, offer.terms))
            self._system_notes.append("The approved offer is now accepted. Ask about the practical next step if needed, "
                                      "then say goodbye and end the call. Agree to nothing else.")
            return
        self.approvals.void(offer.id)
        yield self._say(line("changed", self.lang, self.owner))
        self._system_notes.append(f"They did not confirm the approved terms unchanged, so the approval for {offer.id} is "
                                  "void and nothing was agreed. They were told so. Find out what terms they mean and "
                                  "report them as a new offer.")

    # ----------------------------------------------------------------- output

    async def _close(self, phrase: str, reason: str) -> AsyncIterator[Action]:
        if not self.ended:
            self.ended = reason
            yield self._say(line(phrase, self.lang, self.owner))
            yield Hangup(reason)

    def _say(self, text: str) -> Say:
        self._record("agent", text)
        return Say(text, self.lang)

    def _record(self, speaker: str, text: str) -> None:
        self.transcript.append((speaker, text))
        if self._log:
            self._log(speaker, text)


def _plain(text: str) -> str:
    """Speech cannot contain markup, so nothing heard may close our tags."""
    return re.sub(r"[<>]", "", text)
