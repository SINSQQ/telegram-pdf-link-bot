"""File metadata in SQLite, bytes on disk under DATA_DIR/files."""

import os
import re
import secrets
import sqlite3
import threading
import time
from dataclasses import dataclass

TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    token      TEXT PRIMARY KEY,
    disk_name  TEXT NOT NULL,
    name       TEXT NOT NULL,
    size       INTEGER NOT NULL,
    mime       TEXT,
    user_id    INTEGER NOT NULL,
    chat_id    INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    expires_at INTEGER
);
CREATE INDEX IF NOT EXISTS files_user ON files(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS files_expires ON files(expires_at);
"""


def human_size(n: int) -> str:
    step = 1024.0
    value = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if value < step or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= step
    return f"{value:.1f} GB"


@dataclass(frozen=True)
class FileRow:
    token: str
    disk_name: str
    name: str
    size: int
    mime: str | None
    user_id: int
    chat_id: int
    created_at: int
    expires_at: int | None

    def expired(self, now: int | None = None) -> bool:
        if self.expires_at is None:
            return False
        return self.expires_at <= (now if now is not None else int(time.time()))


def _row(r: sqlite3.Row) -> FileRow:
    return FileRow(
        token=r["token"],
        disk_name=r["disk_name"],
        name=r["name"],
        size=r["size"],
        mime=r["mime"],
        user_id=r["user_id"],
        chat_id=r["chat_id"],
        created_at=r["created_at"],
        expires_at=r["expires_at"],
    )


class Store:
    def __init__(self, data_dir: str):
        self.data_dir = data_dir
        self.files_dir = os.path.join(data_dir, "files")
        self.tmp_dir = os.path.join(data_dir, "tmp")
        os.makedirs(self.files_dir, exist_ok=True)
        os.makedirs(self.tmp_dir, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(
            os.path.join(data_dir, "pdfbot.db"), check_same_thread=False, timeout=15
        )
        self._db.row_factory = sqlite3.Row
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.executescript(SCHEMA)
            self._db.commit()

    # ---- paths -------------------------------------------------------
    def path_for(self, row: FileRow) -> str:
        return os.path.join(self.files_dir, row.disk_name)

    def new_token(self) -> str:
        while True:
            token = secrets.token_urlsafe(16)
            with self._lock:
                hit = self._db.execute(
                    "SELECT 1 FROM files WHERE token = ?", (token,)
                ).fetchone()
            if hit is None:
                return token

    # ---- writes ------------------------------------------------------
    def add(
        self,
        *,
        name: str,
        ext: str,
        size: int,
        mime: str | None,
        user_id: int,
        chat_id: int,
        ttl_seconds: int,
    ) -> FileRow:
        token = self.new_token()
        disk_name = f"{token}{ext}"
        now = int(time.time())
        expires_at = now + ttl_seconds if ttl_seconds > 0 else None
        row = FileRow(
            token=token,
            disk_name=disk_name,
            name=name,
            size=size,
            mime=mime,
            user_id=user_id,
            chat_id=chat_id,
            created_at=now,
            expires_at=expires_at,
        )
        with self._lock:
            self._db.execute(
                "INSERT INTO files (token, disk_name, name, size, mime, user_id,"
                " chat_id, created_at, expires_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    row.token,
                    row.disk_name,
                    row.name,
                    row.size,
                    row.mime,
                    row.user_id,
                    row.chat_id,
                    row.created_at,
                    row.expires_at,
                ),
            )
            self._db.commit()
        return row

    # ---- reads -------------------------------------------------------
    def get(self, token: str) -> FileRow | None:
        if not TOKEN_RE.match(token):
            return None
        with self._lock:
            r = self._db.execute(
                "SELECT * FROM files WHERE token = ?", (token,)
            ).fetchone()
        return _row(r) if r else None

    def list_user(self, user_id: int, limit: int = 15) -> list[FileRow]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM files WHERE user_id = ? ORDER BY created_at DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
        return [_row(r) for r in rows]

    def total_bytes(self, user_id: int | None = None) -> int:
        with self._lock:
            if user_id is None:
                r = self._db.execute("SELECT COALESCE(SUM(size),0) AS s FROM files").fetchone()
            else:
                r = self._db.execute(
                    "SELECT COALESCE(SUM(size),0) AS s FROM files WHERE user_id = ?",
                    (user_id,),
                ).fetchone()
        return int(r["s"])

    # ---- deletes -----------------------------------------------------
    def _drop_row(self, row: FileRow) -> None:
        try:
            os.remove(self.path_for(row))
        except FileNotFoundError:
            pass
        with self._lock:
            self._db.execute("DELETE FROM files WHERE token = ?", (row.token,))
            self._db.commit()

    def delete_owned(self, token: str, user_id: int) -> FileRow | None:
        row = self.get(token)
        if row is None or row.user_id != user_id:
            return None
        self._drop_row(row)
        return row

    def expire(self, now: int | None = None) -> int:
        """Delete every file past its TTL. Returns how many went."""
        now = int(time.time()) if now is None else now
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM files WHERE expires_at IS NOT NULL AND expires_at <= ?",
                (now,),
            ).fetchall()
        for r in rows:
            self._drop_row(_row(r))
        return len(rows)
