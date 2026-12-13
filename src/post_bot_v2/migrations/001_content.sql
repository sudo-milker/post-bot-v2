CREATE TABLE posts (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    caption TEXT NOT NULL,
    variations_json TEXT NOT NULL CHECK(json_valid(variations_json)),
    categories_json TEXT NOT NULL CHECK(json_valid(categories_json)),
    tags_json TEXT NOT NULL CHECK(json_valid(tags_json)),
    state TEXT NOT NULL DEFAULT 'draft' CHECK(state IN ('draft','approved','archived')),
    revision INTEGER NOT NULL DEFAULT 1 CHECK(revision > 0),
    approved_revision INTEGER,
    approved_at TEXT,
    current_image_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(current_image_id,id) REFERENCES images(id,post_id),
    CHECK(state != 'approved' OR (approved_revision IS NOT NULL AND approved_revision=revision AND approved_at IS NOT NULL
          AND current_image_id IS NOT NULL))
);
CREATE TABLE images (
    id TEXT PRIMARY KEY,
    post_id TEXT NOT NULL REFERENCES posts(id),
    source_sha256 TEXT NOT NULL UNIQUE,
    rendition_sha256 TEXT NOT NULL UNIQUE,
    thumbnail_sha256 TEXT NOT NULL,
    source_mime TEXT NOT NULL,
    width INTEGER NOT NULL,
    height INTEGER NOT NULL,
    original_bytes INTEGER NOT NULL,
    rendition_bytes INTEGER NOT NULL,
    thumbnail_bytes INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(id,post_id)
);
CREATE TABLE caption_keys (
    normalized_sha256 TEXT PRIMARY KEY,
    post_id TEXT NOT NULL REFERENCES posts(id)
);
CREATE INDEX posts_state_updated ON posts(state,updated_at,id);
CREATE TABLE connection_checks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    checked_at TEXT NOT NULL,
    connected INTEGER NOT NULL,
    result_json TEXT NOT NULL CHECK(json_valid(result_json))
);
