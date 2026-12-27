import time

import pytest
from fastapi.testclient import TestClient

from carlbot.config import Settings
from carlbot.web import create_app

from .helpers import offer
from .webfakes import PASSWORD, make_app

NUMBER = "070-174 06 05"


@pytest.fixture
def web(tmp_path):
    with TestClient(make_app(tmp_path), base_url="https://test", headers={"x-carlbot": "1"}) as client:
        client.post("/api/login", json={"password": PASSWORD})
        client.script = client.app.state.script
        client.calls = client.app.state.calls
        yield client


def ready_brief(web):
    made = web.post("/api/briefs", json={"task": "Ring om bilen", "number": NUMBER, "name": "Testbilar"}).json()
    assert web.post(f"/api/briefs/{made['brief']['id']}/approve", json=made["brief"]).status_code == 200
    return made["brief"]


def start(web):
    brief = ready_brief(web)
    return brief, web.post("/api/calls", json={"brief_id": brief["id"]}).json()["id"]


def hear(web, text, *turns):
    web.script.then(*turns)
    assert web.post("/api/live/hear", json={"text": text}).status_code == 200


def state(web):
    return web.get("/api/state").json()


def finished(web, call_id):
    for _ in range(100):
        data = web.get(f"/api/calls/{call_id}").json()
        if data["summary"]:
            return data
        time.sleep(0.01)
    raise AssertionError("no summary")


def test_everything_needs_login(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app, base_url="https://test", headers={"x-carlbot": "1"}) as client:
        for route in app.routes:
            path = getattr(route, "path", "")
            if path.startswith("/api/") and path not in ("/api/login", "/api/logout"):
                method = next(iter(route.methods))
                assert client.request(method, path.replace("{contact_id}", "1"), json={}).status_code == 401, path
        assert client.get("/api/state", cookies={"carlbot": "9999999999.aa.bb"}).status_code == 401


def test_login_cookie_and_throttling(tmp_path):
    with TestClient(make_app(tmp_path), base_url="https://test", headers={"x-carlbot": "1"}) as client:
        cookie = client.post("/api/login", json={"password": PASSWORD}).headers["set-cookie"].lower()
        assert all(flag in cookie for flag in ("httponly", "secure", "samesite=strict"))
        client.app.state.calls  # noqa: B018
        codes = [client.post("/api/login", json={"password": "wrong"}).status_code for _ in range(6)]
        assert codes == [401] * 5 + [429]


def test_other_sites_cannot_post(web):
    assert web.post("/api/live/hangup", headers={"x-carlbot": ""}).status_code == 403


@pytest.mark.parametrize("settings", [{"app_password": "short"}, {"approval_secret": "change-me"}])
def test_refuses_to_start_with_weak_secrets(tmp_path, settings):
    good = {"app_password": PASSWORD, "approval_secret": "x" * 40, "data_dir": tmp_path}
    with pytest.raises(RuntimeError):
        create_app(Settings(**good | settings))


def test_no_call_without_an_approved_brief(web):
    made = web.post("/api/briefs", json={"task": "Ring om bilen"}).json()
    brief = made["brief"]
    assert web.post("/api/calls", json={"brief_id": brief["id"]}).status_code == 409
    changed = brief | {"goal": "Köp bilen."}
    assert web.post(f"/api/briefs/{brief['id']}/approve", json=changed).status_code == 409


def test_blocked_numbers_are_refused_early(web):
    assert web.post("/api/briefs", json={"task": "Ring", "number": "112"}).status_code == 409
    assert web.post("/api/contacts", json={"name": "X", "number": "0900-123 45 67"}).status_code == 409


def test_one_call_at_a_time_and_hang_up(web):
    brief, call_id = start(web)
    assert web.post("/api/calls", json={"brief_id": brief["id"]}).status_code == 409
    assert web.post("/api/live/hangup").status_code == 200
    assert state(web)["live"] is None
    assert finished(web, call_id)["outcome"] == "owner_hung_up"


def test_approve_during_a_call(web):
    _, call_id = start(web)
    hear(web, "Du får den för 205 000 kr.", [offer(205_000)], ["Kim måste godkänna det."])
    pending = state(web)["live"]["offers"][0]
    assert (pending["status"], pending["amount"]) == ("pending", 205_000)
    web.script.then([("confirm_approved_offer", {"offer_id": pending["id"]})])
    assert web.post(f"/api/offers/{pending['id']}", json={"decision": "approved"}).status_code == 200
    hear(web, "Ja, det stämmer.", ["Tack, hej då.", ("end_call", {"reason": "goal_reached"})])
    data = finished(web, call_id)
    assert "205 000" in data["summary"]["accepted"] and data["offers"][0]["status"] == "accepted"


def test_owner_too_slow_then_approves_after_a_restart_and_calls_back(tmp_path):
    options = dict(base_url="https://test", headers={"x-carlbot": "1"})
    with TestClient(make_app(tmp_path, owner_reply_seconds=0), **options) as web:
        web.post("/api/login", json={"password": PASSWORD})
        web.script = web.app.state.script
        brief, call_id = start(web)
        hear(web, "Du får den för 205 000 kr.", [offer(205_000)], ["Kim måste godkänna det."])
        data = finished(web, call_id)
        assert data["outcome"] == "needs_owner" and "hör av sig" in data["transcript"][-1][1]
        good = data["offers"][0]["id"]
        assert web.post("/api/calls", json={"brief_id": brief["id"], "offer_id": good}).status_code == 409
        assert web.post(f"/api/offers/{good}", json={"decision": "approved"}).status_code == 200

    with TestClient(make_app(tmp_path), **options) as web:
        web.post("/api/login", json={"password": PASSWORD})
        web.script = web.app.state.script
        assert web.post("/api/calls", json={"brief_id": brief["id"], "offer_id": good}).status_code == 200
        hear(web, "Testbilar, hej.", [("confirm_approved_offer", {"offer_id": good})])
        assert good in web.app.state.calls.live.talk.messages[1]["content"]
        hear(web, "Ja, precis.", [])
        assert "accepterar" in state(web)["live"]["transcript"][-1][1]


def test_time_limit_ends_the_call(tmp_path):
    app = make_app(tmp_path, max_call_seconds=0)
    with TestClient(app, base_url="https://test", headers={"x-carlbot": "1"}) as web:
        web.post("/api/login", json={"password": PASSWORD})
        _, call_id = start(web)
        assert finished(web, call_id)["outcome"] == "time_limit"


def test_a_restart_frees_a_stuck_call(tmp_path):
    options = dict(base_url="https://test", headers={"x-carlbot": "1"})
    with TestClient(make_app(tmp_path), **options) as web:
        web.post("/api/login", json={"password": PASSWORD})
        brief, _ = start(web)
    with TestClient(make_app(tmp_path), **options) as web:
        web.post("/api/login", json={"password": PASSWORD})
        assert state(web)["calls"][0]["outcome"] == "interrupted"
        assert web.post("/api/calls", json={"brief_id": brief["id"]}).status_code == 200


def test_deleting_a_call_removes_everything_about_it(web, tmp_path):
    _, call_id = start(web)
    hear(web, "Du får den för 205 000 kr, sa Robin.", [offer(205_000)], ["Kim måste godkänna det."])
    assert web.delete(f"/api/calls/{call_id}").status_code == 409  # not while it is running
    web.post("/api/live/hangup")
    finished(web, call_id)
    assert web.delete(f"/api/calls/{call_id}").status_code == 200
    assert state(web)["calls"] == [] and web.get(f"/api/calls/{call_id}").status_code == 404
    db = web.calls.store.db
    for table in ("briefs", "transcript", "offers", "calls"):
        assert db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0, table
    assert b"Robin" not in (tmp_path / "carlbot.db").read_bytes()


async def test_nothing_is_recorded_after_hanging_up_mid_reply():
    from .helpers import Call

    call = Call(None, ["Finns bilen kvar?", "Vad kostar den?"])
    said = []
    async for action in call.talk.hear("Hallå?"):
        said.append(action)
        if len(said) == 2:
            call.talk.ended = "owner_hung_up"
    assert len(said) == 2 and len(call.talk.transcript) == 3
