import json
import random
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timedelta
from uuid import uuid4

import httpx
import pytest

from post_bot_v2.automation import Engine, Scheduler
from post_bot_v2.backup import backup, restore
from post_bot_v2.db import connect, migrate
from post_bot_v2.media import path_for, sha
from post_bot_v2.models import Content
from post_bot_v2.publisher import FacebookPublisher, Result
from post_bot_v2.schedule import UTC, Schedule, next_slot
from post_bot_v2.store import Problem, Store
from tests.conftest import png


class Clock:
    at = datetime(2027, 1, 4, 14, 59, 58, tzinfo=UTC)

    def __call__(self):
        return self.at


class Publisher:
    def __init__(self):
        self.calls = []
        self.result = Result("success", facebook_id="1356314250905636_123")
        self.before = None

    def preflight(self):
        if self.before:
            self.before()
        return None

    def publish(self, attempt, image):
        assert (sha(image) if image is not None else None) == attempt["image_sha256"]
        self.calls.append(dict(attempt))
        return self.result


@pytest.fixture
def pool(config):
    config = replace(config, live_enabled=True)
    config.data_root.mkdir()
    config.media_root.mkdir()
    migrate(config.database)
    publisher, clock = Publisher(), Clock()
    engine, store = Engine(config, publisher, clock, random.Random(17)), Store(config)

    def add(index, variations=None):
        post = store.create(
            Content(
                title=f"Synthetic {index}", caption=f"Synthetic body {index}", variations=variations or []
            )
        )
        post = store.upload(post["id"], png((index % 256, (index * 37) % 256, (index * 53) % 256)), 1)
        return store.set_enabled(post["id"], True, post["revision"])

    engine.configure(Schedule(enabled=True, weekdays=[0, 2, 4], times=["09:00", "13:00"]), 1)
    return engine, store, publisher, clock, add


def publish(engine, clock):
    clock.at += timedelta(minutes=1)
    attempt = engine.claim(clock.at, clock.at.isoformat())
    if attempt:
        engine.dispatch(attempt)
    return attempt


def test_hundred_post_cycles_restart_and_image_association(pool):
    engine, store, publisher, clock, add = pool
    posts = {p["id"]: p for p in [add(i) for i in range(100)]}
    for _ in range(100):
        publish(engine, clock)
    first = [a["post_id"] for a in publisher.calls]
    assert len(set(first)) == 100 and set(first) == set(posts)
    assert engine.status()["cycle_completed"] == 100
    restarted = Engine(engine.config, publisher, clock, random.Random(29))
    for _ in range(100):
        publish(restarted, clock)
    second = [a["post_id"] for a in publisher.calls[100:]]
    assert len(set(second)) == 100 and second[0] != first[-1]
    for attempt in publisher.calls:
        assert attempt["caption"] == posts[attempt["post_id"]]["caption"]
        assert attempt["image_id"] == posts[attempt["post_id"]]["current_image_id"]
    assert store.list()["total"] == 100
    assert len(restarted.history(100)["attempts"]) == 100 and restarted.history()["total"] == 200


def test_pool_changes_and_retained_variations(pool):
    engine, store, publisher, clock, add = pool
    first, disabled, archived = add(1, ["Synthetic alternate 1"]), add(2), add(3)
    store.set_enabled(disabled["id"], False, disabled["revision"])
    store.set_state(archived["id"], "archived", archived["revision"])
    publish(engine, clock)
    assert publisher.calls[-1]["post_id"] == first["id"]
    added = add(4)
    publish(engine, clock)
    assert publisher.calls[-1]["post_id"] == added["id"]
    assert engine.status()["cycle_completed"] == 2
    publish(engine, clock)
    assert publisher.calls[-1]["post_id"] == first["id"]
    assert publisher.calls[-1]["caption"] == "Synthetic alternate 1"
    changed = store.update(
        added["id"], Content(title="Edited synthetic", caption="Edited body"), added["revision"]
    )
    publish(engine, clock)
    assert publisher.calls[-1]["caption"] == changed["caption"]


def test_schedule_days_times_dst_and_strict_validation():
    spring = datetime(2027, 3, 14, 6, tzinfo=UTC)
    assert next_slot(spring, [6], ["02:30"])[0] == datetime(2027, 3, 21, 7, 30, tzinfo=UTC)
    fall = datetime(2027, 11, 7, 5, tzinfo=UTC)
    assert next_slot(fall, [6], ["01:30"])[0] == datetime(2027, 11, 7, 6, 30, tzinfo=UTC)
    assert next_slot(datetime(2027, 11, 7, 6, 31, tzinfo=UTC), [6], ["01:30"])[0] == datetime(
        2027, 11, 14, 7, 30, tzinfo=UTC
    )
    assert next_slot(datetime(2027, 1, 5, 12, tzinfo=UTC), [0, 2], ["09:00"])[0].weekday() == 2
    assert next_slot(fall, [], ["09:00"]) is None
    with pytest.raises(ValueError):
        Schedule(enabled=True)
    with pytest.raises(ValueError):
        Schedule(weekdays=[7], times=["25:00"])


def test_scheduler_multiple_slots_edits_pause_restart_and_missed_slots(pool):
    engine, _, publisher, clock, add = pool
    add(1)
    worker = Scheduler(engine)
    worker.tick()
    clock.at += timedelta(seconds=2)
    worker.tick()
    assert len(publisher.calls) == 1
    restarted = Scheduler(engine)
    restarted.tick()
    assert len(publisher.calls) == 1
    assert engine.claim(clock.at, "2027-01-04T09:00") is None
    clock.at = datetime(2027, 1, 4, 18, 59, 58, tzinfo=UTC)
    worker.tick()
    clock.at += timedelta(seconds=2)
    worker.tick()
    assert len(publisher.calls) == 2
    engine.configure(Schedule(enabled=True, weekdays=[0], times=["13:01"]), engine.settings()["revision"])
    worker.tick()
    clock.at += timedelta(minutes=1)
    worker.tick()
    assert len(publisher.calls) == 3
    engine.configure(Schedule(enabled=False, weekdays=[0], times=["13:02"]), engine.settings()["revision"])
    worker.tick()
    clock.at += timedelta(minutes=1)
    worker.tick()
    assert len(publisher.calls) == 3
    engine.configure(Schedule(enabled=True, weekdays=[0], times=["14:00"]), engine.settings()["revision"])
    worker.tick()
    clock.at += timedelta(hours=3)
    worker.tick()
    assert len(publisher.calls) == 3
    assert engine.settings()["times"] == ["14:00"]


def test_empty_pool_and_failed_attempts_do_not_advance_rotation(pool):
    engine, _, publisher, clock, add = pool
    assert publish(engine, clock) is None and not publisher.calls
    add(1)
    publisher.result = Result("failure", "facebook_rate_limited", cooldown=3600)
    publish(engine, clock)
    assert engine.status()["cycle_completed"] == 0
    assert publish(engine, clock) is None
    clock.at += timedelta(hours=2)
    publisher.result = Result("success", facebook_id="1356314250905636_9")
    publish(engine, clock)
    assert engine.status()["cycle_completed"] == 1


def test_uncertain_hold_reconciliation_and_original_history(pool):
    engine, store, publisher, clock, add = pool
    post = add(1)
    publisher.result = Result("uncertain", "facebook_transport_outcome_unconfirmed", pause=True)
    attempt = publish(engine, clock)
    assert not engine.settings()["enabled"] and engine.status()["cycle_completed"] == 0
    assert engine.claim(post_id=post["id"], request_id=str(uuid4())) is None
    with pytest.raises(Problem):
        engine.configure(Schedule(enabled=True, weekdays=[0], times=["09:00"]), engine.settings()["revision"])
    restarted = Engine(engine.config, publisher, clock)
    restarted.recover()
    assert restarted.status()["unresolved_attempt"] == attempt
    engine.resolve(
        attempt, "published", "Owner inspected exact caption and image on the Page", "1356314250905636_999"
    )
    assert engine.status()["cycle_completed"] == 1 and not engine.settings()["enabled"]
    history = engine.history()["attempts"][0]
    assert history["status"] == "uncertain" and history["resolution"]["outcome"] == "published"
    store.update(post["id"], Content(title="Changed later", caption="Changed later body"), post["revision"])
    assert engine.history()["attempts"][0]["caption"] == "Synthetic body 1"
    with pytest.raises(Problem):
        engine.resolve(attempt, "not_published", "Second resolution is prohibited")


def test_interrupted_claims_and_dispatches_fail_closed(pool):
    engine, _, _, clock, add = pool
    add(1)
    attempt = engine.claim(clock.at, "first")
    engine.recover()
    assert engine.history()["attempts"][0]["status"] == "failure"
    with closing(connect(engine.path)) as db:
        db.execute("UPDATE publication_attempts SET status='dispatching' WHERE id=?", (attempt,))
        db.commit()
    engine.recover()
    assert engine.status()["unresolved_attempt"] == attempt
    assert not engine.settings()["enabled"]


def test_concurrent_claim_and_dispatch_only_one_post(pool):
    engine, _, publisher, clock, add = pool
    add(1)
    with ThreadPoolExecutor(max_workers=8) as threads:
        claims = list(threads.map(lambda i: engine.claim(clock.at, "slot-" + str(i)), range(8)))
    assert sum(bool(c) for c in claims) == 1
    attempt = next(c for c in claims if c)
    with ThreadPoolExecutor(max_workers=8) as threads:
        list(threads.map(lambda _: engine.dispatch(attempt), range(8)))
    assert len(publisher.calls) == 1


@pytest.mark.parametrize("action", ["pause", "disable", "edit", "corrupt"])
def test_changes_before_dispatch_never_send_stale_content(pool, action):
    engine, store, publisher, clock, add = pool
    post = add(1)
    attempt = engine.claim(clock.at, "slot")

    def change():
        if action == "pause":
            engine.configure(Schedule(), engine.settings()["revision"])
        elif action == "disable":
            store.set_enabled(post["id"], False, post["revision"])
        elif action == "edit":
            store.update(post["id"], Content(title="Changed", caption="Changed"), post["revision"])
        else:
            target = path_for(engine.config.media_root, post["current_image_id"], "rendition")
            stat = target.stat()
            target.write_bytes(b"x" * stat.st_size)
            import os

            os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns))

    publisher.before = change
    engine.dispatch(attempt)
    assert not publisher.calls and engine.status()["cycle_completed"] == 0
    assert engine.history()["attempts"][0]["status"] == "failure"


def test_live_gate_and_backup_restore_preserve_schedule_rotation_history(pool, tmp_path):
    engine, _, _, clock, add = pool
    add(1)
    publish(engine, clock)
    locked = Engine(replace(engine.config, live_enabled=False))
    with pytest.raises(Problem):
        locked.claim(clock.at, "locked")
    archive = tmp_path / "backup/snapshot.tar.gz"
    result = backup(engine.config.data_root, archive)
    restored = tmp_path / "restored"
    restore(archive, restored, result["archive_sha256"])
    recovered = Engine(replace(engine.config, data_root=restored), clock=clock)
    assert recovered.settings() == engine.settings()
    assert recovered.status()["cycle_completed"] == 1
    assert recovered.history() == engine.history()


@pytest.mark.parametrize("outcome", ["success", "timeout", "rate", "permission", "server", "malformed"])
def test_facebook_adapter_multipart_gates_and_sanitized_outcomes(config, outcome):
    migrate(config.database)
    credential = config.api_key_file.parent / "facebook.json"
    credential.write_text(json.dumps({"page_id": "1356314250905636", "page_token": "synthetic-token"}))
    credential.chmod(0o600)
    config = replace(config, facebook_file=credential, live_enabled=True)
    calls = []

    def facebook(request):
        calls.append(request)
        assert request.headers["authorization"] == "Bearer synthetic-token"
        if request.method == "GET":
            if request.url.path.endswith("/me"):
                return httpx.Response(200, json={"id": "1356314250905636", "name": "Synthetic Page"})
            if request.url.path.endswith("/permissions"):
                return httpx.Response(400, json={"error": {}})
            return httpx.Response(
                200,
                json={
                    "permalink_url": "https://www.facebook.com/test/posts/123",
                    "created_time": "2027-01-04T09:00:00-0600",
                },
            )
        assert request.url.path.endswith("/1356314250905636/photos")
        assert b"Exact synthetic caption" in request.content and b'name="source"' in request.content
        assert b"JPEG-SYNTHETIC-BYTES" in request.content
        if outcome == "timeout":
            raise httpx.ReadTimeout("synthetic-token-private-error")
        return {
            "success": httpx.Response(200, json={"id": "123", "post_id": "1356314250905636_456"}),
            "rate": httpx.Response(429, json={"error": {"code": 80001}}, headers={"retry-after": "120"}),
            "permission": httpx.Response(403, json={"error": {"code": 200}}),
            "server": httpx.Response(503, json={}),
            "malformed": httpx.Response(200, content=b"invalid"),
        }[outcome]

    transport = httpx.MockTransport(facebook)
    publisher = FacebookPublisher(config, transport)
    assert publisher.preflight() is None
    image = b"JPEG-SYNTHETIC-BYTES"
    result = publisher.publish({"caption": "Exact synthetic caption", "image_sha256": sha(image)}, image)
    assert (
        result.status
        == {
            "success": "success",
            "timeout": "uncertain",
            "rate": "failure",
            "permission": "failure",
            "server": "uncertain",
            "malformed": "uncertain",
        }[outcome]
    )
    assert "synthetic-token" not in str(result)
    if outcome == "success":
        assert result.published_at == "2027-01-04T15:00:00+00:00"
    assert sum(r.method == "POST" for r in calls) == 1
    locked = FacebookPublisher(replace(config, live_enabled=False), transport)
    assert (
        locked.publish({"caption": "", "image_sha256": sha(image)}, image).error == "live_publishing_disabled"
    )
    assert sum(r.method == "POST" for r in calls) == 1


@pytest.mark.parametrize("mode", ["rate", "timeout", "wrong_page", "permissions"])
def test_preflight_never_sends_when_identity_permissions_or_transport_fail(config, mode):
    migrate(config.database)
    path = config.api_key_file.parent / "facebook.json"
    path.write_text(json.dumps({"page_id": "1356314250905636", "page_token": "SYNTHETIC-PRIVATE-TOKEN"}))
    path.chmod(0o600)
    config = replace(config, facebook_file=path, live_enabled=True)

    def respond(request):
        assert request.method == "GET"
        if mode == "timeout":
            raise httpx.ReadTimeout("SYNTHETIC-PRIVATE-TOKEN")
        if mode == "rate":
            return httpx.Response(429, json={"error": {"code": 80001}}, headers={"retry-after": "90"})
        if request.url.path.endswith("/permissions"):
            return httpx.Response(
                200, json={"data": [{"permission": "pages_read_engagement", "status": "granted"}]}
            )
        return httpx.Response(
            200, json={"id": "999" if mode == "wrong_page" else "1356314250905636", "name": "Synthetic Page"}
        )

    result = FacebookPublisher(config, httpx.MockTransport(respond)).preflight()
    assert result.status == "failure"
    assert result.pause is (mode in {"wrong_page", "permissions"})
    assert result.cooldown == {"rate": 90, "timeout": 60, "wrong_page": 0, "permissions": 0}[mode]
    assert b"SYNTHETIC-PRIVATE-TOKEN" not in config.database.read_bytes()


def test_optional_images_full_pool_new_post_and_reshuffle(pool, tmp_path):
    engine, store, publisher, clock, add = pool
    posts = [add(i) for i in range(50)]
    for i in range(50, 100):
        p = store.create(Content(title=f"Synthetic text {i}", caption=f"Synthetic text body {i}"))
        posts.append(store.set_enabled(p["id"], True, p["revision"]))
    for _ in range(20):
        publish(engine, clock)
    cycle = engine.status()["cycle_id"]
    extra = store.create(Content(title="Synthetic late text", caption="Synthetic late text body"))
    extra = store.set_enabled(extra["id"], True, extra["revision"])
    assert engine.status()["cycle_completed"] == 20
    for _ in range(81):
        publish(engine, clock)
        assert engine.status()["cycle_id"] == cycle
    assert len({p["post_id"] for p in publisher.calls}) == 101
    assert publisher.calls[-1]["post_id"] == extra["id"]
    assert engine.status()["cycle_completed"] == 101
    first = [p["post_id"] for p in publisher.calls]
    for _ in range(101):
        publish(engine, clock)
    second = [p["post_id"] for p in publisher.calls[101:]]
    assert len(set(second)) == 101 and first[-1] != second[0] and first != second
    text_attempts = [p for p in publisher.calls if p["image_id"] is None]
    assert len(text_attempts) == 102
    assert all(p["image_sha256"] is None and p["original_sha256"] is None for p in text_attempts)
    archive = tmp_path / "optional-images.tar.gz"
    info = backup(engine.config.data_root, archive)
    restored = tmp_path / "optional-restored"
    restore(archive, restored, info["archive_sha256"])
    retained = Engine(replace(engine.config, data_root=restored), publisher, clock)
    assert retained.history()["total"] == 202 and retained.status()["cycle_completed"] == 101


@pytest.mark.parametrize("outcome", ["success", "timeout", "rate", "malformed"])
def test_text_publisher_single_feed_request_no_fallback(config, outcome):
    migrate(config.database)
    path = config.api_key_file.parent / "text-facebook.json"
    path.write_text(json.dumps({"page_id": "1356314250905636", "page_token": "synthetic-text-token"}))
    path.chmod(0o600)
    config = replace(config, facebook_file=path, live_enabled=True)
    calls = []
    def respond(request):
        calls.append(request)
        if request.method == "GET":
            return httpx.Response(200, json={})
        assert request.url.path.endswith("/1356314250905636/feed")
        assert request.content == b"message=Exact+text+body&published=true"
        if outcome == "timeout":
            raise httpx.ReadTimeout("synthetic-text-token")
        return {
            "success": httpx.Response(200, json={"id": "1356314250905636_456"}),
            "rate": httpx.Response(429, json={"error": {"code": 80001}}),
            "malformed": httpx.Response(200, json={"id": "999_456"}),
        }[outcome]
    publisher = FacebookPublisher(config, httpx.MockTransport(respond))
    attempt = {"caption": "Exact text body", "image_id": None, "image_sha256": None, "original_sha256": None}
    result = publisher.publish(attempt, None)
    assert result.status == {
        "success": "success", "timeout": "uncertain", "rate": "failure", "malformed": "uncertain"
    }[outcome]
    assert sum(r.method == "POST" for r in calls) == 1
    before = len(calls)
    assert publisher.publish({**attempt, "image_id": "missing"}, None).status == "failure"
    assert publisher.publish({**attempt, "image_sha256": "missing"}, None).status == "failure"
    assert publisher.publish({**attempt, "caption": " "}, None).status == "failure"
    assert len(calls) == before
    locked = FacebookPublisher(replace(config, live_enabled=False), httpx.MockTransport(respond))
    assert locked.publish(attempt, None).error == "live_publishing_disabled"
    assert len(calls) == before
