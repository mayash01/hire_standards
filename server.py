#!/usr/bin/env python3
"""Local server for Hire Standards.

Serves the app on http://localhost:8000 and keeps everything in ./data:
  data/tracker.db      applications, CV metadata, LaTeX resume sources
  data/cvs/            the CV files you've sent
  data/resume-pdfs/    the latest compiled PDF of each resume

Open to this computer, and to your phone on the same Wi-Fi with the private phone link
(see the Phone button in the app); any other device is turned away. Each person signs in with their own account
and only ever sees their own applications, CVs, resumes and saved jobs (the job board itself is shared). Uses nothing but the Python standard library,
plus your TeX installation (pdflatex / xelatex / lualatex) for compiling resumes.

Online (HOSTED=1, see Dockerfile): there's no Mac or Wi-Fi to check, so accounts are the only lock. Data lives in
the Postgres database at DATABASE_URL (see store.py), and if INVITE_CODE is set, signing up needs it.
"""
import hashlib
import io
import hmac
import ipaddress
import json
import os
import secrets
import socket
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

import ats
import jobs
import mail
import store
from store import connect, json_field, session

ROOT = Path(__file__).resolve().parent
HOSTED = os.environ.get("HOSTED") == "1"
INVITE_CODE = os.environ.get("INVITE_CODE", "").strip()
PORT = int(os.environ.get("PORT", 8000))
# The app's own address, for links in emails. Render sets RENDER_EXTERNAL_URL by itself.
APP_URL = (os.environ.get("APP_URL") or os.environ.get("RENDER_EXTERNAL_URL") or f"http://localhost:{PORT}").rstrip("/")

STATIC = {"index.html", "login.html", "admin.html", "reset.html", "styles.css", "api.js", "db.js", "app.js", "resumes.js", "jobs.js", "icon.png"}
ENGINES = {"pdflatex", "xelatex", "lualatex"}
TEX_DIRS = ["/Library/TeX/texbin", "/usr/local/texlive/bin", "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin"]
MAX_UPLOAD = 25 * 1024 * 1024
ID_RE = re.compile(r"[A-Za-z0-9_-]{1,100}")
EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
SESSION_COOKIE = "hs_session"
SESSION_DAYS = 30
MIN_PASSWORD = 8
LOGIN_TRIES, LOGIN_WINDOW = 5, 15 * 60  # failed logins allowed per email, per window (seconds)
RESET_MINUTES = 60  # how long a password reset link works
RESET_TRIES, RESET_WINDOW = 3, 60 * 60  # reset emails per address, per window (seconds)
REPEAT_WINDOW = 10 * 60 * 1000  # the same action again within this time (ms) isn't logged again (e.g. autosaves)


# ---------- storage ----------

def init_db():
    if store.POSTGRES:
        store.init_postgres()
    else:
        init_sqlite()
    with session() as conn:
        # The secret in the phone link. Other devices need it (as a cookie) to open the app.
        conn.execute("INSERT INTO meta (key, value) VALUES ('phone_key', ?) ON CONFLICT DO NOTHING", (secrets.token_urlsafe(18),))
        # The admin (whoever made the first account) sees everyone's accounts and activity in /admin.
        if not conn.execute("SELECT 1 FROM users WHERE is_admin = 1").fetchone():
            conn.execute("UPDATE users SET is_admin = 1 WHERE id = (SELECT id FROM users ORDER BY created_at LIMIT 1)")


def init_sqlite():
    store.DATA.mkdir(parents=True, exist_ok=True)
    with session() as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.raw.executescript(
            """
            CREATE TABLE IF NOT EXISTS apps (id TEXT PRIMARY KEY, data TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS cvs (
              id TEXT PRIMARY KEY, name TEXT NOT NULL, type TEXT, size INTEGER,
              added_at INTEGER, file TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS resumes (
              id TEXT PRIMARY KEY, name TEXT NOT NULL, app_id TEXT, engine TEXT NOT NULL DEFAULT 'pdflatex',
              source TEXT NOT NULL DEFAULT '', updated_at INTEGER, compiled_at INTEGER);
            CREATE TABLE IF NOT EXISTS jobs (
              id TEXT PRIMARY KEY, source TEXT NOT NULL, data TEXT NOT NULL, first_seen INTEGER, last_seen INTEGER);
            CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE IF NOT EXISTS hearts (user_id TEXT, job_id TEXT NOT NULL, added_at INTEGER, PRIMARY KEY (user_id, job_id));
            CREATE TABLE IF NOT EXISTS users (
              id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE COLLATE NOCASE, name TEXT NOT NULL DEFAULT '',
              password TEXT NOT NULL, created_at INTEGER);
            CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, user_id TEXT NOT NULL, expires_at INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS companies (
              ats TEXT NOT NULL, slug TEXT NOT NULL, company TEXT NOT NULL, origin TEXT, added_at INTEGER, PRIMARY KEY (ats, slug));
            CREATE TABLE IF NOT EXISTS hidden_jobs (user_id TEXT NOT NULL, job_id TEXT NOT NULL, job_key TEXT, hidden_at INTEGER, PRIMARY KEY (user_id, job_id));
            CREATE TABLE IF NOT EXISTS company_checks (name TEXT PRIMARY KEY, checked_at INTEGER, found TEXT);
            CREATE TABLE IF NOT EXISTS password_resets (token TEXT PRIMARY KEY, user_id TEXT NOT NULL, expires_at INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS activity (
              id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, at INTEGER NOT NULL, action TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS activity_user ON activity (user_id, id);
            """
        )
        # Columns added after the first version; add them to existing data files.
        for table, column in (("jobs", "details TEXT"), ("resumes", "requirements TEXT"), ("resumes", "job_title TEXT"),
                              ("resumes", "job_url TEXT"), ("resumes", "job_company TEXT")):
            existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
            if column.split()[0] not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column}")
        # Accounts: every row belongs to a user. Rows from before accounts existed have no owner (NULL)
        # until the first account is created, which takes them over (see claim_unowned).
        for table in ("apps", "cvs", "resumes", "jobs"):
            if "user_id" not in {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN user_id TEXT")
            conn.execute(f"CREATE INDEX IF NOT EXISTS {table}_user ON {table} (user_id)")
        if "user_id" not in {r["name"] for r in conn.execute("PRAGMA table_info(hearts)")}:
            conn.execute("ALTER TABLE hearts RENAME TO hearts_old")
            conn.execute("CREATE TABLE hearts (user_id TEXT, job_id TEXT NOT NULL, added_at INTEGER, PRIMARY KEY (user_id, job_id))")
            conn.execute("INSERT INTO hearts (job_id, added_at) SELECT job_id, added_at FROM hearts_old")
            conn.execute("DROP TABLE hearts_old")
        if "url" not in {r["name"] for r in conn.execute("PRAGMA table_info(companies)")}:
            conn.execute("ALTER TABLE companies ADD COLUMN url TEXT")
        for column in ("is_admin INTEGER NOT NULL DEFAULT 0", "last_seen INTEGER"):
            if column.split()[0] not in {r["name"] for r in conn.execute("PRAGMA table_info(users)")}:
                conn.execute(f"ALTER TABLE users ADD COLUMN {column}")


def phone_key():
    with session() as conn:
        return conn.execute("SELECT value FROM meta WHERE key = 'phone_key'").fetchone()[0]


# ---------- accounts ----------

def hash_password(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"{salt.hex()}${digest.hex()}"


def check_password(password, stored):
    salt = bytes.fromhex(stored.split("$")[0])
    return hmac.compare_digest(hash_password(password, salt), stored)


DUMMY_HASH = hash_password(secrets.token_hex(8))  # checked against for unknown emails, so they take as long as real ones


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()  # only the hash is stored, so a copied database can't sign anyone in


def new_session(conn, user_id):
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    conn.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
    conn.execute("INSERT INTO sessions (token, user_id, expires_at) VALUES (?, ?, ?)",
                 (token_hash(token), user_id, now + SESSION_DAYS * 86400))
    return token


def claim_unowned(conn, user_id):
    """Data from before accounts existed goes to the first account."""
    for table in ("apps", "cvs", "resumes", "hearts"):
        conn.execute(f"UPDATE {table} SET user_id = ? WHERE user_id IS NULL", (user_id,))
    conn.execute("UPDATE jobs SET user_id = ? WHERE source = 'saved' AND user_id IS NULL", (user_id,))


def user_json(row):
    return {"id": row["id"], "name": row["name"], "email": row["email"], "isAdmin": bool(row["is_admin"])}


def log_activity(conn, user_id, action):
    """What someone did, for the admin page. Only the kind of action, never what they wrote or uploaded."""
    last = conn.execute("SELECT action, at FROM activity WHERE user_id = ? ORDER BY id DESC LIMIT 1", (user_id,)).fetchone()
    if last and last["action"] == action and now_ms() - last["at"] < REPEAT_WINDOW:
        return
    conn.execute("INSERT INTO activity (user_id, at, action) VALUES (?, ?, ?)", (user_id, now_ms(), action))


def admin_overview(conn):
    counts = {}
    for key, sql in (("apps", "SELECT user_id, COUNT(*) FROM apps GROUP BY user_id"),
                     ("resumes", "SELECT user_id, COUNT(*) FROM resumes GROUP BY user_id"),
                     ("cvs", "SELECT user_id, COUNT(*) FROM cvs GROUP BY user_id"),
                     ("savedJobs", "SELECT user_id, COUNT(*) FROM jobs WHERE source = 'saved' GROUP BY user_id"),
                     ("hearts", "SELECT user_id, COUNT(*) FROM hearts GROUP BY user_id")):
        for uid, n in conn.execute(sql):
            counts.setdefault(uid, {})[key] = n
    users = [{**user_json(r), "createdAt": r["created_at"], "lastSeen": r["last_seen"],
              "counts": {k: counts.get(r["id"], {}).get(k, 0) for k in ("apps", "resumes", "cvs", "savedJobs", "hearts")}}
             for r in conn.execute("SELECT * FROM users ORDER BY created_at DESC")]
    activity = [dict(r) for r in conn.execute(
        'SELECT id, user_id AS "userId", at, action FROM activity ORDER BY id DESC LIMIT 300')]
    return {"users": users, "activity": activity}


def lan_ip():
    """This Mac's address on the local network (nothing is sent; this just asks which interface would be used)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.168.0.1", 9))
            return s.getsockname()[0]
        except OSError:
            return None


def now_ms():
    return int(time.time() * 1000)


def cv_meta(row):
    return {"id": row["id"], "name": row["name"], "type": row["type"], "size": row["size"], "addedAt": row["added_at"]}


def resume_meta(row):
    return {
        "id": row["id"], "name": row["name"], "appId": row["app_id"], "engine": row["engine"],
        "updatedAt": row["updated_at"], "compiledAt": row["compiled_at"],
        "jobUrl": row["job_url"] or "", "jobCompany": row["job_company"] or "", "jobTitle": row["job_title"] or "",
    }


def save_cv(conn, uid, name, ctype, data):
    """Store a CV file, reusing an identical one (same name and size) if it's already there."""
    dupe = conn.execute("SELECT * FROM cvs WHERE name = ? AND size = ? AND user_id = ?", (name, len(data), uid)).fetchone()
    if dupe and store.get_file(conn, "cvs/" + dupe["file"]) is not None:
        return cv_meta(dupe)
    cv_id = uuid.uuid4().hex
    filename = cv_id + Path(name).suffix.lower()[:10]
    store.put_file(conn, "cvs/" + filename, data)
    conn.execute(
        "INSERT INTO cvs (id, name, type, size, added_at, file, user_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (cv_id, name, ctype, len(data), now_ms(), filename, uid),
    )
    return cv_meta(conn.execute("SELECT * FROM cvs WHERE id = ?", (cv_id,)).fetchone())


def delete_cv_if_unused(conn, uid, cv_id):
    if not cv_id:
        return
    if conn.execute(f"SELECT 1 FROM apps WHERE {json_field('data', 'cvId')} = ? AND user_id = ?", (cv_id, uid)).fetchone():
        return
    row = conn.execute("SELECT file FROM cvs WHERE id = ? AND user_id = ?", (cv_id, uid)).fetchone()
    if row:
        store.delete_file(conn, "cvs/" + row["file"])
        conn.execute("DELETE FROM cvs WHERE id = ?", (cv_id,))


def safe_filename(name):
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "", name).strip()
    return name[:120] or "file"


# ---------- LaTeX ----------

def find_engine(engine):
    found = shutil.which(engine)
    if found:
        return found
    for d in TEX_DIRS:
        p = Path(d) / engine
        if p.exists():
            return str(p)
    return None


def parse_errors(log):
    errors, seen = [], set()
    lines = log.splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"^\./resume\.tex:(\d+): (.*)", line)
        if m:
            item = (int(m.group(1)), m.group(2).strip())
        elif line.startswith("! "):
            # Without a file:line prefix, look ahead for "l.<n>" to find the line.
            ln = next((int(x.group(1)) for x in (re.match(r"^l\.(\d+)", l) for l in lines[i + 1:i + 12]) if x), None)
            item = (ln, line[2:].strip())
        else:
            continue
        if item[1].startswith("==> Fatal error"):
            continue
        if item not in seen:
            seen.add(item)
            errors.append({"line": item[0], "message": item[1]})
        if len(errors) >= 12:
            break
    return errors


def compile_tex(source, engine):
    """Returns (pdf_bytes or None, errors, log)."""
    # lualatex's font loader can't work with paranoid file access (below), so online, where strangers' resumes
    # are compiled next to everyone's data, it's switched off.
    if HOSTED and engine == "lualatex":
        return None, [{"line": None, "message": "lualatex isn't available online. Switch the engine to pdflatex or xelatex."}], ""
    exe = find_engine(engine)
    if not exe:
        return None, [{"line": None, "message": f"{engine} isn't installed on this computer."}], ""
    with tempfile.TemporaryDirectory(prefix="cv-tracker-") as tmp:
        tmp = Path(tmp)
        (tmp / "resume.tex").write_text(source, encoding="utf-8")
        # Only what TeX needs (no server settings), and "paranoid" file access: a resume can't read or write
        # files outside its own temporary folder, e.g. someone else's data.
        env = {"PATH": str(Path(exe).parent) + os.pathsep + os.environ.get("PATH", ""), "HOME": str(tmp),
               "TEXMFOUTPUT": str(tmp), "openin_any": "a" if engine == "lualatex" else "p", "openout_any": "p",
               "LANG": "C.UTF-8"}
        cmd = [exe, "-interaction=nonstopmode", "-halt-on-error", "-file-line-error", "-no-shell-escape", "resume.tex"]
        try:
            proc = subprocess.run(cmd, cwd=tmp, env=env, capture_output=True, timeout=90)
        except subprocess.TimeoutExpired:
            return None, [{"line": None, "message": "Compiling took longer than 90 seconds and was stopped."}], ""
        log_file = tmp / "resume.log"
        log = log_file.read_text(errors="replace") if log_file.exists() else proc.stdout.decode(errors="replace")
        errors = parse_errors(log)
        pdf = tmp / "resume.pdf"
        if proc.returncode == 0 and pdf.exists():
            return pdf.read_bytes(), errors, log
        return None, errors or [{"line": None, "message": "Compiling failed. Open the log for details."}], log


JOB_BOARD = jobs.JobBoard(connect)
FAILED_LOGINS = {}  # email -> times of recent failed logins (kept in memory; a restart clears it)
RESET_REQUESTS = {}  # email -> times of recent reset emails (same)


# ---------- HTTP ----------

class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def log_message(self, fmt, *args):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        if HOSTED:
            self.send_header("Strict-Transport-Security", "max-age=31536000")
        super().end_headers()

    def do_GET(self):
        self.dispatch("GET")

    def do_POST(self):
        self.dispatch("POST")

    def do_PUT(self):
        self.dispatch("PUT")

    def do_DELETE(self):
        self.dispatch("DELETE")

    def is_local(self):
        return ipaddress.ip_address(self.client_address[0]).is_loopback

    # From this Mac: only requests addressed to localhost. From another device (your phone): only with
    # the phone key, given once in the link and then kept as a cookie.
    def allowed(self, url):
        if HOSTED:
            return True
        host = self.headers.get("Host", "")
        if self.is_local() and host in (f"localhost:{PORT}", f"127.0.0.1:{PORT}"):
            return True
        key = phone_key()
        cookie = re.search(r"(?:^|;\s*)hs_key=([\w-]+)", self.headers.get("Cookie", ""))
        if cookie and hmac.compare_digest(cookie.group(1), key):
            return True
        given = parse_qs(url.query).get("key", [""])[0]
        if url.path == "/" and given and hmac.compare_digest(given, key):
            self.send_response(303)
            self.send_header("Set-Cookie", f"hs_key={key}; Max-Age=31536000; Path=/; HttpOnly; SameSite=Lax")
            self.send_header("Location", "/")
            self.end_headers()
            return None  # already answered
        return False

    # Also only accept writes from the app itself
    # (a custom header can't be sent cross-site without a CORS preflight, which we never allow).
    def dispatch(self, method):
        url = urlparse(self.path)
        ok = self.allowed(url)
        if ok is None:
            return
        if not ok:
            body = ("<!doctype html><meta name=viewport content='width=device-width,initial-scale=1'>"
                    "<title>Hire Standards</title><body style='font:16px -apple-system,sans-serif;padding:32px;color:#2a1a2a;background:#fbf4f8'>"
                    "<h2>Hire Standards</h2><p>To open the app on this device, use the phone link: on your Mac, click "
                    "<b>Phone</b> at the top of the app and scan the code.</p>").encode()
            self.send_response(403)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            return self.wfile.write(body)
        if not url.path.startswith("/api/"):
            # The app page needs an account; the sign-in page is for when you're signed out.
            if url.path in ("/", "/login", "/admin"):
                with session() as conn:
                    user = self.current_user(conn)
                if (user is not None) == (url.path == "/login"):
                    return self.redirect("/login" if url.path != "/login" else "/")
                if url.path == "/admin" and not user["is_admin"]:
                    return self.redirect("/")
            name = {"/": "index.html", "/login": "login.html", "/admin": "admin.html", "/reset": "reset.html"}.get(
                url.path, url.path.lstrip("/"))
            if method != "GET" or name not in STATIC:
                return self.send_json({"error": "Not found"}, 404)
            self.path = "/" + name
            return super().do_GET()
        if method != "GET" and self.headers.get("X-Tracker") != "1":
            return self.send_json({"error": "Forbidden"}, 403)
        parts = url.path[len("/api/"):].strip("/").split("/")
        if any(not ID_RE.fullmatch(p) for p in parts[1:]):
            return self.send_json({"error": "Bad id"}, 400)
        if method == "GET" and parts == ["signup-info"]:  # also Render's health check, so no database needed
            return self.send_json({"inviteRequired": bool(INVITE_CODE), "resetByEmail": mail.ENABLED})
        conn = connect()
        # The answer is held back until the changes are saved, so the page's next request always sees them.
        out, self.wfile = self.wfile, io.BytesIO()
        try:
            with conn:  # commits on success, rolls back on error
                public = {("POST", "register"): self.register, ("POST", "login"): self.login,
                          ("POST", "forgot"): self.forgot, ("POST", "reset"): self.reset}
                if len(parts) == 1 and (method, parts[0]) in public:
                    public[(method, parts[0])](conn)
                else:
                    self.user = self.current_user(conn)
                    if not self.user:
                        raise ApiError(401, "Please sign in")
                    self.uid = self.user["id"]
                    if now_ms() - (self.user["last_seen"] or 0) > 60_000:
                        conn.execute("UPDATE users SET last_seen = ? WHERE id = ?", (now_ms(), self.uid))
                    self.route(conn, method, parts, parse_qs(url.query))
            out.write(self.wfile.getvalue())
        except ApiError as e:
            self.wfile = out
            self.send_json({"error": str(e)}, e.status)
        except Exception as e:  # keep the server alive, tell the page what happened
            self.wfile = out
            self.send_json({"error": f"Server error: {e}"}, 500)
        finally:
            self.wfile = out
            conn.close()

    # ----- accounts -----

    def current_user(self, conn):
        cookie = re.search(rf"(?:^|;\s*){SESSION_COOKIE}=([\w-]+)", self.headers.get("Cookie", ""))
        if not cookie:
            return None
        return conn.execute(
            "SELECT users.* FROM sessions JOIN users ON users.id = sessions.user_id WHERE token = ? AND expires_at > ?",
            (token_hash(cookie.group(1)), int(time.time())),
        ).fetchone()

    def session_cookie(self, token, max_age):
        secure = "; Secure" if HOSTED else ""  # online it's always https
        return f"{SESSION_COOKIE}={token}; Max-Age={max_age}; Path=/; HttpOnly; SameSite=Lax{secure}"

    def register(self, conn):
        body = self.read_json()
        name = (body.get("name") or "").strip()[:100]
        email = (body.get("email") or "").strip().lower()[:200]
        password = body.get("password") or ""
        if INVITE_CODE and not hmac.compare_digest((body.get("inviteCode") or "").strip().encode(), INVITE_CODE.encode()):
            raise ApiError(403, "That invite code isn't right. Ask whoever invited you for it.")
        if not name:
            raise ApiError(400, "Enter your name")
        if not EMAIL_RE.fullmatch(email):
            raise ApiError(400, "Enter a valid email address")
        if len(password) < MIN_PASSWORD:
            raise ApiError(400, f"Choose a password of at least {MIN_PASSWORD} characters")
        if conn.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
            raise ApiError(409, "There's already an account with this email. Sign in instead.")
        first = not conn.execute("SELECT 1 FROM users").fetchone()
        uid = uuid.uuid4().hex
        conn.execute("INSERT INTO users (id, email, name, password, created_at) VALUES (?, ?, ?, ?, ?)",
                     (uid, email, name, hash_password(password), now_ms()))
        if first:
            claim_unowned(conn, uid)
            conn.execute("UPDATE users SET is_admin = 1 WHERE id = ?", (uid,))
        log_activity(conn, uid, "Signed up")
        token = new_session(conn, uid)
        self.send_json({"ok": True}, headers={"Set-Cookie": self.session_cookie(token, SESSION_DAYS * 86400)})

    def login(self, conn):
        body = self.read_json()
        email = (body.get("email") or "").strip().lower()
        now = time.time()
        recent = [t for t in FAILED_LOGINS.get(email, []) if now - t < LOGIN_WINDOW]
        if len(recent) >= LOGIN_TRIES:
            raise ApiError(429, "Too many wrong passwords. Wait 15 minutes and try again.")
        row = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if not check_password(body.get("password") or "", row["password"] if row else DUMMY_HASH) or not row:
            FAILED_LOGINS[email] = recent + [now]
            if row:  # kept even though the request fails, so the admin can spot someone guessing passwords
                with session() as log_conn:
                    log_activity(log_conn, row["id"], "Wrong password")
            raise ApiError(401, "Wrong email or password")
        FAILED_LOGINS.pop(email, None)
        log_activity(conn, row["id"], "Signed in")
        token = new_session(conn, row["id"])
        self.send_json({"ok": True}, headers={"Set-Cookie": self.session_cookie(token, SESSION_DAYS * 86400)})

    def forgot(self, conn):
        """Emails a one-time link for choosing a new password. Answers the same whether or not the account
        exists, so the page can't be used to find out who has one."""
        if not mail.ENABLED:
            raise ApiError(503, "Resetting by email isn't set up. Ask whoever runs the app to reset your password.")
        email = (self.read_json().get("email") or "").strip().lower()
        if not EMAIL_RE.fullmatch(email):
            raise ApiError(400, "Enter a valid email address")
        now = time.time()
        recent = [t for t in RESET_REQUESTS.get(email, []) if now - t < RESET_WINDOW]
        row = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if row and len(recent) < RESET_TRIES:
            RESET_REQUESTS[email] = recent + [now]
            token = secrets.token_urlsafe(32)
            conn.execute("DELETE FROM password_resets WHERE expires_at < ?", (int(now),))
            conn.execute("INSERT INTO password_resets (token, user_id, expires_at) VALUES (?, ?, ?)",
                         (token_hash(token), row["id"], int(now) + RESET_MINUTES * 60))
            log_activity(conn, row["id"], "Asked for a password reset email")
            mail.send_later(row["email"], row["name"], *mail.reset_email(row["name"], f"{APP_URL}/reset?token={token}", RESET_MINUTES))
        self.send_json({"ok": True})

    def reset(self, conn):
        body = self.read_json()
        password = body.get("password") or ""
        row = conn.execute("SELECT user_id FROM password_resets WHERE token = ? AND expires_at > ?",
                           (token_hash(body.get("token") or ""), int(time.time()))).fetchone()
        if not row:
            raise ApiError(400, "This link has expired or was already used. Ask for a new one on the sign-in page.")
        if len(password) < MIN_PASSWORD:
            raise ApiError(400, f"Choose a password of at least {MIN_PASSWORD} characters")
        uid = row["user_id"]
        conn.execute("UPDATE users SET password = ? WHERE id = ?", (hash_password(password), uid))
        conn.execute("DELETE FROM password_resets WHERE user_id = ?", (uid,))  # this link and any other
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (uid,))  # signed out everywhere else
        email = conn.execute("SELECT email FROM users WHERE id = ?", (uid,)).fetchone()["email"]
        FAILED_LOGINS.pop(email, None)
        log_activity(conn, uid, "Reset their password by email")
        token = new_session(conn, uid)
        self.send_json({"ok": True}, headers={"Set-Cookie": self.session_cookie(token, SESSION_DAYS * 86400)})

    def logout(self, conn):
        cookie = re.search(rf"(?:^|;\s*){SESSION_COOKIE}=([\w-]+)", self.headers.get("Cookie", ""))
        conn.execute("DELETE FROM sessions WHERE token = ?", (token_hash(cookie.group(1)),))
        log_activity(conn, self.uid, "Signed out")
        self.send_json({"ok": True}, headers={"Set-Cookie": self.session_cookie("", 0)})

    def reset_password(self, conn, user_id):
        """For someone who forgot their password: a new one for the admin to pass on. Signs them out everywhere."""
        if not conn.execute("SELECT 1 FROM users WHERE id = ?", (user_id,)).fetchone():
            raise ApiError(404, "User not found")
        password = "-".join(secrets.token_hex(2) for _ in range(3))
        conn.execute("UPDATE users SET password = ? WHERE id = ?", (hash_password(password), user_id))
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM password_resets WHERE user_id = ?", (user_id,))
        log_activity(conn, user_id, "Password was reset by the admin")
        self.send_json({"password": password})

    def check_owner(self, conn, table, row_id):
        """An id that's taken by someone else's row looks like it doesn't exist, so it can't be overwritten."""
        row = conn.execute(f"SELECT user_id FROM {table} WHERE id = ?", (row_id,)).fetchone()
        if row and row["user_id"] != self.uid:
            raise ApiError(404, "Not found")

    def route(self, conn, method, parts, query):
        uid = self.uid
        match (method, parts):
            case ("GET", ["state"]):
                self.get_state(conn)
            case ("POST", ["logout"]):
                self.logout(conn)
            case ("GET", ["admin"]):
                if not self.user["is_admin"]:
                    raise ApiError(404, "Not found")
                self.send_json(admin_overview(conn))
            case ("POST", ["admin", "users", user_id, "password"]):
                if not self.user["is_admin"]:
                    raise ApiError(404, "Not found")
                self.reset_password(conn, user_id)
            case ("GET", ["phone"]):
                if HOSTED or not self.is_local():
                    raise ApiError(403, "The phone link is only shown on the Mac")
                ip = lan_ip()
                self.send_json({"url": f"http://{ip}:{PORT}/?key={phone_key()}" if ip else None})
            case ("PUT", ["jobs", job_id, "heart"]):
                conn.execute("INSERT INTO hearts (user_id, job_id, added_at) VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
                             (uid, job_id, now_ms()))
                log_activity(conn, uid, "Hearted a job")
                self.send_json({"ok": True})
            case ("DELETE", ["jobs", job_id, "heart"]):
                conn.execute("DELETE FROM hearts WHERE job_id = ? AND user_id = ?", (job_id, uid))
                self.send_json({"ok": True})
            case ("PUT", ["jobs", job_id, "hide"]):
                if not JOB_BOARD.hide(conn, uid, job_id):
                    raise ApiError(404, "Job not found")
                log_activity(conn, uid, "Hid a job as not relevant")
                self.send_json({"ok": True})
            case ("DELETE", ["jobs", job_id, "hide"]):
                conn.execute("DELETE FROM hidden_jobs WHERE user_id = ? AND job_id = ?", (uid, job_id))
                self.send_json({"ok": True})
            case ("PUT", ["apps", app_id]):
                self.put_app(conn, app_id)
            case ("DELETE", ["apps", app_id]):
                self.delete_app(conn, app_id)
            case ("POST", ["cvs"]):
                self.post_cv(conn)
            case ("GET", ["cvs", cv_id]):
                self.get_cv(conn, cv_id, "download" in query)
            case ("GET", ["resumes", rid]):
                self.send_json(self.full_resume(conn, rid))
            case ("PUT", ["resumes", rid]):
                self.put_resume(conn, rid)
            case ("DELETE", ["resumes", rid]):
                if conn.execute("DELETE FROM resumes WHERE id = ? AND user_id = ?", (rid, uid)).rowcount:
                    store.delete_file(conn, f"resume-pdfs/{rid}.pdf")
                    log_activity(conn, uid, "Deleted a resume")
                self.send_json({"ok": True})
            case ("POST", ["resumes", rid, "compile"]):
                self.compile_resume(conn, rid)
            case ("GET", ["resumes", rid, "pdf"]):
                row = self.resume_row(conn, rid)
                self.send_file(store.get_file(conn, f"resume-pdfs/{rid}.pdf"), "application/pdf",
                               safe_filename(row["name"]) + ".pdf", "download" in query)
            case ("POST", ["resumes", rid, "attach"]):
                self.attach_resume(conn, rid)
            case ("GET", ["jobs"]):
                self.send_json(JOB_BOARD.snapshot(conn, uid))
            case ("GET", ["jobs", "status"]):
                self.send_json(JOB_BOARD.current_status())
            case ("POST", ["jobs", "refresh"]):
                JOB_BOARD.start_refresh()
                log_activity(conn, uid, "Refreshed the job board")
                self.send_json(JOB_BOARD.current_status())
            case ("GET", ["jobs", "companies"]):
                self.send_json({"companies": JOB_BOARD.company_list(conn)})
            case ("POST", ["jobs", "companies", "remove"]):
                if not self.user["is_admin"]:  # the board is shared, so only the admin takes companies off it
                    raise ApiError(404, "Not found")
                body = self.read_json()
                jobs.remove_company(conn, str(body.get("ats") or ""), str(body.get("slug") or ""))
                log_activity(conn, uid, "Removed a company from the job board")
                self.send_json({"ok": True})
            case ("POST", ["jobs", "companies"]):
                url = (self.read_json().get("url") or "").strip()
                if not re.match(r"https?://", url):
                    raise ApiError(400, "That doesn't look like a web link")
                try:
                    out = jobs.add_company_from_link(conn, url)
                except ValueError as e:
                    raise ApiError(400, str(e))
                log_activity(conn, uid, "Added a company to the job board")
                self.send_json(out)
            case ("POST", ["jobs", "saved"]):
                body = self.read_json()
                if not (body.get("title") or "").strip():
                    raise ApiError(400, "A job title is needed")
                self.send_json(JOB_BOARD.save_job(conn, uid, body))
                log_activity(conn, uid, "Saved a job")
            case ("DELETE", ["jobs", job_id]):
                if not conn.execute("DELETE FROM jobs WHERE id = ? AND source = 'saved' AND user_id = ?", (job_id, uid)).rowcount:
                    raise ApiError(404, "Only jobs you saved yourself can be removed")
                conn.execute("DELETE FROM hearts WHERE job_id = ?", (job_id,))
                self.send_json({"ok": True})
            case ("GET", ["jobs", job_id, "details"]):
                try:
                    found = JOB_BOARD.job_details(conn, uid, job_id)
                except OSError as e:
                    raise ApiError(502, f"Couldn't reach the company's job page: {e}")
                if found is None:
                    raise ApiError(404, "Job not found")
                self.send_json(found)
            case ("POST", ["jobs", "read-link"]):
                url = (self.read_json().get("url") or "").strip()
                if not re.match(r"https?://", url):
                    raise ApiError(400, "That doesn't look like a web link")
                self.send_json(jobs.read_job_link(conn, uid, url))
            case ("POST", ["lookup"]):
                url = (self.read_json().get("url") or "").strip()
                if not re.match(r"https?://", url):
                    raise ApiError(400, "That doesn't look like a web link")
                self.send_json(jobs.lookup_link(conn, uid, url))
            case ("POST", ["resumes", rid, "ats"]):
                self.ats_check(conn, rid)
            case _:
                raise ApiError(404, "Not found")

    # ----- applications & CVs -----

    def get_state(self, conn):
        uid = (self.uid,)
        self.send_json({
            "user": user_json(self.user),
            "apps": [json.loads(r["data"]) for r in conn.execute("SELECT data FROM apps WHERE user_id = ?", uid)],
            "cvs": [cv_meta(r) for r in conn.execute("SELECT * FROM cvs WHERE user_id = ?", uid)],
            "resumes": [resume_meta(r) for r in conn.execute("SELECT * FROM resumes WHERE user_id = ?", uid)],
        })

    def put_app(self, conn, app_id):
        self.check_owner(conn, "apps", app_id)
        app = self.read_json()
        app["id"] = app_id
        prev = conn.execute(f"SELECT {json_field('data', 'cvId')} AS cv FROM apps WHERE id = ?", (app_id,)).fetchone()
        conn.execute(
            "INSERT INTO apps (id, data, user_id) VALUES (?, ?, ?) ON CONFLICT(id) DO UPDATE SET data = excluded.data",
            (app_id, json.dumps(app), self.uid),
        )
        log_activity(conn, self.uid, "Updated an application" if prev else "Added an application")
        if prev and prev["cv"] != app.get("cvId"):
            delete_cv_if_unused(conn, self.uid, prev["cv"])
        if app.get("link"):  # a resume tailored from the job board now belongs to this application
            conn.execute("UPDATE resumes SET app_id = ? WHERE job_url = ? AND app_id IS NULL AND user_id = ?",
                         (app_id, app["link"], self.uid))
        self.send_json(app)

    def delete_app(self, conn, app_id):
        prev = conn.execute(f"SELECT {json_field('data', 'cvId')} AS cv FROM apps WHERE id = ? AND user_id = ?",
                            (app_id, self.uid)).fetchone()
        if prev:
            conn.execute("DELETE FROM apps WHERE id = ?", (app_id,))
            conn.execute("UPDATE resumes SET app_id = NULL WHERE app_id = ? AND user_id = ?", (app_id, self.uid))
            delete_cv_if_unused(conn, self.uid, prev["cv"])
            log_activity(conn, self.uid, "Deleted an application")
        self.send_json({"ok": True})

    def post_cv(self, conn):
        name = safe_filename(unquote(self.headers.get("X-Filename", "")))
        data = self.read_body()
        if not data:
            raise ApiError(400, "Empty file")
        log_activity(conn, self.uid, "Uploaded a CV")
        self.send_json(save_cv(conn, self.uid, name, self.headers.get("Content-Type", "application/octet-stream"), data))

    def get_cv(self, conn, cv_id, download):
        row = conn.execute("SELECT * FROM cvs WHERE id = ? AND user_id = ?", (cv_id, self.uid)).fetchone()
        if not row:
            raise ApiError(404, "CV not found")
        self.send_file(store.get_file(conn, "cvs/" + row["file"]), row["type"] or "application/octet-stream", row["name"], download)

    # ----- resumes -----

    def resume_row(self, conn, rid):
        row = conn.execute("SELECT * FROM resumes WHERE id = ? AND user_id = ?", (rid, self.uid)).fetchone()
        if not row:
            raise ApiError(404, "Resume not found")
        return row

    def full_resume(self, conn, rid):
        row = self.resume_row(conn, rid)
        return {**resume_meta(row), "source": row["source"], "requirements": row["requirements"] or "", "jobTitle": row["job_title"] or ""}

    def ats_check(self, conn, rid):
        row = self.resume_row(conn, rid)
        body = self.read_json()
        requirements, job_title = body.get("requirements") or "", body.get("jobTitle") or ""
        conn.execute("UPDATE resumes SET requirements = ?, job_title = ? WHERE id = ?", (requirements, job_title, rid))
        log_activity(conn, self.uid, "Ran an ATS check")
        pdf = store.get_file(conn, f"resume-pdfs/{rid}.pdf")
        self.send_json(ats.analyze(row["source"], row["engine"], requirements, job_title, pdf))

    def put_resume(self, conn, rid):
        self.check_owner(conn, "resumes", rid)
        body = self.read_json()
        row = conn.execute("SELECT * FROM resumes WHERE id = ?", (rid,)).fetchone()
        cur = dict(row) if row else {"name": "Untitled resume", "app_id": None, "engine": "pdflatex", "source": "", "compiled_at": None}
        engine = body.get("engine", cur["engine"])
        if engine not in ENGINES:
            raise ApiError(400, "Unknown LaTeX engine")
        conn.execute(
            """INSERT INTO resumes (id, name, app_id, engine, source, updated_at, compiled_at, user_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET name = excluded.name, app_id = excluded.app_id, engine = excluded.engine,
               source = excluded.source, updated_at = excluded.updated_at""",
            (rid, (body.get("name") or cur["name"]).strip()[:200], body.get("appId", cur["app_id"]), engine,
             body.get("source", cur["source"]), now_ms(), cur["compiled_at"], self.uid),
        )
        log_activity(conn, self.uid, "Edited a resume" if row else "Created a resume")
        for key, column in (("requirements", "requirements"), ("jobTitle", "job_title"), ("jobUrl", "job_url"), ("jobCompany", "job_company")):
            if key in body:
                conn.execute(f"UPDATE resumes SET {column} = ? WHERE id = ?", ((body[key] or "")[:20000], rid))
        self.send_json(resume_meta(self.resume_row(conn, rid)))

    def compile_resume(self, conn, rid):
        row = self.resume_row(conn, rid)
        pdf, errors, log = compile_tex(row["source"], row["engine"])
        if pdf:
            store.put_file(conn, f"resume-pdfs/{rid}.pdf", pdf)
            conn.execute("UPDATE resumes SET compiled_at = ? WHERE id = ?", (now_ms(), rid))
        log_activity(conn, self.uid, "Compiled a resume")
        self.send_json({"ok": bool(pdf), "errors": errors, "log": log[-30000:], "resume": resume_meta(self.resume_row(conn, rid))})

    def attach_resume(self, conn, rid):
        """Save the compiled PDF as the CV sent with an application (a snapshot: later edits don't change it)."""
        row = self.resume_row(conn, rid)
        app_id = self.read_json().get("appId")
        app_row = conn.execute("SELECT data FROM apps WHERE id = ? AND user_id = ?", (app_id, self.uid)).fetchone()
        pdf = store.get_file(conn, f"resume-pdfs/{rid}.pdf")
        if not app_row:
            raise ApiError(404, "Application not found")
        if pdf is None:
            raise ApiError(400, "Compile the resume first")
        log_activity(conn, self.uid, "Attached a resume to an application")
        cv = save_cv(conn, self.uid, safe_filename(row["name"]) + ".pdf", "application/pdf", pdf)
        app = json.loads(app_row["data"])
        prev = app.get("cvId")
        app["cvId"] = cv["id"]
        app["updatedAt"] = now_ms()
        conn.execute("UPDATE apps SET data = ? WHERE id = ?", (json.dumps(app), app_id))
        if prev != cv["id"]:
            delete_cv_if_unused(conn, self.uid, prev)
        self.send_json({"cv": cv, "app": app})

    # ----- plumbing -----

    def read_body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_UPLOAD:
            raise ApiError(413, "File is larger than 25 MB")
        return self.rfile.read(n) if n else b""

    def read_json(self):
        try:
            data = json.loads(self.read_body() or b"{}")
        except ValueError:
            raise ApiError(400, "Invalid JSON")
        if not isinstance(data, dict):
            raise ApiError(400, "Expected an object")
        return data

    def send_json(self, obj, status=200, headers=None):
        data = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def redirect(self, location):
        self.send_response(303)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def send_file(self, data, ctype, filename, download=False):
        if data is None:
            raise ApiError(404, "File not found")
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        disposition = "attachment" if download else "inline"
        self.send_header("Content-Disposition", f"{disposition}; filename*=UTF-8''{quote(filename)}")
        self.end_headers()
        self.wfile.write(data)


def main():
    init_db()
    try:
        server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    except OSError:
        print(f"Port {PORT} is busy. Is the tracker already running? Open http://localhost:{PORT}")
        raise SystemExit(1)
    print(f"Hire Standards is running at http://localhost:{PORT}  (press Ctrl+C to stop)")
    print("To open it on your phone (same Wi-Fi), click Phone at the top of the app.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
