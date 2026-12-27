"""Offers and approvals.

An approval is a signed record tied to the exact terms of one offer. Creating one needs an
OwnerDesk, which only the owner's login (or the simulator's owner prompt) holds. The call engine gets an
ApprovalReader, which can check and use approvals but has no way to create them.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .brief import normalise

Decision = Literal["approved", "rejected", "countered"]


class Terms(BaseModel):
    model_config = ConfigDict(frozen=True)

    what: str
    amount: int | None = None
    currency: str = "SEK"
    conditions: tuple[str, ...] = Field(default_factory=tuple)

    def fingerprint(self) -> str:
        canonical = json.dumps([normalise(self.what), self.amount, self.currency.upper(),
                                sorted(normalise(c) for c in self.conditions)], ensure_ascii=False)
        return hashlib.sha256(canonical.encode()).hexdigest()


@dataclass
class Offer:
    terms: Terms
    brief_id: str
    firm: bool = False
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    created: float = field(default_factory=time.time)
    status: Literal["noted", "pending", "approved", "rejected", "countered", "accepted", "void"] = "noted"


@dataclass(frozen=True)
class Approval:
    offer_id: str
    brief_id: str
    fingerprint: str
    expires: float
    signature: str


class ApprovalError(Exception):
    pass


class _Ledger:
    def __init__(self, secret: bytes):
        self._secret = secret
        self.offers: dict[str, Offer] = {}
        self.approvals: dict[str, Approval] = {}

    def sign(self, offer_id: str, brief_id: str, fingerprint: str, expires: float) -> str:
        message = json.dumps([offer_id, brief_id, fingerprint, expires]).encode()
        return hmac.new(self._secret, message, hashlib.sha256).hexdigest()


class ApprovalReader:
    """What the call engine sees: record offers, check approvals, use them once."""

    def __init__(self, ledger: _Ledger, clock=time.time):
        self.__ledger = ledger
        self._clock = clock

    def record(self, offer: Offer) -> Offer:
        offer.status = "pending" if offer.status == "pending" else "noted"
        self.__ledger.offers[offer.id] = offer
        return offer

    def offer(self, offer_id: str) -> Offer | None:
        return self.__ledger.offers.get(offer_id)

    def check(self, offer_id: str, terms: Terms, brief_id: str) -> None:
        """Raise unless a valid, unused approval exists for exactly these terms."""
        approval = self.__ledger.approvals.get(offer_id)
        offer = self.__ledger.offers.get(offer_id)
        if approval is None or offer is None:
            raise ApprovalError("no approval exists for this offer")
        expected = self.__ledger.sign(approval.offer_id, approval.brief_id, approval.fingerprint, approval.expires)
        if not hmac.compare_digest(expected, approval.signature) or approval.offer_id != offer_id:
            raise ApprovalError("the approval signature is not valid")
        if approval.brief_id != brief_id:
            raise ApprovalError("the approval belongs to another task")
        if self._clock() > approval.expires:
            raise ApprovalError("the approval has expired")
        if offer.status != "approved":
            raise ApprovalError(f"the offer is {offer.status}")
        if approval.fingerprint != terms.fingerprint():
            raise ApprovalError("the terms differ from what was approved")

    def use(self, offer_id: str, terms: Terms, brief_id: str) -> None:
        self.check(offer_id, terms, brief_id)
        self.__ledger.offers[offer_id].status = "accepted"
        del self.__ledger.approvals[offer_id]

    def void(self, offer_id: str) -> None:
        self.__ledger.approvals.pop(offer_id, None)
        if offer := self.__ledger.offers.get(offer_id):
            offer.status = "void"


class OwnerDesk:
    """The only place approvals are made. Give this to the owner's session, never to the call engine."""

    def __init__(self, secret: bytes, clock=time.time, valid_seconds: float = 7 * 86400):
        if len(secret) < 32:
            raise ValueError("the approval secret must be at least 32 bytes")
        self._ledger = _Ledger(secret)
        self._clock = clock
        self._valid = valid_seconds

    def reader(self) -> ApprovalReader:
        return ApprovalReader(self._ledger, self._clock)

    def pending(self) -> list[Offer]:
        return [o for o in self._ledger.offers.values() if o.status == "pending"]

    def offers(self) -> list[Offer]:
        return list(self._ledger.offers.values())

    def decide(self, offer_id: str, decision: Decision) -> Offer:
        offer = self._ledger.offers.get(offer_id)
        if offer is None:
            raise ApprovalError("unknown offer")
        if offer.status not in ("pending", "noted"):
            raise ApprovalError(f"the offer is already {offer.status}")
        offer.status = decision
        if decision == "approved":
            expires = self._clock() + self._valid
            fingerprint = offer.terms.fingerprint()
            self._ledger.approvals[offer.id] = Approval(
                offer.id, offer.brief_id, fingerprint, expires,
                self._ledger.sign(offer.id, offer.brief_id, fingerprint, expires))
        return offer
