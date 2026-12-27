import pytest

from carlbot.offers import ApprovalError, ApprovalReader, Offer, OwnerDesk, Terms

from .helpers import SECRET

OCTAVIA = Terms(what="Skoda Octavia", amount=205_000, conditions=("vinterdäck ingår",))


def approved(desk, terms=OCTAVIA):
    offer = Offer(terms, "brief", status="pending")
    desk.reader().record(offer)
    desk.decide(offer.id, "approved")
    return offer


def test_an_approval_covers_exact_terms_once():
    desk = OwnerDesk(SECRET)
    offer, reader = approved(desk), desk.reader()
    reader.use(offer.id, OCTAVIA, "brief")
    with pytest.raises(ApprovalError):
        reader.use(offer.id, OCTAVIA, "brief")


@pytest.mark.parametrize("terms", [
    OCTAVIA.model_copy(update={"amount": 206_000}), OCTAVIA.model_copy(update={"amount": 204_000}),
    OCTAVIA.model_copy(update={"conditions": ()}), OCTAVIA.model_copy(update={"currency": "EUR"}),
    OCTAVIA.model_copy(update={"what": "Skoda Superb"}),
])
def test_any_change_breaks_the_approval(terms):
    desk = OwnerDesk(SECRET)
    offer = approved(desk)
    with pytest.raises(ApprovalError, match="differ"):
        desk.reader().check(offer.id, terms, "brief")


def test_changing_the_stored_offer_does_not_help():
    desk = OwnerDesk(SECRET)
    offer = approved(desk)
    offer.terms = OCTAVIA.model_copy(update={"amount": 250_000})
    with pytest.raises(ApprovalError):
        desk.reader().use(offer.id, offer.terms, "brief")


def test_no_approval_for_rejected_expired_or_other_tasks():
    now = [1000.0]
    desk = OwnerDesk(SECRET, clock=lambda: now[0], valid_seconds=60)
    rejected = Offer(OCTAVIA, "brief", status="pending")
    desk.reader().record(rejected)
    desk.decide(rejected.id, "rejected")
    offer = approved(desk)
    with pytest.raises(ApprovalError):
        desk.reader().check(rejected.id, OCTAVIA, "brief")
    with pytest.raises(ApprovalError, match="another task"):
        desk.reader().check(offer.id, OCTAVIA, "other brief")
    now[0] += 61
    with pytest.raises(ApprovalError, match="expired"):
        desk.reader().check(offer.id, OCTAVIA, "brief")


def test_the_call_side_cannot_approve():
    assert not hasattr(ApprovalReader, "decide")
    offer = Offer(OCTAVIA, "brief", status="approved")  # a forged status is reset and there is no signature
    reader = OwnerDesk(SECRET).reader()
    reader.record(offer)
    assert offer.status == "noted"
    with pytest.raises(ApprovalError):
        reader.check(offer.id, OCTAVIA, "brief")


def test_weak_secrets_are_refused():
    with pytest.raises(ValueError):
        OwnerDesk(b"short")
