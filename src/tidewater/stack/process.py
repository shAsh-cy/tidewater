"""Long-running service processes with pid files, logs and reliable shutdown.

Each service runs in its own session (process group) so that stopping it can also remove
any helper processes it forked. A pid file under the state root lets a later process find
and stop a service it did not start.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import signal
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from tidewater.core.errors import EnvironmentProblemError
from tidewater.core.protocols import Clock

_POLL_MS = 25


@dataclass(frozen=True, slots=True)
class ServiceSpec:
    """How to run one service. ``env`` is the complete environment, nothing is inherited."""

    name: str
    argv: Sequence[str]
    env: Mapping[str, str] = field(default_factory=dict)
    stop_signal: signal.Signals = signal.SIGTERM


def base_environment(home: Path) -> dict[str, str]:
    """The minimal environment every child process gets. No credentials are inherited."""
    return {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(home), "LANG": "C.UTF-8", "TZ": "UTC"}


def _tied_to_parent(argv: Sequence[str]) -> list[str]:
    """Wrap a command so the kernel sends it SIGTERM when the starting process exits.

    ``setpriv`` sets the parent-death signal and then executes the command in the same
    process, so the pid and the command line stay those of the service.
    """
    setpriv = shutil.which("setpriv")
    if setpriv is None:
        raise EnvironmentProblemError("tie_to_parent needs the setpriv tool (util-linux), which is not on PATH")
    return [setpriv, "--pdeathsig", "TERM", *argv]


def _proc_stat(pid: int) -> tuple[str, str] | None:
    """(state letter, start time in clock ticks) from /proc, or None when there is no such process."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    fields = stat.rpartition(")")[2].split()
    return fields[0], fields[19]


def _alive(pid: int, started: str | None = None) -> bool:
    """True when the process exists, is not a zombie and (if given) started at ``started``."""
    stat = _proc_stat(pid)
    return stat is not None and stat[0] != "Z" and started in (None, stat[1])


def wait_until(clock: Clock, timeout_s: float, check: Callable[[], bool]) -> bool:
    """Poll ``check()`` until it is true or ``timeout_s`` has passed on ``clock``."""
    deadline = clock.now_ms() + int(timeout_s * 1000)
    while True:
        if check():
            return True
        if clock.now_ms() >= deadline:
            return False
        clock.sleep_ms(_POLL_MS)


class ServiceProcess:
    """One service: start it, find it again through its pid file, stop it for certain."""

    def __init__(self, spec: ServiceSpec, state_root: Path, clock: Clock, *, tie_to_parent: bool = False) -> None:
        self.spec = spec
        self._clock = clock
        self._tie_to_parent = tie_to_parent
        self._run_dir = state_root / "run"
        self.pid_file = self._run_dir / f"{spec.name}.pid"
        self.log_file = state_root / "logs" / f"{spec.name}.log"
        self._child: subprocess.Popen[bytes] | None = None

    def pid(self) -> int | None:
        """Pid of the running service, or None.

        The pid file holds the pid and the process start time, so a pid that was reused by
        an unrelated process after a crash is not mistaken for the service.
        """
        if self._child is not None:
            return self._child.pid if self._child.poll() is None else None
        try:
            pid_text, started = self.pid_file.read_text(encoding="utf-8").split()
            pid = int(pid_text)
        except (OSError, ValueError):
            return None
        return pid if _alive(pid, started) else None

    def running(self) -> bool:
        return self.pid() is not None

    def start(self) -> None:
        """Start the service unless it is already running."""
        if self.running():
            return
        self._run_dir.mkdir(parents=True, exist_ok=True)
        self.log_file.parent.mkdir(parents=True, exist_ok=True)
        argv = _tied_to_parent(self.spec.argv) if self._tie_to_parent else list(self.spec.argv)
        with self.log_file.open("ab") as log:
            try:
                self._child = subprocess.Popen(
                    argv,
                    env=dict(self.spec.env),
                    cwd=self._run_dir,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
            except OSError as exc:
                raise EnvironmentProblemError(f"cannot start {self.spec.name}: {exc}") from exc
        stat = _proc_stat(self._child.pid)
        self.pid_file.write_text(f"{self._child.pid} {stat[1] if stat else 0}\n", encoding="utf-8")

    def _gone(self, pid: int) -> bool:
        if self._child is not None:
            return self._child.poll() is not None
        return not _alive(pid)

    def stop(self, timeout_s: float) -> None:
        """Stop the service: polite signal first, then SIGKILL for its whole process group."""
        pid = self.pid()
        if pid is not None:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, self.spec.stop_signal)
            wait_until(self._clock, timeout_s, lambda: self._gone(pid))
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(pid, signal.SIGKILL)
            if self._child is not None:
                self._child.wait(timeout=10)
        self._child = None
        self.pid_file.unlink(missing_ok=True)

    def log_tail(self, max_bytes: int = 2000) -> str:
        """The end of the service log, for error messages."""
        try:
            data = self.log_file.read_bytes()
        except OSError:
            return ""
        return data[-max_bytes:].decode(errors="replace")


def run_to_completion(
    name: str, argv: Sequence[str], env: Mapping[str, str], cwd: Path, timeout_s: float
) -> subprocess.CompletedProcess[str]:
    """Run a short setup command. Raises ``EnvironmentProblemError`` when it cannot run."""
    try:
        return subprocess.run(
            list(argv), env=dict(env), cwd=cwd, capture_output=True, text=True, timeout=timeout_s, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise EnvironmentProblemError(f"{name} did not run: {exc}") from exc
