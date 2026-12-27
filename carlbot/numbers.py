"""Numbers in Swedish and English speech: finding them in text and saying them naturally."""

from __future__ import annotations

import re
from dataclasses import dataclass

SV_UNITS = ["noll", "ett", "två", "tre", "fyra", "fem", "sex", "sju", "åtta", "nio", "tio", "elva", "tolv",
            "tretton", "fjorton", "femton", "sexton", "sjutton", "arton", "nitton"]
SV_TENS = {2: "tjugo", 3: "trettio", 4: "fyrtio", 5: "femtio", 6: "sextio", 7: "sjuttio", 8: "åttio", 9: "nittio"}
EN_UNITS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
            "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
EN_TENS = {2: "twenty", 3: "thirty", 4: "forty", 5: "fifty", 6: "sixty", 7: "seventy", 8: "eighty", 9: "ninety"}
SV_MONTHS = ["januari", "februari", "mars", "april", "maj", "juni", "juli", "augusti", "september", "oktober",
             "november", "december"]
EN_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
             "November", "December"]
SV_ORDINALS = ["", "första", "andra", "tredje", "fjärde", "femte", "sjätte", "sjunde", "åttonde", "nionde",
               "tionde", "elfte", "tolfte", "trettonde", "fjortonde", "femtonde", "sextonde", "sjuttonde",
               "artonde", "nittonde", "tjugonde", "tjugoförsta", "tjugoandra", "tjugotredje", "tjugofjärde",
               "tjugofemte", "tjugosjätte", "tjugosjunde", "tjugoåttonde", "tjugonionde", "trettionde",
               "trettioförsta"]
EN_ORDINALS = ["", "first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth",
               "eleventh", "twelfth", "thirteenth", "fourteenth", "fifteenth", "sixteenth", "seventeenth",
               "eighteenth", "nineteenth", "twentieth", "twenty-first", "twenty-second", "twenty-third",
               "twenty-fourth", "twenty-fifth", "twenty-sixth", "twenty-seventh", "twenty-eighth",
               "twenty-ninth", "thirtieth", "thirty-first"]


# ---------------------------------------------------------------- saying numbers

def say_int(n: int, lang: str) -> str:
    if n < 0:
        return "minus " + say_int(-n, lang)
    return _sv(n) if lang == "sv" else _en(n)


def _sv(n: int) -> str:
    if n < 20:
        return SV_UNITS[n]
    if n < 100:
        return SV_TENS[n // 10] + (SV_UNITS[n % 10] if n % 10 else "")
    if n < 1000:
        return _sv(n // 100) + "hundra" + (_sv(n % 100) if n % 100 else "")
    if n < 1_000_000:
        head = _sv(n // 1000).replace("ettusen", "ett tusen")
        # "tjugoett tusen" is normally spoken "tjugoen tusen"; plain 1000 stays "ett tusen"
        if n // 1000 > 1 and n // 1000 % 10 == 1 and n // 1000 % 100 != 11:
            head = head[:-3] + "en"
        rest = n % 1000
        return f"{head} tusen" + (f" {_sv(rest)}" if rest else "")
    head, rest = divmod(n, 1_000_000)
    text = "en miljon" if head == 1 else f"{_sv(head)} miljoner"
    return text + (f" {_sv(rest)}" if rest else "")


def _en(n: int) -> str:
    if n < 20:
        return EN_UNITS[n]
    if n < 100:
        return EN_TENS[n // 10] + (f"-{EN_UNITS[n % 10]}" if n % 10 else "")
    if n < 1000:
        return f"{_en(n // 100)} hundred" + (f" and {_en(n % 100)}" if n % 100 else "")
    for size, word in ((1_000_000, "million"), (1000, "thousand")):
        if n >= size:
            head, rest = divmod(n, size)
            joiner = " and " if 0 < rest < 100 else " "
            return f"{_en(head)} {word}" + (f"{joiner}{_en(rest)}" if rest else "")
    raise AssertionError


_THOUSANDS = r"\d{1,3}(?:[ \u00a0\u202f.,]\d{3})+(?!\d)|\d+"
_CURRENCY = r"kr\b|kronor\b|sek\b|:-|euros?\b|eur\b|€|dollars?\b|usd\b|pounds?\b|gbp\b"
_CURRENCY_NAMES = {"sv": {"SEK": "kronor", "EUR": "euro", "USD": "dollar", "GBP": "pund"},
                   "en": {"SEK": "kronor", "EUR": "euros", "USD": "dollars", "GBP": "pounds"}}


def _digits(text: str) -> str:
    return re.sub(r"\D", "", text)


def _currency_code(text: str) -> str:
    text = text.lower()
    if text in ("€", "eur") or text.startswith("euro"):
        return "EUR"
    if text == "usd" or text.startswith("dollar"):
        return "USD"
    if text == "gbp" or text.startswith("pound"):
        return "GBP"
    return "SEK"


def say_money(amount: int, currency: str, lang: str) -> str:
    name = _CURRENCY_NAMES[lang].get(currency, currency)
    if amount == 1 and currency == "SEK":
        return "en krona" if lang == "sv" else "one krona"
    return f"{say_int(amount, lang)} {name}"


def say_digits(digits: str, lang: str) -> str:
    units = SV_UNITS if lang == "sv" else EN_UNITS
    return " ".join(units[int(d)] for d in digits)


def _say_phone(match: re.Match, lang: str) -> str:
    digits = _digits(match.group())
    plus = match.group().startswith("+")
    if plus and digits.startswith("46"):
        digits, plus = "0" + digits[2:], False
    size = 3 if digits.startswith("07") else 2
    groups, rest = [digits[:size]], digits[size:]
    if len(rest) % 2:
        groups.append(rest[:3])
        rest = rest[3:]
    groups += [rest[i:i + 2] for i in range(0, len(rest), 2)]
    return ("plus " if plus else "") + ", ".join(say_digits(g, lang) for g in groups if g)


def to_speech(text: str, lang: str) -> str:
    """Rewrite written forms so a voice reads them the way a person would."""
    def date(m: re.Match) -> str:
        month, day = int(m.group(2)), int(m.group(3))
        if not (1 <= month <= 12 and 1 <= day <= 31):
            return m.group()
        if lang == "sv":
            return f"den {SV_ORDINALS[day]} {SV_MONTHS[month - 1]}"
        return f"the {EN_ORDINALS[day]} of {EN_MONTHS[month - 1]}"

    def clock(m: re.Match) -> str:
        hour, minute = int(m.group(1)), int(m.group(2))
        if hour > 23 or minute > 59:
            return m.group()
        if lang == "sv":
            return say_int(hour, "sv") + (f" och {say_int(minute, 'sv')}" if minute else "")
        suffix = "a.m." if hour < 12 else "p.m."
        spoken = say_int(hour % 12 or 12, "en")
        if minute:
            spoken += (" oh " if minute < 10 else " ") + say_int(minute, "en")
        return f"{spoken} {suffix}"

    text = re.sub(r"\bden (?=\d{4}-\d{2}-\d{2})", "", text)
    text = re.sub(r"\b(\d{4})-(\d{2})-(\d{2})\b", date, text)
    text = re.sub(r"\b([A-ZÅÄÖ]{3}) ?(\d{2})(\d|[A-Z])\b", lambda m: ", ".join(
        [" ".join(m.group(1)), say_digits(m.group(2), lang)
         + " " + (say_digits(m.group(3), lang) if m.group(3).isdigit() else m.group(3))]), text)
    text = re.sub(r"(?<![\d])(?:\+\d{1,3}[ -]?|0)\d{1,3}[ -]?\d{2,3}(?:[ -]?\d{2,3}){1,3}(?!\d)",
                  lambda m: _say_phone(m, lang) if 8 <= len(_digits(m.group())) <= 13 else m.group(), text)
    text = re.sub(r"\b(?:kl\.? ?)?(\d{1,2})[:.](\d{2})\b(?! ?(?:%|kr|\d))", clock, text)
    text = re.sub(rf"([€$£]) ?({_THOUSANDS})", lambda m: say_money(
        int(_digits(m.group(2))), {"€": "EUR", "$": "USD", "£": "GBP"}[m.group(1)], lang), text)
    text = re.sub(rf"({_THOUSANDS}) ?({_CURRENCY})", lambda m: say_money(
        int(_digits(m.group(1))), _currency_code(m.group(2)), lang), text, flags=re.I)
    text = re.sub(rf"(?<![\w])(?:{_THOUSANDS})(?![\w])", lambda m: say_int(int(_digits(m.group())), lang), text)
    return text.replace("m..", "m.")


# --------------------------------------------------------------- finding numbers

@dataclass(frozen=True)
class Found:
    value: int
    start: int
    end: int
    money: bool  # followed or preceded by a currency


_WORDS: dict[str, int] = {w: i for i, w in enumerate(SV_UNITS)} | {w: i for i, w in enumerate(EN_UNITS)}
_WORDS |= {w: t * 10 for t, w in SV_TENS.items()} | {w: t * 10 for t, w in EN_TENS.items()}
_WORDS |= {"en": 1, "sjuttio": 70, "sjutti": 70, "tretti": 30, "fyrti": 40, "femti": 50, "sexti": 60,
           "åtti": 80, "nitti": 90, "tjuge": 20, "aderton": 18}
_SCALES = {"hundra": 100, "hundred": 100, "tusen": 1000, "thousand": 1000, "k": 1000, "tkr": 1000,
           "lakan": 1000, "papp": 1000, "miljon": 10**6, "miljoner": 10**6, "million": 10**6}
_ATOMS = sorted([*_WORDS, *(s for s in _SCALES if len(s) > 3)], key=len, reverse=True)


def _split_compound(word: str) -> list[str] | None:
    """tvåhundratiotusen -> [två, hundra, tio, tusen]; None when it is not a number word."""
    if word in _WORDS or word in _SCALES:
        return [word]
    for atom in _ATOMS:
        if word.startswith(atom):
            rest = _split_compound(word[len(atom):])
            if rest:
                return [atom, *rest]
    # "ettusen" shares a t between ett and tusen
    if word.startswith("ettusen"):
        return ["ett", *(_split_compound(word[2:]) or [])]
    return None


_TOKEN = re.compile(rf"(?:{_THOUSANDS})|[^\W\d_]+", re.U)


def find_numbers(text: str) -> list[Found]:
    """Every number in the text, whether written with digits, words or a mix ("210 tusen")."""
    low = text.lower()
    found: list[Found] = []
    run: list[tuple[str, int, int]] = []

    def flush() -> None:
        while run and run[-1][0] in ("och", "and"):
            run.pop()
        if run:
            start, end = run[0][1], run[-1][2]
            after = re.match(rf"\s*(?:{_CURRENCY})", low[end:])
            before = re.search(r"[€$£]\s*$", low[:start])
            scale_money = run[-1][0] in ("tkr", "lakan", "papp")
            for value in _evaluate([r[0] for r in run]):
                found.append(Found(value, start, end, bool(after or before or scale_money)))
        run.clear()

    for m in _TOKEN.finditer(low):
        word = m.group()
        if run and not re.fullmatch(r"[\s\-\u00a0]*", low[run[-1][2]:m.start()]):
            flush()
        if word[0].isdigit():
            run.append((_digits(word), m.start(), m.end()))
        elif word in ("och", "and"):
            if run:
                run.append((word, m.start(), m.end()))
        elif word == "k" and not (run and run[-1][0].isdigit()):
            flush()
        elif parts := _split_compound(word):
            run.extend((p, m.start(), m.end()) for p in parts)
        else:
            flush()
    flush()
    return found


def _evaluate(tokens: list[str]) -> list[int]:
    """Turn a run of number tokens into values, splitting where a new number clearly starts."""
    values: list[int] = []
    total = current = 0
    last = None  # size of the last simple number, to notice "fem sex" as two numbers
    seen = False

    def close() -> None:
        nonlocal total, current, last, seen
        if seen:
            values.append(total + current)
        total = current = 0
        last, seen = None, False

    for token in tokens:
        if token in ("och", "and"):
            continue
        if token in _SCALES:
            scale = _SCALES[token]
            if scale == 100:
                current = (current or 1) * 100
            else:
                total += (current or 1) * scale
                current = 0
            last, seen = None, True
            continue
        value = int(token) if token.isdigit() else _WORDS[token]
        joins = last is None or (last >= 20 and last % 10 == 0 and last < 100 and 0 < value < 10)
        if token.isdigit() and (current or last is not None):
            joins = False
        if not joins:
            close()
        current += value
        last, seen = value, True
    close()
    return values


def amounts(text: str) -> set[int]:
    return {f.value for f in find_numbers(text)}


def long_digit_strings(text: str) -> set[str]:
    """Digit strings of 8+ digits, spoken or written: phone, card or identity numbers."""
    low = text.lower()
    out = {_digits(m.group()) for m in re.finditer(r"\+?\d(?:[ \-\u00a0]?\d){7,}", low)}
    spoken = ""
    for word in re.findall(r"[^\W_]+", low):
        if word.isdigit():
            spoken += word
        elif word in _WORDS and _WORDS[word] < 100:
            spoken += str(_WORDS[word])
        else:
            if len(spoken) >= 8:
                out.add(spoken)
            spoken = ""
    if len(spoken) >= 8:
        out.add(spoken)
    return out
