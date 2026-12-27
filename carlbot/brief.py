"""The call brief: what the agent may do, say and must keep to itself."""

from __future__ import annotations

import re
import uuid
from typing import Literal

from pydantic import BaseModel, Field

from .numbers import amounts

Language = Literal["sv", "en"]


class PriceLimits(BaseModel):
    role: Literal["buyer", "seller"] = "buyer"
    currency: str = "SEK"
    target: int | None = Field(None, description="The price the owner hopes for. Secret.")
    limit: int | None = Field(None, description="The worst price the owner would consider. Secret.")
    may_say: list[int] = Field(default_factory=list, description="Amounts the owner explicitly allows as bids.")
    may_reveal_limits: bool = False

    def secrets(self) -> set[int]:
        if self.may_reveal_limits:
            return set()
        return {n for n in (self.target, self.limit) if n is not None} - set(self.may_say)

    def meets_target(self, amount: int) -> bool:
        goal = self.target if self.target is not None else self.limit
        if goal is None:
            return True
        return amount <= goal if self.role == "buyer" else amount >= goal


class PrivateFact(BaseModel):
    topic: str = Field(description="Neutral label that is safe to show the phone model, such as 'budget'.")
    value: str = Field(description="The secret itself. Never shown to the phone model.")


class CallBrief(BaseModel):
    id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    contact_name: str = ""
    contact_type: Literal["friend", "other"] = "other"
    language: Language = "sv"
    goal: str
    shareable_facts: list[str] = Field(default_factory=list)
    private_facts: list[PrivateFact] = Field(default_factory=list)
    limits: list[str] = Field(default_factory=list)
    done_when: str = ""
    price: PriceLimits | None = None
    open_questions: list[str] = Field(default_factory=list)

    def public_text(self) -> str:
        return "\n".join([self.goal, *self.shareable_facts, *self.limits, self.done_when,
                          *(f.topic for f in self.private_facts)])

    def problems(self) -> list[str]:
        """Reasons this brief must not be used for a call yet."""
        found = []
        text = self.public_text()
        if not self.goal.strip():
            found.append("The goal is empty.")
        if self.price and (leaked := self.price.secrets() & amounts(text)):
            found.append(f"A secret price appears in text the phone model can see: {sorted(leaked)}")
        for fact in self.private_facts:
            if normalise(fact.value) and normalise(fact.value) in normalise(text):
                found.append(f"The private fact about '{fact.topic}' also appears in shareable text.")
        return found


def normalise(text: str) -> str:
    return re.sub(r"[\W_]+", " ", text.lower()).strip()
