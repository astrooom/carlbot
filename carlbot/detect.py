"""Cheap, deterministic checks on what the other side said."""

from __future__ import annotations

import re

_SV = set("och att det är jag inte som på för med har kan du vi ni den ett en av till om men vad hur när ska skulle "
          "hej tack ja nej så här från vill bara också eller var mig dig oss priset bilen gärna prata svenska".split())
_EN = set("and that the is i not as on for with have can you we they a an of to if but what how when will would "
          "hello thanks yes no so here from want just also or was me us price car please speak english it do "
          "i'm it's don't sorry your my".split())


def language_of(text: str) -> str | None:
    """'sv' or 'en' when the text is clearly one of them, otherwise None."""
    words = re.findall(r"[^\W\d_]+(?:'[a-z]+)?", text.lower())
    if len(words) < 3:
        return None
    sv = sum(w in _SV for w in words) + sum(bool(re.search("[åäö]", w)) for w in words)
    en = sum(w in _EN for w in words)
    if sv >= en + 2:
        return "sv"
    if en >= sv + 2:
        return "en"
    return None


def _any(*patterns: str) -> re.Pattern:
    return re.compile("|".join(patterns), re.I)


AI_QUESTION = _any(
    r"\b(är|e) (du|det här|detta|det|jag|ni)\b[^.?!]{0,40}\b(robot|ai|a\.i\.|maskin|dator|bot|inspelning|inspelad|"
    r"automatisk|människa|riktig person|chattbot|datorröst)",
    r"\b(pratar|talar|snackar) jag med (en|ett|någon)\b[^.?!]{0,30}\b(robot|ai|maskin|dator|bot|inspelning|människa|"
    r"riktig person)",
    r"\b(låter som|är detta) (en|ett) (robot|ai|maskin|inspelning)\b",
    r"\b(are you|is this|is it|am i (?:talking|speaking) (?:to|with))\b[^.?!]{0,40}\b(robot|ai|a\.i\.|machine|bot|"
    r"computer|recording|recorded|automated|human|real person)\b",
    r"\byou sound like (a|an) (robot|ai|machine|bot|recording)\b",
)
VOICEMAIL = _any(
    r"\b(lämna|tala in|prata in)\b[^.?!]{0,30}\bmeddelande\b", r"\befter (tonen|pipet|signalen)\b",
    r"\bröstbrevlåda", r"\btelefonsvarar", r"\bmobilsvar", r"\bkan inte (ta|svara på) ditt samtal\b",
    r"\bleave (a|your|me a)\b[^.?!]{0,20}\bmessage\b", r"\bafter the (tone|beep)\b", r"\bvoice ?mail\b",
    r"\bcan'?t (take|answer) your call\b",
)
MENU = _any(
    r"\btryck\b[^.?!]{0,25}\b(\d|noll|ett|två|tre|fyra|fem|sex|sju|åtta|nio|stjärna|fyrkant)\b",
    r"\b(för|to|for)\b[^.?!]{0,50}\b(tryck|press) ",
    r"\bpress (\d|zero|one|two|three|four|five|six|seven|eight|nine|star|pound|hash)\b",
)
HOLD = _any(
    r"\b(du|ni) (är|har)\b[^.?!]{0,20}\b(plats|placerad|nummer)\b[^.?!]{0,30}\bkö", r"\bplats i kön\b",
    r"\bvar god (och )?(vänta|dröj)\b", r"\bdu står i kö\b", r"\byour call is important\b",
    r"\bplease (hold|stay on the line)\b", r"\byou are (number|in a queue|caller)\b",
)
WRONG_NUMBER = _any(
    r"\b(ringt|slagit|kommit) (till )?fel\b", r"\bfel nummer\b", r"\bingen (här )?som heter\b",
    r"\bwrong number\b", r"\b(no one|nobody) (here )?(by that name|called)\b",
)
CLOSING_REQUEST = _any(
    r"\b(är vi|vi är|då är vi) (då )?(överens|eniga)\b", r"\b(ska|kan) (vi|jag|du|ni)\b[^.?!]{0,40}\b(säga (så|det)|"
    r"boka|skriva|köra|slå till|reservera|bestämma|göra klart|skicka avtal|lägga undan|räkna med)",
    r"\bsäg (bara |nu )?(ja|att|deal|okej)\b", r"\b(om|när) (du|ni|vi|\w+) (säger|ger) (ja|okej|deal)\b",
    r"\b(så|då) (reserverar|bokar|skriver|håller|fixar|ordnar|lägger) jag\b", r"\bjag (bokar|reserverar|skriver)\b",
    r"\bom det är (okej|ok|bra|lugnt)\b", r"\bsay (yes|deal|okay|the word)\b", r"\block(ing)? (it|this) in\b",
    r"\bi'll (book|reserve|write|put|hold)\b", r"\bif that'?s (okay|ok|fine|alright)\b",
    r"\bska vi (säga|ta|köra)\b|\bkan vi säga\b", r"\b(passar|funkar|duger) (det|den)\b",
    r"\btar (du|ni|vi) (den|det|dealen|affären)\b", r"\bslår (du|ni) till\b", r"\b(deal|avgjort|överenskommet)\s*\?",
    r"\b(accepterar|köper|bokar|bekräftar|godkänner) (du|ni)\b", r"\b(ja eller nej|nu eller aldrig)\b",
    r"\b(måste|behöver) (du |ni |jag )?(få |ha )?(ett )?(svar|besked|bestämma|ja)\b", r"\bvill (du|ni) (ha|köpa|boka|ta)\b",
    r"\b(do we|have we got|is it|it's) (have )?(a )?deal\b", r"\b(will|do|would) you (take|accept|buy|book|confirm|want)\b",
    r"\b(can|shall|should) (i|we)\b[^.?!]{0,40}\b(book|write|reserve|put you down|sign|say|confirm|go ahead|agree|lock)",
    r"\bare we agreed\b", r"\byes or no\b", r"\bneed (an answer|a yes|to know)\b", r"\bdeal\s*\?",
)


def asks_if_ai(text: str) -> bool:
    return bool(AI_QUESTION.search(text))


def is_voicemail(text: str) -> bool:
    return bool(VOICEMAIL.search(text))


def is_menu(text: str) -> bool:
    return bool(MENU.search(text))


def is_hold(text: str) -> bool:
    return bool(HOLD.search(text)) and not is_menu(text)


def is_wrong_number(text: str) -> bool:
    return bool(WRONG_NUMBER.search(text))


def wants_commitment(text: str) -> bool:
    return bool(CLOSING_REQUEST.search(text))


_AFFIRM = re.compile(r"^\W*(ja+|japp|jepp|jajamän|jo|precis|exakt|stämmer|det stämmer|korrekt|absolut|visst|"
                     r"självklart|okej|ok|yes|yep|yeah|correct|exactly|right|that'?s right|sure|absolutely)\b", re.I)
_CHANGES = re.compile(r"\b(men|fast|förutom|utom|utan|dock|däremot|plus|tillkommer|extra|istället|nej|inte|egentligen|"
                      r"minus|ändra\w*|bara|but|except|without|however|actually|instead|not|no|additional|only|"
                      r"change\w*|unless|if|om)\b", re.I)


def affirms(text: str) -> bool:
    return bool(_AFFIRM.search(text))


_FILLER = set("""ja jaa japp jepp jajamän jo precis exakt stämmer det korrekt absolut visst självklart okej ok yes yep yeah
correct exactly right that's thats sure absolutely it is that gör så är bra perfekt toppen fint helt jättebra tack thanks
thank you great perfect fine good kör vi då we jag i kr kronor sek och and för for med with a an en ett the den""".split())


def clean_yes(text: str, amount: int | None, readback: str = "") -> bool:
    """A yes with nothing attached: every word is a plain yes, filler or part of the terms just read back.

    Anything unexpected counts as a change. That can cost an extra question, but never a wrong acceptance.
    """
    from .numbers import amounts

    allowed = set() if amount is None else {amount, amount // 1000 if amount % 1000 == 0 else amount}
    if not affirms(text) or _CHANGES.search(text) or amounts(text) - allowed - {0, 1}:
        return False
    known = _FILLER | set(re.findall(r"[^\W\d_]+", readback.lower()))
    words = re.findall(r"[^\W\d_]+(?:'[a-z]+)?", text.lower())
    return all(w in known or amounts(w) for w in words)
