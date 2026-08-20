from __future__ import annotations

import json
import os
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from trend_reaper.hermes_analyst import run_hermes_analysis


RULES_PATH = Path("data/alert-rules.json")
ANALYST_REPORT_PATH = Path("data/hermes-research/latest.json")
ALLOWED_ORIGINS = {"http://127.0.0.1:3010", "http://localhost:3010"}
ANALYST_LOCK = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def _allowed(self) -> bool:
        return self.headers.get("Origin") in ALLOWED_ORIGINS

    def _reply(self, status: int, payload: object) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", self.headers.get("Origin", ""))
        self.send_header("Vary", "Origin")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self) -> None:
        if not self._allowed():
            self._reply(403, {"error": "origin_not_allowed"})
            return
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", self.headers["Origin"])
        self.send_header("Access-Control-Allow-Methods", "GET, PUT, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self) -> None:
        if not self._allowed():
            self._reply(404, {"error": "not_found"})
            return
        if self.path == "/analyst":
            try:
                report = json.loads(ANALYST_REPORT_PATH.read_text(encoding="utf-8")) if ANALYST_REPORT_PATH.exists() else None
                self._reply(200, report)
            except (OSError, json.JSONDecodeError):
                self._reply(500, {"error": "report_unavailable"})
            return
        if self.path != "/rules":
            self._reply(404, {"error": "not_found"})
            return
        try:
            rules = json.loads(RULES_PATH.read_text(encoding="utf-8")) if RULES_PATH.exists() else []
        except (OSError, json.JSONDecodeError):
            rules = []
        self._reply(200, rules)

    def do_PUT(self) -> None:
        if self.path != "/rules" or not self._allowed():
            self._reply(404, {"error": "not_found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 2 or length > 100_000:
                raise ValueError("invalid_length")
            rules = json.loads(self.rfile.read(length))
            if not isinstance(rules, list) or len(rules) > 50:
                raise ValueError("invalid_rules")
            RULES_PATH.parent.mkdir(parents=True, exist_ok=True)
            handle, temporary = tempfile.mkstemp(prefix="alert-rules-", suffix=".json", dir=RULES_PATH.parent)
            try:
                with os.fdopen(handle, "w", encoding="utf-8") as stream:
                    json.dump(rules, stream, indent=2)
                os.replace(temporary, RULES_PATH)
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)
            self._reply(200, {"saved": len(rules)})
        except (ValueError, json.JSONDecodeError):
            self._reply(400, {"error": "invalid_payload"})

    def do_POST(self) -> None:
        if self.path != "/analyst/run" or not self._allowed():
            self._reply(404, {"error": "not_found"})
            return
        if not ANALYST_LOCK.acquire(blocking=False):
            self._reply(409, {"error": "analysis_already_running"})
            return
        try:
            self._reply(200, run_hermes_analysis(Path.cwd()))
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            self._reply(502, {"error": "analysis_failed", "detail": str(exc)})
        finally:
            ANALYST_LOCK.release()

    def log_message(self, *_: object) -> None:
        return


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 3011), Handler).serve_forever()
