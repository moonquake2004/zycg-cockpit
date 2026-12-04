#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Lightweight local HTTP server backed directly by SQLite (zero external dependencies)."""
import json
import os
import sqlite3
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from config import DB_PATH, OUT_DIR


class Handler(BaseHTTPRequestHandler):
    def _send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            fp = os.path.join(OUT_DIR, "zycg_cockpit.html")
            if not os.path.exists(fp):
                self.send_error(404, "Run scripts/generate_dashboard.py first.")
                return
            data = open(fp, "rb").read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if parsed.path == "/api/stats":
            con = sqlite3.connect(DB_PATH)
            rows = con.execute(
                "SELECT category_display, COUNT(*), ROUND(COALESCE(SUM(金额),0),2) FROM notices GROUP BY category_display"
            ).fetchall()
            con.close()
            self._send_json({"categories": [{"name": r[0], "count": r[1], "amount": r[2]} for r in rows]})
            return

        if parsed.path == "/api/notices":
            qs = urllib.parse.parse_qs(parsed.query)
            q = (qs.get("q") or [""])[0].strip()
            cat = (qs.get("cat") or [""])[0].strip()
            limit = min(200, int((qs.get("limit") or ["50"])[0]))
            sql = "SELECT id, category_display, 项目编号, 项目名称, 招标人, 中标人, 金额, 节资率, 发布时间, url FROM notices WHERE 1=1"
            args = []
            if cat:
                sql += " AND category_display = ?"
                args.append(cat)
            if q:
                sql += " AND (项目名称 LIKE ? OR 招标人 LIKE ? OR 中标人 LIKE ? OR 项目编号 LIKE ?)"
                like = f"%{q}%"
                args.extend([like, like, like, like])
            sql += " ORDER BY 发布时间 DESC LIMIT ?"
            args.append(limit)
            con = sqlite3.connect(DB_PATH)
            con.row_factory = sqlite3.Row
            rows = [dict(r) for r in con.execute(sql, args).fetchall()]
            con.close()
            self._send_json({"items": rows, "count": len(rows)})
            return

        self.send_error(404)


def main():
    port = int(os.environ.get("ZYCG_PORT", "8765"))
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"ZYCG local SQLite server running at http://127.0.0.1:{port}")
    srv.serve_forever()


if __name__ == "__main__":
    main()
