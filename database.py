import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from parser import Publication


class AlreadyRunning(Exception):
    pass


@contextmanager
def run_lock(database_path: Path):
    database_path = database_path.resolve()
    database_path.parent.mkdir(parents=True, exist_ok=True)
    # Keep the lock file in place so competing processes always open the same inode.
    with Path(f"{database_path}.lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt

            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as error:
                if error.errno in {13, 36}:
                    raise AlreadyRunning from None
                raise
        else:
            import fcntl

            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise AlreadyRunning from None
        yield


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


SCHEMA = """
CREATE TABLE IF NOT EXISTS publications (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    published_at TEXT NOT NULL,
    detected_at TEXT NOT NULL,
    brief TEXT NOT NULL,
    is_campaign INTEGER CHECK (is_campaign IN (0, 1)),
    status TEXT NOT NULL CHECK (status IN ('baseline', 'pending', 'ready', 'ignored', 'sent')),
    sent_at TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    message TEXT
);
CREATE INDEX IF NOT EXISTS publications_status ON publications (status, published_at, id);
CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def open_database(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path)
    try:
        connection.row_factory = sqlite3.Row
        connection.executescript(SCHEMA)
    except sqlite3.Error:
        connection.close()
        raise
    return connection


def get_metadata(db, key):
    row = db.execute("SELECT value FROM metadata WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def set_metadata(db, key, value):
    with db:
        db.execute(
            "INSERT INTO metadata VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )


def campaign_flag(kind: str) -> int | None:
    return {"campaign": 1, "possible": None, "news": 0}[kind]


def save_scan(db, publications: list[Publication], *, notify_first: bool, classify_initial) -> tuple[bool, int]:
    baseline = not notify_first and get_metadata(db, "initialized") is None
    discovered_at = now()
    added = 0
    with db:
        for article in publications:
            flag = campaign_flag(classify_initial(article)) if baseline else None
            cursor = db.execute(
                """INSERT INTO publications
                   (id, title, url, published_at, detected_at, brief, is_campaign, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO NOTHING""",
                (article.id, article.title, article.url, article.published_at, discovered_at,
                 article.brief, flag, "baseline" if baseline else "pending"),
            )
            added += cursor.rowcount
        db.execute("INSERT INTO metadata VALUES ('initialized', '1') ON CONFLICT(key) DO NOTHING")
    return baseline, added


def pending(db, status):
    return db.execute(
        "SELECT * FROM publications WHERE status = ? ORDER BY published_at, id", (status,),
    ).fetchall()


def save_classification(db, publication: Publication, kind: str, message: str | None):
    with db:
        db.execute(
            "UPDATE publications SET title = ?, is_campaign = ?, message = ?, status = ? WHERE id = ?",
            (publication.title, campaign_flag(kind), message, "ready" if message else "ignored", publication.id),
        )


def record_attempt(db, identifier: int):
    with db:
        db.execute("UPDATE publications SET attempts = attempts + 1 WHERE id = ?", (identifier,))


def mark_sent(db, identifier: int):
    with db:
        db.execute(
            "UPDATE publications SET status = 'sent', sent_at = ? WHERE id = ?", (now(), identifier),
        )
