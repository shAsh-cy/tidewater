"""Stock PyIceberg as a black-box maintenance engine.

PyIceberg runs in its own virtual environment (``tools/pyiceberg_environment.py`` creates
it with ``ensure_environment``), driven by ``pyiceberg_driver.py`` over stdin and stdout.
What it can and cannot do, and how each operation is mapped, is recorded in docs/adr/0043;
the life of the driver process in docs/adr/0111.
"""

from __future__ import annotations

import dataclasses
import json
import shutil
import sys
import threading
from collections.abc import Mapping
from importlib import resources
from pathlib import Path
from typing import Any

from tidewater.adapters.config import CatalogConfig
from tidewater.adapters.options import cutoff_conflict, ignored_keys, refused, with_ignored
from tidewater.adapters.pyiceberg_driver import STATUS_CRASHED
from tidewater.adapters.sandbox import BlackBoxRun, ProcessResult, SandboxedSession, run_sandboxed
from tidewater.core.errors import EnvironmentProblemError
from tidewater.core.outcome import Outcome, OutcomeKind
from tidewater.core.protocols import (
    OPTION_OLDER_THAN_AGE_MS,
    OPTION_OLDER_THAN_MS,
    OPTION_OLDER_THAN_TIMESTAMP_MS,
    MaintenanceRequest,
    MaintenanceRun,
)
from tidewater.core.types import OpKind

PYICEBERG_REQUIREMENT = "pyiceberg[pyarrow,pyiceberg-core]==0.12.0"
SETUP_HINT = "create it with: uv run python tools/pyiceberg_environment.py"
_SUPPORTED: frozenset[OpKind] = frozenset({OpKind.COMPACT, OpKind.EXPIRE})
_UNSUPPORTED_REASONS: Mapping[OpKind, str] = {
    OpKind.ORPHANS: "PyIceberg 0.12.0 has no orphan file cleanup API",
    OpKind.DANGLING: "PyIceberg 0.12.0 has no API to remove dangling delete files",
}
HONOURED_OPTIONS: Mapping[OpKind, tuple[str, ...]] = {
    OpKind.COMPACT: ("allow_delete",),
    OpKind.EXPIRE: (OPTION_OLDER_THAN_TIMESTAMP_MS, OPTION_OLDER_THAN_MS, "retain_last", "allow_delete"),
}
"""Option keys the recipes read. ``retain_last`` is read only to say that this PyIceberg
version cannot honour it; ``allow_delete`` changes nothing because the recipes delete no
file. Any other key is named in the outcome reason as ignored."""
_STATUS_KINDS: Mapping[str, OutcomeKind] = {
    "committed": OutcomeKind.COMMITTED,
    "nothing-to-do": OutcomeKind.NOTHING_TO_DO,
    "conflict": OutcomeKind.CONFLICT,
    "validation": OutcomeKind.VALIDATION,
    "unsupported": OutcomeKind.UNSUPPORTED,
    "failed": OutcomeKind.FAILED,
}


def default_environment_dir() -> Path:
    return Path.home() / ".local" / "opt" / "pyiceberg-venv"


def environment_python(environment: Path) -> Path:
    return environment / "bin" / "python"


def ensure_environment(environment: Path, *, timeout_s: float = 900.0) -> Path:
    """Create the dedicated PyIceberg environment if it is missing. Returns its interpreter.

    Uses ``uv venv`` (on the interpreter that runs Tidewater) and ``uv pip install`` with the
    exact pin above. Installing downloads
    packages, so this is a setup step and is never called while importing or in a gate.
    """
    python = environment_python(environment)
    if python.is_file():
        return python
    uv = shutil.which("uv")
    if uv is None:
        raise EnvironmentProblemError("uv is needed to create the PyIceberg environment and is not on PATH")
    commands = (
        [uv, "venv", "--python", str(Path(sys.executable).resolve()), str(environment)],
        [uv, "pip", "install", "--python", str(python), PYICEBERG_REQUIREMENT],
    )
    scratch = environment.parent / f".{environment.name}-setup"
    try:
        for command in commands:
            result = run_sandboxed(
                command, sandbox=scratch, env={"UV_CACHE_DIR": str(scratch / "uv-cache")}, timeout_s=timeout_s
            )
            if result.returncode != 0:
                raise EnvironmentProblemError(f"{' '.join(command[:3])} failed: {result.tails()}")
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    return python


def driver_path() -> Path:
    """Location of the driver script shipped in this package."""
    with resources.as_file(resources.files("tidewater.adapters").joinpath("pyiceberg_driver.py")) as path:
        return Path(path)


def classify(op: OpKind, result: ProcessResult) -> Outcome:
    """Map one driver run to an outcome.

    The driver prints one JSON line with its own verdict. A timeout, a non-zero exit (an
    uncaught PyIceberg error) or output that is not that JSON line is reported as failed,
    with the output tails in the reason.
    """
    if result.timed_out:
        return Outcome(op, OutcomeKind.FAILED, reason=f"timed out; {result.tails()}")
    report = _parse_report(result)
    kind = _STATUS_KINDS.get(str(report["status"])) if report is not None else None
    if report is None or kind is None:
        return Outcome(op, OutcomeKind.FAILED, reason=f"exit {result.returncode}; {result.tails()}")
    snapshot_ids = (
        tuple(int(value) for value in report.get("snapshot_ids", ())) if kind is OutcomeKind.COMMITTED else ()
    )
    return Outcome(
        op,
        kind,
        reason=f"{report.get('detail', '')}; stderr: {result.stderr[-500:].strip()!r}",
        planned_actions=1 if kind is OutcomeKind.COMMITTED else 0,
        snapshot_ids=snapshot_ids if op is OpKind.COMPACT else (),
    )


def _parse_report(result: ProcessResult) -> dict[str, Any] | None:
    """The JSON object on the last stdout line of a driver run that exited with status 0."""
    lines = result.stdout.strip().splitlines()
    if result.returncode != 0 or not lines:
        return None
    try:
        report = json.loads(lines[-1])
    except ValueError:
        return None
    return report if isinstance(report, dict) and "status" in report else None


class PyIcebergEngine:
    """``core.protocols.MaintenanceEngine`` for stock PyIceberg in its own environment.

    Expiry takes the cutoff as ``older_than_timestamp_ms`` (or the deprecated
    ``older_than_ms``, read as a timestamp). ``older_than_age_ms`` is refused: PyIceberg's
    ``expire_snapshots().older_than`` takes an absolute time and this adapter has no clock
    to turn an age into one. A request with ``dry_run`` set is refused as well, because
    the recipes cannot preview. Any other key the recipes do not read is named in the
    outcome reason as ignored (``HONOURED_OPTIONS``).

    One driver process serves the requests of one engine object one after the other
    (docs/adr/0111). It is started at the first request, started again after a timeout or
    after it died, and killed by ``close`` or when the engine object is no longer referenced.
    A request that arrives while every driver is busy gets a driver of its own, so two runs
    of one engine object still run side by side, as they did with a process per request.
    """

    name = "pyiceberg"

    def __init__(
        self, config: CatalogConfig, sandbox: Path, *, python: Path, version: str, timeout_s: float = 600.0
    ) -> None:
        self._config = config
        self._sandbox = sandbox
        self._python = python
        self._timeout_s = timeout_s
        self._idle: list[SandboxedSession] = []
        self._lock = threading.Lock()
        self.version = version

    @staticmethod
    def discover(
        config: CatalogConfig, sandbox: Path, *, environment: Path | None = None, timeout_s: float = 600.0
    ) -> PyIcebergEngine:
        """Use the existing environment and record the PyIceberg version it reports.

        The version is asked of the driver once per sandbox and interpreter and kept in
        ``sandbox/pyiceberg-version.json``; an engine object built on a sandbox that has the
        answer starts no process until its first request.
        """
        python = environment_python(environment or default_environment_dir())
        if not python.is_file():
            raise EnvironmentProblemError(f"the PyIceberg environment is missing ({python}); {SETUP_HINT}")
        known = _recorded_version(sandbox, python)
        engine = PyIcebergEngine(config, sandbox, python=python, version=known or "unknown", timeout_s=timeout_s)
        if known is None:
            engine.warm_up()
            _record_version(sandbox, python, engine.version)
        return engine

    def capabilities(self) -> frozenset[OpKind]:
        return _SUPPORTED

    def warm_up(self) -> float:
        """Start the driver unless it runs, and wait until it has loaded PyIceberg.

        Returns the milliseconds this took, which is the launch time a comparison reports
        apart from the time of an operation. Its answer carries the version, kept as
        ``version``. Raises ``EnvironmentProblemError`` when the driver does not answer.
        """
        result = self._drive({"op": "version"})
        report = _parse_report(result)
        if report is None or "version" not in report:
            raise EnvironmentProblemError(f"cannot read the PyIceberg version: {result.tails()}")
        self.version = str(report["version"])
        return result.duration_ms

    def close(self) -> None:
        """Stop every driver that is not answering a request. The next request starts one again."""
        with self._lock:
            idle, self._idle = self._idle, []
        for session in idle:
            session.close()

    def _free_session(self) -> SandboxedSession:
        """A running driver no request is using, or a new one."""
        with self._lock:
            while self._idle:
                session = self._idle.pop()
                if session.alive:
                    return session
        return SandboxedSession(
            [str(self._python), "-I", str(driver_path())], sandbox=self._sandbox, env={}, secrets=self._config.secrets()
        )

    def _drive(self, request: Mapping[str, Any]) -> ProcessResult:
        """One request through a driver, as the result of a process that ran only it."""
        session = self._free_session()
        result = session.exchange(json.dumps(request), self._timeout_s)
        if session.alive:
            with self._lock:
                self._idle.append(session)
        report = _parse_report(result)
        if report is not None and report["status"] == STATUS_CRASHED:
            return dataclasses.replace(result, returncode=1, stdout="")
        return result

    def _execute(self, request: MaintenanceRequest) -> Outcome:
        if request.op not in _SUPPORTED:
            return Outcome(request.op, OutcomeKind.UNSUPPORTED, reason=_UNSUPPORTED_REASONS[request.op])
        if request.partitions is not None:
            reason = "the PyIceberg recipes act on the whole table, not on named partitions"
            return Outcome(request.op, OutcomeKind.UNSUPPORTED, reason=reason)
        conflict = cutoff_conflict(request.options)
        if request.options.get("dry_run"):
            conflict = "the PyIceberg recipes have no dry run: running one would commit"
        elif conflict is None and OPTION_OLDER_THAN_AGE_MS in request.options:
            conflict = (
                "the PyIceberg recipe takes an absolute expiry cutoff and this adapter has no clock: "
                "give older_than_timestamp_ms, not older_than_age_ms"
            )
        if conflict is not None:
            return refused(request.op, conflict)
        payload = {
            "op": request.op.value,
            "table": request.table,
            "catalog_name": self._config.catalog_name,
            "properties": self._config.pyiceberg_properties(),
            "options": dict(request.options),
        }
        ignored = ignored_keys(request.options, (*HONOURED_OPTIONS[request.op], "dry_run"))
        return with_ignored(classify(request.op, self._drive(payload)), ignored)

    def start(self, request: MaintenanceRequest) -> MaintenanceRun:
        return BlackBoxRun(lambda: self._execute(request))


def _version_file(sandbox: Path) -> Path:
    return sandbox / "pyiceberg-version.json"


def _recorded_version(sandbox: Path, python: Path) -> str | None:
    """The version an earlier engine object read in this sandbox from the same interpreter."""
    try:
        recorded = json.loads(_version_file(sandbox).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(recorded, dict) or recorded.get("python") != str(python):
        return None
    version = recorded.get("version")
    return version if isinstance(version, str) else None


def _record_version(sandbox: Path, python: Path, version: str) -> None:
    sandbox.mkdir(parents=True, exist_ok=True)
    _version_file(sandbox).write_text(json.dumps({"python": str(python), "version": version}), encoding="utf-8")
