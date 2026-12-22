"""Media files on disk, plus a SQLite index of files and conversations."""

import hashlib
import os
import sqlite3
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO

EXTENSIONS = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/heic": ".heic",
    "image/heif": ".heif",
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS media (
    sha256 TEXT PRIMARY KEY,
    path TEXT NOT NULL,
    content_type TEXT NOT NULL,
    size INTEGER NOT NULL,
    captured_at TEXT NOT NULL,
    uploaded_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS media_captured_at ON media (captured_at);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY,
    conversation_id TEXT NOT NULL,
    role TEXT NOT NULL,
    text TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS messages_conversation ON messages (conversation_id, id);
"""


class UploadTooLarge(Exception):
    pass


class Storage:
    def __init__(self, data_dir: Path, max_upload_bytes: int) -> None:
        self.root = data_dir.resolve()
        self.max_upload_bytes = max_upload_bytes
        self.tmp = self.root / "tmp"
        self.tmp.mkdir(parents=True, exist_ok=True)
        # Uploads cut off by a restart; the phone sends those files again.
        for leftover in self.tmp.iterdir():
            leftover.unlink()
        with self._db() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.root / "index.sqlite3", timeout=30)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def save(self, file: BinaryIO, content_type: str, captured_at: datetime) -> tuple[str, bool]:
        """Store an upload; return its SHA-256 and whether it is new.

        The file appears in the index only once it is completely on disk.
        """
        captured_at = captured_at.astimezone(UTC)
        digest = hashlib.sha256()
        size = 0
        fd, tmp_name = tempfile.mkstemp(dir=self.tmp)
        try:
            with os.fdopen(fd, "wb") as out:
                while chunk := file.read(1024 * 1024):
                    size += len(chunk)
                    if size > self.max_upload_bytes:
                        raise UploadTooLarge
                    digest.update(chunk)
                    out.write(chunk)
                out.flush()
                os.fsync(out.fileno())

            sha256 = digest.hexdigest()
            if self.find(sha256):
                return sha256, False
            relative = Path("media", f"{captured_at:%Y/%m/%d}", sha256 + EXTENSIONS[content_type])
            target = self.root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(tmp_name, target)
        finally:
            Path(tmp_name).unlink(missing_ok=True)

        with self._db() as db:
            db.execute(
                "INSERT OR IGNORE INTO media VALUES (?, ?, ?, ?, ?, ?)",
                (
                    sha256,
                    str(relative),
                    content_type,
                    size,
                    captured_at.isoformat(),
                    datetime.now(UTC).isoformat(),
                ),
            )
        return sha256, True

    def find(self, sha256: str) -> dict | None:
        with self._db() as db:
            row = db.execute("SELECT * FROM media WHERE sha256 = ?", (sha256,)).fetchone()
        return dict(row) if row else None

    def list_media(self, limit: int, offset: int) -> list[dict]:
        with self._db() as db:
            rows = db.execute(
                "SELECT sha256, content_type, size, captured_at, uploaded_at FROM media"
                " ORDER BY captured_at DESC, sha256 LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
        return [dict(row) for row in rows]

    def history(self, conversation_id: str, limit: int) -> list[dict]:
        """The latest messages, oldest first. Use an even limit so that it starts with the user."""
        with self._db() as db:
            rows = db.execute(
                "SELECT role, text FROM messages WHERE conversation_id = ?"
                " ORDER BY id DESC LIMIT ?",
                (conversation_id, limit),
            ).fetchall()
        return [{"role": row["role"], "content": row["text"]} for row in reversed(rows)]

    def add_exchange(self, conversation_id: str, question: str, answer: str) -> None:
        with self._db() as db:
            db.executemany(
                "INSERT INTO messages (conversation_id, role, text) VALUES (?, ?, ?)",
                [(conversation_id, "user", question), (conversation_id, "assistant", answer)],
            )
