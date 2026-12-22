"""Record the terminal session that the landing page shows.

Runs the command in an empty directory and writes it, its output and the commit to
``web/src/landing/session.json``. ``tests/tools/test_record_session.py`` runs the command again
and compares, so the page cannot show an output that the tool no longer has.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
SESSION = REPOSITORY / "web" / "src" / "landing" / "session.json"
COMMAND = "tidewater check --scenario fragment-and-heal"


def run(command: str) -> list[str]:
    """The lines a command of this package prints. A command that fails is an error."""
    program, *arguments = command.split()
    with tempfile.TemporaryDirectory() as empty:
        done = subprocess.run(
            [str(Path(sys.executable).parent / program), *arguments],
            cwd=empty,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            check=True,
        )
    return done.stdout.splitlines()


def main() -> None:
    # The last commit that changed the tool. One that changes only the site prints the same.
    head = subprocess.run(
        ["git", "log", "-1", "--format=%h", "--abbrev=12", "--", "src/tidewater"],
        cwd=REPOSITORY,
        capture_output=True,
        text=True,
        check=True,
    )
    session = {"command": COMMAND, "output": run(COMMAND), "commit": head.stdout.strip()}
    SESSION.write_text(json.dumps(session, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
