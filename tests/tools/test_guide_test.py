"""The runner of the beginner guide, and the guide as it is in this checkout."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tests.tools.loading import REPOSITORY, load_tool

TOOL = load_tool("guide_test")
IDENTITY = ("-c", "user.name=t", "-c", "user.email=t@example.invalid")
GUIDE = """# Guide

## First

```sh
echo "3 files, 0 errors"
```

You see:

```text
5 files, 0 errors
```

## Second

Not run by the test: it waits
for you.

```sh
sleep 1000
```
"""
CHANGE = """## Change 1: a word

```diff
--- a/word.txt
+++ b/word.txt
@@ -1 +1 @@
-old
+new
```

```sh
cat word.txt
```

```text
new
```

```sh
git restore word.txt
git diff --exit-code
```
"""


@pytest.fixture
def repository(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    subprocess.run(["git", "init", "-q"], check=True)
    Path("docs").mkdir()
    Path("word.txt").write_text("old\n", encoding="utf-8")
    return tmp_path


def run_guide(text: str, *arguments: str) -> int:
    TOOL.GUIDE.write_text(text, encoding="utf-8")
    subprocess.run(["git", "add", "."], check=True)
    subprocess.run(["git", *IDENTITY, "commit", "-qm", "guide"], check=True)
    return int(TOOL.main(arguments))


def test_blocks_have_their_heading_output_and_reason() -> None:
    first, second = TOOL.blocks_of(GUIDE)
    assert (first.heading, first.line, first.output, first.left_out) == ("First", 5, "5 files, 0 errors\n", None)
    assert (second.heading, second.left_out) == ("Second", "it waits\nfor you.")


@pytest.mark.parametrize(
    ("expected", "actual", "result"),
    [
        ("12 files", "7 files", True),
        ("0 errors", "1 errors", False),
        ("2 errors", "0 errors", False),
        ("took 1.5 s", "took 0.2 s", True),
        ("bug B09", "bug B10", False),
        ("a\n...\nz", "a\nb\nc\nz", True),
        ("a\n...\nz", "a\nz", True),
        ("a\n...\nz", "a\nb", False),
        ("a\n  ...\nz", "a\n  b\n  c\nz", True),
        ("at .../out", "at /tmp/x/out", True),
        ("a", "a\nb", False),
        ("a\n\nb", "\x1b[32ma\x1b[0m  \nb\n", True),
        ("(x)", "x", False),
    ],
)
def test_an_output_fits_what_the_guide_shows(expected: str, actual: str, result: bool) -> None:
    assert TOOL.fits(expected, actual) is result


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("```python\nx\n```\n", "no rule for a block in python"),
        ("```\nx\n```\n", "no rule for a block in no language"),
        ("```text\nx\n```\n", "an output without a command"),
        ("```powershell\nx\n```\n", "gives no reason"),
        ("Not tested:\n\n```powershell\nx\n```\n", "gives no reason"),
        ("Runs until you press Ctrl and C.\n\n```sh\nx\n```\n", "no output says when it is ready"),
        (CHANGE.replace("git diff --exit-code\n", ""), "needs an edit, a proof, and an undo"),
        (CHANGE.replace("```diff", "```sh"), "needs an edit, a proof, and an undo"),
    ],
)
def test_a_guide_that_cannot_be_tested_is_refused(text: str, problem: str) -> None:
    (found,) = TOOL.problems_in(TOOL.blocks_of(text))
    assert problem in found


def test_a_guide_runs_in_a_clone(repository: Path, capsys: pytest.CaptureFixture[str]) -> None:
    summary = repository / "out" / "guide-test.json"
    assert run_guide(GUIDE + CHANGE, "--summary", str(summary)) == 0
    printed = capsys.readouterr().out
    assert "it waits for you." in printed
    assert "guide-test: 4 blocks run, 1 not run" in printed
    assert summary.read_text(encoding="utf-8") == '{"blocks run": 4, "blocks not run": 1}\n'
    assert Path("word.txt").read_text(encoding="utf-8") == "old\n"


@pytest.mark.parametrize(
    ("old", "new", "told"),
    [
        ("0 errors\n```\n\n## Second", "1 errors\n```\n\n## Second", "the output is not the one shown"),
        ('echo "3 files, 0 errors"', "false", "exit code 1"),
        ("-old", "-other", "patch does not apply"),
        ("git restore word.txt\n", "", "exit code 1"),
        ("```sh\necho", "```bash\necho", "no rule for a block in bash"),
    ],
)
def test_a_guide_that_is_wrong_fails(
    repository: Path, capsys: pytest.CaptureFixture[str], old: str, new: str, told: str
) -> None:
    text = GUIDE + CHANGE
    assert old in text
    assert run_guide(text.replace(old, new, 1), "--summary", "out/counts.json") == 1
    assert told in capsys.readouterr().out
    assert not Path("out/counts.json").exists()


def test_directory_and_variables_stay_for_the_next_block(tmp_path: Path) -> None:
    environment = {"PATH": "/usr/bin:/bin"}
    terminal = TOOL.Terminal(tmp_path, tmp_path / "state", environment)
    first, second = TOOL.blocks_of(
        '```sh\nmkdir "a b"\ncd "a b"\nexport WORD="x y"\n```\n\n```sh\necho "$PWD $WORD"\n```\n'
    )
    assert terminal.run(first) == (0, "")
    assert terminal.run(second) == (0, f"{tmp_path}/a b x y\n")


def test_a_block_that_does_not_end_is_stopped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(TOOL, "BLOCK_LIMIT_S", 0.1)
    (block,) = TOOL.blocks_of("```sh\nsleep 1000 &\nsleep 1000\n```\n")
    status, _ = TOOL.Terminal(tmp_path, tmp_path / "state", {"PATH": "/usr/bin:/bin"}).run(block)
    assert status == 124


SERVER = """Runs until you press Ctrl and C. The address may differ.

```sh
%s
```

```text
ready at 80
...
```
"""


@pytest.mark.parametrize(
    ("command", "status"),
    [
        ("echo ready at 81; sleep 1000", 0),
        ("trap 'echo bye; exit 0' INT; echo ready at 81; while true; do sleep 0.1; done", 0),
        ("trap '' INT; echo ready at 81; while true; do sleep 0.1; done", 124),
        ("echo no", 1),
        ("echo no; exit 7", 7),
        ("echo no; sleep 1000", 124),
    ],
)
def test_a_command_that_runs_on_is_stopped_once_it_is_ready(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: str, status: int
) -> None:
    monkeypatch.setattr(TOOL, "BLOCK_LIMIT_S", 2)
    monkeypatch.setattr(TOOL, "STOP_LIMIT_S", 1)
    (block,) = TOOL.blocks_of(SERVER % command)
    terminal = TOOL.Terminal(tmp_path, tmp_path / "state", {"PATH": "/usr/bin:/bin"})
    assert terminal.run(block)[0] == status


def test_the_reader_has_nothing_of_the_environment_of_the_gate() -> None:
    environment = {"PATH": "/x/.venv/bin:/usr/bin", "VIRTUAL_ENV": "/x/.venv", "MAKEFLAGS": "k", "HOME": "/h"}
    assert TOOL.reader_environment(environment) == {"PATH": "/usr/bin", "HOME": "/h", "TERM": "dumb"}


def test_times_go_into_the_table_of_the_guide(repository: Path) -> None:
    TOOL.GUIDE.write_text("a\n<!-- generated:guide-times -->\n<!-- /generated:guide-times -->\nb\n", encoding="utf-8")
    TOOL.record({"Set it up": 61.4, "Look": 0.2, "Problem 1: x": 9.0})
    text = TOOL.GUIDE.read_text(encoding="utf-8")
    assert "| Set it up | 61 s |" in text
    assert "Look" not in text
    assert "Problem" not in text


def test_the_guide_can_be_tested_and_its_edits_apply() -> None:
    """The commands run in ``make guide-test``. An edit that no longer fits the code shows here at once."""
    blocks = TOOL.blocks_of((REPOSITORY / TOOL.GUIDE).read_text(encoding="utf-8"))
    assert TOOL.problems_in(blocks) == []
    assert len({block.heading for block in blocks if TOOL.CHANGE.match(block.heading)}) == 5
    for block in blocks:
        if block.language == "diff":
            subprocess.run(["git", "apply", "--check", "-"], input=block.body, text=True, check=True, cwd=REPOSITORY)
