import base64
import io
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from PIL import Image, PngImagePlugin

from post_bot_v2.api import create_app
from post_bot_v2.db import connect, migrate
from post_bot_v2.media import MAX_IMAGE_BYTES, prepare
from post_bot_v2.models import Content
from post_bot_v2.store import Problem
from tests.conftest import create, png, upload


def test_auth_and_no_public_surface(client):
    for path in ["/v1/posts", "/v1/openapi.json", "/readyz", "/v1/facebook/connection",
                 "/docs", "/", "/v1/posts/anything/image/original"]:
        assert client.get(path, headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/healthz", headers={"Authorization": ""}).json() == {"status": "ok"}
    assert client.get("/v1/posts", headers={"Origin": "https://example.invalid"}).status_code == 403
    assert client.get("/v1/openapi.json").status_code == 200
    assert client.get("/docs").status_code == 404
    assert client.post("/v1/publish").status_code == 404
    assert client.post("/v1/schedule").status_code == 404
    assert client.get("/readyz").json()["publishing_enabled"] is False


def test_empty_crud_filters_and_conflicts(client):
    assert client.get("/v1/posts").json()["total"] == 0
    post = create(client)
    path = "/v1/posts/" + post["id"]
    assert client.get(path).headers["etag"] == '"1"'
    assert client.get("/v1/posts?category=SYNTHETIC%20category&tag=synthetic%20tag").json()["total"] == 1
    assert client.get("/v1/posts?state=approved").json()["total"] == 0
    content = {"title": "Revised synthetic", "caption": "Changed synthetic caption"}
    assert client.put(path, json=content).status_code == 428
    assert client.put(path, json=content, headers={"If-Match": "0"}).status_code == 400
    changed = client.put(path, json=content, headers={"If-Match": '"1"'}).json()
    assert changed["revision"] == 2 and changed["state"] == "draft"
    assert client.put(path, json=content, headers={"If-Match": "1"}).status_code == 409
    archived = client.delete(path, headers={"If-Match": "2"}).json()
    assert archived["state"] == "archived"
    assert client.post(path + "/approval", headers={"If-Match": "3"}).status_code == 409
    assert client.put(path + "/state", json={"state": "approved"},
                      headers={"If-Match": "3"}).status_code == 422


def test_dedicated_images_approval_and_exact_preview(client, config):
    post = create(client)
    path = "/v1/posts/" + post["id"]
    assert client.post(path + "/approval", headers={"If-Match": "1"}).status_code == 409
    post = upload(client, post)
    assert post["revision"] == 2
    response = client.post(path + "/approval", headers={"If-Match": "2"})
    assert response.json()["approved_revision"] == 2
    preview = client.get(path + "/preview?variation=1").json()
    assert preview["caption"] == post["variations"][0]
    assert preview["content_ready"] and not preview["publish_ready"]
    assert preview["image"]["id"] == post["current_image_id"]
    rendition = client.get(path + "/image/rendition")
    assert rendition.content == prepare(png()).rendition
    assert client.get(path + "/image/thumbnail").headers["content-type"] == "image/jpeg"
    other = create(client, "Synthetic caption B")
    duplicate = client.put(f'/v1/posts/{other["id"]}/image', content=png(),
                           headers={"If-Match": "1", "Content-Type": "image/png"})
    assert duplicate.status_code == 200
    assert duplicate.json()["current_image_id"] != post["current_image_id"]
    with closing(connect(config.database)) as db:
        snapshot = json.loads(db.execute("SELECT snapshot_json FROM approvals").fetchone()[0])
        assert snapshot["image"]["id"] == post["current_image_id"]
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE posts SET current_image_id=? WHERE id=?",
                       (post["current_image_id"], other["id"]))


def test_edits_invalidate_and_replacements_preserve_old_images(client, config):
    post = upload(client, create(client))
    path = "/v1/posts/" + post["id"]
    client.post(path + "/approval", headers={"If-Match": str(post["revision"])})
    old_image = post["current_image_id"]
    identical = upload(client, post)
    assert identical["revision"] == 2 and identical["state"] == "approved"
    changed = upload(client, identical, "blue")
    assert changed["state"] == "draft" and changed["approved_revision"] is None
    assert changed["current_image_id"] != old_image
    assert (config.media_root / old_image / "rendition").exists()
    client.post(path + "/approval", headers={"If-Match": str(changed["revision"])})
    content = {k: changed[k] for k in ["title", "caption", "variations", "categories", "tags"]}
    content["title"] = "New synthetic internal title"
    updated = client.put(path, json=content, headers={"If-Match": str(changed["revision"])}).json()
    assert updated["state"] == "draft" and updated["approved_at"] is None


@pytest.mark.parametrize("kind", ["original", "rendition", "thumbnail"])
def test_corruption_or_missing_image_blocks_approval_and_readiness(client, config, kind):
    post = upload(client, create(client))
    path = "/v1/posts/" + post["id"]
    client.post(path + "/approval", headers={"If-Match": "2"})
    target = config.media_root / post["current_image_id"] / kind
    target.write_bytes(b"corrupted")
    assert not client.get(path + "/preview").json()["content_ready"]
    assert client.post(path + "/approval", headers={"If-Match": "2"}).status_code == 409
    target.unlink()
    assert client.get(path + "/image/" + kind).status_code == 409


@pytest.mark.parametrize("data", [b"not an image", b"<svg></svg>", png(size=(40, 40)),
                                  b"x" * (MAX_IMAGE_BYTES + 1)])
def test_invalid_media(client, data):
    post = create(client)
    r = client.put(f'/v1/posts/{post["id"]}/image', content=data,
                   headers={"If-Match": "1", "Content-Type": "image/png"})
    assert r.status_code == 422
    assert client.get(f'/v1/posts/{post["id"]}').json()["revision"] == 1


def test_animation_bomb_and_metadata():
    out = io.BytesIO()
    Image.new("RGB", (300, 300), "red").save(out, "PNG", save_all=True,
                 append_images=[Image.new("RGB", (300, 300), "blue")])
    with pytest.raises(ValueError):
        prepare(out.getvalue())
    out = io.BytesIO()
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("private", "synthetic metadata")
    Image.new("RGB", (300, 300), "green").save(out, "PNG", pnginfo=metadata)
    result = prepare(out.getvalue())
    assert b"synthetic metadata" not in result.rendition
    assert b"synthetic metadata" not in result.thumbnail
    with pytest.raises(ValueError):
        prepare(png(size=(5000, 5000)))


def test_duplicate_captions_and_variations(client):
    post = create(client)
    duplicate = client.post("/v1/posts", json={"title": "Other", "caption": " SYNTHETIC   CAPTION a "})
    assert duplicate.status_code == 409
    r = client.post("/v1/posts", json={"title": "Other", "caption": "New text",
                                      "variations": [post["variations"][0]]})
    assert r.status_code == 409
    assert client.get("/v1/posts").json()["total"] == 1


def test_atomic_import_export_idempotency(client, config, tmp_path):
    post = upload(client, create(client))
    bundle = client.get("/v1/library/export").json()
    assert bundle["posts"][0]["image_base64"] == base64.b64encode(png()).decode()
    assert client.post("/v1/library/import", json=bundle).json()["skipped"] == [post["id"]]
    second = replace(config, data_root=tmp_path / "other")
    with TestClient(create_app(second), headers=client.headers) as other:
        result = other.post("/v1/library/import", json=bundle)
        assert result.status_code == 200, result.text
        assert other.get("/v1/posts").json()["posts"][0]["state"] == "draft"
        assert other.get(f'/v1/posts/{post["id"]}/image/original').content == png()
    bundle["posts"][0]["caption"] = "Conflicting synthetic edit"
    assert client.post("/v1/library/import", json=bundle).status_code == 409
    bundle["posts"][0]["id"] = "00000000-0000-4000-8000-000000000001"
    bundle["posts"][0]["caption"] = "New synthetic caption"
    bundle["posts"][0]["variations"] = []
    assert client.post("/v1/library/import", json=bundle).status_code == 200
    assert client.get("/v1/posts").json()["total"] == 2
    assert len(list(config.media_root.iterdir())) == 2


def test_concurrent_duplicate_claims_are_serialized(client):
    store = client.app.state.store
    def attempt(_):
        try:
            return store.create(Content(title="Test", caption="Concurrent synthetic caption"))["id"]
        except Problem as p:
            return p.code
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(attempt, range(4)))
    assert results.count("duplicate_caption") == 3


def test_import_rolls_back_earlier_rows_and_files(client, config):
    existing = create(client)
    bundle = {"schema_version": 1, "posts": [
        {"id": "00000000-0000-4000-8000-000000000001", "title": "First synthetic",
         "caption": "Distinct new import caption", "image_base64": base64.b64encode(png("green")).decode()},
        {"id": "00000000-0000-4000-8000-000000000002", "title": "Conflicting synthetic",
         "caption": existing["caption"]}]}
    assert client.post("/v1/library/import", json=bundle).status_code == 409
    assert client.get("/v1/posts").json()["total"] == 1
    assert not list(config.media_root.iterdir())


def test_content_update_conflict_preserves_approved_revision(client):
    approved = upload(client, create(client))
    path = "/v1/posts/" + approved["id"]
    client.post(path + "/approval", headers={"If-Match": "2"})
    other = create(client, "Different synthetic caption")
    response = client.put(path, json={"title": "Should roll back", "caption": other["caption"]},
                          headers={"If-Match": "2"})
    assert response.status_code == 409
    after = client.get(path).json()
    assert after["revision"] == 2 and after["state"] == "approved"


def test_persistence_and_sanitized_validation(client, config):
    post = upload(client, create(client))
    with TestClient(create_app(config), headers=client.headers) as second:
        assert second.get(f'/v1/posts/{post["id"]}').json()["current_image_id"] == post["current_image_id"]
    secret = "synthetic-secret-must-not-be-echoed"
    response = client.post("/v1/posts", json={"title": secret, "caption": 17})
    assert response.status_code == 422 and secret not in response.text
    assert config.api_key() not in client.get("/v1/openapi.json").text


def test_body_limit_and_readiness(client, config, tmp_path):
    small = replace(config, data_root=tmp_path / "small", max_body_bytes=100)
    with TestClient(create_app(small), headers=client.headers) as second:
        assert second.post("/v1/posts", content=b"x"*101).status_code == 413
    with closing(connect(config.database)) as db:
        db.execute("UPDATE schema_migrations SET sha256='tampered'")
        db.commit()
    assert client.get("/readyz").status_code == 503
    with pytest.raises(Exception, match="migration_checksum_mismatch"):
        migrate(config.database)


def test_overview_search_and_strict_revision(client):
    post = create(client, 'Searchable synthetic HDMI caption')
    assert client.get('/v1/posts?q=HDMI').json()['total'] == 1
    assert client.get('/v1/posts?q=%25').json()['total'] == 0
    summary = client.get('/v1/overview').json()
    assert summary['counts'] == {'draft': 1, 'approved': 0, 'archived': 0}
    assert summary['recent'][0]['id'] == post['id']
    assert summary['storage_ready'] and not summary['publishing_enabled']
    for header in ['"1', '1"', '""1"', '9'*5000]:
        assert client.post(f'/v1/posts/{post["id"]}/approval',
                           headers={'If-Match': header}).status_code == 400


def test_preview_image_revision_cannot_silently_change(client):
    post = upload(client, create(client))
    path = f'/v1/posts/{post["id"]}/image/rendition?revision=2'
    assert client.get(path).status_code == 200
    upload(client, post, 'blue')
    assert client.get(path).status_code == 409


def test_reused_image_replacement_is_independent(client, config):
    from post_bot_v2.media import sha

    first = upload(client, create(client, "Synthetic reusable image A"))
    second = upload(client, create(client, "Synthetic reusable image B"))
    assert first["current_image_id"] != second["current_image_id"]
    first_path = "/v1/posts/" + first["id"]
    second_path = "/v1/posts/" + second["id"]
    assert client.get(first_path + "/image/original").content == png()
    assert client.get(second_path + "/image/original").content == png()
    replacement = upload(client, first, "blue")
    assert client.get(second_path + "/image/original").content == png()
    assert client.get(second_path).json() == second
    reverted = upload(client, replacement)
    assert reverted["current_image_id"] not in [first["current_image_id"], second["current_image_id"]]
    assert client.get(first_path + "/image/original").content == png()
    with closing(connect(config.database)) as db:
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        assert db.execute("SELECT COUNT(*) FROM images WHERE source_sha256=?",
                          (sha(png()),)).fetchone()[0] == 3
