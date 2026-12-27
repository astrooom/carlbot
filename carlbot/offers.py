"""Offers and approvals.

An approval is a signed record tied to the exact terms of one offer. Creating one needs an
OwnerDesk, which only the owner's login (or the simulator's owner prompt) holds. The call engine gets an
ApprovalReader, which can check and use approvals but has no way to create them.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
import time
import uuid
from dataclasses import asdict, dataclass, field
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
    """Offers and approvals, optionally kept in SQLite so an approval survives a restart."""

    def __init__(self, secret: bytes, db: sqlite3.Connection | None = None):
        self._secret = secret
        self._db = db
        self.offers: dict[str, Offer] = {}
        self.approvals: dict[str, Approval] = {}
        if db:
            with db:
                db.execute("CREATE TABLE IF NOT EXISTS offers (id TEXT PRIMARY KEY, brief_id TEXT, terms TEXT, "
                           "firm INT, created REAL, status TEXT, approval TEXT)")
            for row in db.execute("SELECT id, brief_id, terms, firm, created, status, approval FROM offers"):
                self.offers[row[0]] = Offer(Terms.model_validate_json(row[2]), row[1], bool(row[3]), row[0], row[4], row[5])
                if row[6]:
                    self.approvals[row[0]] = Approval(**json.loads(row[6]))

    def save(self, offer: Offer) -> None:
        if self._db:
            approval = self.approvals.get(offer.id)
            with self._db:
                self._db.execute("INSERT OR REPLACE INTO offers VALUES (?,?,?,?,?,?,?)", (
                    offer.id, offer.brief_id, offer.terms.model_dump_json(), offer.firm, offer.created, offer.status,
                    json.dumps(asdict(approval)) if approval else None))

    def forget(self, brief_id: str) -> None:
        for offer_id in [o.id for o in self.offers.values() if o.brief_id == brief_id]:
            del self.offers[offer_id]
            self.approvals.pop(offer_id, None)
        if self._db:
            with self._db:
                self._db.execute("DELETE FROM offers WHERE brief_id=?", (brief_id,))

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
        self.__ledger.save(offer)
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
        self.__ledger.save(self.__ledger.offers[offer_id])

    def void(self, offer_id: str) -> None:
        self.__ledger.approvals.pop(offer_id, None)
        if offer := self.__ledger.offers.get(offer_id):
            offer.status = "void"
            self.__ledger.save(offer)


class OwnerDesk:
    """The only place approvals are made. Give this to the owner's session, never to the call engine."""

    def __init__(self, secret: bytes, clock=time.time, valid_seconds: float = 7 * 86400,
                 db: sqlite3.Connection | None = None):
        if len(secret) < 32:
            raise ValueError("the approval secret must be at least 32 bytes")
        self._ledger = _Ledger(secret, db)
        self._clock = clock
        self._valid = valid_seconds

    def reader(self) -> ApprovalReader:
        return ApprovalReader(self._ledger, self._clock)

    def pending(self) -> list[Offer]:
        return [o for o in self._ledger.offers.values() if o.status == "pending"]

    def offers(self) -> list[Offer]:
        return list(self._ledger.offers.values())

    def forget(self, brief_id: str) -> None:
        self._ledger.forget(brief_id)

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
        self._ledger.save(offer)
        return offer
