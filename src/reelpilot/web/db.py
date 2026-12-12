"""SQLite storage. Billing changes are also appended to an event log."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL UNIQUE,
    pw_hash TEXT NOT NULL,
    plan TEXT NOT NULL DEFAULT 'free',
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    status TEXT NOT NULL,            -- queued | processing | done | failed
    stage TEXT,
    source_name TEXT NOT NULL,
    input_path TEXT NOT NULL,
    output_path TEXT NOT NULL,
    language TEXT,
    result TEXT,                     -- EditResult json
    error TEXT,
    platforms TEXT NOT NULL DEFAULT '[]',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS jobs_user ON jobs(user_id, created_at);
CREATE TABLE IF NOT EXISTS accounts (
    user_id INTEGER NOT NULL REFERENCES users(id),
    platform TEXT NOT NULL,
    name TEXT,
    access_token TEXT,               -- encrypted
    refresh_token TEXT,              -- encrypted
    expires_at REAL,
    external_id TEXT,
    PRIMARY KEY (user_id, platform)
);
CREATE TABLE IF NOT EXISTS posts (
    id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs(id),
    user_id INTEGER NOT NULL REFERENCES users(id),
    platform TEXT NOT NULL,
    status TEXT NOT NULL,            -- queued | uploading | published | failed
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    privacy TEXT NOT NULL,
    external_id TEXT,
    url TEXT,
    error TEXT,
    options TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS posts_job ON posts(job_id);
CREATE TABLE IF NOT EXISTS strategies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    channel TEXT NOT NULL DEFAULT '',
    niche TEXT NOT NULL DEFAULT '',
    data TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS audits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    platform TEXT NOT NULL,
    data TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    kind TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at REAL NOT NULL
);
"""

# Columns added after the first release (older databases get them on start).
MIGRATIONS = [
    ("jobs", "edit_style", "TEXT NOT NULL DEFAULT 'classic'"),
    ("accounts", "external_id", "TEXT"),
    ("posts", "options", "TEXT NOT NULL DEFAULT '{}'"),
    ("jobs", "parts", "TEXT NOT NULL DEFAULT '[]'"),
    ("jobs", "broll", "TEXT NOT NULL DEFAULT '{}'"),
    ("users", "birth_date", "TEXT"),                       # ISO date; sign-up requires 18+
    ("users", "totp_secret", "TEXT"),                      # encrypted (TokenBox)
    ("users", "totp_on", "INTEGER NOT NULL DEFAULT 0"),
    ("users", "totp_last", "INTEGER NOT NULL DEFAULT 0"),  # last TOTP step used, against replay
    ("users", "backup_codes", "TEXT NOT NULL DEFAULT '[]'"),  # sha256 of unused backup codes
    ("jobs", "deleted", "INTEGER NOT NULL DEFAULT 0"),   # hidden + files erased, still counts toward the plan   # {"on": bool, "hints": [stock queries]}   # several uploaded clips, joined before editing
]


class Database:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._conn.executescript(SCHEMA)
            for table, column, decl in MIGRATIONS:
                cols = {r[1] for r in self._conn.execute(f"PRAGMA table_info({table})")}
                if column not in cols:
                    self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")
            self._conn.commit()

    def query(self, sql: str, args: tuple = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, args).fetchall()]

    def one(self, sql: str, args: tuple = ()) -> dict[str, Any] | None:
        rows = self.query(sql, args)
        return rows[0] if rows else None

    def execute(self, sql: str, args: tuple = ()) -> int:
        with self._lock, self._conn:
            return self._conn.execute(sql, args).lastrowid

    # --- users ---
    def create_user(self, email: str, pw_hash: str, birth_date: str | None = None) -> int:
        return self.execute(
            "INSERT INTO users (email, pw_hash, birth_date, created_at) VALUES (?, ?, ?, ?)",
            (email, pw_hash, birth_date, time.time()),
        )

    def user_by_email(self, email: str):
        return self.one("SELECT * FROM users WHERE email = ?", (email,))

    def user(self, user_id: int):
        return self.one("SELECT * FROM users WHERE id = ?", (user_id,))

    def set_plan(self, user_id: int, plan: str, event: dict) -> None:
        self.execute("UPDATE users SET plan = ? WHERE id = ?", (plan, user_id))
        self.log_event(user_id, "plan_changed", {"plan": plan, **event})

    def log_event(self, user_id: int | None, kind: str, payload: dict) -> None:
        self.execute(
            "INSERT INTO events (user_id, kind, payload, created_at) VALUES (?, ?, ?, ?)",
            (user_id, kind, json.dumps(payload, ensure_ascii=False), time.time()),
        )

    # --- jobs ---
    def create_job(self, job: dict) -> None:
        now = time.time()
        self.execute(
            "INSERT INTO jobs (id, user_id, status, source_name, input_path, output_path, parts,"
            " language, edit_style, broll, created_at, updated_at)"
            " VALUES (?, ?, 'queued', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (job["id"], job["user_id"], job["source_name"], job["input_path"],
             job["output_path"], json.dumps(job.get("parts", [])), job.get("language"),
             job.get("edit_style", "classic"), json.dumps(job.get("broll", {})), now, now),
        )

    def update_job(self, job_id: str, **fields: Any) -> None:
        cols = ", ".join(f"{k} = ?" for k in fields)
        self.execute(
            f"UPDATE jobs SET {cols}, updated_at = ? WHERE id = ?",
            (*fields.values(), time.time(), job_id),
        )

    def job(self, job_id: str, user_id: int | None = None):
        if user_id is None:
            return self.one("SELECT * FROM jobs WHERE id = ?", (job_id,))
        return self.one("SELECT * FROM jobs WHERE id = ? AND user_id = ? AND deleted = 0", (job_id, user_id))

    def jobs_for(self, user_id: int, limit: int = 50):
        return self.query(
            "SELECT * FROM jobs WHERE user_id = ? AND deleted = 0 ORDER BY created_at DESC LIMIT ?",
            (user_id, limit),
        )

    def jobs_with_status(self, *statuses: str):
        marks = ",".join("?" * len(statuses))
        return self.query(f"SELECT * FROM jobs WHERE status IN ({marks}) ORDER BY created_at", statuses)

    def mark_job_deleted(self, job_id: str) -> None:
        self.execute("UPDATE jobs SET deleted = 1, result = NULL, updated_at = ? WHERE id = ?", (time.time(), job_id))

    def count_jobs_since(self, user_id: int, since: float) -> int:
        row = self.one(
            "SELECT COUNT(*) AS n FROM jobs WHERE user_id = ? AND created_at >= ? AND status != 'failed'",
            (user_id, since),
        )
        return int(row["n"])

    # --- connected social accounts (tokens arrive already encrypted) ---
    def save_account(self, user_id: int, platform: str, name: str, access: str,
                     refresh: str | None, expires_at: float, external_id: str | None = None) -> None:
        self.execute(
            "INSERT INTO accounts (user_id, platform, name, access_token, refresh_token, expires_at,"
            " external_id) VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(user_id, platform) DO UPDATE SET"
            " name = excluded.name, access_token = excluded.access_token,"
            " refresh_token = COALESCE(excluded.refresh_token, accounts.refresh_token),"
            " expires_at = excluded.expires_at,"
            " external_id = COALESCE(excluded.external_id, accounts.external_id)",
            (user_id, platform, name, access, refresh, expires_at, external_id),
        )

    def account(self, user_id: int, platform: str):
        return self.one("SELECT * FROM accounts WHERE user_id = ? AND platform = ?", (user_id, platform))

    def accounts_for(self, user_id: int):
        return self.query("SELECT platform, name FROM accounts WHERE user_id = ?", (user_id,))

    def delete_user(self, user_id: int) -> None:
        """Erase everything we store about a user (posts, jobs, linked accounts, events)."""
        with self._lock, self._conn:
            for table in ("posts", "jobs", "accounts", "strategies", "audits", "events"):
                self._conn.execute(f"DELETE FROM {table} WHERE user_id = ?", (user_id,))
            self._conn.execute("DELETE FROM users WHERE id = ?", (user_id,))

    # --- content strategy ---
    def save_strategy(self, user_id: int, channel: str, niche: str, data: dict) -> None:
        self.execute("INSERT INTO strategies (user_id, channel, niche, data, created_at) VALUES (?, ?, ?, ?, ?)",
                     (user_id, channel, niche, json.dumps(data, ensure_ascii=False), time.time()))

    def latest_strategy(self, user_id: int):
        row = self.one("SELECT * FROM strategies WHERE user_id = ? ORDER BY id DESC LIMIT 1", (user_id,))
        if row:
            row["data"] = json.loads(row["data"])
        return row

    # --- profile audits ---
    def save_audit(self, user_id: int, platform: str, data: dict) -> None:
        self.execute("INSERT INTO audits (user_id, platform, data, created_at) VALUES (?, ?, ?, ?)",
                     (user_id, platform, json.dumps(data, ensure_ascii=False), time.time()))

    def latest_audit(self, user_id: int, platform: str):
        row = self.one("SELECT * FROM audits WHERE user_id = ? AND platform = ? ORDER BY id DESC LIMIT 1",
                       (user_id, platform))
        if row:
            row["data"] = json.loads(row["data"])
        return row

    def delete_account(self, user_id: int, platform: str) -> None:
        self.execute("DELETE FROM accounts WHERE user_id = ? AND platform = ?", (user_id, platform))

    # --- posts ---
    def create_post(self, post: dict) -> bool:
        now = time.time()
        with self._lock, self._conn:
            cursor = self._conn.execute(
                "INSERT INTO posts (id, job_id, user_id, platform, status, title, description, privacy,"
                " options, created_at, updated_at)"
                " SELECT ?, ?, ?, ?, 'queued', ?, ?, ?, ?, ?, ? WHERE NOT EXISTS ("
                " SELECT 1 FROM posts WHERE job_id = ? AND platform = ?"
                " AND status IN ('queued', 'uploading', 'published', 'unknown'))",
                (post["id"], post["job_id"], post["user_id"], post["platform"], post["title"],
                 post["description"], post["privacy"], post.get("options", "{}"), now, now,
                 post["job_id"], post["platform"]),
            )
            return cursor.rowcount == 1

    def update_post(self, post_id: str, **fields: Any) -> None:
        cols = ", ".join(f"{k} = ?" for k in fields)
        self.execute(f"UPDATE posts SET {cols}, updated_at = ? WHERE id = ?",
                     (*fields.values(), time.time(), post_id))

    def post(self, post_id: str):
        return self.one("SELECT * FROM posts WHERE id = ?", (post_id,))

    def posts_for_job(self, job_id: str):
        return self.query("SELECT * FROM posts WHERE job_id = ? ORDER BY created_at", (job_id,))

    def posts_with_status(self, *statuses: str):
        marks = ",".join("?" * len(statuses))
        return self.query(f"SELECT * FROM posts WHERE status IN ({marks}) ORDER BY created_at", statuses)
