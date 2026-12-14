ALTER TABLE posts ADD COLUMN enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1));
CREATE TABLE automation_settings (
 id INTEGER PRIMARY KEY CHECK(id=1),
 enabled INTEGER NOT NULL DEFAULT 0 CHECK(enabled IN (0,1)),
 weekdays_json TEXT NOT NULL DEFAULT '[]',
 times_json TEXT NOT NULL DEFAULT '[]',
 revision INTEGER NOT NULL DEFAULT 1,
 pause_reason TEXT,
 cooldown_until TEXT,
 last_tick_at TEXT,
 updated_at TEXT NOT NULL
);
INSERT INTO automation_settings(id,updated_at) VALUES(1,strftime('%Y-%m-%dT%H:%M:%f+00:00','now'));
CREATE TABLE rotation_cycles (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 started_at TEXT NOT NULL
);
CREATE TABLE rotation_entries (
 cycle_id INTEGER NOT NULL REFERENCES rotation_cycles(id),
 post_id TEXT NOT NULL,
 rank INTEGER NOT NULL,
 consumed_at TEXT,
 PRIMARY KEY(cycle_id,post_id)
);
CREATE TABLE schedule_claims (
 slot_key TEXT PRIMARY KEY,
 scheduled_at TEXT NOT NULL,
 claimed_at TEXT NOT NULL,
 schedule_revision INTEGER NOT NULL,
 outcome TEXT NOT NULL
);
CREATE TABLE publication_attempts (
 id TEXT PRIMARY KEY,
 slot_key TEXT UNIQUE,
 source TEXT NOT NULL CHECK(source IN ('automatic','manual')),
 post_id TEXT NOT NULL,
 title TEXT NOT NULL,
 caption TEXT NOT NULL,
 post_revision INTEGER NOT NULL,
 variation_index INTEGER NOT NULL,
 image_id TEXT NOT NULL,
 image_sha256 TEXT NOT NULL,
 original_sha256 TEXT NOT NULL,
 cycle_id INTEGER NOT NULL,
 scheduled_at TEXT,
 claimed_at TEXT NOT NULL,
 dispatched_at TEXT,
 owner_token TEXT,
 finished_at TEXT,
 published_at TEXT,
 publication_time_source TEXT,
 status TEXT NOT NULL CHECK(status IN ('claimed','dispatching','success','failure','uncertain')),
 facebook_id TEXT,
 permalink TEXT,
 error TEXT,
 resolved_at TEXT
);
CREATE UNIQUE INDEX single_unresolved_publication ON publication_attempts((1))
 WHERE status IN ('claimed','dispatching','uncertain') AND resolved_at IS NULL;
CREATE INDEX publication_history ON publication_attempts(claimed_at DESC,id);
CREATE TABLE rotation_events (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 cycle_id INTEGER NOT NULL,
 post_id TEXT NOT NULL,
 attempt_id TEXT NOT NULL UNIQUE REFERENCES publication_attempts(id),
 succeeded_at TEXT NOT NULL,
 source TEXT NOT NULL
);
CREATE TABLE publication_resolutions (
 attempt_id TEXT PRIMARY KEY REFERENCES publication_attempts(id),
 outcome TEXT NOT NULL CHECK(outcome IN ('published','not_published')),
 note TEXT NOT NULL,
 facebook_id TEXT,
 resolved_at TEXT NOT NULL
);
