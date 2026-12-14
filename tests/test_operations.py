import io
import json
import os
import tarfile
from contextlib import closing
from dataclasses import replace

import httpx
import pytest
from fastapi.testclient import TestClient

from post_bot_v2.api import create_app
from post_bot_v2.backup import backup, digest, restore
from post_bot_v2.config import EXPECTED_PAGE_ID
from post_bot_v2.db import MigrationError, connect, migrate, migration_files, schema_ready
from tests.conftest import create, upload


def test_backup_restore_with_images_and_approval(client, config, tmp_path):
    post = upload(client, create(client))
    client.post(f'/v1/posts/{post["id"]}/approval', headers={"If-Match": "2"})
    archive = tmp_path / "private-backups/snapshot.tar.gz"
    result = backup(config.data_root, archive)
    assert result["files"] == 4
    restored = tmp_path / "restored"
    restore(archive, restored, result["archive_sha256"])
    other = replace(config, data_root=restored)
    with TestClient(create_app(other), headers=client.headers) as recovered:
        preview = recovered.get(f'/v1/posts/{post["id"]}/preview').json()
        assert preview["content_ready"]
        assert recovered.get(f'/v1/posts/{post["id"]}/image/original').content == \
            client.get(f'/v1/posts/{post["id"]}/image/original').content
    with tarfile.open(archive) as tar:
        names = tar.getnames()
        assert not any("secret" in n or "credential" in n or "api-key" in n for n in names)
    with pytest.raises(ValueError):
        restore(archive, restored, result["archive_sha256"])
    with pytest.raises(ValueError):
        restore(archive, tmp_path / "wronghash", "0"*64)
    with pytest.raises(ValueError):
        backup(config.data_root, config.data_root / "unsafe.tar.gz")


def test_backup_fails_on_corrupt_media(client, config, tmp_path):
    post = upload(client, create(client))
    (config.media_root / post["current_image_id"] / "thumbnail").unlink()
    with pytest.raises(ValueError, match="backup_media_integrity_failed"):
        backup(config.data_root, tmp_path / "bad.tar.gz")


def test_restore_rejects_traversal_and_links(tmp_path):
    for name, link in [("../escape", False), ("media/00000000-0000-4000-8000-000000000000/original", True)]:
        archive = tmp_path / ("link.tar.gz" if link else "traversal.tar.gz")
        with tarfile.open(archive, "w:gz") as tar:
            info = tarfile.TarInfo(name)
            if link:
                info.type = tarfile.SYMTYPE
                info.linkname = "/etc/passwd"
                tar.addfile(info)
            else:
                info.size = 4
                tar.addfile(info, io.BytesIO(b"test"))
        with pytest.raises(ValueError):
            restore(archive, tmp_path / "restored", digest(archive))
        assert not (tmp_path / "restored").exists()
        assert not (tmp_path.parent / "escape").exists()


def test_migration_upgrade_repeat_checksum_and_future_schema(tmp_path):
    database = tmp_path / "data.sqlite3"
    migrate(database)
    assert schema_ready(database)
    # Recreate the exact schema-001 state, then verify the incremental 002 migration.
    with closing(connect(database)) as db:
        db.execute("DROP TABLE approvals")
        db.execute("DELETE FROM schema_migrations WHERE version='002_approvals.sql'")
        db.commit()
    migrate(database)
    migrate(database)
    with closing(connect(database)) as db:
        assert db.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 5
        db.execute("INSERT INTO schema_migrations VALUES('999_future.sql','unknown')")
        db.commit()
    with pytest.raises(MigrationError, match="newer"):
        migrate(database)
    assert len(migration_files()) == 5


@pytest.mark.parametrize("bind", ["0.0.0.0", "::", "8.8.8.8", "192.168.1.10"])
def test_reject_public_and_unapproved_bind(config, bind):
    with pytest.raises(ValueError, match="bind_must"):
        replace(config, bind_ip=bind).validate()


def test_config_secret_permissions_and_live_gate(config, monkeypatch):
    if os.name != "nt":
        config.api_key_file.chmod(0o644)
        with pytest.raises(ValueError, match="permissions"):
            config.validate()
        config.api_key_file.chmod(0o640)
        config.validate()
    assert config.live_enabled is False
    replace(config, live_enabled=True).validate()
    monkeypatch.setenv("POST_BOT_V2_AUTOMATION_ENABLED", "true")
    with pytest.raises(ValueError, match="persistent_settings"):
        config.validate()


def facebook_config(config, tmp_path, page_id=EXPECTED_PAGE_ID):
    file = tmp_path / "facebook.json"
    file.write_text(json.dumps({"page_id": page_id, "page_token": "synthetic-private-token"}))
    file.chmod(0o600)
    return replace(config, facebook_file=file)


def test_facebook_read_only_sanitized_metadata_and_history(config, tmp_path):
    cfg = facebook_config(config, tmp_path)
    seen = []
    failing = False
    def mock(request):
        seen.append(request)
        assert request.method == "GET"
        assert "synthetic-private-token" not in str(request.url)
        if failing:
            return httpx.Response(400, json={"error": {"message": "synthetic-private-token"}})
        if request.url.path.endswith("permissions"):
            return httpx.Response(200, json={"data": [
                {"permission": "pages_manage_posts", "status": "granted"}]})
        return httpx.Response(200, json={"id": EXPECTED_PAGE_ID, "name": "Blake's PC Repair"})
    with TestClient(create_app(cfg, httpx.MockTransport(mock)),
                    headers={"Authorization": "Bearer " + cfg.api_key()}) as c:
        result = c.post("/v1/facebook/connection/check")
        assert result.json()["connected"]
        assert result.json()["permissions"][0]["permission"] == "pages_manage_posts"
        assert result.json()["expires_at"] is None
        stamp = result.json()["last_successful_check"]
        assert stamp
        failing = True
        error = c.post("/v1/facebook/connection/check")
        assert error.json()["last_successful_check"] == stamp
        assert error.json()["status"] == "connection_failed"
        assert "synthetic-private-token" not in error.text
        cfg.facebook_file.unlink()
        status = c.get("/v1/facebook/connection").json()
        assert not status["credential_available"] and not status["connected"]
    assert len(seen) == 3
    assert b"synthetic-private-token" not in cfg.database.read_bytes()


@pytest.mark.parametrize("mode", ["wrong_page", "timeout", "bad_json", "missing"])
def test_facebook_failures(config, tmp_path, mode):
    cfg = facebook_config(config, tmp_path)
    if mode == "missing":
        cfg.facebook_file.unlink()
    def mock(request):
        if mode == "timeout":
            raise httpx.ConnectTimeout("synthetic-private-token")
        if mode == "bad_json":
            return httpx.Response(200, content=b"invalid")
        return httpx.Response(200, json={"id": "999", "name": "Wrong account"})
    with TestClient(create_app(cfg, httpx.MockTransport(mock)),
                    headers={"Authorization": "Bearer " + cfg.api_key()}) as c:
        result = c.post("/v1/facebook/connection/check")
        assert not result.json()["connected"]
        assert result.json()["last_successful_check"] is None
        assert "synthetic-private-token" not in result.text


def test_request_logs_are_allowlisted(client, capsys):
    import logging

    from post_bot_v2.api import logger
    capture = io.StringIO()
    handler = logging.StreamHandler(capture)
    logger.addHandler(handler)
    try:
        marker = "sensitive-token-in-path-and-query"
        client.get("/" + marker + "?access_token=" + marker)
        client.post("/v1/posts", json={"title": marker, "caption": marker})
    finally:
        logger.removeHandler(handler)
    assert marker not in capture.getvalue()
    rows = [json.loads(line) for line in capture.getvalue().splitlines()]
    assert all(row["event"] == "request" for row in rows)


def test_heavy_requests_wait_before_body_buffering(config):
    import asyncio

    from post_bot_v2.api import Boundary

    async def exercise():
        first_entered, release_first = asyncio.Event(), asyncio.Event()
        reads, responses = [], []

        async def inner(scope, receive, send):
            await receive()
            if scope["test_id"] == 1:
                first_entered.set()
                await release_first.wait()
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"ok"})

        boundary = Boundary(inner, config, config.api_key())

        async def request(number):
            scope = {"type": "http", "path": "/v1/library/import", "method": "POST",
                     "headers": [(b"authorization", b"Bearer " + config.api_key().encode())],
                     "test_id": number}

            async def receive():
                reads.append(number)
                return {"type": "http.request", "body": b"{}", "more_body": False}

            async def send(message):
                responses.append(message)

            await boundary(scope, receive, send)

        first = asyncio.create_task(request(1))
        await first_entered.wait()
        second = asyncio.create_task(request(2))
        await asyncio.sleep(0)
        assert reads == [1]
        release_first.set()
        await asyncio.gather(first, second)
        assert reads == [1, 2]
        assert sum(m["type"] == "http.response.start" for m in responses) == 2

    asyncio.run(exercise())


def test_reusable_image_migration_preserves_existing_library(config, monkeypatch):
    import post_bot_v2.db as database
    from post_bot_v2.models import Content
    from post_bot_v2.store import Store
    from tests.conftest import png

    files = migration_files()
    with monkeypatch.context() as old:
        old.setattr(database, "migration_files", lambda: files[:3])
        migrate(config.database)
    config.media_root.mkdir(parents=True)
    store = Store(config)
    first = store.create(Content(title="Synthetic existing", caption="Synthetic existing image"))
    first = store.upload(first["id"], png(), first["revision"])
    with closing(connect(config.database)) as db:
        image_before = dict(db.execute("SELECT * FROM images").fetchone())
    migrate(config.database)
    migrate(config.database)
    assert store.get(first["id"]) == first
    with closing(connect(config.database)) as db:
        assert dict(db.execute("SELECT * FROM images").fetchone()) == image_before
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
    second = store.create(Content(title="Synthetic second", caption="Synthetic second image"))
    second = store.upload(second["id"], png(), second["revision"])
    assert second["current_image_id"] != first["current_image_id"]


def test_migration_rebuild_rejects_broken_foreign_keys_atomically(config, monkeypatch, tmp_path):
    import post_bot_v2.db as database

    migrate(config.database)
    files = migration_files()
    bad = tmp_path / "005_synthetic_invalid.sql"
    bad.write_text("INSERT INTO caption_keys VALUES('synthetic','missing-post');\n", encoding="utf-8")
    monkeypatch.setattr(database, "migration_files", lambda: [*files, bad])
    with pytest.raises(MigrationError, match="foreign_key_check"):
        migrate(config.database)
    with closing(connect(config.database)) as db:
        assert db.execute("SELECT COUNT(*) FROM caption_keys").fetchone()[0] == 0
        assert not db.execute("SELECT 1 FROM schema_migrations WHERE version=?", (bad.name,)).fetchone()
        assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_optional_image_migration_preserves_existing_attempts(config, monkeypatch):
    import random

    import post_bot_v2.db as database
    from post_bot_v2.automation import Engine
    from post_bot_v2.models import Content
    from post_bot_v2.schedule import Schedule
    from post_bot_v2.store import Store
    from tests.conftest import png
    from tests.test_automation import Clock, Publisher, publish

    files = migration_files()
    with monkeypatch.context() as old:
        old.setattr(database, "migration_files", lambda: files[:4])
        migrate(config.database)
    config = replace(config, live_enabled=True)
    config.media_root.mkdir(parents=True)
    store = Store(config)
    post = store.create(Content(title="Synthetic photo", caption="Synthetic pre-migration attempt"))
    post = store.upload(post["id"], png(), post["revision"])
    store.set_enabled(post["id"], True, post["revision"])
    engine = Engine(config, Publisher(), Clock(), random.Random(3))
    engine.configure(Schedule(enabled=True, weekdays=[0], times=["09:00"]), 1)
    publish(engine, engine.clock)
    with closing(connect(config.database)) as db:
        tables = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
                  if r[0] != "schema_migrations"]
        before = {t:db.execute("SELECT * FROM " + t + " ORDER BY rowid").fetchall() for t in tables}
    migrate(config.database)
    with closing(connect(config.database)) as db:
        assert {t:db.execute("SELECT * FROM " + t + " ORDER BY rowid").fetchall() for t in tables} == before
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
    text = store.create(Content(title="Synthetic text", caption="Synthetic post-migration text"))
    store.set_enabled(text["id"], True, text["revision"])
    publish(engine, engine.clock)
    assert engine.history()["total"] == 2
    assert engine.history()["attempts"][0]["image_id"] is None
