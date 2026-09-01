from __future__ import annotations

import json
import sqlite3
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from trend_reaper.hermes_analyst import run_hermes_analysis
from trend_reaper.research_memory import memory_summary, set_decision
from trend_reaper.research_charter import load_research_charter
ANALYST_REPORT_PATH = Path("data/hermes-research/latest.json")
DATABASE_PATH = Path("data/collector/extremes.db")
DASHBOARD_PATH = Path("dashboard/public/data/dashboard.json")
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
                charter = load_research_charter(Path.cwd())
                if report and report.get("charterHash") != charter["sha256"]:
                    # Keep the file as historical evidence, but never present a
                    # pre-transition report as the active study review.
                    report = None
                self._reply(200, report)
            except (OSError, json.JSONDecodeError):
                self._reply(500, {"error": "report_unavailable"})
            return
        if self.path == "/health":
            self._reply(200, {"service": "trend-reaper-analyst", "schemaVersion": 7, "mode": "manual_ranked_extreme_research_only", "activeContract": "extreme-turning-point-v1", "evidenceSchema": 12})
            return
        if self.path == "/memory":
            try:
                payload=json.loads(DASHBOARD_PATH.read_text(encoding="utf-8"))
                self._reply(200,memory_summary(DATABASE_PATH,payload.get("majorTrend") or {}))
            except (OSError,json.JSONDecodeError,sqlite3.Error) as exc:
                self._reply(500,{"error":"memory_unavailable","detail":str(exc)})
            return
        if self.path == "/charter":
            try:
                self._reply(200,load_research_charter(Path.cwd()))
            except (OSError,RuntimeError) as exc:
                self._reply(500,{"error":"charter_unavailable","detail":str(exc)})
            return
        self._reply(404, {"error": "not_found"})

    def do_PUT(self) -> None:
        if not self._allowed() or not self.path.startswith("/recommendations/"):
            self._reply(404,{"error":"not_found"}); return
        try:
            recommendation_id=int(self.path.rsplit("/",1)[-1]); length=int(self.headers.get("Content-Length","0"))
            if length<2 or length>1000: raise ValueError("invalid_length")
            payload=json.loads(self.rfile.read(length)); self._reply(200,set_decision(DATABASE_PATH,recommendation_id,str(payload.get("decision"))))
        except KeyError:
            self._reply(404,{"error":"recommendation_not_found"})
        except (ValueError,json.JSONDecodeError):
            self._reply(400,{"error":"invalid_payload"})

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
