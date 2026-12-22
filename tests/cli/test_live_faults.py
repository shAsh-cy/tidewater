"""Faults of ``tidewater live`` that its checker found."""

from __future__ import annotations

import http.client
import json
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.parse import SplitResult, parse_qs, urlsplit

import pytest

import tidewater
from tests.cli.test_live import read_until, site, started
from tidewater.cli import live

__all__ = ["site"]

QUICK = "ambiguous-commit"


def address_in(lines: list[str]) -> SplitResult:
    return urlsplit(next(line for line in lines if line.startswith("open ")).removeprefix("open "))


def report_at(address: SplitResult) -> tuple[int, bytes]:
    connection = http.client.HTTPConnection(address.netloc, timeout=10)
    connection.request("GET", parse_qs(address.query)["report"][0])
    answer = connection.getresponse()
    body = answer.read()
    connection.close()
    return answer.status, body


@pytest.mark.model
def test_the_address_of_an_older_run_never_shows_a_newer_one(site: Path, tmp_path: Path) -> None:
    """The bar shows the time and the commit of the address, so an old tab would put them over the new result."""
    with started(site, tmp_path / "out", "--scenario", QUICK) as first:
        older = address_in(read_until(first, "Ctrl-C"))
        status, body = report_at(older)
        assert status == 200
        assert json.loads(body)["summary"]["generated_at"] == parse_qs(older.query)["at"][0]
        first.send_signal(signal.SIGINT)
        first.wait(20)
    with started(site, tmp_path / "out", "--scenario", QUICK, "--port", str(older.port)) as second:
        read_until(second, "Ctrl-C")
        status, _body = report_at(older)
        second.send_signal(signal.SIGINT)
        second.wait(20)
    assert status == 404


def test_the_commit_of_another_project_is_not_said(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Installed in the environment of another project, the code lies in that project's repository."""
    project = tmp_path / "project"
    installed = project / ".venv" / "tidewater"
    shutil.copytree(Path(tidewater.__file__).parent, installed, ignore=shutil.ignore_patterns("__pycache__"))
    (project / ".gitignore").write_text(".venv\n", encoding="utf-8")
    who = ["-c", "user.name=someone", "-c", "user.email=someone@example.invalid"]
    for command in (["init", "-q"], ["add", ".gitignore"], [*who, "commit", "-q", "-m", "theirs"]):
        subprocess.run(["git", "-C", str(project), *command], check=True, capture_output=True)
    monkeypatch.setattr(live, "__file__", str(installed / "cli" / "live.py"))
    assert live.commit_of_the_code() is None


@pytest.mark.model
def test_a_browser_that_keeps_the_terminal_gets_the_page(site: Path, tmp_path: Path) -> None:
    """A browser in the terminal, or a script named in BROWSER, ends only after it has shown the page."""
    seen = tmp_path / "seen"
    browser = tmp_path / "browser"
    browser.write_text(
        f"#!{sys.executable}\n"
        "import sys, pathlib, urllib.request\n"
        "try:\n    said = str(urllib.request.urlopen(sys.argv[1], timeout=3).status)\n"
        "except OSError as error:\n    said = repr(error)\n"
        f"with pathlib.Path({str(seen)!r}).open('a') as file:\n    file.write(said + '\\n')\n"
        "print('browser done', flush=True)\n",
        encoding="utf-8",
    )
    browser.chmod(0o755)
    code = "import signal, sys; signal.signal(signal.SIGINT, signal.default_int_handler)\n"
    code += "from tidewater.cli.main import main; sys.exit(main(sys.argv[1:]))"
    arguments: list[Any] = ["live", "--scenario", QUICK, "--site", site, "--out", tmp_path / "out"]
    environment = {**os.environ, "BROWSER": str(browser)}
    with subprocess.Popen(
        [sys.executable, "-c", code, *arguments], stdout=subprocess.PIPE, text=True, env=environment
    ) as process:
        read_until(process, "browser done")
        process.send_signal(signal.SIGINT)
        process.wait(20)
    assert seen.read_text(encoding="utf-8").splitlines()[0] == "200"
