"""``tidewater live`` as its reader meets it: a page of another site, a stuck connection, a run that proves nothing."""

from __future__ import annotations

import http.client
import socket
import webbrowser
from pathlib import Path
from queue import SimpleQueue
from urllib.parse import parse_qs, urlsplit

import pytest

from tests.cli.test_live import SCENARIO, ask, server, site
from tests.harness.engines import FullRewriteEngine
from tidewater.cli import live
from tidewater.cli.main import main
from tidewater.core.outcome import Outcome, OutcomeKind
from tidewater.core.protocols import MaintenanceEngine, MaintenanceRequest, MaintenanceRun
from tidewater.harness.check import EXIT_NOT_EXERCISED
from tidewater.harness.world import EngineHandles

__all__ = ["server", "site"]


class _Nothing:
    """A run that finds nothing to do."""

    def __init__(self, request: MaintenanceRequest) -> None:
        self._request = request

    def step(self) -> None:
        return None

    def outcome(self) -> Outcome:
        return Outcome(self._request.op, OutcomeKind.NOTHING_TO_DO)


class _IdleEngine(FullRewriteEngine):
    def start(self, request: MaintenanceRequest) -> MaintenanceRun:
        return _Nothing(request)


def idle_engine(handles: EngineHandles) -> MaintenanceEngine:
    """Importable by name: it breaks nothing because it does nothing."""
    return _IdleEngine(handles, name="idle")


@pytest.mark.parametrize("path", [None, "/explore/"])
def test_a_page_of_another_site_can_neither_read_nor_frame_an_answer(server: live.LiveServer, path: str | None) -> None:
    connection = http.client.HTTPConnection(live.ADDRESS, server.server_port, timeout=10)
    connection.request("GET", path or server.report_path, headers={"Origin": "http://evil.example"})
    answer = connection.getresponse()
    answer.read()
    connection.close()
    assert answer.status == 200
    assert answer.headers["Access-Control-Allow-Origin"] is None
    assert answer.headers["Cross-Origin-Resource-Policy"] == "same-origin"
    assert answer.headers["X-Frame-Options"] == "DENY"


def test_requests_that_never_end_do_not_stop_the_page(server: live.LiveServer) -> None:
    stuck = [socket.create_connection((live.ADDRESS, server.server_port), timeout=10) for _ in range(5)]
    try:
        for connection in stuck:
            connection.sendall(b"GET /explore")
        assert ask(server, "GET", server.report_path) == (200, server.report)
    finally:
        for connection in stuck:
            connection.close()


@pytest.mark.model
def test_a_run_whose_subject_did_not_occur_is_no_pass(
    site: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    opened: SimpleQueue[str] = SimpleQueue()

    def serve(_server: live.LiveServer) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(live, "REFERENCE_SPEC", f"{__name__}:{idle_engine.__name__}")
    monkeypatch.setattr(webbrowser, "open", opened.put)
    monkeypatch.setattr(live.LiveServer, "serve_forever", serve)
    arguments = ["live", "--scenario", SCENARIO, "--site", str(site), "--out", str(tmp_path)]
    assert main(arguments) == EXIT_NOT_EXERCISED
    printed = capsys.readouterr().out
    assert "NOT EXERCISED" in printed
    assert "steps, pass" not in printed
    address = urlsplit(opened.get(timeout=10))
    assert address.path == "/explore/matrix/"
    assert parse_qs(address.query)["run"] == [f"idle/{SCENARIO}/model"]
