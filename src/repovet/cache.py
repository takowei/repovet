"""Local sqlite cache for raw GitHub API responses.

Keyed by the full request URL (path + sorted query params). Avoids re-hitting
the API for repeat queries within the TTL window.
"""

import hashlib
import json
import sqlite3
import threading
import time
from pathlib import Path

DEFAULT_CACHE_DIR = Path.home() / ".cache" / "repovet"
DEFAULT_CACHE_PATH = DEFAULT_CACHE_DIR / "cache.sqlite3"
DEFAULT_TTL_SECONDS = 3600
SQLITE_TIMEOUT = 30.0


class ResponseCache:
    def __init__(self, path: Path = DEFAULT_CACHE_PATH):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # check_same_thread=False: app_server.py handles each webhook
        # delivery on its own thread (ThreadingHTTPServer). A single shared
        # connection is NOT safe for interleaved transactions, so every
        # statement runs under self._lock. WAL + busy timeout cover the other
        # containers that share this file via the data volume.
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False, timeout=SQLITE_TIMEOUT)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS responses (
                cache_key TEXT PRIMARY KEY,
                json_blob TEXT NOT NULL,
                fetched_at REAL NOT NULL
            )
            """
        )
        self._conn.commit()

    def get(self, cache_key: str, ttl_seconds: int = DEFAULT_TTL_SECONDS):
        with self._lock:
            row = self._conn.execute(
                "SELECT json_blob, fetched_at FROM responses WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
        if row is None:
            return None
        json_blob, fetched_at = row
        if time.time() - fetched_at > ttl_seconds:
            return None
        return json.loads(json_blob)

    def set(self, cache_key: str, value) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO responses (cache_key, json_blob, fetched_at) "
                "VALUES (?, ?, ?)",
                (cache_key, json.dumps(value), time.time()),
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()


def auth_namespace(token: str | None) -> str:
    """Cache-key prefix separating responses fetched with different
    credentials, so data fetched with a privileged token (e.g. a private repo)
    is never served to an anonymous or lower-privileged caller."""
    if not token:
        return "anon"
    return "tok-" + hashlib.sha256(token.encode()).hexdigest()[:16]
