#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Lightweight SQLite PV/UV visit tracker for ZYCG cockpit (stdlib only)."""
import hashlib
import json
import os
import sqlite3
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DB_PATH = os.environ.get("ZYCG_VISIT_DB", "/var/lib/zycg/visits.db")
PORT = int(os.environ.get("ZYCG_VISIT_PORT", "8766"))
WINDOW_SEC = int(os.environ.get("ZYCG_VISIT_WINDOW_SEC", "1800"))


def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.execute(
        """CREATE TABLE IF NOT EXISTS visits (
             id INTEGER PRIMARY KEY AUTOINCREMENT,
             day TEXT NOT NULL,
             ip_hash TEXT NOT NULL,
             ua TEXT,
             ts TEXT NOT NULL
           )"""
    )
    con.execute("CREATE INDEX IF NOT EXISTS idx_visits_day ON visits(day)")
    con.commit()
    con.close()


def record_and_stats(ip: str, ua: str, record: bool) -> dict:
    now = datetime.now()
    day = now.strftime("%Y-%m-%d")
    ip_hash = hashlib.sha256(ip.encode("utf-8")).hexdigest()[:16]
    con = sqlite3.connect(DB_PATH)
    if record:
        last = con.execute("SELECT ts FROM visits WHERE ip_hash=? ORDER BY id DESC LIMIT 1", (ip_hash,)).fetchone()
        should_insert = True
        if last and last[0]:
            try:
                last_dt = datetime.strptime(last[0], "%Y-%m-%d %H:%M:%S")
                if (now - last_dt).total_seconds() < WINDOW_SEC:
                    should_insert = False
            except ValueError:
                pass
        if should_insert:
            con.execute(
                "INSERT INTO visits (day, ip_hash, ua, ts) VALUES (?, ?, ?, ?)",
                (day, ip_hash, ua[:200], now.strftime("%Y-%m-%d %H:%M:%S")),
            )
            con.commit()
    total_pv = con.execute("SELECT COUNT(*) FROM visits").fetchone()[0]
    today_pv = con.execute("SELECT COUNT(*) FROM visits WHERE day=?", (day,)).fetchone()[0]
    total_uv = con.execute("SELECT COUNT(DISTINCT ip_hash) FROM visits").fetchone()[0]
    today_uv = con.execute("SELECT COUNT(DISTINCT ip_hash) FROM visits WHERE day=?", (day,)).fetchone()[0]
    con.close()
    return {"total_pv": total_pv, "today_pv": today_pv, "total_uv": total_uv, "today_uv": today_uv}


class Handler(BaseHTTPRequestHandler):
    def _send(self, obj, code=200):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _client_ip(self):
        return (
            self.headers.get("CF-Connecting-IP")
            or (self.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
            or self.client_address[0]
        )

    def do_POST(self):
        if self.path.startswith("/api/visit"):
            self._send(record_and_stats(self._client_ip(), self.headers.get("User-Agent", ""), True))
        else:
            self.send_error(404)

    def do_GET(self):
        if self.path.startswith("/api/visit"):
            self._send(record_and_stats(self._client_ip(), self.headers.get("User-Agent", ""), False))
        else:
            self.send_error(404)

    def log_message(self, fmt, *args):
        pass


if __name__ == "__main__":
    init_db()
    print(f"Visit tracker listening on 127.0.0.1:{PORT} (db={DB_PATH})")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
