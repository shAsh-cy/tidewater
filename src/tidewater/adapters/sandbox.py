"""Run a third-party engine as a subprocess inside a sandbox directory, once or as a session.

The child gets a scrubbed environment (nothing inherited: no cloud credentials, no tokens,
no user configuration), its own home, temp and cache directories under the sandbox, a
working directory inside the sandbox, and a timeout that kills its whole process group.
This is a working directory and an environment, not a kernel boundary (THREAT_MODEL T9).
"""

from __future__ import annotations

import contextlib
import os
import select
import signal
import subprocess
import tempfile
import time
import weakref
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any

from tidewater.core.errors import EnvironmentProblemError, UsageError
from tidewater.core.outcome import Outcome
from tidewater.core.types import Phase

TAIL_CHARS = 1500
_SYSTEM_PATH = "/usr/local/bin:/usr/bin:/bin"
_SANDBOX_DIRECTORIES = ("work", "home", "tmp", "cache", "config")
_READ_BYTES = 65536
_EXIT_GRACE_S = 5.0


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


def _start(
    argv: Sequence[str], sandbox: Path, env: Mapping[str, str], *, stderr: int | IO[bytes], text: bool
) -> subprocess.Popen[Any]:
    """Start ``argv`` in ``sandbox/work`` as the leader of its own process group, with piped stdin and stdout."""
    for name in _SANDBOX_DIRECTORIES:
        (sandbox / name).mkdir(parents=True, exist_ok=True)
    try:
        return subprocess.Popen(
            list(argv),
            cwd=sandbox / "work",
            env=scrubbed_environment(sandbox, env),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=stderr,
            text=text,
            bufsize=-1 if text else 0,
            start_new_session=True,
        )
    except OSError as exc:
        raise EnvironmentProblemError(f"cannot run {argv[0]}: {exc}") from exc


def _kill_group(child: subprocess.Popen[Any]) -> None:
    with contextlib.suppress(ProcessLookupError):
        os.killpg(child.pid, signal.SIGKILL)


def run_sandboxed(
    argv: Sequence[str], *, sandbox: Path, env: Mapping[str, str], timeout_s: float, secrets: Sequence[str] = ()
) -> ProcessResult:
    """Run ``argv`` in ``sandbox/work`` with the scrubbed environment plus ``env``.

    Output is captured as text with ``secrets`` redacted. On timeout the process group is
    killed and ``timed_out`` is set. Raises ``EnvironmentProblemError`` when the program
    cannot be started at all.
    """
    started = time.perf_counter_ns()
    child = _start(argv, sandbox, env, stderr=subprocess.PIPE, text=True)
    timed_out = False
    try:
        stdout, stderr = child.communicate("", timeout=timeout_s)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_group(child)
        stdout, stderr = child.communicate()
    finally:
        _kill_group(child)
    return ProcessResult(
        returncode=None if timed_out else child.returncode,
        stdout=redact(stdout, secrets),
        stderr=redact(stderr, secrets),
        timed_out=timed_out,
        duration_ms=(time.perf_counter_ns() - started) / 1e6,
    )


def _pipe_descriptors(child: subprocess.Popen[Any]) -> tuple[int, int]:
    if child.stdin is None or child.stdout is None:
        raise EnvironmentProblemError("the sandboxed child was started without pipes")
    return child.stdin.fileno(), child.stdout.fileno()


def _end(child: subprocess.Popen[Any], stderr: IO[bytes]) -> None:
    """Kill the child's process group, reap it and release the pipes. Safe to call twice."""
    _kill_group(child)
    child.wait()
    for stream in (child.stdin, child.stdout, stderr):
        if stream is not None:
            with contextlib.suppress(OSError):
                stream.close()


class SandboxedSession:
    """A sandboxed child that stays up and answers one line on stdout for each line on stdin.

    The sandbox is the one ``run_sandboxed`` gives a child. What the child writes to stderr
    goes to an unnamed file under ``sandbox/tmp``; each exchange returns the part written
    during it, so the child must flush stderr before it answers. The child is killed with
    its process group when the session is closed or no longer referenced, and it sees the
    end of its stdin if this process dies first.
    """

    def __init__(self, argv: Sequence[str], *, sandbox: Path, env: Mapping[str, str], secrets: Sequence[str] = ()):
        (sandbox / "tmp").mkdir(parents=True, exist_ok=True)
        self._stderr: IO[bytes] = tempfile.TemporaryFile(dir=sandbox / "tmp")  # noqa: SIM115 (lives as long as the child)
        self._child = _start(argv, sandbox, env, stderr=self._stderr, text=False)
        self._stdin, self._stdout = _pipe_descriptors(self._child)
        self._secrets = tuple(secrets)
        self._pending = b""
        self._finalizer = weakref.finalize(self, _end, self._child, self._stderr)

    @property
    def pid(self) -> int:
        """The child's process id, which is also the id of its process group."""
        return self._child.pid

    @property
    def alive(self) -> bool:
        return self._finalizer.alive and self._child.poll() is None

    def close(self) -> None:
        self._finalizer()

    def exchange(self, line: str, timeout_s: float) -> ProcessResult:
        """Send one line and wait for the child's one-line answer.

        ``returncode`` is 0 when the answer arrived and the child's exit status when it ended
        without one. When nothing arrives within ``timeout_s``, or the child closed its
        stdout and stayed, the process group is killed and ``timed_out`` is set, as in
        ``run_sandboxed``. After either the session is over.
        """
        started = time.perf_counter_ns()
        mark = self._stderr.seek(0, os.SEEK_END)
        with contextlib.suppress(OSError):  # a child that is gone is reported by the read below
            os.write(self._stdin, line.encode() + b"\n")
        answer = self._read_line(started + int(timeout_s * 1e9))
        timed_out = answer is None and self._child.poll() is None
        if answer is None:
            _kill_group(self._child)
            self._child.wait()
        self._stderr.seek(mark)
        stderr = self._stderr.read().decode(errors="replace")
        stdout = (self._pending if answer is None else answer).decode(errors="replace")
        if answer is None:
            self.close()
        return ProcessResult(
            returncode=0 if answer is not None else None if timed_out else self._child.returncode,
            stdout=redact(stdout, self._secrets),
            stderr=redact(stderr, self._secrets),
            timed_out=timed_out,
            duration_ms=(time.perf_counter_ns() - started) / 1e6,
        )

    def _read_line(self, deadline_ns: int) -> bytes | None:
        """The next line of the child's stdout, or None at its end or at the deadline."""
        while b"\n" not in self._pending:
            remaining = (deadline_ns - time.perf_counter_ns()) / 1e9
            if remaining <= 0 or not select.select([self._stdout], [], [], remaining)[0]:
                return None
            chunk = os.read(self._stdout, _READ_BYTES)
            if not chunk:
                # Its stdout ended. A child that is exiting gets a moment to do so, so that its
                # own status is reported; one that stays is killed by the caller.
                with contextlib.suppress(subprocess.TimeoutExpired):
                    self._child.wait(timeout=_EXIT_GRACE_S)
                return None
            self._pending += chunk
        answer, _, self._pending = self._pending.partition(b"\n")
        return answer + b"\n"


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
