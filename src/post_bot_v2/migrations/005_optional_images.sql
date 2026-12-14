CREATE TABLE optional_image_attempts (
 id TEXT PRIMARY KEY,
 slot_key TEXT UNIQUE,
 source TEXT NOT NULL CHECK(source IN ('automatic','manual')),
 post_id TEXT NOT NULL,
 title TEXT NOT NULL,
 caption TEXT NOT NULL,
 post_revision INTEGER NOT NULL,
 variation_index INTEGER NOT NULL,
 image_id TEXT,
 image_sha256 TEXT,
 original_sha256 TEXT,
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
INSERT INTO optional_image_attempts SELECT * FROM publication_attempts;
DROP TABLE publication_attempts;
ALTER TABLE optional_image_attempts RENAME TO publication_attempts;
CREATE UNIQUE INDEX single_unresolved_publication ON publication_attempts((1))
 WHERE status IN ('claimed','dispatching','uncertain') AND resolved_at IS NULL;
CREATE INDEX publication_history ON publication_attempts(claimed_at DESC,id);
