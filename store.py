"""Where Hire Standards keeps its data.

On the Mac: a SQLite file (data/tracker.db), with CVs and resume PDFs as files next to it.
Online (DATABASE_URL set, e.g. a free Neon Postgres database): everything, files included, lives in that
database, so nothing is lost when the server restarts or sleeps.

The rest of the app writes SQLite-style SQL (`?` placeholders); for Postgres it's translated here.
"""
import os
import queue
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
POSTGRES = DATABASE_URL.startswith(("postgres://", "postgresql://"))

if POSTGRES:
    import psycopg

DATA = Path(os.environ.get("DATA_DIR") or Path(__file__).resolve().parent / "data")
DB_PATH = DATA / "tracker.db"


def json_field(column, key):
    """SQL for one top-level field of a JSON text column."""
    return f"({column}::json->>'{key}')" if POSTGRES else f"json_extract({column}, '$.{key}')"


# ---------- connections ----------

class Row(tuple):
    """A result row usable both as row["name"] and row[0], like sqlite3.Row."""

    def __new__(cls, values, names):
        row = super().__new__(cls, values)
        row._names = names
        return row

    def __getitem__(self, key):
        if isinstance(key, str):
            return super().__getitem__(self._names.index(key))
        return super().__getitem__(key)

    def keys(self):
        return list(self._names)


def _row_factory(cursor):
    names = [c.name for c in cursor.description or []]
    return lambda values: Row(values, names)


class Conn:
    """One database connection. `with conn:` commits (or rolls back on an error); close() hands it back."""

    def __init__(self, raw, pool=None):
        self.raw, self.pool, self.closed = raw, pool, False

    def execute(self, sql, params=()):
        if POSTGRES:
            sql = sql.replace("%", "%%").replace("?", "%s")
        return self.raw.execute(sql, params)

    def __enter__(self):
        return self

    def __exit__(self, kind, *_):
        if kind is None:
            self.raw.commit()
        else:
            self.raw.rollback()

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self.pool:
            self.pool.give_back(self.raw)
        else:
            self.raw.close()


class Pool:
    """Reuses Postgres connections: opening one to the database over the internet takes a moment."""

    def __init__(self, url, keep=5):
        self.url, self.idle = url, queue.LifoQueue(keep)

    def take(self):
        while True:
            try:
                raw, since = self.idle.get_nowait()
            except queue.Empty:
                return psycopg.connect(self.url, row_factory=_row_factory, connect_timeout=15)
            if raw.closed or raw.broken:
                continue
            if time.time() - since > 30:  # the database may have gone to sleep and dropped it
                try:
                    raw.execute("SELECT 1")
                    raw.rollback()
                except Exception:
                    raw.close()
                    continue
            return raw

    def give_back(self, raw):
        try:
            if raw.closed or raw.broken:
                return
            raw.rollback()  # never hand on a half-finished transaction
            self.idle.put_nowait((raw, time.time()))
        except queue.Full:
            raw.close()
        except Exception:
            raw.close()


POOL = Pool(DATABASE_URL) if POSTGRES else None


def connect():
    if POSTGRES:
        return Conn(POOL.take(), POOL)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return Conn(conn)


@contextmanager
def session():
    """A connection that commits at the end and is always closed."""
    conn = connect()
    try:
        with conn:
            yield conn
    finally:
        conn.close()


# ---------- files (CVs and compiled resume PDFs) ----------
# Names look like "cvs/<id>.pdf" or "resume-pdfs/<id>.pdf".

def put_file(conn, name, data):
    if POSTGRES:
        conn.execute("INSERT INTO files (name, data) VALUES (?, ?) ON CONFLICT (name) DO UPDATE SET data = excluded.data",
                     (name, data))
    else:
        path = DATA / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def get_file(conn, name):
    """The file's bytes, or None if it isn't there."""
    if POSTGRES:
        row = conn.execute("SELECT data FROM files WHERE name = ?", (name,)).fetchone()
        return bytes(row["data"]) if row else None
    path = DATA / name
    return path.read_bytes() if path.exists() else None


def delete_file(conn, name):
    if POSTGRES:
        conn.execute("DELETE FROM files WHERE name = ?", (name,))
    else:
        (DATA / name).unlink(missing_ok=True)


# ---------- tables ----------

# Online the database starts empty, so it gets the whole current layout at once. (The Mac's SQLite file is
# brought up to date step by step in server.init_db, because it may have been made by an older version.)
POSTGRES_SCHEMA = """
CREATE TABLE IF NOT EXISTS apps (id TEXT PRIMARY KEY, data TEXT NOT NULL, user_id TEXT);
CREATE TABLE IF NOT EXISTS cvs (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, type TEXT, size BIGINT, added_at BIGINT, file TEXT NOT NULL, user_id TEXT);
CREATE TABLE IF NOT EXISTS resumes (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, app_id TEXT, engine TEXT NOT NULL DEFAULT 'pdflatex',
  source TEXT NOT NULL DEFAULT '', updated_at BIGINT, compiled_at BIGINT, requirements TEXT, job_title TEXT,
  job_url TEXT, job_company TEXT, user_id TEXT);
CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY, source TEXT NOT NULL, data TEXT NOT NULL, first_seen BIGINT, last_seen BIGINT,
  details TEXT, user_id TEXT);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS hearts (user_id TEXT, job_id TEXT NOT NULL, added_at BIGINT, PRIMARY KEY (user_id, job_id));
CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE, name TEXT NOT NULL DEFAULT '', password TEXT NOT NULL,
  created_at BIGINT, is_admin INTEGER NOT NULL DEFAULT 0, last_seen BIGINT);
CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, user_id TEXT NOT NULL, expires_at BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS companies (
  ats TEXT NOT NULL, slug TEXT NOT NULL, company TEXT NOT NULL, origin TEXT, added_at BIGINT, url TEXT,
  PRIMARY KEY (ats, slug));
ALTER TABLE companies ADD COLUMN IF NOT EXISTS url TEXT;
CREATE TABLE IF NOT EXISTS hidden_jobs (user_id TEXT NOT NULL, job_id TEXT NOT NULL, job_key TEXT, hidden_at BIGINT, PRIMARY KEY (user_id, job_id));
CREATE TABLE IF NOT EXISTS company_checks (name TEXT PRIMARY KEY, checked_at BIGINT, found TEXT);
CREATE TABLE IF NOT EXISTS password_resets (token TEXT PRIMARY KEY, user_id TEXT NOT NULL, expires_at BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS activity (
  id BIGSERIAL PRIMARY KEY, user_id TEXT NOT NULL, at BIGINT NOT NULL, action TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS files (name TEXT PRIMARY KEY, data BYTEA NOT NULL);
CREATE INDEX IF NOT EXISTS apps_user ON apps (user_id);
CREATE INDEX IF NOT EXISTS cvs_user ON cvs (user_id);
CREATE INDEX IF NOT EXISTS resumes_user ON resumes (user_id);
CREATE INDEX IF NOT EXISTS jobs_user ON jobs (user_id);
CREATE INDEX IF NOT EXISTS activity_user ON activity (user_id, id);
"""


def init_postgres():
    with session() as conn:
        for statement in filter(str.strip, POSTGRES_SCHEMA.split(";")):
            conn.execute(statement)
