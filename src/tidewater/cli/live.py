"""``tidewater live``: run one scenario on this machine now and open the explorer on its result.

The result is a report like any other and the page is the built site, so nothing here draws or
judges (docs/adr/0138). The server answers this machine only, and only reads.
"""

from __future__ import annotations

import argparse
import json
import secrets
import signal
import subprocess
import sys
import tempfile
import threading
import webbrowser
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from functools import partial
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlsplit

from tidewater.cli.check import model_lines
from tidewater.cli.common import Subparsers
from tidewater.core.errors import EnvironmentProblemError, UsageError
from tidewater.harness.check import CheckOptions, CheckResult, run_check
from tidewater.harness.reference import REFERENCE_SPEC
from tidewater.harness.scenarios import PUBLISHED_SIZING, scenario_named
from tidewater.harness.timeline import Lane
from tidewater.report.build import assemble_bundle, build_summary, timestamp
from tidewater.report.documents import Evidence
from tidewater.report.validate import validate_document
from tidewater.store.clock import SystemClock

ADDRESS = "127.0.0.1"
REPORTS = "/live/"
"""Below this path nothing published lies, so the site can call the report a live run (docs/adr/0136)."""
SITE = Path("web", "dist")
EXPLORER = "/explore/"
MATRIX = "/explore/matrix/"
EXIT_INTERRUPTED = 130
"""What a shell reports for a command that Ctrl-C ended before it was done."""


def register(subparsers: Subparsers) -> None:
    parser = subparsers.add_parser("live", help="run a scenario on this machine and open the explorer on its result")
    parser.add_argument("--scenario", required=True, metavar="NAME", help="scenario to run")
    parser.add_argument("--port", type=int, default=0, help="port of the page on this machine (default: a free one)")
    parser.add_argument("--no-open", action="store_true", help="print the address and open no browser")
    parser.add_argument("--site", type=Path, default=SITE, help="the built site")
    parser.add_argument("--out", type=Path, default=Path("out"), help="directory for reproductions and failures")
    parser.set_defaults(handler=run)


class LiveServer(ThreadingHTTPServer):
    """The built site and one report, for this machine only."""

    daemon_threads = True

    def __init__(self, port: int, site: Path) -> None:
        self.report = b""
        # A path of its own: the time and the commit are in the address, and an old tab must not put
        # them over the result of a later run.
        self.report_path = f"{REPORTS}{secrets.token_hex(8)}.json"
        try:
            super().__init__((ADDRESS, port), partial(_Handler, directory=str(site)))
        except (OSError, OverflowError) as error:
            raise UsageError(f"port {port} cannot be used ({error}); leave --port out to take a free one") from error

    @property
    def origin(self) -> str:
        return f"http://{ADDRESS}:{self.server_port}"

    def handle_error(self, request: Any, client_address: Any) -> None:
        """Quiet: a browser that ends a connection early is no fault of the run in the terminal."""


class _Handler(SimpleHTTPRequestHandler):
    """Answers GET and HEAD. No other method exists here, so no page can start or delete anything."""

    server: LiveServer

    def do_GET(self) -> None:
        if not self._refused():
            super().do_GET()

    def do_HEAD(self) -> None:
        if not self._refused():
            super().do_HEAD()

    def _refused(self) -> bool:
        """Whether the request was answered here: the report, or a page of another site that found this port."""
        host = f"{ADDRESS}:{self.server.server_port}"
        if self.headers.get("Host") not in (host, f"localhost:{self.server.server_port}"):
            self.send_error(HTTPStatus.MISDIRECTED_REQUEST, "this server answers to its own address only")
            return True
        path = urlsplit(self.path).path
        if "%00" in path:
            self.send_error(HTTPStatus.NOT_FOUND)
            return True
        if path != self.server.report_path:
            return False
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(self.server.report)))
        self.end_headers()
        if self.command == "GET":
            self.wfile.write(self.server.report)
        return True

    def list_directory(self, path: Any) -> None:
        del path
        self.send_error(HTTPStatus.NOT_FOUND)

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        super().end_headers()

    def log_message(self, format: str, *args: Any) -> None:
        """Quiet: the terminal shows the run."""


def built_site(site: Path) -> Path:
    if not (site / "explore" / "index.html").is_file():
        raise EnvironmentProblemError(f"no built site in {site}; build it with: cd web && npm ci && npm run build")
    return site


def commit_of_the_code() -> str | None:
    """The commit this code is at, or None when it is not known or the code or the site has other changes."""
    source = Path(__file__).resolve().parents[1]

    def git(*arguments: str) -> str:
        done = subprocess.run(["git", "-C", str(source), *arguments], check=True, capture_output=True, text=True)
        return done.stdout.strip()

    try:
        # Installed in the environment of another project, this file lies in a repository that does not track it.
        git("ls-files", "--error-unmatch", "cli/live.py")
        changed = git("status", "--porcelain", "--", ":/src", ":/web", ":/pyproject.toml", ":/uv.lock")
        return None if changed else git("rev-parse", "HEAD")
    except (OSError, subprocess.CalledProcessError):
        return None


def progress() -> Callable[[Mapping[str, Any]], None]:
    """Tells each step on one line of a terminal, and only those of maintenance in a file."""
    in_place = sys.stdout.isatty()

    def tell(step: Mapping[str, Any]) -> None:
        line = f"  step {step['index'] + 1}: {step['by']} {step['op']}, {step['outcome']}"
        if in_place:
            print(f"\r\x1b[K{line}", end="", flush=True)
        elif step["lane"] == Lane.MAINTAINER:
            print(line, flush=True)

    return tell


def report_of(result: CheckResult, generated_at: str) -> bytes:
    """The run as a report of the format that the site reads."""
    evidence = Evidence(
        Path(),
        {"matrix": result.matrix_document(generated_at)},
        tuple(result.scenario_documents().values()),
        tuple(result.playbacks().values()),
    )
    bundle = assemble_bundle(evidence, build_summary(evidence, generated_at))
    validate_document(bundle)
    return json.dumps(bundle).encode()


def address_of(server: LiveServer, result: CheckResult, at: str, commit: str | None) -> str:
    """The time-lapse of a run that went well. Any other opens on its verdict."""
    said = {"report": server.report_path, "at": at, **({"commit": commit} if commit else {})}
    page = EXPLORER
    if result.exit_code:
        page = MATRIX
        said["run"] = f"{result.engine}/{result.scenarios[0].name}/{result.tier}"
    return f"{server.origin}{page}?{urlencode(said, safe='/')}"


def _checked(args: argparse.Namespace) -> CheckResult:
    print(f"running {args.scenario} on this machine", flush=True)
    with tempfile.TemporaryDirectory(prefix="tidewater-live-") as work_dir:
        options = CheckOptions(
            engine_specs=(REFERENCE_SPEC, REFERENCE_SPEC),
            out_dir=args.out,
            work_dir=Path(work_dir),
            # The size of the published runs: with less the files are too small to be seen.
            scale=PUBLISHED_SIZING.scale,
            row_factor=PUBLISHED_SIZING.row_factor,
            target_file_size_bytes=PUBLISHED_SIZING.target_file_size_bytes,
            on_step=progress(),
        )
        result = run_check(None, [args.scenario], 0, options=options)
    if sys.stdout.isatty():
        print("\r\x1b[K", end="")
    for line in model_lines(result):
        print(line)
    return result


@contextmanager
def _ends_like_ctrl_c() -> Iterator[None]:
    """A closed terminal or a stop from outside ends the run as Ctrl-C does, and nothing is left behind."""

    def stop(number: int, frame: object) -> None:
        del number, frame
        raise KeyboardInterrupt

    before = {number: signal.signal(number, stop) for number in (signal.SIGTERM, signal.SIGHUP)}
    try:
        yield
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)


def _served(server: LiveServer, address: str, opens: bool) -> None:
    """Answer until Ctrl-C. The browser is started beside it, because it may wait for the page."""
    if opens:
        threading.Thread(target=webbrowser.open, args=(address,), daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")


def run(args: argparse.Namespace) -> int:
    scenario_named(args.scenario)
    commit = commit_of_the_code()
    with _ends_like_ctrl_c(), LiveServer(args.port, built_site(args.site)) as server:
        try:
            result = _checked(args)
            at = timestamp(SystemClock().now_ms())
            server.report = report_of(result, at)
        except KeyboardInterrupt:
            print("\nstopped before the run was done; there is no result")
            return EXIT_INTERRUPTED
        address = address_of(server, result, at, commit)
        print(f"live run on this machine, {at}, {f'commit {commit[:7]}' if commit else 'code without a commit'}")
        print(f"open {address}")
        print("Ctrl-C stops the page", flush=True)
        _served(server, address, not args.no_open)
    return result.exit_code
