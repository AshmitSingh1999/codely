"""SQLite access: the schema, connections and small query helpers. One file, standard library only."""

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CONTENT = ROOT / "content"

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS patterns(
  id TEXT PRIMARY KEY, topic TEXT NOT NULL, name TEXT NOT NULL,
  spot TEXT, action TEXT, cost TEXT, tier TEXT NOT NULL DEFAULT 'C', seq INTEGER NOT NULL,
  in_sheet INTEGER NOT NULL DEFAULT 1, UNIQUE(topic, name));
CREATE TABLE IF NOT EXISTS questions(
  id TEXT PRIMARY KEY, lc TEXT, title TEXT NOT NULL, url TEXT NOT NULL,
  topic TEXT NOT NULL, pattern_id TEXT NOT NULL REFERENCES patterns(id),
  difficulty TEXT NOT NULL, section TEXT NOT NULL, note TEXT, premium INTEGER NOT NULL DEFAULT 0,
  row INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS picks(
  pattern_id TEXT NOT NULL, question_id TEXT NOT NULL, role TEXT NOT NULL, pos INTEGER NOT NULL,
  PRIMARY KEY(pattern_id, question_id));
CREATE TABLE IF NOT EXISTS queue(
  id INTEGER PRIMARY KEY, track TEXT NOT NULL, kind TEXT NOT NULL, ref TEXT NOT NULL, title TEXT NOT NULL,
  minutes INTEGER NOT NULL, priority INTEGER NOT NULL, seq INTEGER NOT NULL, not_before TEXT,
  status TEXT NOT NULL DEFAULT 'todo', done_on TEXT, UNIQUE(kind, ref));
CREATE TABLE IF NOT EXISTS day(date TEXT PRIMARY KEY, hours REAL NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS day_items(
  id INTEGER PRIMARY KEY, date TEXT NOT NULL, pos INTEGER NOT NULL, track TEXT NOT NULL, kind TEXT NOT NULL,
  ref TEXT NOT NULL, title TEXT NOT NULL, minutes INTEGER NOT NULL, queue_id INTEGER,
  done INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS attempts(
  id INTEGER PRIMARY KEY, question_id TEXT NOT NULL, date TEXT NOT NULL, minutes REAL NOT NULL,
  outcome TEXT NOT NULL CHECK(outcome IN ('cold','hint','failed')), hint_level INTEGER NOT NULL DEFAULT 0,
  mistake TEXT, trigger_note TEXT, note TEXT, is_review INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS reviews(
  question_id TEXT PRIMARY KEY, interval INTEGER NOT NULL, due TEXT NOT NULL, streak INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS notes(kind TEXT NOT NULL, ref TEXT NOT NULL, body TEXT NOT NULL, updated TEXT NOT NULL,
  PRIMARY KEY(kind, ref));
CREATE TABLE IF NOT EXISTS canvases(id TEXT PRIMARY KEY, data TEXT NOT NULL, updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS jobs(
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL, param TEXT, status TEXT NOT NULL, created TEXT NOT NULL,
  finished TEXT, result TEXT, error TEXT);
-- No longer used; kept so that older databases keep their history.
CREATE TABLE IF NOT EXISTS mocks(
  id INTEGER PRIMARY KEY, date TEXT NOT NULL, q1 TEXT NOT NULL, q2 TEXT NOT NULL, design TEXT NOT NULL,
  answers TEXT NOT NULL DEFAULT '{}', scores TEXT NOT NULL DEFAULT '{}', job_id INTEGER, finished INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS drafts(question_id TEXT NOT NULL, language TEXT NOT NULL, code TEXT NOT NULL, updated TEXT NOT NULL,
  PRIMARY KEY(question_id, language));
CREATE TABLE IF NOT EXISTS mytests(id INTEGER PRIMARY KEY, question_id TEXT NOT NULL, args TEXT NOT NULL, want TEXT NOT NULL);
"""


def db_path() -> Path:
    return Path(os.environ.get("PREP_DB", ROOT / "data" / "prep.db"))


def connect(path=None) -> sqlite3.Connection:
    p = Path(path or db_path())
    p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(p, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con


@contextmanager
def session():
    con = connect()
    try:
        with con:
            yield con
    finally:
        con.close()


def rows(con, sql, *args):
    return [dict(r) for r in con.execute(sql, args)]


def one(con, sql, *args):
    r = con.execute(sql, args).fetchone()
    return dict(r) if r else None


def get_setting(con, key, default=None):
    r = one(con, "SELECT value FROM settings WHERE key=?", key)
    return r["value"] if r else default


def set_setting(con, key, value):
    con.execute(
        "INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value))
    )
