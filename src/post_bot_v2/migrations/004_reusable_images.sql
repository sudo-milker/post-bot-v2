CREATE TABLE reusable_images (
    id TEXT PRIMARY KEY,
    post_id TEXT NOT NULL REFERENCES posts(id),
    source_sha256 TEXT NOT NULL,
    rendition_sha256 TEXT NOT NULL,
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
INSERT INTO reusable_images SELECT * FROM images;
DROP TABLE images;
ALTER TABLE reusable_images RENAME TO images;
CREATE INDEX images_post_checksums ON images(post_id,source_sha256,rendition_sha256);
