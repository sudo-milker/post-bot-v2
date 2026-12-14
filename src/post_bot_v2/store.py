import base64
import binascii
import json
import shutil
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from uuid import uuid4

from post_bot_v2.db import connect, transaction
from post_bot_v2.media import path_for, prepare, sha, store_files, verified_bytes
from post_bot_v2.models import Content, caption_hash


def now():
    return datetime.now(timezone.utc).isoformat()


class Problem(Exception):
    def __init__(self, code, status=409):
        self.code = code
        self.status = status


class Store:
    def __init__(self, config):
        self.config = config
        self.path = config.database
        self.media = config.media_root

    def _post(self, db, post_id):
        row = db.execute("SELECT * FROM posts WHERE id=?", (post_id,)).fetchone()
        if not row:
            raise Problem("post_not_found", 404)
        return dict(row)

    def _check_revision(self, post, revision):
        if post["revision"] != revision:
            raise Problem("revision_conflict")

    def _caption_keys(self, db, post_id, content):
        db.execute("DELETE FROM caption_keys WHERE post_id=?", (post_id,))
        for caption in [content.caption, *content.variations]:
            db.execute("INSERT INTO caption_keys VALUES(?,?)", (caption_hash(caption), post_id))

    def _insert(self, db, content, post_id):
        stamp = now()
        db.execute("INSERT INTO posts(id,title,caption,variations_json,categories_json,tags_json,"
                   "created_at,updated_at,enabled) VALUES(?,?,?,?,?,?,?,?,0)",
                   (post_id, *content.columns(), stamp, stamp))
        self._caption_keys(db, post_id, content)

    def create(self, content):
        post_id = str(uuid4())
        try:
            with transaction(self.path) as db:
                self._insert(db, content, post_id)
        except sqlite3.IntegrityError:
            raise Problem("duplicate_caption") from None
        return self.get(post_id)

    def get(self, post_id):
        with closing(connect(self.path)) as db:
            return self.serialize(self._post(db, post_id))

    @staticmethod
    def serialize(post):
        result = dict(post)
        if 'enabled' in result:
            result['enabled'] = bool(result['enabled'])
        for column, name in [("variations_json", "variations"), ("categories_json", "categories"),
                             ("tags_json", "tags")]:
            result[name] = json.loads(result.pop(column))
        return result

    def set_enabled(self, post_id, enabled, revision):
        with transaction(self.path) as db:
            post = self._post(db, post_id)
            self._check_revision(post, revision)
            if bool(post['enabled']) != enabled:
                db.execute("UPDATE posts SET enabled=?,revision=revision+1,updated_at=?,"
                           "state=CASE WHEN state='approved' THEN 'draft' ELSE state END,"
                           "approved_revision=NULL,approved_at=NULL WHERE id=?",
                           (int(enabled), now(), post_id))
        return self.get(post_id)

    def list(self, state=None, category=None, tag=None, limit=50, offset=0, q=None, enabled=None):
        where, params = [], []
        if enabled is not None:
            where.append("enabled=? AND state!='archived'")
            params.append(int(enabled))
        if state:
            where.append("state=?")
            params.append(state)
        if q:
            pattern = '%' + q.replace('!', '!!').replace('%', '!%').replace('_', '!_') + '%'
            where.append("(title LIKE ? ESCAPE '!' OR caption LIKE ? ESCAPE '!' "
                         "OR variations_json LIKE ? ESCAPE '!')")
            params.extend([pattern] * 3)
        for field, value in [("categories_json", category), ("tags_json", tag)]:
            if value:
                where.append(f"EXISTS (SELECT 1 FROM json_each(posts.{field}) WHERE value=?)")
                params.append(value)
        condition = "WHERE " + " AND ".join(where) if where else ""
        with closing(connect(self.path)) as db:
            rows = db.execute(f"SELECT * FROM posts {condition} ORDER BY created_at,id LIMIT ? OFFSET ?",
                              [*params, limit, offset]).fetchall()
            count = db.execute(f"SELECT COUNT(*) FROM posts {condition}", params).fetchone()[0]
            return {"posts": [self.serialize(r) for r in rows], "total": count,
                    "limit": limit, "offset": offset}

    def overview(self):
        with closing(connect(self.path)) as db:
            counts = {state: 0 for state in ['draft', 'approved', 'archived']}
            counts.update({r['state']: r['n'] for r in db.execute(
                'SELECT state,COUNT(*) n FROM posts GROUP BY state')})
            recent = [self.serialize(r) for r in db.execute(
                'SELECT * FROM posts ORDER BY updated_at DESC,id LIMIT 6')]
            categories = [r[0] for r in db.execute(
                'SELECT DISTINCT value FROM posts,json_each(categories_json) ORDER BY value')]
            tags = [r[0] for r in db.execute(
                'SELECT DISTINCT value FROM posts,json_each(tags_json) ORDER BY value')]
        return {'counts': counts, 'recent': recent, 'categories': categories, 'tags': tags,
                'publishing_enabled': False, 'scheduling_enabled': False}

    def update(self, post_id, content, revision):
        try:
            with transaction(self.path) as db:
                post = self._post(db, post_id)
                self._check_revision(post, revision)
                old = (post["title"], post["caption"], post["variations_json"],
                       post["categories_json"], post["tags_json"])
                if old != content.columns():
                    self._caption_keys(db, post_id, content)
                    db.execute("UPDATE posts SET title=?,caption=?,variations_json=?,categories_json=?,"
                               "tags_json=?,revision=revision+1,state='draft',approved_revision=NULL,"
                               "approved_at=NULL,updated_at=? WHERE id=?",
                               (*content.columns(), now(), post_id))
        except sqlite3.IntegrityError:
            raise Problem("duplicate_caption") from None
        return self.get(post_id)

    def image(self, db, post):
        row = db.execute("SELECT * FROM images WHERE id=? AND post_id=?",
                         (post["current_image_id"], post["id"])).fetchone()
        return dict(row) if row else None

    def _attach(self, db, post_id, prepared, created):
        source, rendition = sha(prepared.original), sha(prepared.rendition)
        existing = db.execute("SELECT * FROM images WHERE source_sha256=? OR rendition_sha256=?",
                              (source, rendition)).fetchall()
        if existing:
            if any(row["post_id"] != post_id for row in existing):
                raise Problem("image_already_owned_by_another_post")
            # Identical current bytes are idempotent, but do not silently repair damaged storage.
            row = dict(existing[0])
            current = self._post(db, post_id)
            if current["current_image_id"] == row["id"]:
                if all(verified_bytes(self.media, row, k) is not None
                       for k in ["original", "rendition", "thumbnail"]):
                    return
                raise Problem("existing_image_integrity_failed")
            raise Problem("historical_image_reuse_not_supported")
        image_id = str(uuid4())
        created.append(image_id)
        store_files(self.media, image_id, prepared)
        db.execute("INSERT INTO images VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                   (image_id, post_id, source, rendition, sha(prepared.thumbnail), prepared.mime,
                    prepared.width, prepared.height, len(prepared.original), len(prepared.rendition),
                    len(prepared.thumbnail), now()))
        db.execute("UPDATE posts SET current_image_id=?,revision=revision+1,state='draft',"
                   "approved_revision=NULL,approved_at=NULL,updated_at=? WHERE id=?",
                   (image_id, now(), post_id))

    def _clean_created(self, ids):
        for image_id in ids:
            folder = path_for(self.media, image_id, "original").parent
            if folder.exists():
                shutil.rmtree(folder)

    def upload(self, post_id, data, revision):
        try:
            prepared = prepare(data)
        except ValueError as exc:
            raise Problem(str(exc), 422) from None
        created = []
        try:
            with transaction(self.path) as db:
                self._check_revision(self._post(db, post_id), revision)
                self._attach(db, post_id, prepared, created)
        except BaseException:
            self._clean_created(created)
            raise
        return self.get(post_id)

    def set_state(self, post_id, state, revision):
        with transaction(self.path) as db:
            self._check_revision(self._post(db, post_id), revision)
            db.execute("UPDATE posts SET state=?,revision=revision+1,approved_revision=NULL,"
                       "approved_at=NULL,updated_at=? WHERE id=?", (state, now(), post_id))
        return self.get(post_id)

    def approve(self, post_id, revision):
        with transaction(self.path) as db:
            post = self._post(db, post_id)
            self._check_revision(post, revision)
            if post["state"] == "archived":
                raise Problem("archived_post_cannot_be_approved")
            image = self.image(db, post)
            if not image or any(verified_bytes(self.media, image, k) is None
                                for k in ["original", "rendition", "thumbnail"]):
                raise Problem("required_image_unavailable")
            db.execute("UPDATE posts SET state='approved',approved_revision=revision,approved_at=?,"
                       "updated_at=? WHERE id=?", (post["approved_at"] or now(), now(), post_id))
            db.execute("INSERT OR IGNORE INTO approvals(post_id,revision,approved_at,snapshot_json) "
                       "VALUES(?,?,?,?)", (post_id, revision, now(),
                                           json.dumps({"post": self.serialize(self._post(db, post_id)),
                                                       "image": image})))
        return self.get(post_id)

    def preview(self, post_id, variation=0):
        with closing(connect(self.path)) as db:
            post = self._post(db, post_id)
            captions = [post["caption"], *json.loads(post["variations_json"])]
            if not 0 <= variation < len(captions):
                raise Problem("variation_not_found", 404)
            image = self.image(db, post)
            healthy = bool(image and all(verified_bytes(self.media, image, k) is not None
                                        for k in ["original", "rendition", "thumbnail"]))
            blockers = []
            if post["state"] != "approved" or post["approved_revision"] != post["revision"]:
                blockers.append("current_revision_not_approved")
            if not healthy:
                blockers.append("required_image_unavailable")
            return {"post_id": post_id, "revision": post["revision"], "variation": variation,
                    "caption": captions[variation], "image": image,
                    "content_ready": not blockers, "content_blockers": blockers,
                    "publishing_enabled": False, "publish_ready": False,
                    "publishing_blockers": ["publishing_not_implemented"]}

    def image_bytes(self, post_id, kind, revision=None):
        with closing(connect(self.path)) as db:
            db.execute('BEGIN')
            post = self._post(db, post_id)
            if revision is not None:
                self._check_revision(post, revision)
            image = self.image(db, post)
            data = verified_bytes(self.media, image, kind) if image else None
            if data is None:
                raise Problem("required_image_unavailable", 409)
            return data, image["source_mime"] if kind == "original" else "image/jpeg"

    def export(self, limit=20, offset=0):
        with closing(connect(self.path)) as db:
            db.execute("BEGIN")
            rows = db.execute("SELECT * FROM posts ORDER BY created_at,id LIMIT ? OFFSET ?",
                              (limit, offset)).fetchall()
            total = db.execute("SELECT COUNT(*) FROM posts").fetchone()[0]
            result, size = [], 0
            for row in rows:
                post = dict(row)
                image = self.image(db, post)
                data = verified_bytes(self.media, image, "original") if image else None
                if image and data is None:
                    raise Problem("export_image_integrity_failed")
                size += len(data or b"")
                if size > 20 * 1024 * 1024:
                    raise Problem("export_page_too_large_reduce_limit", 413)
                content = self.serialize(post)
                result.append({k: content[k] for k in ["id", "title", "caption", "variations",
                                                       "categories", "tags"]})
                result[-1]["image_base64"] = base64.b64encode(data).decode() if data else None
            return {"schema_version": 1, "posts": result, "total": total, "offset": offset,
                    "next_offset": offset + len(rows) if offset + len(rows) < total else None}

    def import_bundle(self, bundle):
        prepared, total = [], 0
        try:
            for item in bundle.posts:
                data = base64.b64decode(item.image_base64, validate=True) if item.image_base64 else None
                total += len(data or b"")
                if total > 20 * 1024 * 1024:
                    raise ValueError("import_images_too_large")
                prepared.append(prepare(data) if data is not None else None)
        except (ValueError, binascii.Error):
            raise Problem("invalid_import_image", 422) from None
        created, imported, skipped = [], [], []
        try:
            with transaction(self.path) as db:
                for item, image in zip(bundle.posts, prepared, strict=True):
                    post_id = str(item.id)
                    content = Content(**item.model_dump(exclude={"id", "image_base64"}))
                    existing = db.execute("SELECT * FROM posts WHERE id=?", (post_id,)).fetchone()
                    if existing:
                        old = dict(existing)
                        old_content = Content(**{k: self.serialize(old)[k] for k in
                                                 ["title", "caption", "variations", "categories", "tags"]})
                        old_image = self.image(db, old)
                        old_sha = old_image["source_sha256"] if old_image else None
                        if old_content != content or old_sha != (sha(image.original) if image else None):
                            raise Problem("import_id_conflict")
                        skipped.append(post_id)
                        continue
                    self._insert(db, content, post_id)
                    if image:
                        self._attach(db, post_id, image, created)
                    imported.append(post_id)
        except sqlite3.IntegrityError:
            self._clean_created(created)
            raise Problem("duplicate_import_content") from None
        except BaseException:
            self._clean_created(created)
            raise
        return {"imported": imported, "skipped": skipped}
