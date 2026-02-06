from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "app.db"
UPLOAD_DIR = BASE_DIR / "uploads"
STATIC_DIR = BASE_DIR / "static"
TEMPLATES_DIR = BASE_DIR / "templates"
UPLOAD_DIR.mkdir(exist_ok=True)

TOKENS: dict[str, int] = {}


class AppDB:
    def __init__(self, path: Path):
        self.path = path

    def connect(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def init(self):
        conn = self.connect()
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT UNIQUE NOT NULL,
                password TEXT NOT NULL,
                age_verified INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS videos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                owner_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                description TEXT,
                tags TEXT,
                filename TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending_review',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS moderation_flags (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                video_id INTEGER NOT NULL,
                reporter_id INTEGER,
                reason TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )
        conn.commit()
        conn.close()


db = AppDB(DB_PATH)


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, payload: dict | list):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path, content_type: str):
        if not path.exists():
            self.send_error(404)
            return
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json_body(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length else b"{}"
        return json.loads(raw.decode("utf-8"))

    def _auth_user(self) -> int | None:
        auth = self.headers.get("Authorization", "")
        token = auth.replace("Bearer ", "", 1)
        return TOKENS.get(token)

    def do_GET(self):
        parsed = urlparse(self.path)

        if parsed.path == "/":
            return self._send_file(TEMPLATES_DIR / "index.html", "text/html; charset=utf-8")
        if parsed.path == "/static/style.css":
            return self._send_file(STATIC_DIR / "style.css", "text/css; charset=utf-8")

        if parsed.path.startswith("/api/videos/"):
            try:
                video_id = int(parsed.path.rsplit("/", 1)[1])
            except ValueError:
                return self._send(400, {"error": "invalid id"})
            conn = db.connect()
            row = conn.execute(
                "SELECT id, title, description, tags, status, created_at FROM videos WHERE id = ?",
                (video_id,),
            ).fetchone()
            conn.close()
            if not row:
                return self._send(404, {"error": "not found"})
            return self._send(200, dict(row))

        if parsed.path == "/api/search":
            query = parse_qs(parsed.query).get("q", [""])[0]
            conn = db.connect()
            rows = conn.execute(
                "SELECT id, title, tags, status, created_at FROM videos WHERE title LIKE ? OR tags LIKE ? ORDER BY id DESC LIMIT 25",
                (f"%{query}%", f"%{query}%"),
            ).fetchall()
            conn.close()
            return self._send(200, {"results": [dict(r) for r in rows]})

        self._send(404, {"error": "not found"})

    def do_POST(self):
        if self.path == "/api/register":
            data = self._json_body()
            email = data.get("email", "").strip().lower()
            password = data.get("password", "")
            age_verified = bool(data.get("age_verified", False))
            if not email or not password:
                return self._send(400, {"error": "email and password are required"})
            conn = db.connect()
            try:
                cur = conn.execute(
                    "INSERT INTO users(email, password, age_verified, created_at) VALUES (?, ?, ?, ?)",
                    (email, password, int(age_verified), datetime.utcnow().isoformat()),
                )
                conn.commit()
            except sqlite3.IntegrityError:
                conn.close()
                return self._send(409, {"error": "email already exists"})
            conn.close()
            return self._send(201, {"user_id": cur.lastrowid, "message": "registered"})

        if self.path == "/api/login":
            data = self._json_body()
            conn = db.connect()
            row = conn.execute(
                "SELECT id, age_verified FROM users WHERE email = ? AND password = ?",
                (data.get("email", "").strip().lower(), data.get("password", "")),
            ).fetchone()
            conn.close()
            if not row:
                return self._send(401, {"error": "invalid credentials"})
            if not row["age_verified"]:
                return self._send(403, {"error": "age verification required"})
            token = str(uuid4())
            TOKENS[token] = row["id"]
            return self._send(200, {"access_token": token})

        if self.path == "/api/videos":
            user_id = self._auth_user()
            if not user_id:
                return self._send(401, {"error": "Unauthorized"})
            data = self._json_body()
            title = data.get("title", "").strip()
            description = data.get("description", "")
            tags = data.get("tags", "")
            content = data.get("content", "")
            if not title or not content:
                return self._send(400, {"error": "title and content are required"})
            filename = f"{uuid4()}.txt"
            (UPLOAD_DIR / filename).write_text(content, encoding="utf-8")
            conn = db.connect()
            cur = conn.execute(
                "INSERT INTO videos(owner_id, title, description, tags, filename, status, created_at) VALUES (?, ?, ?, ?, ?, 'pending_review', ?)",
                (user_id, title, description, tags, filename, datetime.utcnow().isoformat()),
            )
            conn.commit()
            conn.close()
            return self._send(201, {"video_id": cur.lastrowid, "status": "pending_review"})

        if self.path == "/api/moderation/flag":
            user_id = self._auth_user()
            if not user_id:
                return self._send(401, {"error": "Unauthorized"})
            data = self._json_body()
            video_id = data.get("video_id")
            reason = data.get("reason", "").strip()
            if not video_id or not reason:
                return self._send(400, {"error": "video_id and reason are required"})
            conn = db.connect()
            exists = conn.execute("SELECT id FROM videos WHERE id = ?", (video_id,)).fetchone()
            if not exists:
                conn.close()
                return self._send(404, {"error": "video not found"})
            conn.execute(
                "INSERT INTO moderation_flags(video_id, reporter_id, reason, created_at) VALUES (?, ?, ?, ?)",
                (video_id, user_id, reason, datetime.utcnow().isoformat()),
            )
            conn.commit()
            conn.close()
            return self._send(201, {"message": "flag submitted"})

        if self.path == "/api/billing/checkout-session":
            user_id = self._auth_user()
            if not user_id:
                return self._send(401, {"error": "Unauthorized"})
            data = self._json_body()
            return self._send(
                200,
                {
                    "status": "placeholder",
                    "provider": "stripe",
                    "plan": data.get("plan", "monthly"),
                    "message": "Implement provider SDK call here.",
                },
            )

        self._send(404, {"error": "not found"})


def run(host: str = "0.0.0.0", port: int = 5000):
    db.init()
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"Serving on http://{host}:{port}")
    server.serve_forever()


if __name__ == "__main__":
    run()
