"""The text check, and its search for the home directory of a user."""

from __future__ import annotations

import gzip
import subprocess
from pathlib import Path

import pytest

from tests.tools.loading import REPOSITORY, load_tool

CHECK = load_tool("check_text")
HOME = "/".join(["", "home", "someone", "x"])
WINDOWS_HOME = "/".join(["", "mnt", "c", "Users", "x"])


@pytest.mark.parametrize("line", [f"see {HOME}", f'"{HOME}"', WINDOWS_HOME, WINDOWS_HOME.lower()])
def test_a_home_directory_is_found(line: str) -> None:
    assert CHECK.home_paths_in("a.md", f"first\n{line}\n") == ["a.md:2: home directory of a user"]


@pytest.mark.parametrize("separator", ["/", "\\", "\\\\"])
def test_a_windows_home_with_its_drive_letter_is_found(separator: str) -> None:
    line = separator.join(["C:", "Users", "someone", "x"])
    assert CHECK.home_paths_in("a.md", line) == ["a.md:1: home directory of a user"]


@pytest.mark.parametrize("end", ["", " ", '"', ":"])
def test_a_home_directory_with_nothing_below_it_is_found(end: str) -> None:
    line = f"cwd={HOME.removesuffix('/x')}{end}"
    assert CHECK.home_paths_in("a.md", line) == ["a.md:1: home directory of a user"]


@pytest.mark.parametrize("line", ["$HOME/.local", "~/code", "/home/<user>/", "the /home directory", "/srv/home"])
def test_other_paths_are_not(line: str) -> None:
    assert CHECK.home_paths_in("a.md", line) == []


@pytest.mark.parametrize("before", ["/srv", "https://host", "s3:/", "https://host/x-a"])
def test_a_directory_called_home_elsewhere_is_not(before: str) -> None:
    assert CHECK.home_paths_in("a.md", f"{before}{HOME}/") == []


def test_a_home_directory_in_a_file_url_or_with_escaped_slashes_is_found() -> None:
    for line in (f"file://{HOME}", HOME.replace("/", "\\/")):
        assert CHECK.home_paths_in("a.md", line) != [], line


@pytest.mark.parametrize("before", ["\\u003d", "%3D", "\\r", "\\n", "-I"])
def test_an_escape_or_a_flag_hides_neither_form_of_a_home_directory(before: str) -> None:
    for home in (HOME, "/".join(["C:", "Users", "someone"])):
        assert CHECK.home_paths_in("evidence/a.json", f'"at {before}{home}"') != [], home


@pytest.mark.parametrize("before", ["\\n", "\\t", "-I", "-L"])
def test_a_home_directory_after_an_escape_or_a_flag_is_found(before: str) -> None:
    """A stack trace in a JSON file has the two characters of an escaped line break before the path."""
    assert CHECK.home_paths_in("evidence/a.json", f'"trace{before}{HOME}/a.py"') != []


def test_generated_files_are_searched_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "evidence").mkdir()
    (tmp_path / "evidence" / "a.json").write_text(f'{{"reason": "{HOME}"}}', encoding="utf-8")
    (tmp_path / "evidence" / "raw.jsonl.gz").write_bytes(gzip.compress(f"{{}}\n{HOME}\n".encode()))
    subprocess.run(["git", "add", "."], check=True)
    assert CHECK.main() == 1
    assert capsys.readouterr().out.splitlines() == [
        "evidence/a.json:1: home directory of a user",
        "evidence/raw.jsonl.gz:2: home directory of a user",
    ]


@pytest.mark.model
def test_the_repository_is_clean(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.chdir(REPOSITORY)
    assert CHECK.main() == 0, capsys.readouterr().out
