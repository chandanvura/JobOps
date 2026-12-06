import hashlib
import hmac
import json
import os
import secrets
import smtplib
import sqlite3
import time
from email.message import EmailMessage
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx

from engine.storage.db import DEFAULT_DB_PATH, JobDatabase

ALLOWED_CORS_ORIGINS = frozenset({
    "https://chandanvura.github.io",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
})


def send_alert_via_provider(payload: dict[str, Any]) -> bool:
    """Delivers an alert payload via configured webhook or SMTP provider."""
    webhook = os.environ.get("JOBOPS_WEBHOOK_URL", "").strip()
    if webhook:
        try:
            resp = httpx.post(webhook, json=payload, timeout=10.0)
            return 200 <= resp.status_code < 300
        except (httpx.HTTPError, OSError):
            return False

    smtp_host = os.environ.get("SMTP_HOST", "").strip()
    smtp_to = payload.get("email") or os.environ.get("JOBOPS_ALERT_TO", "").strip()
    if smtp_host and smtp_to:
        msg = EmailMessage()
        msg["Subject"] = f"JobOps Alert: {len(payload.get('job_ids', []))} new matching roles"
        msg["From"] = os.environ.get("SMTP_FROM", "alerts@jobops.local")
        msg["To"] = smtp_to
        msg.set_content(json.dumps(payload, indent=2))
        try:
            with smtplib.SMTP(smtp_host, int(os.environ.get("SMTP_PORT", "587")), timeout=10) as srv:
                srv.starttls()
                user = os.environ.get("SMTP_USER", "")
                pw = os.environ.get("SMTP_PASS", "")
                if user and pw:
                    srv.login(user, pw)
                srv.send_message(msg)
            return True
        except OSError:
            return False
    return False


def _hash_password(password: str, salt: str | None = None) -> str:
    salt_hex = salt or secrets.token_hex(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt_hex.encode("utf-8"), n=16384, r=8, p=1)
    return f"{salt_hex}${dk.hex()}"


def _verify_password(password: str, stored: str) -> bool:
    if "$" not in stored:
        return False
    salt_hex, expected_hex = stored.split("$", 1)
    actual = _hash_password(password, salt_hex).split("$", 1)[1]
    return hmac.compare_digest(actual, expected_hex)


class JobOpsAPI:
    """Thread-safe SQLite-backed public & candidate API service."""

    def __init__(self, db_path: Path = DEFAULT_DB_PATH, secret_key: str | None = None) -> None:
        self.db = JobDatabase(db_path=db_path, auto_seed=False)
        self.secret = (secret_key or os.environ.get("JOBOPS_API_SECRET") or secrets.token_hex(32)).encode("utf-8")
        self._init_candidate_tables()

    def _init_candidate_tables(self) -> None:
        with self.db._get_conn() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    email TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL,
                    created_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS candidate_preferences (
                    user_id TEXT PRIMARY KEY,
                    prefs_json TEXT NOT NULL,
                    updated_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS saved_jobs (
                    user_id TEXT NOT NULL,
                    job_id TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'Saved',
                    notes TEXT DEFAULT '',
                    updated_at INTEGER NOT NULL,
                    PRIMARY KEY (user_id, job_id)
                );
                CREATE TABLE IF NOT EXISTS job_alerts (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    query_json TEXT NOT NULL,
                    frequency TEXT NOT NULL DEFAULT 'daily',
                    is_active INTEGER NOT NULL DEFAULT 1,
                    created_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS job_feedback (
                    id TEXT PRIMARY KEY,
                    user_id TEXT,
                    job_id TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    details TEXT DEFAULT '',
                    created_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS alert_deliveries (
                    alert_id TEXT NOT NULL,
                    job_id TEXT NOT NULL,
                    delivered_at INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending_no_provider',
                    PRIMARY KEY (alert_id, job_id)
                );
                """
            )

    def sign_token(self, user_id: str) -> str:
        exp = int(time.time()) + 86400 * 7
        payload = f"{user_id}.{exp}"
        sig = hmac.new(self.secret, payload.encode("utf-8"), hashlib.sha256).hexdigest()
        return f"{payload}.{sig}"

    def verify_token(self, token: str | None) -> str | None:
        if not token:
            return None
        parts = token.split(".")
        if len(parts) != 3:
            return None
        user_id, exp_s, sig = parts
        try:
            if int(exp_s) < int(time.time()):
                return None
        except ValueError:
            return None
        expected = hmac.new(self.secret, f"{user_id}.{exp_s}".encode(), hashlib.sha256).hexdigest()
        return user_id if hmac.compare_digest(sig, expected) else None

    def register(self, email: str, password: str) -> tuple[int, dict[str, Any]]:
        clean_email = email.strip().lower()
        if "@" not in clean_email or len(password) < 8:
            return 400, {"error": "Valid email and password (>= 8 chars) required"}
        uid = secrets.token_hex(12)
        pw_hash = _hash_password(password)
        try:
            with self.db._get_conn() as conn:
                conn.execute(
                    "INSERT INTO users (id, email, password_hash, created_at) VALUES (?, ?, ?, ?)",
                    (uid, clean_email, pw_hash, int(time.time())),
                )
        except sqlite3.IntegrityError:
            return 409, {"error": "Email already registered"}
        return 201, {"user_id": uid, "email": clean_email, "token": self.sign_token(uid)}

    def login(self, email: str, password: str) -> tuple[int, dict[str, Any]]:
        clean_email = email.strip().lower()
        with self.db._get_conn() as conn:
            row = conn.execute("SELECT id, password_hash FROM users WHERE email = ?", (clean_email,)).fetchone()
        if not row or not _verify_password(password, row["password_hash"]):
            return 401, {"error": "Invalid credentials"}
        return 200, {"user_id": row["id"], "email": clean_email, "token": self.sign_token(row["id"])}

    def list_jobs(self, query_params: dict[str, list[str]]) -> tuple[int, dict[str, Any]]:
        q = (query_params.get("q") or [""])[0].strip().lower()
        city = (query_params.get("city") or [""])[0].strip()
        role = (query_params.get("role") or [""])[0].strip().lower()
        work_mode = (query_params.get("work_mode") or [""])[0].strip().lower()
        experience = (query_params.get("experience") or [""])[0].strip().lower()
        fresh = (query_params.get("fresh") or [""])[0].lower() == "true"
        limit = min(100, max(1, int((query_params.get("limit") or ["25"])[0])))
        offset = max(0, int((query_params.get("offset") or ["0"])[0]))

        clauses = ["is_active = 1"]
        params: list[Any] = []
        if q:
            clauses.append("(LOWER(title) LIKE ? OR LOWER(company_name) LIKE ? OR LOWER(summary) LIKE ?)")
            like = f"%{q}%"
            params.extend([like, like, like])
        if city:
            clauses.append("LOWER(city) = ?")
            params.append(city.lower())
        if role:
            clauses.append("LOWER(role_category) = ?")
            params.append(role)
        if work_mode:
            clauses.append("LOWER(work_mode) = ?")
            params.append(work_mode)
        if experience:
            clauses.append("LOWER(experience_level) = ?")
            params.append(experience)
        if fresh:
            clauses.append("is_fresh_24h = 1")

        where = " AND ".join(clauses)
        with self.db._get_conn() as conn:
            total = conn.execute(f"SELECT COUNT(*) FROM jobs WHERE {where}", params).fetchone()[0]
            rows = conn.execute(
                f"SELECT * FROM jobs WHERE {where} ORDER BY posted_at DESC LIMIT ? OFFSET ?",
                [*params, limit, offset],
            ).fetchall()
        return 200, {"total": total, "limit": limit, "offset": offset, "jobs": [dict(r) for r in rows]}

    def get_job(self, job_id: str) -> tuple[int, dict[str, Any]]:
        with self.db._get_conn() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            return 404, {"error": "Job not found"}
        return 200, dict(row)

    def get_preferences(self, user_id: str) -> tuple[int, dict[str, Any]]:
        with self.db._get_conn() as conn:
            row = conn.execute("SELECT prefs_json FROM candidate_preferences WHERE user_id = ?", (user_id,)).fetchone()
        return 200, {"preferences": json.loads(row["prefs_json"]) if row else {}}

    def put_preferences(self, user_id: str, prefs: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        with self.db._get_conn() as conn:
            conn.execute(
                """
                INSERT INTO candidate_preferences (user_id, prefs_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET prefs_json = excluded.prefs_json, updated_at = excluded.updated_at
                """,
                (user_id, json.dumps(prefs), int(time.time())),
            )
        return 200, {"preferences": prefs}

    def save_job(self, user_id: str, job_id: str, status: str = "Saved", notes: str = "") -> tuple[int, dict[str, Any]]:
        with self.db._get_conn() as conn:
            conn.execute(
                """
                INSERT INTO saved_jobs (user_id, job_id, status, notes, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(user_id, job_id) DO UPDATE SET status = excluded.status, notes = excluded.notes, updated_at = excluded.updated_at
                """,
                (user_id, job_id, status, notes, int(time.time())),
            )
        return 200, {"job_id": job_id, "status": status}

    def list_saved_jobs(self, user_id: str) -> tuple[int, dict[str, Any]]:
        with self.db._get_conn() as conn:
            rows = conn.execute(
                "SELECT job_id, status, notes, updated_at FROM saved_jobs WHERE user_id = ? ORDER BY updated_at DESC",
                (user_id,),
            ).fetchall()
        return 200, {"saved_jobs": [dict(r) for r in rows]}

    def delete_saved_job(self, user_id: str, job_id: str) -> tuple[int, dict[str, Any]]:
        with self.db._get_conn() as conn:
            cur = conn.execute("DELETE FROM saved_jobs WHERE user_id = ? AND job_id = ?", (user_id, job_id))
        return (200, {"deleted": job_id}) if cur.rowcount else (404, {"error": "Not found"})

    def create_alert(self, user_id: str, query: dict[str, Any], frequency: str = "daily") -> tuple[int, dict[str, Any]]:
        aid = secrets.token_hex(10)
        with self.db._get_conn() as conn:
            conn.execute(
                "INSERT INTO job_alerts (id, user_id, query_json, frequency, is_active, created_at) VALUES (?, ?, ?, ?, 1, ?)",
                (aid, user_id, json.dumps(query), frequency, int(time.time())),
            )
        return 201, {"id": aid, "frequency": frequency, "is_active": True}

    def list_alerts(self, user_id: str) -> tuple[int, dict[str, Any]]:
        with self.db._get_conn() as conn:
            rows = conn.execute("SELECT id, query_json, frequency, is_active, created_at FROM job_alerts WHERE user_id = ?", (user_id,)).fetchall()
        return 200, {"alerts": [dict(r) for r in rows]}

    def unsubscribe_alert(self, user_id: str, alert_id: str) -> tuple[int, dict[str, Any]]:
        with self.db._get_conn() as conn:
            cur = conn.execute(
                "UPDATE job_alerts SET is_active = 0 WHERE id = ? AND user_id = ?",
                (alert_id, user_id),
            )
        return (200, {"id": alert_id, "is_active": False}) if cur.rowcount else (404, {"error": "Alert not found"})

    def dispatch_alerts(
        self,
        user_id: str,
        notifier: Any = None,
    ) -> tuple[int, dict[str, Any]]:
        """Evaluates configured filters (city, role, q), delivers via notifier, and deduplicates."""
        now_ts = int(time.time())
        dispatched: list[dict[str, Any]] = []
        with self.db._get_conn() as conn:
            alerts = conn.execute(
                "SELECT id, query_json FROM job_alerts WHERE user_id = ? AND is_active = 1",
                (user_id,),
            ).fetchall()
            for al in alerts:
                q_obj = json.loads(al["query_json"] or "{}")
                city = (q_obj.get("city") or "").strip().lower()
                role = (q_obj.get("role") or "").strip().lower()
                kw = (q_obj.get("q") or "").strip().lower()
                clauses = ["is_active = 1"]
                params: list[Any] = []
                if city:
                    clauses.append("LOWER(city) = ?")
                    params.append(city)
                if role:
                    clauses.append("(LOWER(role_category) LIKE ? OR LOWER(title) LIKE ?)")
                    params.extend([f"%{role}%", f"%{role}%"])
                if kw:
                    clauses.append("(LOWER(title) LIKE ? OR LOWER(summary) LIKE ?)")
                    params.extend([f"%{kw}%", f"%{kw}%"])
                jobs = conn.execute(
                    f"SELECT id, title, company_name, job_url FROM jobs WHERE {' AND '.join(clauses)} LIMIT 50",
                    params,
                ).fetchall()
                new_ids: list[str] = []
                for j in jobs:
                    cur = conn.execute(
                        "INSERT OR IGNORE INTO alert_deliveries (alert_id, job_id, delivered_at) VALUES (?, ?, ?)",
                        (al["id"], j["id"], now_ts),
                    )
                    if cur.rowcount > 0:
                        new_ids.append(j["id"])
                if new_ids:
                    payload = {"alert_id": al["id"], "user_id": user_id, "job_ids": new_ids}
                    if callable(notifier):
                        ok = bool(notifier(payload))
                        delivery_status = "delivered" if ok else "failed"
                    else:
                        ok = False
                        delivery_status = "pending_no_provider"
                    conn.execute(
                        "UPDATE alert_deliveries SET status = ? WHERE alert_id = ? AND job_id IN ({})".format(
                            ",".join("?" for _ in new_ids)
                        ),
                        [delivery_status, al["id"], *new_ids],
                    )
                    dispatched.append({**payload, "delivered": ok, "status": delivery_status})
        return 200, {"dispatched": dispatched}

    def submit_feedback(self, user_id: str | None, job_id: str, reason: str, details: str = "") -> tuple[int, dict[str, Any]]:
        fid = secrets.token_hex(10)
        with self.db._get_conn() as conn:
            conn.execute(
                "INSERT INTO job_feedback (id, user_id, job_id, reason, details, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (fid, user_id, job_id, reason, details, int(time.time())),
            )
        return 201, {"id": fid, "status": "queued_for_review"}

    def export_user_data(self, user_id: str) -> tuple[int, dict[str, Any]]:
        _, prefs = self.get_preferences(user_id)
        _, saved = self.list_saved_jobs(user_id)
        _, alerts = self.list_alerts(user_id)
        return 200, {"user_id": user_id, **prefs, **saved, **alerts}

    def delete_user_account(self, user_id: str) -> tuple[int, dict[str, Any]]:
        with self.db._get_conn() as conn:
            conn.execute("DELETE FROM candidate_preferences WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM saved_jobs WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM job_alerts WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        return 200, {"deleted": True}


def run_api_server(host: str = "127.0.0.1", port: int = 8000, db_path: Path = DEFAULT_DB_PATH) -> None:
    api = JobOpsAPI(db_path=db_path)

    class Handler(BaseHTTPRequestHandler):
        def _cors_origin(self) -> str:
            configured = os.environ.get("JOBOPS_CORS_ORIGIN", "").strip()
            if configured:
                return configured
            req_origin = self.headers.get("Origin", "").strip()
            if req_origin in ALLOWED_CORS_ORIGINS:
                return req_origin
            return "https://chandanvura.github.io"

        def _send(self, code: int, body: dict[str, Any]) -> None:
            raw = json.dumps(body).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", self._cors_origin())
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_OPTIONS(self) -> None:
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", self._cors_origin())
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
            self.end_headers()

        def _auth_user(self) -> str | None:
            auth = self.headers.get("Authorization", "")
            if auth.startswith("Bearer "):
                return api.verify_token(auth[7:].strip())
            return None

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or 0)
            return json.loads(self.rfile.read(length).decode("utf-8")) if length > 0 else {}

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)
            if path == "/api/jobs":
                return self._send(*api.list_jobs(qs))
            if path.startswith("/api/jobs/"):
                return self._send(*api.get_job(path.split("/api/jobs/", 1)[1]))
            uid = self._auth_user()
            if path.startswith("/api/me") and not uid:
                return self._send(401, {"error": "Unauthorized"})
            if path == "/api/me/preferences" and uid:
                return self._send(*api.get_preferences(uid))
            if path == "/api/me/saved-jobs" and uid:
                return self._send(*api.list_saved_jobs(uid))
            if path == "/api/me/alerts" and uid:
                return self._send(*api.list_alerts(uid))
            if path == "/api/me/export" and uid:
                return self._send(*api.export_user_data(uid))
            return self._send(404, {"error": "Not found"})

        def do_POST(self) -> None:
            path = urlparse(self.path).path
            body = self._read_json()
            if path == "/api/auth/register":
                return self._send(*api.register(body.get("email", ""), body.get("password", "")))
            if path == "/api/auth/login":
                return self._send(*api.login(body.get("email", ""), body.get("password", "")))
            uid = self._auth_user()
            if path == "/api/me/job-feedback":
                return self._send(*api.submit_feedback(uid, body.get("job_id", ""), body.get("reason", ""), body.get("details", "")))
            if not uid:
                return self._send(401, {"error": "Unauthorized"})
            if path == "/api/me/saved-jobs":
                return self._send(*api.save_job(uid, body.get("job_id", ""), body.get("status", "Saved"), body.get("notes", "")))
            if path == "/api/me/alerts":
                return self._send(*api.create_alert(uid, body.get("query", {}), body.get("frequency", "daily")))
            return self._send(404, {"error": "Not found"})

        def do_PUT(self) -> None:
            path = urlparse(self.path).path
            uid = self._auth_user()
            if not uid:
                return self._send(401, {"error": "Unauthorized"})
            if path == "/api/me/preferences":
                return self._send(*api.put_preferences(uid, self._read_json()))
            return self._send(404, {"error": "Not found"})

        def do_DELETE(self) -> None:
            path = urlparse(self.path).path
            uid = self._auth_user()
            if not uid:
                return self._send(401, {"error": "Unauthorized"})
            if path.startswith("/api/me/saved-jobs/"):
                return self._send(*api.delete_saved_job(uid, path.split("/api/me/saved-jobs/", 1)[1]))
            if path == "/api/me":
                return self._send(*api.delete_user_account(uid))
            return self._send(404, {"error": "Not found"})

    ThreadingHTTPServer((host, port), Handler).serve_forever()
