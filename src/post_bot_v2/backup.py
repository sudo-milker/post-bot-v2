"""Consistent database/media archives; credentials are deliberately outside this storage root."""
import hashlib
import io
import json
import os
import re
import tarfile
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from post_bot_v2.db import connect, schema_ready, transaction
from post_bot_v2.media import path_for, verified_bytes

MAX_RESTORE_BYTES = 2 * 1024**3


def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for data in iter(lambda: f.read(1024*1024), b""):
            h.update(data)
    return h.hexdigest()


def backup(data_root: Path, output: Path):
    data_root, output = data_root.resolve(), output.resolve()
    if output.exists() or output.with_suffix(output.suffix + ".sha256").exists() \
            or output.is_relative_to(data_root):
        raise ValueError("backup_requires_new_external_path")
    if not schema_ready(data_root / "content.sqlite3"):
        raise ValueError("database_not_ready")
    output.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.umask(0o077)
    # The write reservation prevents image registration/replacement while a separate reader
    # uses SQLite online backup. Existing image bytes are immutable.
    with transaction(data_root / "content.sqlite3"), TemporaryDirectory(dir=output.parent) as temp:
        snapshot = Path(temp) / "content.sqlite3"
        with closing(connect(data_root / "content.sqlite3")) as src, closing(connect(snapshot)) as dst:
            src.backup(dst)
            if dst.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("snapshot_integrity_failed")
            images = [dict(r) for r in dst.execute("SELECT * FROM images")]
        files = {"content.sqlite3": snapshot}
        for image in images:
            for kind in ["original", "rendition", "thumbnail"]:
                if verified_bytes(data_root / "media", image, kind) is None:
                    raise ValueError("backup_media_integrity_failed")
                files[f'media/{image["id"]}/{kind}'] = path_for(data_root / "media", image["id"], kind)
        manifest = {name: {"sha256": digest(p), "bytes": p.stat().st_size} for name, p in files.items()}
        temporary = Path(temp) / "backup.tar.gz"
        with tarfile.open(temporary, "w:gz") as tar:
            for name, path in files.items():
                tar.add(path, arcname=name, recursive=False)
            data = json.dumps({"format": 1, "files": manifest}).encode()
            info = tarfile.TarInfo("manifest.json")
            info.size, info.mode = len(data), 0o600
            tar.addfile(info, io.BytesIO(data))
        temporary.replace(output)
    result = {"archive_sha256": digest(output), "files": len(files)}
    output.with_suffix(output.suffix + ".sha256").write_text(result["archive_sha256"] + "\n")
    return result


def restore(archive: Path, destination: Path, expected_sha256: str):
    """Restore offline to a new directory only, never overwrite a running or existing store."""
    destination = destination.resolve()
    if destination.exists() or digest(archive) != expected_sha256:
        raise ValueError("restore_destination_exists_or_archive_checksum_failed")
    destination.parent.mkdir(parents=True, exist_ok=True)
    os.umask(0o077)
    with TemporaryDirectory(dir=destination.parent) as temp:
        root = Path(temp) / "data"
        root.mkdir(mode=0o700)
        with tarfile.open(archive, "r:gz") as tar:
            members, names, total = [], set(), 0
            for member in tar:
                total += member.size
                if member.name in names or len(members) >= 30002:
                    raise ValueError("invalid_backup_members")
                if total > MAX_RESTORE_BYTES:
                    raise ValueError("restore_size_limit")
                if not member.isfile() or member.size > 256 * 1024**2:
                    raise ValueError("invalid_backup_member")
                if member.name != "manifest.json" and not re.fullmatch(
                        r"content\.sqlite3|media/[0-9a-f-]{36}/(original|rendition|thumbnail)", member.name):
                    raise ValueError("invalid_backup_path")
                members.append(member)
                names.add(member.name)
            meta = tar.getmember("manifest.json")
            if meta.size > 8 * 1024**2:
                raise ValueError("manifest_too_large")
            manifest = json.load(tar.extractfile(meta))
            if manifest.get("format") != 1 or not isinstance(manifest.get("files"), dict):
                raise ValueError("invalid_backup_manifest")
            if set(manifest["files"]) != {m.name for m in members if m.name != "manifest.json"}:
                raise ValueError("backup_manifest_mismatch")
            if "content.sqlite3" not in manifest["files"]:
                raise ValueError("backup_database_missing")
            for member in members:
                if member.name == "manifest.json":
                    continue
                target = root / member.name
                target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                with target.open("xb") as f, tar.extractfile(member) as source:
                    while data := source.read(1024*1024):
                        f.write(data)
                expected = manifest["files"][member.name]
                if digest(target) != expected["sha256"] or target.stat().st_size != expected["bytes"]:
                    raise ValueError("restored_file_checksum_failed")
        if not schema_ready(root / "content.sqlite3"):
            raise ValueError("restored_schema_invalid")
        with closing(connect(root / "content.sqlite3")) as db:
            if db.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("restored_foreign_keys_invalid")
            images = [dict(r) for r in db.execute("SELECT * FROM images")]
            for image in images:
                if any(verified_bytes(root / "media", image, k) is None
                       for k in ["original", "rendition", "thumbnail"]):
                    raise ValueError("restored_media_invalid")
        (root / "media").mkdir(exist_ok=True, mode=0o700)
        root.replace(destination)
    return {"restored": True, "archive_sha256": expected_sha256}
