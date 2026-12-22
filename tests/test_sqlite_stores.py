"""ResponseCache / PlanStore are shared by ThreadingHTTPServer threads and by
several containers, so they must serialize access and use WAL."""

import sqlite3
import threading

from repovet.cache import ResponseCache
from repovet.plan_store import PlanStore


def _journal_mode(path) -> str:
    conn = sqlite3.connect(path)
    try:
        return conn.execute("PRAGMA journal_mode").fetchone()[0].lower()
    finally:
        conn.close()


def _hammer(worker, n_threads=8):
    errors: list[Exception] = []

    def run(i):
        try:
            worker(i)
        except Exception as e:  # noqa: BLE001 -- the test asserts none occur
            errors.append(e)

    threads = [threading.Thread(target=run, args=(i,)) for i in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return errors


def test_cache_uses_wal(tmp_path):
    path = tmp_path / "cache.sqlite3"
    ResponseCache(path=path)
    assert _journal_mode(path) == "wal"


def test_plan_store_uses_wal(tmp_path):
    path = tmp_path / "plans.sqlite3"
    PlanStore(path=path)
    assert _journal_mode(path) == "wal"


def test_cache_survives_concurrent_readers_and_writers(tmp_path):
    cache = ResponseCache(path=tmp_path / "cache.sqlite3")

    def worker(i):
        for j in range(100):
            cache.set(f"k{i}-{j}", {"i": i, "j": j})
            assert cache.get(f"k{i}-{j}") == {"i": i, "j": j}

    assert _hammer(worker) == []


def test_plan_store_survives_concurrent_writers(tmp_path):
    store = PlanStore(path=tmp_path / "plans.sqlite3")

    def worker(i):
        for j in range(50):
            store.upsert_plan(f"acct{i}", i, 1, "Free")
            assert store.get_plan(f"acct{i}")["plan_name"] == "Free"
            store.remove_plan(f"acct{i}")

    assert _hammer(worker) == []


def test_cache_prune_expired_removes_only_stale_rows(tmp_path):
    cache = ResponseCache(path=tmp_path / "cache.sqlite3")
    cache.set("fresh", {"ok": True})
    cache.set("stale", {"ok": False})
    with cache._lock:
        cache._conn.execute(
            "UPDATE responses SET fetched_at = fetched_at - 100000 WHERE cache_key = 'stale'"
        )
        cache._conn.commit()

    deleted = cache.prune_expired(max_age_seconds=86400, vacuum=True)
    assert deleted == 1
    assert cache.get("fresh") == {"ok": True}
    assert cache.get("stale", ttl_seconds=999999) is None
    cache.close()
