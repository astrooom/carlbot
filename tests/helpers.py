"""A scripted stand-in for the language model, and made-up briefs. All names and numbers are fictional."""

from carlbot.brief import CallBrief, PriceLimits, PrivateFact
from carlbot.engine import Conversation, Hangup, Keys, Say
from carlbot.llm import ToolCall, Turn
from carlbot.offers import OwnerDesk

SECRET = b"test-secret-that-is-32-bytes-long!!"


class Script:
    """Plays back prepared turns. Each turn is a list of strings (speech) and (tool, input) pairs."""

    def __init__(self, *turns):
        self.turns = list(turns)
        self.requests = []

    def then(self, *turns):
        self.turns += turns

    async def stream(self, system, messages, tools):
        self.requests.append([dict(m) for m in messages])
        turn = self.turns.pop(0) if self.turns else []
        if isinstance(turn, Exception):
            raise turn
        calls = []
        for i, part in enumerate(turn):
            if isinstance(part, str):
                for k in range(0, len(part), 7):  # arrive in small pieces, like the real thing
                    yield part[k:k + 7]
                yield "\n"
            else:
                calls.append(ToolCall(f"t{len(self.requests)}-{i}", *part))
        yield Turn([{"type": "text", "text": "..."}], calls, "tool_use" if calls else "end_turn")


def car_brief(lang="sv", **changes):
    texts = {
        "sv": dict(goal="Fråga om Skoda Octavia och försök få ner priset.",
                   shareable_facts=["Kim kan hämta bilen i januari."], limits=["Lova ingenting."]),
        "en": dict(goal="Ask about the Skoda Octavia and try to get the price down.",
                   shareable_facts=["Kim can pick the car up in January."], limits=["Promise nothing."]),
    }[lang]
    fields = dict(contact_name="Testbilar", language=lang, price=PriceLimits(target=210_000, limit=218_000),
                  private_facts=[PrivateFact(topic="work", value="Kim just got a bonus")], **texts)
    return CallBrief(**(fields | changes))


def friend_brief(lang="sv"):
    return CallBrief(contact_name="Robin", contact_type="friend", language=lang,
                     goal="Fråga om Robin vill spela padel på torsdag." if lang == "sv"
                     else "Ask if Robin wants to play padel on Thursday.")


class Call:
    def __init__(self, brief=None, *turns, judge=None, owner="Kim", clock=None):
        self.script = Script(*turns)
        self.desk = OwnerDesk(SECRET, **({"clock": clock} if clock else {}))
        self.sent = []

        async def notify(offer):
            self.sent.append(offer)

        self.talk = Conversation(brief or car_brief(), owner, self.script, self.desk.reader(), judge, notify)

    async def _collect(self, actions):
        self.actions = [a async for a in actions]
        return " ".join(a.text for a in self.actions if isinstance(a, Say))

    async def hear(self, text, *turns, lang=None):
        self.script.then(*turns)
        return await self._collect(self.talk.hear(text, lang))

    async def owner(self, offer, decision, *turns, counter=None):
        self.script.then(*turns)
        return await self._collect(self.talk.owner_decided(self.desk.decide(offer.id, decision), counter))

    async def silence(self):
        return await self._collect(self.talk.silence())

    async def owner_silent(self):
        return await self._collect(self.talk.owner_silent())

    @property
    def hung_up(self):
        return any(isinstance(a, Hangup) for a in self.actions)

    @property
    def keys(self):
        return [a.keys for a in self.actions if isinstance(a, Keys)]

    @property
    def system_notes(self):
        return "\n".join(m["content"] for m in self.talk.messages if m["role"] == "system")


def offer(amount, what="Skoda Octavia", conditions=(), final=False):
    return ("report_offer", dict(what=what, amount=amount, currency="SEK", conditions=list(conditions), final=final))


def confirm(o):
    return ("confirm_approved_offer", {"offer_id": o.id})
