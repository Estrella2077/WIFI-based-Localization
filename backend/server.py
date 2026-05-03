from __future__ import annotations

import json
import mimetypes
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

from .service import PositioningService
from .simulator import Simulator


STATIC_DIR = Path(__file__).resolve().parent / "static"


def json_response(handler: BaseHTTPRequestHandler, payload: dict, status: int = 200) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(body)


def read_json_body(handler: BaseHTTPRequestHandler) -> dict:
    length = int(handler.headers.get("Content-Length", "0"))
    if length <= 0:
        return {}
    body = handler.rfile.read(length)
    return json.loads(body.decode("utf-8"))


def build_handler(service: PositioningService, simulator: Simulator) -> type[BaseHTTPRequestHandler]:
    class AppHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):  # noqa: A003
            return

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path == "/api/state":
                json_response(self, service.snapshot())
                return
            self._serve_static(parsed.path)

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            try:
                payload = read_json_body(self)
            except json.JSONDecodeError:
                json_response(self, {"error": "invalid_json"}, status=400)
                return

            routes: dict[str, Callable[[dict], dict]] = {
                "/api/ingest/anchor": lambda data: service.ingest_anchor_heartbeat(data),
                "/api/ingest/scan": lambda data: service.ingest_scan(data),
                "/api/sim/start": lambda data: self._start_simulator(),
                "/api/sim/stop": lambda data: self._stop_simulator(),
                "/api/truth": lambda data: self._set_truth(data),
            }
            handler = routes.get(parsed.path)
            if handler is None:
                json_response(self, {"error": "not_found"}, status=404)
                return
            try:
                result = handler(payload)
            except KeyError as exc:
                json_response(self, {"error": f"missing_field:{exc.args[0]}"}, status=400)
                return
            json_response(self, result)

        def _start_simulator(self) -> dict:
            simulator.start()
            return {"ok": True, "simulator_running": True}

        def _stop_simulator(self) -> dict:
            simulator.stop()
            return {"ok": True, "simulator_running": False}

        def _set_truth(self, payload: dict) -> dict:
            tag_id = payload.get("tag_id", service.config.tag_id)
            x = payload.get("x")
            y = payload.get("y")
            service.set_manual_truth(tag_id, x, y)
            return {"ok": True, "tag_id": tag_id, "x": x, "y": y}

        def _serve_static(self, path: str) -> None:
            requested = "index.html" if path in ("", "/") else path.lstrip("/")
            target = (STATIC_DIR / requested).resolve()
            if STATIC_DIR not in target.parents and target != STATIC_DIR / "index.html":
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            if not target.exists() or target.is_dir():
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            content_type, _ = mimetypes.guess_type(str(target))
            body = target.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", content_type or "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return AppHandler


def run_server(service: PositioningService, simulator: Simulator, host: str, port: int) -> ThreadingHTTPServer:
    handler = build_handler(service, simulator)
    server = ThreadingHTTPServer((host, port), handler)
    return server

