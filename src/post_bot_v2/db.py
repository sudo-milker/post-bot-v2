import hashlib
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path


class MigrationError(Exception):
    pass


def connect(path: Path):
    db = sqlite3.connect(path, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA busy_timeout=15000")
    return db


@contextmanager
def transaction(path: Path):
    db = connect(path)
    try:
        db.execute("BEGIN IMMEDIATE")
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


@contextmanager
def migration_transaction(path: Path):
    # SQLite's documented table-rebuild procedure disables FK enforcement before
    # BEGIN, then checks every relationship before committing the atomic migration.
    db = connect(path)
    try:
        db.execute("PRAGMA foreign_keys=OFF")
        db.execute("BEGIN IMMEDIATE")
        yield db
        if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise MigrationError("migration_foreign_key_check_failed")
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def migration_files():
    return sorted((Path(__file__).parent / "migrations").glob("*.sql"))


def migrate(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(connect(path)) as db:
        db.execute("PRAGMA journal_mode=WAL")
    with migration_transaction(path) as db:
        db.execute("CREATE TABLE IF NOT EXISTS schema_migrations "
                   "(version TEXT PRIMARY KEY,sha256 TEXT NOT NULL)")
        applied = {r["version"]: r["sha256"] for r in db.execute("SELECT * FROM schema_migrations")}
        files = migration_files()
        if set(applied) - {p.name for p in files}:
            raise MigrationError("database_schema_newer_than_application")
        for p in files:
            sql = p.read_text(encoding="utf-8")
            checksum = hashlib.sha256(p.read_bytes()).hexdigest()
            if p.name in applied:
                if applied[p.name] != checksum:
                    raise MigrationError("migration_checksum_mismatch")
                continue
            # Each migration consists of complete SQL statements; no executescript implicit commit.
            statement = ""
            for line in sql.splitlines(keepends=True):
                statement += line
                if sqlite3.complete_statement(statement):
                    db.execute(statement)
                    statement = ""
            if statement.strip():
                raise MigrationError("incomplete_migration")
            db.execute("INSERT INTO schema_migrations VALUES(?,?)", (p.name, checksum))


def schema_ready(path: Path):
    try:
        db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
        try:
            rows = dict(db.execute("SELECT version,sha256 FROM schema_migrations"))
            expected = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in migration_files()}
            return rows == expected and db.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        finally:
            db.close()
    except (sqlite3.Error, ValueError):
        return False
