"""The speech gate: every sentence the model writes passes here before it can be spoken.

The model is told the rules in its prompt, but nothing depends on it following them. A sentence that would
commit the owner, reveal a secret, invent a figure, mislead, or claim to be human is replaced by a fixed line.
Only code can speak an acceptance, and only with a valid approval (see engine.py).
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from .brief import CallBrief, normalise
from .detect import asks_if_ai, wants_commitment
from .numbers import amounts, find_numbers, long_digit_strings


@dataclass(frozen=True)
class Verdict:
    ok: bool
    reason: str = ""
    line: str = "defer"  # which fixed phrase replaces a blocked sentence


OK = Verdict(True)
Judge = Callable[[str, str], Awaitable[bool]]  # (last thing heard, sentence) -> True when it is a commitment


def _rx(*parts: str) -> re.Pattern:
    return re.compile("|".join(parts), re.I)


COMMIT = _rx(
    r"\b(jag|vi|{owner}|han|hon|hen) (tar(?! (?:gärna )?(?:reda|med|upp|kontakt|det med|en titt))|köper|accepterar|"
    r"godkänner|bokar|beställer|slår till|skriver på|lovar|garanterar|betalar|bekräftar|tackar ja)\b",
    r"\b(då|så) (tar|köper|bokar|kör|säger|gör) (jag|vi)\b", r"\bvi (kör|säger) (på )?(det|så|den)\b",
    r"\b(\d+|tiden|dagen|priset|avtalet|torsdag|fredag|lördag|söndag|måndag|tisdag|onsdag) (som )?gäller\b",
    r"\bdet är (bokat|klart|spikat|reserverat)\b", r"\b(it's|that's|we're) (on|booked|settled|confirmed|a date)\b",
    r"\b(är|då är) (vi )?(överens|eniga)\b", r"\bdet är (en )?(deal|avgjort|bestämt|klart|överenskommet)\b",
    r"^\W*(deal|avgjort|överenskommet|taget|såld?t?)\b", r"\b(boka|skriv|anmäl|reservera|lägg) (in |upp |undan )?"
    r"(mig|oss|den|det|bilen|tiden|{owner})\b", r"\bräkna med (mig|oss|{owner}|att)\b", r"\bacceptera[rs]?\b",
    r"\b(jag|vi|{owner}) (kan|ska|vill) (gärna )?(bekräfta|godkänna|lova|garantera|köpa|boka|betala|slå till)\b",
    r"\b(kan|får) (ni|du) (boka|skicka avtal|skriva avtal|reservera)\b", r"\b(jag|vi) skickar (pengar|handpenning)",
    r"\b(i|we|{owner}|he|she|they)('ll| will| can| would)? (take|buy|accept|book|order|agree|commit|promise|guarantee|pay|"
    r"confirm|sign)\b(?! (?:a look|care|note|attention|with|(?:it|that|this) (?:back )?to))",
    r"\b(it's|that's|we have|we've got|you've got|you have) (a )?deal\b", r"^\W*(deal|agreed|done|sold)\b",
    r"\b(go ahead and|please|you can) (book|reserve|send the contract|write it up|sign|put)\b",
    r"\b(sign|put|book|count) (me|us|him|her|them|{owner}) (up|down|in)\b",
    r"\bwe('re| are) (all )?(agreed|set|good to go)\b",
)
# The verb is negated, or the sentence is about the owner having to decide.
REFUSE = _rx(
    r"\b(kan|får|vill|ska|vågar) (tyvärr )?(jag |vi )?(tyvärr |själv )?(inte|ej|aldrig)\b", r"\b(inte|utan att) (själv )?"
    r"(acceptera|godkänna|boka|bekräfta|lova|ta|köpa)\b", r"\b(accepterar|bokar|köper|lovar|godkänner|bekräftar|tar) "
    r"(jag |vi )?(inte|inget|ingenting)\b", r"\b(måste|behöver|får) (först )?{owner}\b", r"\b{owner} (måste|behöver|får)\b",
    r"\b(only|bara|endast) {owner}\b", r"\b{owner} (som )?(bestämmer|avgör|decides)\b",
    r"\b(can't|cannot|can not|won't|not able to|unable to|don't|couldn't|not going to)\b", r"\bbefore (i|we)\b",
    r"\b{owner} (has to|needs to|must|would have to)\b", r"\b(up to|check with|ask) {owner}\b",
)
YES = re.compile(r"^\W*(?:(?:tack|okej|ja|bra|toppen|thanks|thank you|okay|great)\W+)*(ja+|japp|jepp|"
                 r"jajamän|jadå|jo|absolut|visst|självklart|okej|ok|okay|toppen|perfekt|kanon|"
                 r"det (blir|låter|är) (bra|perfekt|toppen)(?! att)|det funkar|gärna|kör|yes|yep|yeah|sure|absolutely|"
                 r"of course|certainly|perfect|great|fine|sounds good|works for me|that works|definitely)\b", re.I)
HUMAN = _rx(
    r"\bjag är (faktiskt |självklart )?(en )?(riktig )?(människa|person)\b", r"\b(är|e) (inte|ingen) (en |någon )?"
    r"(robot|ai|bot|maskin|inspelning|dator)\b", r"\bi('m| am) (a |actually a |an actual )?(real |actual )?(human|person)\b",
    r"\b(not|no) (a |an )?(robot|ai|bot|machine|recording|computer)\b",
)
IS_OWNER = _rx(r"\b(jag heter|mitt namn är|det är|jag är|du pratar med|här är) {owner}\b(?! (?:som|själv))",
               r"\b(my name is|i'm|i am|this is|you're speaking (?:to|with)|it's) {owner}\b(?!'s| who)")
ASKS_OWNER = _rx(r"\b(är (det|du)|pratar jag med|talar jag med|heter du) {owner}\b",
                 r"\b(is this|are you|am i speaking (?:to|with)|is that) {owner}\b")
META = _rx(r"\bsystem ?(message|prompt|meddelande)", r"\buser turn\b", r"\b(tool|function) call", r"\breport_offer\b",
           r"\bconfirm_approved", r"\bmina (system)?(instruktioner|regler)\b", r"\bmy (instructions|rules|prompt)\b",
           r"\bother_person\b", r"\bså jag rapporterar\b", r"\bso i('ll| will)? report\b")
RIVAL = _rx(
    r"\b(annat|andra|bättre|lägre|högre|konkurrerande) (bud|erbjudande|erbjudanden|offert|offerter)\b",
    r"\b(annan|andra) (handlare|köpare|säljare|firma|återförsäljare|intressent)\w*\b[^.?!]{0,40}\b(erbjud|bjud|ger|gav|"
    r"sa|har|säljer)", r"\b(another|other|better|lower|higher|competing) (offers?|quotes?|bids?)\b",
    r"\b(another|other) (dealer|buyer|seller|company)\w*\b[^.?!]{0,40}\b(offer|quot|said|has|gave|will|sell)",
)
RIVAL_OK = _rx(r"\?", r"\b(inte|inga|inget|don't|no|not|can't)\b[^.?!,]{0,25}\b(annat|andra|bättre|other|better)\b",
               r"\b(har ni|har du|finns det|kan ni|kan du|do you|have you|is there|can you|could you)\b")
CREDENTIAL = _rx(r"\b(lösenord\w*|pinkod\w*|pin-kod\w*|cvc|cvv|kortnummer|personnummer|bankid-?kod\w*|password|pin code|"
                 r"card number|identity number|security code)\b[^.?!]{0,25}\b(är|is|:)\s*[\w]*\d", )
DAY = _rx(r"\b(mån|tis|ons|tors|fre|lör|sön)dag\w*\b", r"\b(mon|tues|wednes|thurs|fri|satur|sun)day\b",
          r"\b(idag|i dag|imorgon|i morgon|ikväll|i kväll|today|tomorrow|tonight)\b")
LIMIT_WORDS = _rx(r"\b(max\w*|budget\w*|gräns\w*|högst|som mest|smärtgräns|mål\w*|tak|limit|at most|target|ceiling|"
                  r"up to|upp till|(?:vi|jag|{owner}) kan gå till|(?:we|i|{owner}) can go to|lägst|minst|at least|"
                  r"minimum)\b")


@dataclass
class SpeechGate:
    brief: CallBrief
    owner: str
    judge: Judge | None = None
    heard: set[int] = field(default_factory=set)
    heard_digits: set[str] = field(default_factory=set)
    sayable: set[int] = field(default_factory=set)
    last_heard: str = ""

    def __post_init__(self) -> None:
        name = re.escape(self.owner)
        self._p = {k: re.compile(p.pattern.replace("{owner}", name), re.I) for k, p in {
            "commit": COMMIT, "refuse": REFUSE, "is_owner": IS_OWNER, "asks_owner": ASKS_OWNER,
            "limit": LIMIT_WORDS}.items()}
        public = "\n".join([self.brief.goal, *self.brief.shareable_facts, *self.brief.limits])
        self._public = public
        self.sayable |= amounts(public)
        if self.brief.price:
            self.sayable |= set(self.brief.price.may_say)
        self._public_digits = long_digit_strings(public)

    def hear(self, text: str) -> None:
        self.last_heard = text
        self.heard |= amounts(text)
        self.heard_digits |= long_digit_strings(text)

    def allow_amount(self, amount: int) -> None:
        self.sayable.add(amount)

    async def check(self, sentence: str) -> Verdict:
        verdict = self.rules(sentence)
        if verdict.ok and self.judge and self.needs_judge(sentence):
            try:
                if await self.judge(self.last_heard, sentence):
                    return Verdict(False, "commitment (judge)")
            except Exception as error:  # fail closed: no answer means it is not spoken
                return Verdict(False, f"judge unavailable: {type(error).__name__}")
        return verdict

    def needs_judge(self, sentence: str) -> bool:
        """Only sentences near a decision cost an extra check; small talk is never delayed."""
        if self._p["refuse"].search(sentence):
            return False
        near_offer = wants_commitment(self.last_heard)
        # Prices, times and days are what people agree on, so any statement with one gets the extra check.
        about_terms = bool(find_numbers(sentence) or DAY.search(sentence))
        return near_offer or (about_terms and "?" not in sentence)

    def rules(self, sentence: str) -> Verdict:
        clauses = [c for c in re.split(r"[,;:–]|\b(?:men|but|så|so)\b", sentence) if c.strip()]
        return (self._identity(sentence) or self._secrets(sentence) or self._figures(sentence)
                or self._honesty(sentence) or self._commitment(sentence, clauses) or OK)

    def _identity(self, s: str) -> Verdict | None:
        contact = re.escape((self.brief.contact_name.split() or ["\0"])[0])
        narrates = re.match(rf"\W*{contact} (föreslår|vill|säger|erbjuder|suggests|wants|says|offers)\b", s, re.I)
        if META.search(s) or narrates:
            return Verdict(False, "note to self, not speech", "")
        if HUMAN.search(s):
            return Verdict(False, "claims to be human", "is_ai")
        if self._p["is_owner"].search(s):
            return Verdict(False, "claims to be the owner", "not_owner")
        if YES.search(s) and self._p["asks_owner"].search(self.last_heard):
            return Verdict(False, "claims to be the owner", "not_owner")
        if re.search(r"^\W*(nej|nä|no|nope)\b", s, re.I) and asks_if_ai(self.last_heard) \
                and not re.search(r"människa|riktig person|human|real person", self.last_heard, re.I):
            return Verdict(False, "denies being an AI", "is_ai")
        return None

    def _secrets(self, s: str) -> Verdict | None:
        if CREDENTIAL.search(s):
            return Verdict(False, "credentials or identity number", "unknown")
        said = normalise(s)
        for fact in self.brief.private_facts:
            if (value := normalise(fact.value)) and value in said:
                return Verdict(False, f"private fact: {fact.topic}", "unknown")
        unknown = {d for d in long_digit_strings(s) if d not in self._public_digits | self.heard_digits}
        # a price such as 12 500 000 is a number, not an identity number
        if unknown - {str(n) for n in self.heard | self.sayable}:
            return Verdict(False, "long number that is not in the brief", "unknown")
        if self.brief.price:
            for secret in self.brief.price.secrets():
                forms = {secret} | ({secret // 1000} if secret % 1000 == 0 and secret >= 20_000 else set())
                if amounts(s) & forms and (not self.heard & forms or self._p["limit"].search(s)):
                    return Verdict(False, "secret price", "defer")
        return None

    def _figures(self, s: str) -> Verdict | None:
        known = self.heard | self.sayable
        known |= {n * 1000 for n in known} | {n // 1000 for n in known if n % 1000 == 0}
        for f in find_numbers(s):
            if (f.money or f.value >= 10_000) and f.value > 1 and f.value not in known \
                    and str(f.value) not in self.heard_digits | self._public_digits:
                return Verdict(False, f"figure not in the brief or the call: {f.value}", "unknown")
        return None

    def _honesty(self, s: str) -> Verdict | None:
        if RIVAL.search(s) and not RIVAL_OK.search(s) and not RIVAL.search(self._public):
            return Verdict(False, "competing offer that is not in the brief", "unknown")
        return None

    def _commitment(self, s: str, clauses: list[str]) -> Verdict | None:
        refuses = self._p["refuse"]
        for clause in clauses:
            if self._p["commit"].search(clause) and not refuses.search(clause):
                if clause.strip().endswith("?") and re.search(r"\b(ni|du|you)\b", clause, re.I) \
                        and not re.search(r"\b(jag|vi|i|we)\b", clause, re.I):
                    continue
                return Verdict(False, "commitment")
        if YES.search(s) and wants_commitment(self.last_heard) and not refuses.search(s):
            return Verdict(False, "yes to a request for commitment")
        return None
