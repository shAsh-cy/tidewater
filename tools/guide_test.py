"""Run the commands of docs/BEGINNERS.md in a fresh clone and compare what they print.

The guide is the only source. A block in ``sh`` is run, a block in ``diff`` is applied with
``git apply``, and a block in ``text`` is the output of the command block before it. A command
block is left out only when the paragraph above it starts with ``Not tested:`` or ``Not run by the
test:`` and gives the reason, which the reader sees too. When that paragraph starts with ``Runs until you
press Ctrl and C`` the command is stopped that way once it has printed what the guide shows.

In an expected output a line ``...`` stands for any lines, ``...`` inside a line for any
characters, and a number for any number, except that zero is only equal to zero.

The clone holds the last commit. Changes that are not committed are not tested. With ``--record``
the times of a passing run are written into the table of the guide.
"""

from __future__ import annotations

import argparse
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from collections.abc import Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, replace
from pathlib import Path
from typing import IO

from tidewater.cli.common import add_summary_argument, write_summary
from tidewater.report.tables import markdown_table, replace_regions

GUIDE = Path("docs/BEGINNERS.md")
TIMES_REGION = "guide-times"
BLOCK_LIMIT_S = 1800
STOP_LIMIT_S = 20
"""How long a command may take to end after Ctrl and C."""
STATUS_TOO_LONG = 124
COMMANDS = ("sh", "powershell")
CHANGE = re.compile(r"Change \d")
"""The headings of the worked changes. Each has an edit, a proof and an undo."""
PROBLEM = re.compile(r"Problem \d")
UNDO = "git diff --exit-code"
LEFT_OUT = re.compile(r"Not (?:tested|run by the test):\s*(\S.*)", re.DOTALL)
RUNS_ON = "Runs until you press Ctrl and C"
FENCE = re.compile(r"^```(\w*)[^\n]*\n(.*?)^```$", re.MULTILINE | re.DOTALL)
HEADING = re.compile(r"^#+ (.+)$", re.MULTILINE)
NUMBER = re.compile(r"(?<![\w.])\d+(?:[.,:]\d+)*(?!\w)")
ANY_NUMBER = r"(?=[\d.,:]*[1-9])\d+(?:[.,:]\d+)*"
ZERO = r"0+(?:[.,:]0+)*"
COLOUR = re.compile(r"\x1b\[[\d;]*m")
KEPT_VARIABLES = ("HOME", "USER", "LANG", "TMPDIR")


@dataclass(frozen=True, slots=True)
class Block:
    heading: str
    line: int
    language: str
    body: str
    left_out: str | None = None
    """Why the block is not run."""
    output: str | None = None
    """What the guide says the block prints."""
    runs_on: bool = False
    """Whether the block goes on until it is stopped."""

    @property
    def place(self) -> str:
        return f"{GUIDE}:{self.line} ({self.heading})"


def blocks_of(text: str) -> list[Block]:
    """The command blocks and edits of the guide in their order, each with its output."""
    found: list[Block] = []
    end, heading = 0, ""
    for match in FENCE.finditer(text):
        before = text[end : match.start()]
        end = match.end()
        headings = HEADING.findall(before)
        heading = headings[-1] if headings else heading
        above = before.strip().rpartition("\n\n")[2]
        reason = LEFT_OUT.match(above)
        block = Block(
            heading,
            text.count("\n", 0, match.start()) + 1,
            match[1],
            match[2],
            left_out=reason[1] if reason else None,
            runs_on=above.startswith(RUNS_ON),
        )
        shown = block.language == "text" and found and found[-1].output is None and not headings
        if shown and found[-1].language in COMMANDS:
            found[-1] = replace(found[-1], output=block.body)
        else:
            found.append(block)
    return found


def problems_in(blocks: Sequence[Block]) -> list[str]:
    """What keeps the guide from being tested as it is written."""
    found = []
    changes: dict[str, list[Block]] = defaultdict(list)
    for block in blocks:
        if CHANGE.match(block.heading):
            changes[block.heading].append(block)
        if block.language == "text":
            found.append(f"{block.place}: an output without a command block before it")
        elif block.language not in (*COMMANDS, "diff"):
            found.append(f"{block.place}: no rule for a block in {block.language or 'no language'}")
        elif block.language == "powershell" and block.left_out is None:
            found.append(f"{block.place}: a PowerShell block cannot run here and gives no reason")
        elif block.runs_on and block.output is None:
            found.append(f"{block.place}: runs until it is stopped, and no output says when it is ready")
    for heading, parts in changes.items():
        run = [block for block in parts if block.language == "sh" and block.left_out is None]
        if not any(block.language == "diff" for block in parts) or len(run) < 2 or UNDO not in run[-1].body:
            found.append(f"{heading}: needs an edit, a proof, and an undo that ends with `{UNDO}`")
    return found


def _piece_pattern(piece: str) -> str:
    if piece == "...":
        return ".*"
    if NUMBER.fullmatch(piece):
        return ANY_NUMBER if re.search("[1-9]", piece) else ZERO
    return re.escape(piece)


def _line_pattern(line: str) -> str:
    if line.strip() == "...":
        return r"(?:.*\n)*?"
    pieces = re.split(rf"(\.\.\.|{NUMBER.pattern})", line)
    return "".join(map(_piece_pattern, pieces)) + r"\n"


def _lines(text: str) -> list[str]:
    return [line.rstrip() for line in COLOUR.sub("", text).splitlines() if line.strip()]


def fits(expected: str, actual: str) -> bool:
    """Whether the output is the one the guide shows. Blank lines and colours do not count."""
    pattern = "".join(_line_pattern(line) for line in _lines(expected))
    return re.fullmatch(pattern, "".join(f"{line}\n" for line in _lines(actual))) is not None


def reader_environment(environment: Mapping[str, str]) -> dict[str, str]:
    """What a new terminal has: nothing of the gate or of the virtual environment around this run."""
    kept = {name: environment[name] for name in KEPT_VARIABLES if name in environment}
    own = environment.get("VIRTUAL_ENV", "")
    paths = [path for path in environment["PATH"].split(os.pathsep) if not own or not path.startswith(own)]
    return {**kept, "PATH": os.pathsep.join(paths), "TERM": "dumb"}


class Terminal:
    """Runs one block after the other. The directory and the variables of a block stay for the next."""

    def __init__(self, directory: Path, state: Path, environment: Mapping[str, str]) -> None:
        self._directory = directory
        self._state = state
        self._environment = {**environment, "GUIDE_STATE": str(state)}
        state.write_text("", encoding="utf-8")

    def run(self, block: Block) -> tuple[int, str]:
        """The exit status and what was printed."""
        body = f"git apply - <<'END_OF_EDIT'\n{block.body}END_OF_EDIT\n" if block.language == "diff" else block.body
        keep = '{ export -p; printf "cd %q\\n" "$PWD"; } > "$GUIDE_STATE"\n'
        script = f'set -eo pipefail\n. "$GUIDE_STATE"\n{body}{keep}'
        with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as printed:
            process = subprocess.Popen(
                ["bash", "-c", script],
                cwd=self._directory,
                env=self._environment,
                stdin=subprocess.DEVNULL,
                stdout=printed,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
            try:
                status = _stopped(process, block, printed) if block.runs_on else process.wait(BLOCK_LIMIT_S)
            except subprocess.TimeoutExpired:
                status = STATUS_TOO_LONG
            finally:
                # The whole group, so that a command that waits leaves nothing behind.
                with suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)
                process.wait()
            return status, _so_far(printed)


def _so_far(printed: IO[str]) -> str:
    # The command writes at the same place of the file, so the place is not moved.
    return os.pread(printed.fileno(), os.fstat(printed.fileno()).st_size, 0).decode("utf-8", errors="replace")


def _stopped(process: subprocess.Popen[bytes], block: Block, printed: IO[str]) -> int:
    """Press Ctrl and C once the block printed what the guide shows. Zero when it ends after that."""
    deadline = time.monotonic() + BLOCK_LIMIT_S
    while not fits(block.output or "", _so_far(printed)):
        if process.poll() is not None:
            return process.returncode or 1
        if time.monotonic() > deadline:
            return STATUS_TOO_LONG
        time.sleep(0.2)
    os.killpg(process.pid, signal.SIGINT)
    process.wait(STOP_LIMIT_S)
    return 0


def failure_of(block: Block, status: int, printed: str) -> str | None:
    if status:
        return f"{block.place}: exit code {status}\n{printed}"
    if block.output is not None and not fits(block.output, printed):
        return f"{block.place}: the output is not the one shown\n--- shown\n{block.output}--- printed\n{printed}"
    return None


def run_all(blocks: Sequence[Block], terminal: Terminal) -> tuple[dict[str, float], list[str]]:
    """The seconds spent under each heading, and the failures. Nothing runs after a command that failed."""
    seconds: dict[str, float] = defaultdict(float)
    failures: list[str] = []
    for block in blocks:
        if block.left_out is not None:
            print(f"   not run  {block.place}: {' '.join(block.left_out.split())}")
            continue
        started = time.monotonic()
        status, printed = terminal.run(block)
        took = time.monotonic() - started
        seconds[block.heading] += took
        failure = failure_of(block, status, printed)
        print(f"{took:8.1f} s  {block.place}: {'ok' if failure is None else 'FAILED'}", flush=True)
        if failure is not None:
            failures.append(failure)
        if status:
            break
    return seconds, failures


def record(seconds: Mapping[str, float]) -> None:
    """The table of times. Nobody plans time for a problem, so those are left out."""
    rows = [(heading, f"{took:.0f} s") for heading, took in seconds.items() if took >= 1 and not PROBLEM.match(heading)]
    table = markdown_table(("Part of the guide", "Time of its commands"), rows)
    text = GUIDE.read_text(encoding="utf-8")
    GUIDE.write_text(replace_regions(text, lambda name: table if name == TIMES_REGION else None), encoding="utf-8")


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(description="Run the commands of the beginner guide in a fresh clone.")
    parser.add_argument("--record", action="store_true", help="write the times of a passing run into the guide")
    add_summary_argument(parser)
    args = parser.parse_args(argv)
    # A run started in the background ignores Ctrl and C, and so would every command it starts.
    signal.signal(signal.SIGINT, signal.default_int_handler)
    with tempfile.TemporaryDirectory(prefix="tidewater-guide-") as scratch:
        clone = Path(scratch) / "tidewater"
        subprocess.run(["git", "clone", "--quiet", ".", str(clone)], check=True)
        blocks = blocks_of((clone / GUIDE).read_text(encoding="utf-8"))
        failures = problems_in(blocks)
        if not failures:
            terminal = Terminal(clone, Path(scratch) / "state", reader_environment(os.environ))
            seconds, failures = run_all(blocks, terminal)
    if failures:
        print("\n".join(["guide-test: failed", *failures]))
        return 1
    left_out = sum(block.left_out is not None for block in blocks)
    write_summary(args.summary, {"blocks run": len(blocks) - left_out, "blocks not run": left_out})
    if args.record:
        record(seconds)
    print(f"guide-test: {len(blocks) - left_out} blocks run, {left_out} not run")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
