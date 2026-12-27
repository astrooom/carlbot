import pytest

from carlbot.config import Settings
from carlbot.limits import CallGuard, CallRefused, check_number
from carlbot.store import Store

from .helpers import car_brief

MOBILE, OTHER = "070-174 06 05", "070-174 06 06"  # from the PTS range reserved for fiction


@pytest.mark.parametrize("number", [
    "112", "911", "+46112", "114 14", "1177", "118 118", "0900-123 45 67", "0939-100 00 00", "0944-12 34 56",
    "+1 900 555 0123", "+44 20 7946 0000", "hello", "", "070-174 06 05 ext 5",
])
def test_blocked_numbers(number):
    with pytest.raises(CallRefused):
        check_number(number)


@pytest.mark.parametrize("number,e164,kind", [
    (MOBILE, "+46701740605", "mobile"), ("08-465 004 00", "+46846500400", "landline"),
    ("0771-00 00 00", "+46771000000", "landline"),
])
def test_ordinary_numbers(number, e164, kind):
    assert (check_number(number).e164, check_number(number).kind) == (e164, kind)


class Setup:
    def __init__(self, **settings):
        self.now, self.store, self.brief = 1_000_000.0, Store(":memory:"), car_brief()
        self.guard = CallGuard(self.store, Settings(**settings), clock=lambda: self.now)
        self.store.save_brief(self.brief)
        self.store.approve_brief(self.brief)

    def call(self, number=MOBILE, cost=1.0):
        self.guard.authorise(number, self.brief)
        self.store.end_call(self.store.active_call(), self.now, cost, "done")


def test_the_brief_must_be_approved_and_unchanged():
    s = Setup()
    s.brief.limits.append("Du får köpa bilen.")
    with pytest.raises(CallRefused, match="approved"):
        s.guard.authorise(MOBILE, s.brief)
    s.store.save_brief(s.brief)  # saving a change clears the approval
    with pytest.raises(CallRefused, match="approved"):
        s.guard.authorise(MOBILE, s.brief)


def test_one_call_at_a_time():
    s = Setup()
    s.guard.authorise(MOBILE, s.brief)
    with pytest.raises(CallRefused, match="already in progress"):
        s.guard.authorise(OTHER, s.brief)


def test_no_redial_loops():
    s = Setup()
    s.call()
    with pytest.raises(CallRefused, match="a moment ago"):
        s.call()
    for _ in range(2):
        s.now += 200
        s.call()
    s.now += 200
    with pytest.raises(CallRefused, match="maximum number"):
        s.call()


def test_daily_cap_survives_deleting_calls():
    s = Setup(daily_cap_sek=30)
    s.guard.authorise(MOBILE, s.brief)
    call_id = s.store.active_call()
    s.store.end_call(call_id, s.now, 25, "done")
    s.store.delete_call(call_id)
    s.store.save_brief(s.brief)
    s.store.approve_brief(s.brief)
    with pytest.raises(CallRefused, match="spending cap"):
        s.guard.authorise(OTHER, s.brief)


def test_old_calls_are_purged_with_their_content():
    s = Setup()
    s.guard.authorise(MOBILE, s.brief)
    call_id = s.store.active_call()
    s.store.add_line(call_id, "other", "Hallå?")
    s.store.end_call(call_id, s.now, 1, "done")
    assert s.store.purge(s.now + 29 * 86400, 30) == 0
    assert s.store.purge(s.now + 31 * 86400, 30) == 1
    assert s.store.transcript(call_id) == []
    assert s.store.db.execute("SELECT COUNT(*) FROM briefs WHERE id=?", (s.brief.id,)).fetchone()[0] == 0
