"""The runner of the beginner guide, and the guide as it is in this checkout."""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Iterator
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
git status
```

```text
...
nothing to commit, working tree clean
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
        ("exit code 2", "exit code 6", False),
        ("exit code 2...", "exit code 25", False),
        ("1 of 1 searches", "1 of 5 searches", False),
        ("found in 1 of 1", "found in 11 of 1", False),
        ("1 of 1 | 10", "1 of 1 | 12", True),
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
        (CHANGE.replace("git status\n", ""), "needs an edit, a proof, and an undo"),
        (CHANGE.replace("nothing to commit, working tree clean\n", ""), "needs an edit, a proof, and an undo"),
        (CHANGE.replace("Change 1", "Problem 1").replace("git status\n", ""), "needs an edit, a proof, and an undo"),
        ("# G\n\n~~~sh\nx\n", "docs/BEGINNERS.md:3: a fence"),
        ("````sh\nx\n", "docs/BEGINNERS.md:1: a fence"),
        ("- one:\n\n  ```sh\n", "docs/BEGINNERS.md:3: a fence"),
        ("- ```sh\n", "docs/BEGINNERS.md:1: a fence"),
        ("> ```sh\n", "docs/BEGINNERS.md:1: a fence"),
        ("```sh\nx\n```\n\n```sh\nx\n", "docs/BEGINNERS.md:5: a fence"),
        ("Do this:\n\n    rm x\n", "docs/BEGINNERS.md:3: code by indentation"),
        ("Do this:\n\n\trm x\n", "docs/BEGINNERS.md:3: code by indentation"),
    ],
)
def test_a_guide_that_cannot_be_tested_is_refused(text: str, problem: str) -> None:
    (found,) = TOOL.problems_in(text)
    assert problem in found


def test_a_fence_that_is_closed_by_a_longer_one_is_refused() -> None:
    text = "```sh\nx\n````\n\n```sh\ny\n```\n"
    assert any("docs/BEGINNERS.md:3: a fence" in found for found in TOOL.problems_in(text))


def test_code_in_a_block_may_be_indented() -> None:
    assert TOOL.problems_in("```sh\nif true; then\n    ls\nfi\n```\n") == []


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
        ("cat word.txt\n", "cat word.txt\ntouch new.txt\n", "the output is not the one shown"),
        ("git restore word.txt\n", "git add word.txt\n", "the output is not the one shown"),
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
        ("echo ready at 81", 1),
        ("echo ready at 81; sleep 0.3; exit 3", 3),
        ("trap 'exit 5' INT; echo ready at 81; while true; do sleep 0.1; done", 5),
        ("trap 'exit 130' INT; echo ready at 81; while true; do sleep 0.1; done", 0),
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
    assert TOOL.reader_environment(environment) == {"PATH": "/usr/bin", "HOME": "/h", "TERM": "dumb", "BROWSER": "true"}


def test_times_go_into_the_table_of_the_guide(repository: Path) -> None:
    TOOL.GUIDE.write_text("a\n<!-- generated:guide-times -->\n<!-- /generated:guide-times -->\nb\n", encoding="utf-8")
    TOOL.record({"Set it up": 61.4, "Look": 0.2, "Problem 1: x": 9.0})
    text = TOOL.GUIDE.read_text(encoding="utf-8")
    assert "| Set it up | 61 s |" in text
    assert "Look" not in text
    assert "Problem" not in text


def placement_of(edit: str, directory: Path) -> str:
    """What git says about an edit that does not fit, or that fits at another line than it names."""
    command = ["git", "apply", "--check", "--verbose", "-"]
    environment = {"PATH": os.environ["PATH"], "LC_ALL": "C"}
    done = subprocess.run(
        command, check=False, input=edit, capture_output=True, text=True, cwd=directory, env=environment
    )
    if done.returncode or "offset" in done.stderr:
        return done.stderr
    return "".join(misplaced(edit, directory))


def misplaced(edit: str, directory: Path) -> Iterator[str]:
    """The places whose old lines are not at the number after ``@@ -``, where a reader looks. Git ignores it."""
    for part in re.split(r"^--- a/", edit, flags=re.MULTILINE)[1:]:
        lines = (directory / part.partition("\n")[0]).read_text(encoding="utf-8").splitlines()
        for start, body in re.findall(r"^@@ -(\d+).*\n((?:[-+ ].*\n?|\n)*)", part, flags=re.MULTILINE):
            old = [line[1:] for line in body.splitlines() if not line.startswith("+")]
            first = int(start) - 1
            if lines[first : first + len(old)] != old:
                yield f"the old lines are not at line {start}\n"


def test_an_edit_that_names_the_wrong_line_is_seen(repository: Path) -> None:
    Path("word.txt").write_text("a\na\na\nb\nold\nz\n", encoding="utf-8")
    edit = "--- a/word.txt\n+++ b/word.txt\n@@ -%d,3 +%d,3 @@\n b\n-old\n+new\n z\n"
    assert placement_of(edit % (4, 4), repository) == ""
    assert "offset" in placement_of(edit % (2, 2), repository)
    assert placement_of(edit % (2, 4), repository) == "the old lines are not at line 2\n"
    assert "does not apply" in placement_of(edit.replace("old", "other") % (4, 4), repository)


def test_the_guide_can_be_tested_and_its_edits_apply() -> None:
    """The commands run in ``make guide-test``. An edit that no longer fits the code shows here at once."""
    text = (REPOSITORY / TOOL.GUIDE).read_text(encoding="utf-8")
    blocks = TOOL.blocks_of(text)
    assert TOOL.problems_in(text) == []
    assert len({block.heading for block in blocks if TOOL.CHANGE.match(block.heading)}) == 5
    for block in blocks:
        if block.language == "diff":
            assert placement_of(block.body, REPOSITORY) == "", block.place
