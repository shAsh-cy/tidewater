"""Run a third-party engine as a subprocess inside a sandbox directory.

The child gets a scrubbed environment (nothing inherited: no cloud credentials, no tokens,
no user configuration), its own home, temp and cache directories under the sandbox, a
working directory inside the sandbox, and a timeout that kills its whole process group.
This is a working directory and an environment, not a kernel boundary (THREAT_MODEL T9).
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from tidewater.core.errors import EnvironmentProblemError, UsageError
from tidewater.core.outcome import Outcome
from tidewater.core.types import Phase

TAIL_CHARS = 1500
_SYSTEM_PATH = "/usr/local/bin:/usr/bin:/bin"


@dataclass(frozen=True, slots=True)
class ProcessResult:
    """What a sandboxed run produced. ``returncode`` is None when it was killed on timeout."""

    returncode: int | None
    stdout: str
    stderr: str
    timed_out: bool
    duration_ms: float

    def tails(self) -> str:
        """The ends of stdout and stderr, for ``Outcome.reason``."""
        return f"stdout: {self.stdout[-TAIL_CHARS:].strip()!r} stderr: {self.stderr[-TAIL_CHARS:].strip()!r}"


def scrubbed_environment(sandbox: Path, extra: Mapping[str, str]) -> dict[str, str]:
    """The complete environment of a sandboxed child: fixed basics plus ``extra``."""
    return {
        "PATH": _SYSTEM_PATH,
        "HOME": str(sandbox / "home"),
        "TMPDIR": str(sandbox / "tmp"),
        "XDG_CACHE_HOME": str(sandbox / "cache"),
        "XDG_CONFIG_HOME": str(sandbox / "config"),
        "LANG": "C.UTF-8",
        "TZ": "UTC",
        **extra,
    }


def redact(text: str, secrets: Sequence[str]) -> str:
    """Replace every occurrence of a secret value in captured output."""
    for secret in secrets:
        if secret:
            text = text.replace(secret, "***")
    return text


def run_sandboxed(
    argv: Sequence[str],
    *,
    sandbox: Path,
    env: Mapping[str, str],
    timeout_s: float,
    stdin: str = "",
    secrets: Sequence[str] = (),
) -> ProcessResult:
    """Run ``argv`` in ``sandbox/work`` with the scrubbed environment plus ``env``.

    Output is captured as text with ``secrets`` redacted. On timeout the process group is
    killed and ``timed_out`` is set. Raises ``EnvironmentProblemError`` when the program
    cannot be started at all.
    """
    for name in ("work", "home", "tmp", "cache", "config"):
        (sandbox / name).mkdir(parents=True, exist_ok=True)
    started = time.perf_counter_ns()
    try:
        child = subprocess.Popen(
            list(argv),
            cwd=sandbox / "work",
            env=scrubbed_environment(sandbox, env),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
    except OSError as exc:
        raise EnvironmentProblemError(f"cannot run {argv[0]}: {exc}") from exc
    timed_out = False
    try:
        stdout, stderr = child.communicate(stdin, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        timed_out = True
        with contextlib.suppress(ProcessLookupError):
            os.killpg(child.pid, signal.SIGKILL)
        stdout, stderr = child.communicate()
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(child.pid, signal.SIGKILL)
    duration_ms = (time.perf_counter_ns() - started) / 1e6
    return ProcessResult(
        returncode=None if timed_out else child.returncode,
        stdout=redact(stdout, secrets),
        stderr=redact(stderr, secrets),
        timed_out=timed_out,
        duration_ms=duration_ms,
    )


class BlackBoxRun:
    """A maintenance run that cannot be paused: one step runs the whole engine.

    ``step`` returns ``Phase.COMMIT`` after the engine has run to completion, then ``None``.
    Interleaving with a black-box engine is done from outside, with the proxy's hold gate.
    """

    def __init__(self, execute: Callable[[], Outcome]) -> None:
        self._execute = execute
        self._outcome: Outcome | None = None

    def step(self) -> Phase | None:
        if self._outcome is None:
            self._outcome = self._execute()
            return Phase.COMMIT
        return None

    def outcome(self) -> Outcome:
        if self._outcome is None:
            raise UsageError("the run has not been stepped yet")
        return self._outcome
