"""Local SQLite storage. Everything lives in ./data on the candidate's own laptop."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _default_data_dir() -> Path:
    # Data lives outside the app folder, so a new version can be unzipped anywhere and keeps everything.
    legacy = ROOT / "data"
    if (legacy / "jobpilot.db").exists():
        return legacy
    return Path.home() / "JobPilot Data"


DATA_DIR = Path(os.environ.get("JOBPILOT_DATA") or _default_data_dir())
FILES_DIR = DATA_DIR / "files"
DB_PATH = DATA_DIR / "jobpilot.db"

DATA_DIR.mkdir(parents=True, exist_ok=True)
FILES_DIR.mkdir(parents=True, exist_ok=True)

_lock = threading.RLock()
_conn: sqlite3.Connection | None = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY,
  value TEXT
);
CREATE TABLE IF NOT EXISTS companies (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  ats TEXT NOT NULL,
  token TEXT NOT NULL,
  extra TEXT,
  enabled INTEGER DEFAULT 1,
  last_scraped TEXT,
  last_status TEXT,
  UNIQUE(ats, token)
);
CREATE TABLE IF NOT EXISTS jobs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  source TEXT NOT NULL,
  ext_id TEXT NOT NULL,
  company TEXT,
  title TEXT,
  location TEXT,
  remote INTEGER DEFAULT 0,
  url TEXT,
  apply_url TEXT,
  description TEXT,
  salary TEXT,
  posted_at TEXT,
  found_at TEXT,
  score INTEGER DEFAULT 0,
  score_detail TEXT,
  sponsorship TEXT,
  matched_role TEXT,
  status TEXT DEFAULT 'new',
  UNIQUE(source, ext_id)
);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
CREATE TABLE IF NOT EXISTS applications (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_id INTEGER UNIQUE REFERENCES jobs(id),
  stage TEXT DEFAULT 'ready',
  resume_json TEXT,
  resume_pdf TEXT,
  resume_docx TEXT,
  cover_letter TEXT,
  cover_pdf TEXT,
  keywords TEXT,
  created_at TEXT,
  applied_at TEXT,
  failed_at TEXT,
  failed_reason TEXT,
  last_update TEXT,
  follow_up_at TEXT,
  notes TEXT,
  contact TEXT
);
CREATE INDEX IF NOT EXISTS idx_apps_stage ON applications(stage);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  app_id INTEGER,
  ts TEXT,
  kind TEXT,
  detail TEXT
);
CREATE TABLE IF NOT EXISTS emails (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  msg_id TEXT UNIQUE,
  ts TEXT,
  sender TEXT,
  subject TEXT,
  snippet TEXT,
  category TEXT,
  app_id INTEGER
);
CREATE TABLE IF NOT EXISTS activity (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT,
  level TEXT,
  msg TEXT
);
"""


def now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def conn() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        _conn.execute("PRAGMA journal_mode=WAL")
        _conn.executescript(SCHEMA)
        _conn.commit()
    return _conn


def q(sql: str, args: tuple | list = ()) -> list[dict]:
    with _lock:
        cur = conn().execute(sql, args)
        return [dict(r) for r in cur.fetchall()]


def one(sql: str, args: tuple | list = ()) -> dict | None:
    rows = q(sql, args)
    return rows[0] if rows else None


def ex(sql: str, args: tuple | list = ()) -> int:
    with _lock:
        cur = conn().execute(sql, args)
        conn().commit()
        return cur.lastrowid


def get(key: str, default=None):
    row = one("SELECT value FROM settings WHERE key=?", (key,))
    if not row or row["value"] is None:
        return default
    try:
        return json.loads(row["value"])
    except json.JSONDecodeError:
        return default


def put(key: str, value) -> None:
    ex(
        "INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, json.dumps(value)),
    )


def log(msg: str, level: str = "info") -> None:
    ex("INSERT INTO activity(ts,level,msg) VALUES(?,?,?)", (now(), level, msg))
    print(f"[{level}] {msg}", flush=True)


def event(app_id: int, kind: str, detail: str = "") -> None:
    ex("INSERT INTO events(app_id,ts,kind,detail) VALUES(?,?,?,?)", (app_id, now(), kind, detail))


# ---- secrets: OS keychain (Windows Credential Manager / macOS Keychain) with local fallback ----
_SERVICE = "jobpilot-local"


def set_secret(name: str, value: str) -> None:
    try:
        import keyring

        if value:
            keyring.set_password(_SERVICE, name, value)
        else:
            try:
                keyring.delete_password(_SERVICE, name)
            except Exception:
                pass
        put(f"secret_in_keyring:{name}", bool(value))
        return
    except Exception:
        put(f"secret:{name}", value)


def get_secret(name: str) -> str:
    if get(f"secret_in_keyring:{name}"):
        try:
            import keyring

            return keyring.get_password(_SERVICE, name) or ""
        except Exception:
            return ""
    return get(f"secret:{name}", "") or ""
