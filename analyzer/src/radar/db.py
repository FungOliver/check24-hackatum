"""Facts store. One SQLite file per repository, with the tables from the plan's data model.

Raw facts are stored per file version (content hash) and per snapshot; everything a view shows (units, unit
graph, scores) is derived and can be recomputed from them. SQLite keeps the prototype dependency-free; the
schema uses only portable types so it can move to Postgres unchanged.
"""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS repo (key TEXT PRIMARY KEY, value TEXT);

-- one analysed commit
CREATE TABLE IF NOT EXISTS snapshot (
  id INTEGER PRIMARY KEY, sha TEXT UNIQUE NOT NULL, date INTEGER NOT NULL, tier TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued', author TEXT, message TEXT, files INTEGER, new_versions INTEGER,
  seconds REAL, error TEXT
);

-- a file's content at a hash, shared across snapshots; facts holds raw per-file facts as JSON
CREATE TABLE IF NOT EXISTS file_version (
  hash TEXT PRIMARY KEY, lang TEXT NOT NULL, kind TEXT NOT NULL, ncloc INTEGER NOT NULL,
  extractor INTEGER NOT NULL, facts TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS snapshot_file (
  snapshot INTEGER NOT NULL, path TEXT NOT NULL, hash TEXT NOT NULL, PRIMARY KEY (snapshot, path)
);

CREATE TABLE IF NOT EXISTS file_metric (
  hash TEXT NOT NULL, metric TEXT NOT NULL, value REAL NOT NULL, PRIMARY KEY (hash, metric)
);

CREATE TABLE IF NOT EXISTS file_edge (
  snapshot INTEGER NOT NULL, src TEXT NOT NULL, dst TEXT NOT NULL, type TEXT NOT NULL,
  weight REAL NOT NULL, confidence REAL NOT NULL, detail TEXT
);
CREATE INDEX IF NOT EXISTS file_edge_snap ON file_edge (snapshot);

-- structural problems; view/partition are NULL for file-level findings (shared by all views)
CREATE TABLE IF NOT EXISTS finding (
  id INTEGER PRIMARY KEY, snapshot INTEGER NOT NULL, view TEXT, scope TEXT, partition INTEGER,
  category TEXT NOT NULL, kind TEXT NOT NULL, severity REAL NOT NULL, files TEXT NOT NULL, units TEXT,
  analyser TEXT NOT NULL, detail TEXT
);
CREATE INDEX IF NOT EXISTS finding_snap ON finding (snapshot, view, scope);

CREATE TABLE IF NOT EXISTS view_def (
  name TEXT PRIMARY KEY, config TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1, updated INTEGER,
  author TEXT, reason TEXT
);
CREATE TABLE IF NOT EXISTS view_def_history (
  name TEXT NOT NULL, version INTEGER NOT NULL, config TEXT NOT NULL, created INTEGER, author TEXT, reason TEXT
);

-- a versioned split for one view scope
CREATE TABLE IF NOT EXISTS partition (
  id INTEGER PRIMARY KEY, view TEXT NOT NULL, scope TEXT NOT NULL, version INTEGER NOT NULL,
  source TEXT NOT NULL, input_hash TEXT NOT NULL, snapshot INTEGER, created INTEGER, style TEXT,
  confidence REAL, validation TEXT, active INTEGER NOT NULL DEFAULT 1, author TEXT, reason TEXT
);

CREATE TABLE IF NOT EXISTS unit (
  partition INTEGER NOT NULL, uid TEXT NOT NULL, name TEXT NOT NULL, purpose TEXT, kind TEXT,
  layer INTEGER, globs TEXT NOT NULL, PRIMARY KEY (partition, uid)
);

CREATE TABLE IF NOT EXISTS unit_lineage (
  old_partition INTEGER NOT NULL, old_uid TEXT, new_partition INTEGER NOT NULL, new_uid TEXT,
  overlap REAL NOT NULL, relation TEXT NOT NULL
);

-- human edits to a split; applied on top of every (re)partition and passed to the LLM as constraints
CREATE TABLE IF NOT EXISTS override (
  id INTEGER PRIMARY KEY, view TEXT NOT NULL, scope TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL,
  author TEXT NOT NULL, reason TEXT NOT NULL, created INTEGER, reverted INTEGER
);

CREATE TABLE IF NOT EXISTS unit_score (
  snapshot INTEGER NOT NULL, view TEXT NOT NULL, scope TEXT NOT NULL, mode TEXT NOT NULL, partition INTEGER,
  uid TEXT NOT NULL, absolute REAL, relative REAL, rank_abs INTEGER, rank_rel INTEGER, kloc REAL,
  categories TEXT, test TEXT, generated TEXT, langs TEXT,
  PRIMARY KEY (snapshot, view, scope, mode, uid)
);

-- git mining (C8): one row per non-merge commit and per changed path, with a rename-stable file id
CREATE TABLE IF NOT EXISTS git_commit (
  sha TEXT PRIMARY KEY, date INTEGER NOT NULL, author TEXT, message TEXT, nfiles INTEGER, noise INTEGER
);
CREATE TABLE IF NOT EXISTS git_change (sha TEXT NOT NULL, date INTEGER NOT NULL, path TEXT NOT NULL, fid INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS git_change_date ON git_change (date);

CREATE TABLE IF NOT EXISTS job (
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL, payload TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'queued',
  priority INTEGER NOT NULL DEFAULT 0, created INTEGER, started INTEGER, finished INTEGER, error TEXT
);

CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY, ts INTEGER NOT NULL, author TEXT, reason TEXT, action TEXT NOT NULL, payload TEXT
);
"""


# columns added after the first schema; applied to existing databases on connect
MIGRATIONS = [
    ("partition", "label", "TEXT"),  # what the units of this level are, e.g. "Services", "Feature modules", "Layers"
    ("unit", "deeper", "INTEGER"),  # split this unit further? (LLM judgement; NULL = not judged)
    ("unit", "deeper_reason", "TEXT"),
]


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=60, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    con.executescript(SCHEMA)
    for table, column, typ in MIGRATIONS:
        cols = {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
        if column not in cols:
            con.execute(f"ALTER TABLE {table} ADD COLUMN {column} {typ}")
    con.commit()
    return con


def now() -> int:
    return int(time.time())


def dumps(o) -> str:
    return json.dumps(o, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def audit(con: sqlite3.Connection, action: str, payload, author: str | None = None, reason: str | None = None) -> None:
    con.execute(
        "INSERT INTO audit (ts, author, reason, action, payload) VALUES (?,?,?,?,?)",
        (now(), author, reason, action, dumps(payload)),
    )


def get_meta(con: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = con.execute("SELECT value FROM repo WHERE key=?", (key,)).fetchone()
    return row[0] if row else default


def set_meta(con: sqlite3.Connection, key: str, value: str) -> None:
    con.execute("INSERT OR REPLACE INTO repo (key, value) VALUES (?,?)", (key, value))
