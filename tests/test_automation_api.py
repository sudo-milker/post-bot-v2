import time
from dataclasses import replace
from uuid import uuid4

import pytest

from post_bot_v2.automation import Engine, Scheduler
from post_bot_v2.models import Content
from post_bot_v2.publisher import Result
from post_bot_v2.store import Problem
from tests.conftest import create, upload
from tests.test_automation import pool as pool


def test_automation_api_locked_defaults_persistent_schedule_and_pool_toggle(client):
    status = client.get("/v1/automation").json()
    assert not status["settings"]["enabled"] and not status["live_publishing_enabled"]
    assert status["eligible_posts"] == 0
    change = {"enabled": False, "weekdays": [0, 2, 4], "times": ["09:00", "13:30", "09:00"]}
    assert client.put("/v1/automation", json=change).status_code == 428
    saved = client.put("/v1/automation", json=change, headers={"If-Match": "1"}).json()
    assert saved["times"] == ["09:00", "13:30"] and saved["timezone"] == "America/Chicago"
    assert client.put("/v1/automation", json=change, headers={"If-Match": "1"}).status_code == 409
    response = client.put(
        "/v1/automation", json={**change, "enabled": True}, headers={"If-Match": str(saved["revision"])}
    )
    assert response.status_code == 409 and response.json()["error"] == "live_publishing_disabled"
    post = upload(client, create(client))
    assert post["enabled"] is False
    path = "/v1/posts/" + post["id"]
    assert client.put(path + "/enabled", json={"enabled": True}).status_code == 428
    active = client.put(path + "/enabled", json={"enabled": True}, headers={"If-Match": "2"}).json()
    assert active["enabled"] is True and active["revision"] == 3
    assert client.get("/v1/automation").json()["eligible_posts"] == 1
    assert client.get("/v1/posts?enabled=true").json()["total"] == 1
    client.delete(path, headers={"If-Match": "3"})
    assert client.get("/v1/automation").json()["eligible_posts"] == 0
    assert client.get("/v1/posts?enabled=true").json()["total"] == 0
    assert client.get("/v1/publications").json()["total"] == 0
    manual = client.post(path + "/publish", headers={"Idempotency-Key": str(uuid4())})
    assert manual.status_code == 409 and manual.json()["error"] == "live_publishing_disabled"
    assert client.get("/v1/publications").json()["total"] == 0


def test_new_automation_routes_require_service_auth(client):
    for method, path in [
        ("GET", "/v1/automation"),
        ("PUT", "/v1/automation"),
        ("GET", "/v1/publications"),
        ("POST", "/v1/publications/" + str(uuid4()) + "/resolution"),
    ]:
        assert client.request(method, path, headers={"Authorization": "Bearer bad"}).status_code == 401


def test_idempotent_manual_claim_result_and_not_published_reconciliation(pool):
    engine, _, publisher, clock, add = pool
    post = add(1)
    request = str(uuid4())
    attempt = engine.claim(post_id=post["id"], request_id=request)
    engine.dispatch(attempt)
    assert engine.claim(post_id=post["id"], request_id=request) is None
    assert engine.manual_result(request)["id"] == attempt
    assert "owner_token" not in engine.manual_result(request)
    assert len(publisher.calls) == 1
    other = add(2)
    with pytest.raises(Problem):
        engine.claim(post_id=other["id"], request_id=request)
    publisher.result = Result("uncertain")
    ambiguous = engine.claim(post_id=post["id"], request_id=str(uuid4()))
    engine.dispatch(ambiguous)
    done = engine.status()["cycle_completed"]
    engine.resolve(ambiguous, "not_published", "Owner verified the synthetic Page had no such publication")
    assert engine.status()["cycle_completed"] == done
    assert not engine.settings()["enabled"]


def test_exclusive_worker_lock_and_locked_recovery(pool):
    engine, _, _, _, _ = pool
    locked = Engine(replace(engine.config, live_enabled=False))
    first, second = Scheduler(locked, interval=0.05), Scheduler(locked, interval=0.05)
    try:
        first.start()
        for _ in range(100):
            if first.owned:
                break
            time.sleep(0.01)
        assert first.owned
        second.start()
        second.thread.join(timeout=2)
        assert not second.owned and second.last_error == "scheduler_already_owned"
        assert not engine.settings()["enabled"]
    finally:
        first.stop()
        second.stop()


def test_edit_does_not_repeat_successful_post_in_same_cycle(pool):
    engine, store, publisher, clock, add = pool
    posts = [add(i) for i in range(3)]
    first = engine.claim(clock.at, "slot1")
    engine.dispatch(first)
    selected = store.get(publisher.calls[-1]["post_id"])
    store.update(
        selected["id"],
        Content(title="Edited successful", caption="Edited after success"),
        selected["revision"],
    )
    for i in range(2):
        attempt = engine.claim(clock.at, "slot-" + str(i + 2))
        engine.dispatch(attempt)
    assert len({p["post_id"] for p in publisher.calls}) == len(posts)
