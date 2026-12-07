"""SQLite storage for the request log and the response cache."""
import os
import sqlite3
import threading
import time

import numpy as np

import impact
from config import DB_PATH

_lock = threading.Lock()
os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)
_conn = sqlite3.connect(DB_PATH, check_same_thread=False)
_conn.row_factory = sqlite3.Row
_conn.execute("PRAGMA temp_store = MEMORY")
_conn.execute("PRAGMA busy_timeout = 5000")
_conn.execute("PRAGMA journal_mode = WAL")
CACHE_LIMIT = 1024

with _lock:
    _conn.executescript("""
    CREATE TABLE IF NOT EXISTS requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts REAL, org TEXT, prompt TEXT, source TEXT, tier TEXT, model TEXT,
        prompt_tokens INTEGER, completion_tokens INTEGER,
        cost REAL, overhead_cost REAL, baseline_cost REAL,
        energy_wh REAL, baseline_energy_wh REAL,
        latency_ms INTEGER, escalated INTEGER, generations INTEGER, reasons TEXT
    );
    CREATE TEMP TABLE cache (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts REAL, namespace TEXT, norm_key TEXT, prompt TEXT, answer TEXT,
        tier TEXT, prompt_tokens INTEGER, completion_tokens INTEGER, vector BLOB
    );
    CREATE INDEX temp.idx_cache_key ON cache(namespace, norm_key);
    """)
    if "budget_capped" not in {r["name"] for r in _conn.execute("PRAGMA table_info(requests)")}:
        _conn.execute("ALTER TABLE requests ADD COLUMN budget_capped INTEGER NOT NULL DEFAULT 0")
    _conn.execute("CREATE INDEX IF NOT EXISTS idx_requests_org ON requests(org)")
    _conn.commit()


def ready():
    try:
        with _lock:
            return _conn.execute("SELECT 1 FROM requests LIMIT 1").fetchall() is not None
    except sqlite3.Error:
        return False


def spent_co2_g(org):
    with _lock:
        wh = _conn.execute("SELECT COALESCE(SUM(energy_wh), 0) FROM requests WHERE org=?", (org,)).fetchone()[0]
    return impact.carbon_g(wh)


def log_request(row: dict) -> None:
    cols = ["ts", "org", "prompt", "source", "tier", "model", "prompt_tokens", "completion_tokens",
            "cost", "overhead_cost", "baseline_cost", "energy_wh", "baseline_energy_wh",
            "latency_ms", "escalated", "generations", "reasons", "budget_capped"]
    row = {"budget_capped": 0, **row, "ts": time.time(), "prompt": "", "reasons": "[]"}
    with _lock:
        _conn.execute(f"INSERT INTO requests ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                      [row.get(c) for c in cols])
        _conn.commit()


def fetch_requests(org: str | None = None) -> list[dict]:
    with _lock:
        if org:
            cur = _conn.execute("SELECT * FROM requests WHERE org=? ORDER BY id", (org,))
        else:
            cur = _conn.execute("SELECT * FROM requests ORDER BY id")
        return [dict(r) for r in cur.fetchall()]


def cache_put(namespace, norm_key, prompt, answer, tier, ptok, ctok, vector):
    blob = vector.astype(np.float32).tobytes() if vector is not None else None
    with _lock:
        _conn.execute("INSERT INTO cache (ts,namespace,norm_key,prompt,answer,tier,prompt_tokens,completion_tokens,vector)"
                      " VALUES (?,?,?,?,?,?,?,?,?)",
                      (time.time(), namespace, norm_key, prompt, answer, tier, ptok, ctok, blob))
        _conn.execute("DELETE FROM cache WHERE id <= last_insert_rowid() - ?", (CACHE_LIMIT,))
        _conn.commit()


def cache_exact(namespace, norm_key):
    with _lock:
        r = _conn.execute("SELECT * FROM cache WHERE namespace=? AND norm_key=? ORDER BY id DESC LIMIT 1",
                          (namespace, norm_key)).fetchone()
    return dict(r) if r else None


def cache_vectors(namespace):
    with _lock:
        rows = _conn.execute("SELECT * FROM cache WHERE namespace=? AND vector IS NOT NULL", (namespace,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["vector"] = np.frombuffer(d["vector"], dtype=np.float32)
        out.append(d)
    return out


def reset(org: str | None = None):
    with _lock:
        if org:
            _conn.execute("DELETE FROM requests WHERE org=?", (org,))
        else:
            _conn.execute("DELETE FROM requests")
            _conn.execute("DELETE FROM cache")
            # Legacy versions stored prompt and answer text in a persistent cache.
            if _conn.execute("SELECT 1 FROM main.sqlite_master WHERE type='table' AND name='cache'").fetchone():
                _conn.execute("DELETE FROM main.cache")
        _conn.commit()
