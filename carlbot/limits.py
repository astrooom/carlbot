"""Rules about dialling: which numbers, how many calls, how long and how much."""

from __future__ import annotations

import time
from dataclasses import dataclass

import phonenumbers
from phonenumbers import PhoneNumberType as T

from .config import Settings

# 46elks price per started minute: the call itself plus the audio connection (SEK, excluding VAT).
SEK_PER_MINUTE = {"mobile": 0.57 + 0.15, "landline": 0.15 + 0.15}
AI_SEK_PER_MINUTE = 0.5  # deliberately a little high, so the cap is reached early rather than late

ALLOWED = {T.FIXED_LINE, T.MOBILE, T.FIXED_LINE_OR_MOBILE, T.VOIP, T.TOLL_FREE}
NAMES = {T.PREMIUM_RATE: "premium-rate", T.PERSONAL_NUMBER: "a personal number service", T.PAGER: "a pager",
         T.SHARED_COST: "shared-cost", T.UAN: "a company access number"}


class CallRefused(Exception):
    pass


@dataclass(frozen=True)
class Number:
    e164: str
    kind: str


def check_number(raw: str, countries: tuple[str, ...] = ("SE",)) -> Number:
    """Return the number in international form, or refuse it. Emergency and short numbers never pass."""
    try:
        number = phonenumbers.parse(raw, "SE")
    except phonenumbers.NumberParseException as error:
        raise CallRefused("That is not a phone number I can read.") from error
    if number.extension or not phonenumbers.is_valid_number(number):
        raise CallRefused("Only full, ordinary phone numbers can be called. Emergency and short numbers are blocked.")
    if phonenumbers.region_code_for_number(number) not in countries:
        raise CallRefused("Calls to that country are not allowed.")
    kind = phonenumbers.number_type(number)
    # Swedish 077 numbers cost the caller the same as a normal call.
    national = str(number.national_number)
    if kind not in ALLOWED and not (number.country_code == 46 and national.startswith("77")):
        raise CallRefused(f"This number is {NAMES.get(kind, 'of an unknown type')} and is blocked.")
    e164 = phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)
    return Number(e164, "mobile" if kind == T.MOBILE else "landline")


def estimate_cost(seconds: float, kind: str) -> float:
    minutes = max(1, -(-int(seconds) // 60))
    return minutes * (SEK_PER_MINUTE[kind] + AI_SEK_PER_MINUTE)


class CallGuard:
    """Decides whether a call may start now. `store` supplies the history (see store.py)."""

    def __init__(self, store, settings: Settings, clock=time.time):
        self.store, self.settings, self.clock = store, settings, clock

    def authorise(self, raw_number: str, brief) -> Number:
        """Check every rule and reserve the single call slot. Raises CallRefused."""
        number = check_number(raw_number)
        self._check_brief(brief)
        now, s = self.clock(), self.settings
        recent = self.store.calls_to(number.e164, since=now - 86400)
        if len(recent) >= s.max_calls_per_number_per_day:
            raise CallRefused("This number has already been called the maximum number of times today.")
        if recent and now - max(recent) < s.min_seconds_between_redials:
            raise CallRefused("This number was called a moment ago. Wait a little before trying again.")
        self._reserve(brief, number, now, estimate_cost(s.max_call_seconds, number.kind))
        return number

    def authorise_practice(self, brief) -> None:
        """A practice call dials nobody, but still uses the single call slot and the daily cap."""
        self._check_brief(brief)
        worst = self.settings.max_call_seconds / 60 * AI_SEK_PER_MINUTE
        self._reserve(brief, Number("practice", "practice"), self.clock(), worst)

    def _check_brief(self, brief) -> None:
        if problems := brief.problems():
            raise CallRefused(problems[0])
        if not self.store.brief_approved(brief):
            raise CallRefused("The brief has to be approved, unchanged, before calling.")

    def _reserve(self, brief, number: Number, now: float, worst: float) -> None:
        if self.store.spent(since=now - 86400) + worst > self.settings.daily_cap_sek:
            raise CallRefused("The daily spending cap does not leave room for another call.")
        if not self.store.reserve_call(brief, number, now):
            raise CallRefused("Another call is already in progress.")
