"""Tiny HTTP server for the demo UI. Standard library only."""

from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from .app import Session

WEB = os.path.join(os.path.dirname(__file__), "web")
RESULTS = os.path.join(os.path.dirname(os.path.dirname(__file__)), "results", "benchmark-latest.json")


def make_handler(session: Session):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a: Any) -> None:  # quiet
            pass

        def _send(self, code: int, body: bytes, ctype: str = "application/json") -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj: Any, code: int = 200) -> None:
            self._send(code, json.dumps(obj).encode())

        def do_GET(self) -> None:
            path = self.path.split("?")[0]
            if path in ("/", "/index.html"):
                with open(os.path.join(WEB, "index.html"), "rb") as fh:
                    return self._send(200, fh.read(), "text/html; charset=utf-8")
            if path == "/api/state":
                return self._json(session.state())
            if path == "/api/example":
                return self._json(session.example())
            if path == "/api/bench":
                st = session.bench_state
                saved = None
                if os.path.exists(RESULTS):
                    with open(RESULTS, encoding="utf-8") as fh:
                        saved = json.load(fh)
                return self._json({"running": st["running"], "progress": st["progress"], "error": st["error"], "live": st["result"], "saved": saved})
            self._send(404, b'{"error":"not found"}')

        def do_POST(self) -> None:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
            try:
                if self.path == "/api/seed":
                    return self._json(session.seed())
                if self.path == "/api/ingest":
                    return self._json(session.ingest(body["note"]))
                if self.path == "/api/calc":
                    return self._json(session.calc(body["date"], body["service"]))
                if self.path == "/api/dispute":
                    return self._json(session.explain(body["question"]))
                if self.path == "/api/bench":
                    session.start_bench(int(body.get("runs", 10)), [int(x) for x in body.get("scales", [120])])
                    return self._json({"started": True})
            except Exception as e:
                return self._json({"error": f"{type(e).__name__}: {e}"}, 400)
            self._send(404, b'{"error":"not found"}')

    return H


def serve(session: Session, host: str = "127.0.0.1", port: int = 8080) -> None:
    srv = ThreadingHTTPServer((host, port), make_handler(session))
    print(f"TipOut Ledger Agents UI on http://{host}:{port}  (backend: {session.layer.label})")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
