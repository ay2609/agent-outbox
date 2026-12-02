"""Dashboard: stdlib HTTP server with a JSON API and one static page."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import db

PAGE = Path(__file__).resolve().parent / "dashboard.html"


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json"):
        data = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):  # quiet
        pass

    def do_GET(self):  # noqa: N802
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path in ("/", "/index.html"):
                return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            con = db.connect()
            if u.path == "/api/rounds":
                rows = db.query_rounds(
                    con, days=int(q["days"]) if q.get("days") else None, stage=q.get("stage") or None,
                    focus_min=float(q["focus"]) if q.get("focus") else None, q=q.get("q") or None,
                    sector=q.get("sector") or None, limit=int(q.get("limit", 3000)),
                )
                return self._send(200, json.dumps(rows, default=str))
            if u.path == "/api/health":
                runs = [dict(r) for r in con.execute(
                    """SELECT source, MAX(finished_at) last_run, SUM(fetched) fetched_total,
                              SUM(new_items) new_total,
                              (SELECT error FROM runs r2 WHERE r2.source=runs.source ORDER BY id DESC LIMIT 1) last_error,
                              (SELECT new_items FROM runs r3 WHERE r3.source=runs.source ORDER BY id DESC LIMIT 1) last_new
                       FROM runs GROUP BY source ORDER BY source""")]
                totals = dict(con.execute(
                    """SELECT COUNT(*) rounds, SUM(focus>=0.6) focus_rounds,
                              MAX(first_seen) last_round FROM rounds""").fetchone())
                raw = dict(con.execute("SELECT COUNT(*) raw FROM raw_items").fetchone())
                return self._send(200, json.dumps({"runs": runs, **totals, **raw}, default=str))
            return self._send(404, '{"error":"not found"}')
        except Exception as e:  # noqa: BLE001
            return self._send(500, json.dumps({"error": str(e)}))

    def do_POST(self):  # noqa: N802
        u = urlparse(self.path)
        if u.path.startswith("/api/star/"):
            rid = int(u.path.rsplit("/", 1)[-1])
            con = db.connect()
            con.execute("UPDATE rounds SET starred = 1 - starred WHERE id=?", (rid,))
            con.commit()
            return self._send(200, '{"ok":true}')
        return self._send(404, '{"error":"not found"}')


def serve(host="0.0.0.0", port=8787):
    srv = ThreadingHTTPServer((host, port), Handler)
    print(f"dashboard on http://{host}:{port}")
    srv.serve_forever()
