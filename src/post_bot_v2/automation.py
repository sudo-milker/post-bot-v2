"""Transactional publication claims, persistent shuffled cycles and an in-process scheduler."""

import json
import os
import random
import re
import threading
from contextlib import closing
from datetime import datetime, timedelta
from uuid import uuid4

from post_bot_v2.config import EXPECTED_PAGE_ID
from post_bot_v2.db import connect, transaction
from post_bot_v2.media import path_for, verified_bytes
from post_bot_v2.publisher import FacebookPublisher, Result
from post_bot_v2.schedule import UTC, Schedule, next_slot
from post_bot_v2.store import Problem


def stamp(value):
    return value.astimezone(UTC).isoformat()


class Engine:
    def __init__(self, config, publisher=None, clock=None, rng=None):
        self.config = config
        self.path = config.database
        self.publisher = publisher or FacebookPublisher(config)
        self.clock = clock or (lambda: datetime.now(UTC))
        self.rng = rng or random.SystemRandom()
        self.media_cache = {}

    def _settings(self, db):
        row = dict(db.execute("SELECT * FROM automation_settings WHERE id=1").fetchone())
        return {
            "enabled": bool(row["enabled"]),
            "weekdays": json.loads(row["weekdays_json"]),
            "times": json.loads(row["times_json"]),
            "revision": row["revision"],
            "timezone": "America/Chicago",
            "pause_reason": row["pause_reason"],
            "cooldown_until": row["cooldown_until"],
            "last_tick_at": row["last_tick_at"],
            "updated_at": row["updated_at"],
        }

    def settings(self):
        with closing(connect(self.path)) as db:
            return self._settings(db)

    def _open(self, db):
        return db.execute(
            "SELECT id FROM publication_attempts WHERE status IN "
            "('claimed','dispatching','uncertain') AND resolved_at IS NULL LIMIT 1"
        ).fetchone()

    def configure(self, change: Schedule, revision):
        with transaction(self.path) as db:
            settings = self._settings(db)
            if settings["revision"] != revision:
                raise Problem("revision_conflict")
            if change.enabled and not self.config.live_enabled:
                raise Problem("live_publishing_disabled")
            if (
                change.enabled
                and db.execute(
                    "SELECT 1 FROM publication_attempts WHERE status='uncertain' AND resolved_at IS NULL"
                ).fetchone()
            ):
                raise Problem("publication_requires_reconciliation")
            db.execute(
                "UPDATE automation_settings SET enabled=?,weekdays_json=?,times_json=?,"
                "revision=revision+1,pause_reason=NULL,updated_at=? WHERE id=1",
                (
                    int(change.enabled),
                    json.dumps(change.weekdays),
                    json.dumps(change.times),
                    stamp(self.clock()),
                ),
            )
        return self.settings()

    def _image_ok(self, image, fresh=False):
        if not image or image["rendition_bytes"] > 4 * 1024**2:
            return False
        try:
            for kind in ["original", "rendition", "thumbnail"]:
                path = path_for(self.config.media_root, image["id"], kind)
                stat = path.stat()
                key = (
                    str(path),
                    stat.st_ino,
                    stat.st_size,
                    stat.st_mtime_ns,
                    image["source_sha256"] if kind == "original" else image[kind + "_sha256"],
                )
                if fresh or key not in self.media_cache:
                    if verified_bytes(self.config.media_root, image, kind) is None:
                        return False
                    if len(self.media_cache) > 10000:
                        self.media_cache.clear()
                    self.media_cache[key] = True
            return True
        except (OSError, ValueError):
            return False

    def eligible(self, db):
        images = {r["id"]: dict(r) for r in db.execute("SELECT * FROM images")}
        result = {}
        for row in db.execute("SELECT * FROM posts WHERE enabled=1 AND state!='archived'"):
            post = dict(row)
            image = images.get(post["current_image_id"])
            if post["caption"].strip() and (
                not post["current_image_id"]
                or (image and image["post_id"] == post["id"] and self._image_ok(image))
            ):
                result[post["id"]] = (post, image)
        return result

    def _new_cycle(self, db, eligible):
        cycle = db.execute(
            "INSERT INTO rotation_cycles(started_at) VALUES(?)", (stamp(self.clock()),)
        ).lastrowid
        ids = list(eligible)
        self.rng.shuffle(ids)
        last = db.execute("SELECT post_id FROM rotation_events ORDER BY id DESC LIMIT 1").fetchone()
        if len(ids) > 1 and last and ids[0] == last[0]:
            ids[0], ids[1] = ids[1], ids[0]
        db.executemany(
            "INSERT INTO rotation_entries(cycle_id,post_id,rank) VALUES(?,?,?)",
            [(cycle, post_id, i) for i, post_id in enumerate(ids)],
        )
        return cycle

    def _cycle(self, db, eligible):
        cycle = db.execute("SELECT MAX(id) FROM rotation_cycles").fetchone()[0]
        if not cycle:
            return self._new_cycle(db, eligible)
        entries = {
            r["post_id"]: dict(r)
            for r in db.execute("SELECT * FROM rotation_entries WHERE cycle_id=?", (cycle,))
        }
        added = [p for p in eligible if p not in entries]
        self.rng.shuffle(added)
        rank = max((r["rank"] for r in entries.values()), default=-1) + 1
        db.executemany(
            "INSERT INTO rotation_entries(cycle_id,post_id,rank) VALUES(?,?,?)",
            [(cycle, p, rank + i) for i, p in enumerate(added)],
        )
        if not added and not any(p in eligible and not r["consumed_at"] for p, r in entries.items()):
            cycle = self._new_cycle(db, eligible)
        return cycle

    def claim(self, scheduled=None, slot_key=None, post_id=None, request_id=None):
        source = "manual" if post_id else "automatic"
        key = "manual:" + request_id if source == "manual" else slot_key
        with transaction(self.path) as db:
            existing = db.execute("SELECT id FROM publication_attempts WHERE slot_key=?", (key,)).fetchone()
            if existing:
                if (
                    post_id
                    and db.execute(
                        "SELECT post_id FROM publication_attempts WHERE id=?", (existing["id"],)
                    ).fetchone()[0]
                    != post_id
                ):
                    raise Problem("idempotency_conflict")
                return None  # Never dispatch an existing claim again, including ambiguous manual requests.
            if not self.config.live_enabled:
                raise Problem("live_publishing_disabled")
            settings = self._settings(db)
            if source == "automatic" and not settings["enabled"]:
                return None
            if self._open(db):
                return None
            if settings["cooldown_until"] and settings["cooldown_until"] > stamp(self.clock()):
                return None
            if source == "automatic":
                if db.execute("SELECT 1 FROM schedule_claims WHERE slot_key=?", (key,)).fetchone():
                    return None
                db.execute(
                    "INSERT INTO schedule_claims VALUES(?,?,?,?,?)",
                    (key, stamp(scheduled), stamp(self.clock()), settings["revision"], "claimed"),
                )
            eligible = self.eligible(db)
            if not eligible or (post_id and post_id not in eligible):
                if source == "automatic":
                    db.execute("UPDATE schedule_claims SET outcome='empty' WHERE slot_key=?", (key,))
                    return None
                raise Problem("post_not_eligible")
            cycle = self._cycle(db, eligible)
            if not post_id:
                post_id = next(
                    r["post_id"]
                    for r in db.execute(
                        "SELECT * FROM rotation_entries WHERE cycle_id=? "
                        "AND consumed_at IS NULL ORDER BY rank",
                        (cycle,),
                    )
                    if r["post_id"] in eligible
                )
            post, image = eligible[post_id]
            count = db.execute("SELECT COUNT(*) FROM rotation_events WHERE post_id=?", (post_id,)).fetchone()[
                0
            ]
            captions = [post["caption"], *json.loads(post["variations_json"])]
            variation = count % len(captions)
            attempt = {
                "id": str(uuid4()),
                "slot_key": key,
                "source": source,
                "post_id": post_id,
                "title": post["title"],
                "caption": captions[variation],
                "post_revision": post["revision"],
                "variation_index": variation,
                "image_id": image["id"] if image else None,
                "image_sha256": image["rendition_sha256"] if image else None,
                "original_sha256": image["source_sha256"] if image else None,
                "cycle_id": cycle,
                "scheduled_at": stamp(scheduled) if scheduled else None,
                "claimed_at": stamp(self.clock()),
                "status": "claimed",
            }
            columns = ",".join(attempt)
            db.execute(
                f"INSERT INTO publication_attempts({columns}) VALUES({','.join('?' for _ in attempt)})",
                tuple(attempt.values()),
            )
        return attempt["id"]

    def _success(self, db, attempt, source):
        at = stamp(self.clock())
        db.execute(
            "INSERT INTO rotation_events(cycle_id,post_id,attempt_id,succeeded_at,source) VALUES(?,?,?,?,?)",
            (attempt["cycle_id"], attempt["post_id"], attempt["id"], at, source),
        )
        db.execute(
            "UPDATE rotation_entries SET consumed_at=COALESCE(consumed_at,?) WHERE cycle_id=? AND post_id=?",
            (at, attempt["cycle_id"], attempt["post_id"]),
        )

    def finish(self, attempt_id, result):
        with transaction(self.path) as db:
            attempt = dict(
                db.execute("SELECT * FROM publication_attempts WHERE id=?", (attempt_id,)).fetchone()
            )
            if attempt["status"] not in {"claimed", "dispatching"}:
                return
            at = stamp(self.clock())
            db.execute(
                "UPDATE publication_attempts SET status=?,finished_at=?,published_at=?,error=?,"
                "facebook_id=?,permalink=?,publication_time_source=? WHERE id=?",
                (
                    result.status,
                    at,
                    (result.published_at or at) if result.status == "success" else None,
                    result.error,
                    result.facebook_id,
                    result.permalink,
                    ("facebook" if result.published_at else "acknowledged")
                    if result.status == "success"
                    else None,
                    attempt_id,
                ),
            )
            if result.status == "success":
                self._success(db, attempt, attempt["source"])
            elif result.status == "failure":
                rank = db.execute(
                    "SELECT COALESCE(MAX(rank),0)+1 FROM rotation_entries WHERE cycle_id=?",
                    (attempt["cycle_id"],),
                ).fetchone()[0]
                db.execute(
                    "UPDATE rotation_entries SET rank=? WHERE cycle_id=? AND post_id=?",
                    (rank, attempt["cycle_id"], attempt["post_id"]),
                )
            if result.pause or result.status == "uncertain":
                db.execute(
                    "UPDATE automation_settings SET enabled=0,pause_reason=?,revision=revision+1 WHERE id=1",
                    (result.error or "publication_requires_reconciliation",),
                )
            if result.cooldown:
                db.execute(
                    "UPDATE automation_settings SET cooldown_until=? WHERE id=1",
                    (stamp(self.clock() + timedelta(seconds=result.cooldown)),),
                )
            if attempt["source"] == "automatic":
                db.execute(
                    "UPDATE schedule_claims SET outcome=? WHERE slot_key=?",
                    (result.status, attempt["slot_key"]),
                )

    def dispatch(self, attempt_id):
        owner = str(uuid4())
        with transaction(self.path) as db:
            row = db.execute("SELECT * FROM publication_attempts WHERE id=?", (attempt_id,)).fetchone()
            if not row or row["status"] != "claimed" or row["owner_token"]:
                return
            db.execute("UPDATE publication_attempts SET owner_token=? WHERE id=?", (owner, attempt_id))
        try:
            failure = self.publisher.preflight()
        except Exception:
            failure = Result("failure", "facebook_preflight_failed", cooldown=60)
        if failure:
            self.finish(attempt_id, failure)
            return
        failure, image_bytes = None, None
        with transaction(self.path) as db:
            attempt = dict(
                db.execute("SELECT * FROM publication_attempts WHERE id=?", (attempt_id,)).fetchone()
            )
            if attempt["status"] != "claimed" or attempt["owner_token"] != owner:
                return
            post = db.execute("SELECT * FROM posts WHERE id=?", (attempt["post_id"],)).fetchone()
            image = db.execute("SELECT * FROM images WHERE id=?", (attempt["image_id"],)).fetchone()
            if not self.config.live_enabled:
                failure = "live_publishing_disabled"
            elif attempt["source"] == "automatic" and not self._settings(db)["enabled"]:
                failure = "automation_paused_before_dispatch"
            elif (
                not post
                or not post["enabled"]
                or post["state"] == "archived"
                or post["revision"] != attempt["post_revision"]
                or post["current_image_id"] != attempt["image_id"]
            ):
                failure = "content_changed_before_dispatch"
            elif attempt["image_id"] is None:
                pass  # Explicitly image-free posts publish as text; attached invalid media still blocks.
            elif not image or not self._image_ok(dict(image), fresh=True):
                failure = "required_image_unavailable"
            else:
                image_bytes = verified_bytes(self.config.media_root, dict(image), "rendition")
                if not image_bytes:
                    failure = "required_image_unavailable"
            if not failure:
                db.execute(
                    "UPDATE publication_attempts SET status='dispatching',dispatched_at=? WHERE id=?",
                    (stamp(self.clock()), attempt_id),
                )
        if failure:
            self.finish(attempt_id, Result("failure", failure))
            return
        try:
            result = self.publisher.publish(attempt, image_bytes)
        except Exception:
            result = Result("uncertain", "publisher_outcome_unconfirmed", pause=True)
        self.finish(attempt_id, result)

    def recover(self):
        # Called only by the exclusive scheduler owner after acquiring its OS process lock.
        if not self.config.live_enabled:
            with transaction(self.path) as db:
                db.execute(
                    "UPDATE automation_settings SET enabled=0,pause_reason='live_publishing_disabled',"
                    "revision=revision+1 WHERE id=1 AND enabled=1"
                )
        with closing(connect(self.path)) as db:
            rows = list(
                db.execute(
                    "SELECT id,status FROM publication_attempts WHERE status IN ('claimed','dispatching')"
                )
            )
        for row in rows:
            self.finish(
                row["id"],
                Result("uncertain", "interrupted_publication_requires_reconciliation", pause=True)
                if row["status"] == "dispatching"
                else Result("failure", "interrupted_before_dispatch"),
            )

    def resolve(self, attempt_id, outcome, note, facebook_id=None):
        if outcome not in {"published", "not_published"} or not 10 <= len(note.strip()) <= 1000:
            raise Problem("reconciliation_details_required", 422)
        if outcome == "published" and (
            not isinstance(facebook_id, str)
            or not re.fullmatch(r"(?:" + EXPECTED_PAGE_ID + r"_)?[0-9]{1,40}", facebook_id)
        ):
            raise Problem("facebook_publication_id_required", 422)
        with transaction(self.path) as db:
            row = db.execute("SELECT * FROM publication_attempts WHERE id=?", (attempt_id,)).fetchone()
            if not row or row["status"] != "uncertain" or row["resolved_at"]:
                raise Problem("publication_not_awaiting_reconciliation")
            attempt = dict(row)
            at = stamp(self.clock())
            db.execute(
                "INSERT INTO publication_resolutions VALUES(?,?,?,?,?)",
                (attempt_id, outcome, note.strip(), facebook_id, at),
            )
            db.execute("UPDATE publication_attempts SET resolved_at=? WHERE id=?", (at, attempt_id))
            if outcome == "published":
                self._success(db, attempt, "operator_reconciliation")
            db.execute(
                "UPDATE automation_settings SET enabled=0,revision=revision+1,"
                "pause_reason='operator_reconciled' WHERE id=1"
            )
        return {"resolved": True, "automation_enabled": False}

    def history(self, limit=20, offset=0):
        with closing(connect(self.path)) as db:
            rows = [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM publication_attempts ORDER BY claimed_at DESC,rowid DESC LIMIT ? OFFSET ?",
                    (limit, offset),
                )
            ]
            for row in rows:
                row.pop("owner_token", None)
                resolved = db.execute(
                    "SELECT * FROM publication_resolutions WHERE attempt_id=?", (row["id"],)
                ).fetchone()
                row["resolution"] = dict(resolved) if resolved else None
            total = db.execute("SELECT COUNT(*) FROM publication_attempts").fetchone()[0]
        return {"attempts": rows, "total": total, "limit": limit, "offset": offset}

    def manual_result(self, request_id):
        with closing(connect(self.path)) as db:
            row = db.execute(
                "SELECT * FROM publication_attempts WHERE slot_key=?", ("manual:" + request_id,)
            ).fetchone()
        if not row:
            raise Problem("publication_in_progress_or_cooling_down")
        result = dict(row)
        result.pop("owner_token", None)
        return result

    def status(self):
        with closing(connect(self.path)) as db:
            settings = self._settings(db)
            eligible = self.eligible(db)
            cycle = db.execute("SELECT MAX(id) FROM rotation_cycles").fetchone()[0]
            done = sum(
                r["post_id"] in eligible
                for r in db.execute(
                    "SELECT post_id FROM rotation_entries WHERE cycle_id=? AND consumed_at IS NOT NULL",
                    (cycle,),
                )
            )
            hold = db.execute(
                "SELECT id FROM publication_attempts WHERE status='uncertain' AND resolved_at IS NULL"
            ).fetchone()
            errors = [
                dict(r)
                for r in db.execute(
                    "SELECT id,title,status,error,finished_at FROM "
                    "publication_attempts WHERE status IN "
                    "('failure','uncertain') ORDER BY claimed_at DESC,rowid DESC "
                    "LIMIT 5"
                )
            ]
        planned = next_slot(self.clock(), settings["weekdays"], settings["times"])
        after = self.clock()
        if settings["cooldown_until"]:
            after = max(after, datetime.fromisoformat(settings["cooldown_until"]))
        actual = next_slot(after, settings["weekdays"], settings["times"])
        can_run = settings["enabled"] and self.config.live_enabled and eligible and not hold
        history = self.history(5)
        return {
            "settings": settings,
            "live_publishing_enabled": self.config.live_enabled,
            "eligible_posts": len(eligible),
            "cycle_id": cycle,
            "cycle_completed": done,
            "next_scheduled_at": stamp(actual[0]) if actual and can_run else None,
            "next_configured_at": stamp(planned[0]) if planned else None,
            "unresolved_attempt": hold["id"] if hold else None,
            "last_publication": history["attempts"][0] if history["attempts"] else None,
            "recent_errors": errors,
            "cooldown_active": bool(
                settings["cooldown_until"] and settings["cooldown_until"] > stamp(self.clock())
            ),
        }


class Scheduler:
    def __init__(self, engine, interval=2):
        self.engine, self.interval = engine, interval
        self.stop_event = threading.Event()
        self.thread = None
        self.cursor = None
        self.revision = None
        self.last_error = None
        self.owned = False
        self.heartbeat = None

    def tick(self, at=None):
        at = at or self.engine.clock()
        settings = self.engine.settings()
        if self.heartbeat is None or at < self.heartbeat or (at - self.heartbeat).total_seconds() >= 30:
            with transaction(self.engine.path) as db:
                db.execute("UPDATE automation_settings SET last_tick_at=? WHERE id=1", (stamp(at),))
            self.heartbeat = at
        if self.cursor is None or at < self.cursor:
            self.cursor, self.revision = at, settings["revision"]
            return  # Startup, schedule edit and clock rollback never trigger a catch-up publication.
        if settings["revision"] != self.revision:
            changed = datetime.fromisoformat(settings["updated_at"])
            self.cursor = max(self.cursor, min(changed, at))
            self.revision = settings["revision"]
        due = next_slot(self.cursor, settings["weekdays"], settings["times"]) if settings["enabled"] else None
        self.cursor = at
        if due and due[0] <= at and (at - due[0]).total_seconds() <= 30 and self.engine.config.live_enabled:
            attempt = self.engine.claim(due[0], due[1])
            if attempt:
                self.engine.dispatch(attempt)

    def _run(self):
        try:
            self._owned_run()
        except Exception:
            self.last_error = "scheduler_startup_failed"
            self.owned = False

    def _owned_run(self):
        path = self.engine.config.data_root / "scheduler.lock"
        with path.open("a+b") as lock:
            try:
                if os.name == "nt":
                    import msvcrt

                    lock.seek(0)
                    if not lock.read(1):
                        lock.write(b"0")
                        lock.flush()
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                self.last_error = "scheduler_already_owned"
                return
            try:
                self.engine.recover()
                self.owned = True
                while not self.stop_event.is_set():
                    try:
                        self.tick()
                        self.last_error = None
                    except Exception:
                        self.last_error = "scheduler_tick_failed"
                        try:
                            self.engine.recover()
                        except Exception:
                            pass
                    self.stop_event.wait(self.interval)
            finally:
                self.owned = False
                if os.name == "nt":
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)

    def start(self):
        self.thread = threading.Thread(target=self._run, name="post-bot-scheduler", daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=20)
