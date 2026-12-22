"""``tidewater live``: a real run, its page for this machine only, and the ways it ends."""

from __future__ import annotations

import http.client
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import webbrowser
from collections.abc import Iterator
from pathlib import Path
from queue import SimpleQueue
from urllib.parse import parse_qs, urlsplit

import pytest

from tidewater.cli import live
from tidewater.cli.main import main
from tidewater.core.outcome import EXIT_ENVIRONMENT, EXIT_INVARIANT_VIOLATION, EXIT_USAGE

SCENARIO = "race-the-merge"


@pytest.fixture
def site(tmp_path: Path) -> Path:
    page = tmp_path / "site" / "explore" / "index.html"
    page.parent.mkdir(parents=True)
    page.write_text("<p>the explorer</p>", encoding="utf-8")
    return tmp_path / "site"


@pytest.fixture
def server(site: Path) -> Iterator[live.LiveServer]:
    with live.LiveServer(0, site) as running:
        running.report = b'{"kind": "bundle"}'
        thread = threading.Thread(target=running.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        yield running
        running.shutdown()
        thread.join()


def ask(server: live.LiveServer, method: str, path: str, host: str | None = None) -> tuple[int, bytes]:
    connection = http.client.HTTPConnection(live.ADDRESS, server.server_port, timeout=10)
    connection.request(method, path, headers={"Host": host} if host else {})
    answer = connection.getresponse()
    body = answer.read()
    connection.close()
    return answer.status, body


def test_the_page_and_the_report_are_served(server: live.LiveServer) -> None:
    assert ask(server, "GET", "/explore/?report=/live/report.json") == (200, b"<p>the explorer</p>")
    assert ask(server, "GET", server.report_path) == (200, server.report)
    assert ask(server, "HEAD", server.report_path) == (200, b"")
    assert ask(server, "GET", "/explore/index.html", f"localhost:{server.server_port}")[0] == 200


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE", "PATCH", "OPTIONS"])
def test_no_page_can_start_or_delete_anything(server: live.LiveServer, method: str) -> None:
    assert ask(server, method, server.report_path)[0] == 501


@pytest.mark.parametrize("path", ["/", "/../secret.txt", "/%2e%2e/secret.txt", "/missing"])
def test_nothing_outside_the_site_and_no_list_is_served(server: live.LiveServer, site: Path, path: str) -> None:
    (site.parent / "secret.txt").write_text("secret", encoding="utf-8")
    assert ask(server, "GET", path)[0] == 404


@pytest.mark.parametrize("host", ["evil.example", "evil.example:80", "127.0.0.1", "127.0.0.1:1"])
def test_a_request_under_another_name_is_refused(server: live.LiveServer, host: str) -> None:
    """A page of another site can point its own name at this machine."""
    status, body = ask(server, "GET", server.report_path, host)
    assert status == 421
    assert server.report not in body


def test_another_address_of_this_machine_finds_no_server(server: live.LiveServer) -> None:
    assert server.server_address[0] == "127.0.0.1"
    with pytest.raises(ConnectionRefusedError):
        socket.create_connection(("127.0.0.2", server.server_port), timeout=5)


def test_a_port_in_use_is_said_before_anything_runs(
    server: live.LiveServer, site: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    arguments = ["live", "--scenario", SCENARIO, "--site", str(site), "--port", str(server.server_port)]
    assert main(arguments) == EXIT_USAGE
    told = capsys.readouterr()
    assert "cannot be used" in told.err
    assert "leave --port out" in told.err
    assert told.out == ""


def test_a_missing_site_and_an_unknown_scenario_are_said_before_anything_runs(
    tmp_path: Path, site: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["live", "--scenario", SCENARIO, "--site", str(tmp_path / "none")]) == EXIT_ENVIRONMENT
    assert "npm run build" in capsys.readouterr().err
    assert main(["live", "--scenario", "nothing-like-it", "--site", str(site)]) == EXIT_USAGE
    assert "nothing-like-it" in capsys.readouterr().err


def test_code_with_other_changes_names_no_commit(monkeypatch: pytest.MonkeyPatch) -> None:
    def git(answers: dict[str, str]) -> None:
        def run(command: list[str], **_options: object) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(command, 0, stdout=answers[command[3]])

        monkeypatch.setattr(subprocess, "run", run)

    git({"ls-files": "", "status": "", "rev-parse": "abc1234\n"})
    assert live.commit_of_the_code() == "abc1234"
    git({"ls-files": "", "status": " M cli/live.py\n", "rev-parse": "abc1234\n"})
    assert live.commit_of_the_code() is None

    def no_git(*_command: object, **_options: object) -> None:
        raise FileNotFoundError("git")

    monkeypatch.setattr(subprocess, "run", no_git)
    assert live.commit_of_the_code() is None


def started(site: Path, out: Path, *more: str) -> subprocess.Popen[str]:
    code = "import signal, sys; signal.signal(signal.SIGINT, signal.default_int_handler)\n"
    code += "from tidewater.cli.main import main; sys.exit(main(sys.argv[1:]))"
    command = [sys.executable, "-c", code, "live", "--no-open", "--site", str(site), "--out", str(out), *more]
    return subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env={**os.environ})


def read_until(process: subprocess.Popen[str], beginning: str) -> list[str]:
    assert process.stdout is not None
    lines = []
    for line in process.stdout:
        lines.append(line.rstrip("\n"))
        if line.startswith(beginning):
            return lines
    raise AssertionError("\n".join(lines))


@pytest.mark.model
def test_a_real_run_is_shown_until_ctrl_c(site: Path, tmp_path: Path) -> None:
    with started(site, tmp_path / "out", "--scenario", SCENARIO) as process:
        lines = read_until(process, "Ctrl-C")
        address = urlsplit(next(line for line in lines if line.startswith("open ")).removeprefix("open "))
        said = parse_qs(address.query)
        connection = http.client.HTTPConnection(address.netloc, timeout=10)
        connection.request("GET", said["report"][0])
        report = json.loads(connection.getresponse().read())
        connection.close()
        process.send_signal(signal.SIGINT)
        assert process.wait(20) == 0
    assert any("maintainer" not in line and "compact" in line for line in lines), "no progress"
    assert f"  {SCENARIO}: {len(report['playbacks'][0]['steps'])} steps, pass" in lines
    assert any(line.startswith(f"live run on this machine, {said['at'][0]}") for line in lines)
    assert address.path == "/explore/"
    assert report["scenarios"][0]["name"] == SCENARIO
    assert report["summary"]["generated_at"] == said["at"][0]


@pytest.mark.model
def test_a_failing_run_opens_on_its_verdict_and_fails(
    site: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    opened: SimpleQueue[str] = SimpleQueue()
    monkeypatch.setattr(live, "REFERENCE_SPEC", "tests.harness.engines:skip_validation_engine")
    monkeypatch.setattr(webbrowser, "open", opened.put)

    def serve(server: live.LiveServer) -> None:
        reports.append(json.loads(server.report))
        raise KeyboardInterrupt

    reports: list[dict[str, list[dict[str, object]]]] = []
    monkeypatch.setattr(live.LiveServer, "serve_forever", serve)
    arguments = ["live", "--scenario", SCENARIO, "--site", str(site), "--out", str(tmp_path)]
    assert main(arguments) == EXIT_INVARIANT_VIOLATION
    assert "VIOLATION" in capsys.readouterr().out
    address = urlsplit(opened.get(timeout=10))
    assert address.path == "/explore/matrix/"
    engine, scenario, tier = parse_qs(address.query)["run"][0].split("/")
    [cell] = reports[0]["matrix"]["cells"]  # type: ignore[call-overload]
    assert (cell["engine"], cell["scenario"], cell["tier"]) == (engine, scenario, tier)
    assert cell["status"] == "finding"


@pytest.mark.model
def test_ctrl_c_during_the_run_ends_it_without_a_result(site: Path, tmp_path: Path) -> None:
    with started(site, tmp_path / "out", "--scenario", "fragment-and-heal") as process:
        read_until(process, "running ")
        process.send_signal(signal.SIGINT)
        printed = process.communicate(timeout=20)[0]
        assert process.returncode == live.EXIT_INTERRUPTED
    assert "there is no result" in printed
    assert "Traceback" not in printed


@pytest.mark.model
@pytest.mark.parametrize("ending", [signal.SIGTERM, signal.SIGHUP])
def test_a_stop_from_outside_during_the_run_leaves_nothing_behind(
    site: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ending: signal.Signals
) -> None:
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setenv("TMPDIR", str(scratch))
    with started(site, tmp_path / "out", "--scenario", "fragment-and-heal") as process:
        read_until(process, "  step ")
        process.send_signal(ending)
        printed = process.communicate(timeout=20)[0]
        assert process.returncode == live.EXIT_INTERRUPTED
    assert "there is no result" in printed
    assert list(scratch.glob("tidewater-live-*")) == []
