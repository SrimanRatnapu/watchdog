"""Response cache for llm.py: one SQLite file (DL_LLM_CACHE_FILE, default backend/.llm_cache.db, gitignored).

The key is a SHA-256 of the whole request as it would be sent (model, system, messages, tools and schema, tool_choice,
max_tokens, thinking/effort settings, image bytes) plus the temperature asked for, so any change to a prompt, a
listing, the model or a photo is a miss. The random untrusted-text marker is replaced by a placeholder for the key
only (untrusted.normalize_markers); the request that is actually sent keeps it.

Each answer keeps how long the original call took. With DL_LLM_CACHE_REPLAY_TIMING on (the default) a hit waits that
long before answering: in dynamic mode the agents talk at the same time and what each one sees depends on who finished
first, so instant hits would reorder the discussion, change later prompts (paid misses) and could change the outcome.
Waiting the original time replays the same order, and the demo keeps its pace.

Only successful tool outputs are stored; errors and refusals raise before anything is written. SQLite in WAL mode
with a busy timeout makes it safe for the API server and the agent processes (AGNTCY mode) to share one file. Any
cache failure is logged and treated as a miss: the cache can make a call free, never make it fail.
"""
from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import threading
from pathlib import Path
from typing import Any

from deadlang import untrusted
from deadlang.schemas import now_iso

log = logging.getLogger("deadlang.llm_cache")

KEY_VERSION = 1          # bump to invalidate every stored answer (e.g. when the meaning of a stored output changes)

_SCHEMA = ("create table if not exists responses(key text primary key, model text not null, schema_name text not null, "
           "output text not null, ms real not null, created_at text not null)")


def key(req: dict, temperature: float) -> str:
    body = json.dumps({"v": KEY_VERSION, "temperature": temperature, "request": req},
                      sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
    return hashlib.sha256(untrusted.normalize_markers(body).encode()).hexdigest()


class ResponseCache:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self._db: sqlite3.Connection | None = None
        self._lock = threading.Lock()

    def _conn(self) -> sqlite3.Connection:
        if self._db is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            db = sqlite3.connect(str(self.path), timeout=10.0, check_same_thread=False, isolation_level=None)
            db.execute("pragma journal_mode=wal")
            db.execute(_SCHEMA)
            self._db = db
        return self._db

    def get(self, k: str) -> tuple[dict, float] | None:
        """(stored tool output, how long the original call took in ms), or None on a miss."""
        try:
            with self._lock:
                row = self._conn().execute("select output, ms from responses where key=?", (k,)).fetchone()
            return (json.loads(row[0]), float(row[1])) if row else None
        except (sqlite3.Error, OSError, ValueError):
            log.exception("llm cache: read failed; calling the API instead")
            return None

    def put(self, k: str, model: str, schema_name: str, output: dict, ms: float) -> None:
        try:
            text = json.dumps(output, ensure_ascii=False)
            with self._lock:   # one statement, one implicit transaction: other processes see all of it or none
                self._conn().execute("insert or replace into responses values(?,?,?,?,?,?)",
                                     (k, model, schema_name, text, ms, now_iso()))
        except (sqlite3.Error, OSError, TypeError, ValueError):
            log.exception("llm cache: write failed; the answer is used but not stored")

    def count(self) -> int:
        with self._lock:
            return self._conn().execute("select count(*) from responses").fetchone()[0]

    def close(self) -> None:
        with self._lock:
            if self._db is not None:
                self._db.close()
                self._db = None


_caches: dict[Path, ResponseCache] = {}
_caches_lock = threading.Lock()


def for_path(path: Path | str) -> ResponseCache:
    p = Path(path)
    with _caches_lock:
        if p not in _caches:
            _caches[p] = ResponseCache(p)
        return _caches[p]


def stats_template() -> dict[str, Any]:
    return {"hits": 0, "misses": 0, "stored": 0}
