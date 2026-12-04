"""Stand-ins for the stack binaries, run as real child processes by the stack tests.

Usage: ``fake_service.py ROLE [ARGS...]``. Behaviour switches are read from
``$HOME/fake-control.json`` (the stack sets HOME to its state root) and every HTTP request
the fake catalog receives is appended to ``$HOME/fake-requests.jsonl``.
"""

from __future__ import annotations

import json
import os
import signal
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

HOME = Path(os.environ.get("HOME", "."))


def control() -> dict[str, Any]:
    path = HOME / "fake-control.json"
    return dict(json.loads(path.read_text())) if path.is_file() else {}


class Handler(BaseHTTPRequestHandler):
    role = "versitygw"
    bootstrapped = False

    def log_message(self, format: str, *args: object) -> None:
        del format, args

    def _reply(self, status: int, body: object = None) -> None:
        payload = b"" if body is None else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _serve(self) -> None:
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.role == "versitygw":
            self._reply(403, {"error": "AccessDenied"})
            return
        body = json.loads(raw) if raw else None
        with (HOME / "fake-requests.jsonl").open("a") as log:
            log.write(json.dumps({"method": self.command, "path": self.path, "body": body}) + "\n")
        self._catalog(self.command, self.path.split("?", 1)[0], body)

    do_GET = do_POST = do_DELETE = _serve  # noqa: N815 (names fixed by the base class)

    def _catalog(self, method: str, path: str, body: Any) -> None:
        flags = control()
        if path == "/health":
            self._reply(503 if flags.get("unhealthy") else 200, {"health": "ok"})
        elif path == "/management/v1/info":
            self._reply(500 if flags.get("info_fail") else 200, {"bootstrapped": Handler.bootstrapped})
        elif path == "/management/v1/bootstrap":
            Handler.bootstrapped = True
            self._reply(500 if flags.get("bootstrap_fail") else 204)
        elif path == "/management/v1/warehouse":
            if flags.get("warehouse_fail"):
                self._reply(400, {"error": "bad storage profile"})
            else:
                self._reply(201, {"warehouse-id": f"wid-{body['warehouse-name']}"})
        elif method == "GET" and path.endswith("/namespaces"):
            self._reply(500 if flags.get("list_fail") else 200, {"namespaces": [["ns"], ["a", "b"]]})
        elif method == "DELETE":
            failing = flags.get("delete_fail", "")
            self._reply(409 if failing and failing in path else 204)
        else:
            self._reply(404)


def serve(role: str, port: int) -> None:
    Handler.role = role
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    signal.signal(signal.SIGTERM, lambda *_: os._exit(0))
    server.serve_forever()


def main(argv: list[str]) -> int:  # noqa: C901 (one branch per role keeps the roles readable)
    role, args = argv[0], argv[1:]
    flags = control()
    if role == "initdb":
        data = Path(args[args.index("-D") + 1])
        data.mkdir(parents=True, exist_ok=True)
        (data / "PG_VERSION").write_text("19\n")
        return 0
    if role == "pg_isready":
        return 1 if flags.get("postgres_not_ready") else 0
    if role == "createdb":
        marker = HOME / "fake-db-created"
        if marker.exists():
            sys.stderr.write('createdb: error: database "lakekeeper" already exists\n')
            return 1
        marker.write_text("1")
        return 0
    if role == "postgres":
        signal.signal(signal.SIGINT, lambda *_: os._exit(0))
        if flags.get("postgres_ignores_signals"):
            signal.signal(signal.SIGINT, signal.SIG_IGN)
        while True:
            time.sleep(3600)
    if role == "versitygw":
        serve(role, int(args[args.index("--port") + 1].rsplit(":", 1)[1]))
        return 0
    if role == "lakekeeper" and args == ["migrate"]:
        sys.stderr.write("fake migrate\n")
        return 1 if flags.get("migrate_fail") else 0
    if role == "lakekeeper" and args == ["serve"]:
        if flags.get("catalog_crash"):
            sys.stderr.write("fake catalog crashed on purpose\n")
            return 3
        serve(role, int(os.environ["LAKEKEEPER__LISTEN_PORT"]))
        return 0
    sys.stderr.write(f"unknown fake role {argv}\n")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
