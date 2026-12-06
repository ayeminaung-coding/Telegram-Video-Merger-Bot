"""SQLite storage for waiting videos, merge jobs, allowed users and metadata."""

from __future__ import annotations

import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from tgmerger.states import ACTIVE_STATES, InvalidTransition, JobState, can_transition

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    chat_id INTEGER NOT NULL,
    status_msg_id INTEGER NOT NULL,
    state TEXT NOT NULL,
    mode TEXT NOT NULL,
    created_at REAL NOT NULL,
    started_at REAL,
    finished_at REAL,
    error TEXT
);
CREATE TABLE IF NOT EXISTS videos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    chat_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    document_id INTEGER NOT NULL,
    file_size INTEGER NOT NULL,
    duration REAL NOT NULL,
    fwd_channel_id INTEGER,
    fwd_post_id INTEGER,
    caption_first_line TEXT,
    job_id INTEGER REFERENCES jobs(id),
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS videos_waiting ON videos(user_id, job_id);
CREATE TABLE IF NOT EXISTS allowed_users (
    user_id INTEGER PRIMARY KEY,
    added_by INTEGER NOT NULL,
    added_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS user_prefs (
    user_id INTEGER PRIMARY KEY,
    language TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

_VIDEO_COLS = (
    "id, user_id, chat_id, message_id, document_id, file_size, duration, "
    "fwd_channel_id, fwd_post_id, caption_first_line, job_id, created_at"
)
_JOB_COLS = "id, user_id, chat_id, status_msg_id, state, mode, error, created_at"


@dataclass
class VideoRow:
    user_id: int
    chat_id: int
    message_id: int
    document_id: int
    file_size: int
    duration: float
    fwd_channel_id: int | None
    fwd_post_id: int | None
    caption_first_line: str | None
    id: int | None = None
    job_id: int | None = None
    created_at: float | None = None


@dataclass
class Job:
    id: int
    user_id: int
    chat_id: int
    status_msg_id: int
    state: JobState
    mode: str
    error: str | None
    created_at: float


def _video(row: tuple) -> VideoRow:
    (id_, user_id, chat_id, message_id, document_id, file_size, duration,
     fwd_channel_id, fwd_post_id, caption, job_id, created_at) = row
    return VideoRow(user_id, chat_id, message_id, document_id, file_size, duration,
                    fwd_channel_id, fwd_post_id, caption, id_, job_id, created_at)


def _job(row: tuple) -> Job:
    id_, user_id, chat_id, status_msg_id, state, mode, error, created_at = row
    return Job(id_, user_id, chat_id, status_msg_id, JobState(state), mode, error, created_at)


class Database:
    def __init__(self, path: Path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._lock = threading.RLock()
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.executescript(SCHEMA)

    def close(self) -> None:
        self._conn.close()

    def _q(self, sql: str, args: tuple = ()) -> list[tuple]:
        with self._lock:
            return self._conn.execute(sql, args).fetchall()

    # --- videos -----------------------------------------------------------
    def add_video(self, v: VideoRow) -> bool:
        with self._lock:
            dup = self._conn.execute(
                "SELECT 1 FROM videos WHERE user_id=? AND job_id IS NULL AND document_id=?",
                (v.user_id, v.document_id),
            ).fetchone()
            if dup:
                return False
            self._conn.execute(
                "INSERT INTO videos (user_id, chat_id, message_id, document_id, file_size, "
                "duration, fwd_channel_id, fwd_post_id, caption_first_line, job_id, created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,NULL,?)",
                (v.user_id, v.chat_id, v.message_id, v.document_id, v.file_size, v.duration,
                 v.fwd_channel_id, v.fwd_post_id, v.caption_first_line, time.time()),
            )
            return True

    def waiting_videos(self, user_id: int) -> list[VideoRow]:
        rows = self._q(
            f"SELECT {_VIDEO_COLS} FROM videos WHERE user_id=? AND job_id IS NULL "
            "ORDER BY message_id",
            (user_id,),
        )
        return [_video(r) for r in rows]

    def clear_waiting(self, user_id: int) -> int:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM videos WHERE user_id=? AND job_id IS NULL", (user_id,)
            )
            return cur.rowcount

    def users_with_waiting(self) -> list[tuple[int, int]]:
        rows = self._q("SELECT DISTINCT user_id, chat_id FROM videos WHERE job_id IS NULL")
        return [(u, c) for u, c in rows]

    # --- jobs -------------------------------------------------------------
    def claim_job(self, user_id: int, chat_id: int, status_msg_id: int,
                  state: JobState, mode: str) -> Job | None:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                count = self._conn.execute(
                    "SELECT COUNT(*) FROM videos WHERE user_id=? AND job_id IS NULL", (user_id,)
                ).fetchone()[0]
                if count == 0:
                    self._conn.execute("ROLLBACK")
                    return None
                now = time.time()
                cur = self._conn.execute(
                    "INSERT INTO jobs (user_id, chat_id, status_msg_id, state, mode, created_at) "
                    "VALUES (?,?,?,?,?,?)",
                    (user_id, chat_id, status_msg_id, state.value, mode, now),
                )
                job_id = cur.lastrowid
                self._conn.execute(
                    "UPDATE videos SET job_id=? WHERE user_id=? AND job_id IS NULL",
                    (job_id, user_id),
                )
                self._conn.execute("COMMIT")
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
        return self.get_job(job_id)

    def job_videos(self, job_id: int) -> list[VideoRow]:
        rows = self._q(
            f"SELECT {_VIDEO_COLS} FROM videos WHERE job_id=? ORDER BY message_id", (job_id,)
        )
        return [_video(r) for r in rows]

    def get_job(self, job_id: int) -> Job | None:
        rows = self._q(f"SELECT {_JOB_COLS} FROM jobs WHERE id=?", (job_id,))
        return _job(rows[0]) if rows else None

    def active_job(self, user_id: int) -> Job | None:
        marks = ",".join("?" for _ in ACTIVE_STATES)
        rows = self._q(
            f"SELECT {_JOB_COLS} FROM jobs WHERE user_id=? AND state IN ({marks}) "
            "ORDER BY id LIMIT 1",
            (user_id, *[s.value for s in ACTIVE_STATES]),
        )
        return _job(rows[0]) if rows else None

    def jobs_in_state(self, state: JobState) -> list[Job]:
        rows = self._q(
            f"SELECT {_JOB_COLS} FROM jobs WHERE state=? ORDER BY created_at, id", (state.value,)
        )
        return [_job(r) for r in rows]

    def set_state(self, job_id: int, new: JobState, error: str | None = None) -> None:
        with self._lock:
            job = self.get_job(job_id)
            if job is None:
                raise InvalidTransition(f"job {job_id} does not exist")
            if not can_transition(job.state, new):
                raise InvalidTransition(f"{job.state.value} -> {new.value}")
            now = time.time()
            started = now if new is JobState.RUNNING else None
            finished = now if new in (JobState.DONE, JobState.FAILED, JobState.CANCELLED) else None
            self._conn.execute(
                "UPDATE jobs SET state=?, error=?, "
                "started_at=COALESCE(?, started_at), finished_at=? WHERE id=?",
                (new.value, error, started, finished, job_id),
            )

    def set_mode(self, job_id: int, mode: str) -> None:
        self._q("UPDATE jobs SET mode=? WHERE id=?", (mode, job_id))

    def set_status_msg(self, job_id: int, msg_id: int) -> None:
        self._q("UPDATE jobs SET status_msg_id=? WHERE id=?", (msg_id, job_id))

    def delete_job(self, job_id: int) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM videos WHERE job_id=?", (job_id,))
            self._conn.execute("DELETE FROM jobs WHERE id=?", (job_id,))

    def release_job(self, job_id: int) -> None:
        """Put the job's videos back in the waiting list and delete the job."""
        with self._lock:
            self._conn.execute("UPDATE videos SET job_id=NULL WHERE job_id=?", (job_id,))
            self._conn.execute("DELETE FROM jobs WHERE id=?", (job_id,))

    # --- access -----------------------------------------------------------
    def allow_user(self, user_id: int, added_by: int) -> None:
        self._q(
            "INSERT OR REPLACE INTO allowed_users (user_id, added_by, added_at) VALUES (?,?,?)",
            (user_id, added_by, time.time()),
        )

    def deny_user(self, user_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM allowed_users WHERE user_id=?", (user_id,))
            return cur.rowcount > 0

    def allowed_users(self) -> set[int]:
        return {r[0] for r in self._q("SELECT user_id FROM allowed_users")}

    # --- per-user settings ------------------------------------------------
    def get_language(self, user_id: int) -> str | None:
        rows = self._q("SELECT language FROM user_prefs WHERE user_id=?", (user_id,))
        return rows[0][0] if rows else None

    def set_language(self, user_id: int, language: str) -> None:
        self._q("INSERT OR REPLACE INTO user_prefs (user_id, language) VALUES (?,?)",
                (user_id, language))

    # --- meta -------------------------------------------------------------
    def get_meta(self, key: str) -> str | None:
        rows = self._q("SELECT value FROM meta WHERE key=?", (key,))
        return rows[0][0] if rows else None

    def set_meta(self, key: str, value: str) -> None:
        self._q("INSERT OR REPLACE INTO meta (key, value) VALUES (?,?)", (key, value))
