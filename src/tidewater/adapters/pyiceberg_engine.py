"""Stock PyIceberg as a black-box maintenance engine.

PyIceberg runs in its own virtual environment (``ensure_environment`` creates it), driven
by ``pyiceberg_driver.py`` over stdin and stdout. What it can and cannot do, and how each
operation is mapped, is recorded in docs/adr/0043.
"""

from __future__ import annotations

import json
import shutil
import sys
from collections.abc import Mapping
from importlib import resources
from pathlib import Path
from typing import Any

from tidewater.adapters.config import CatalogConfig
from tidewater.adapters.options import cutoff_conflict, ignored_keys, refused, with_ignored
from tidewater.adapters.sandbox import BlackBoxRun, ProcessResult, run_sandboxed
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
    """

    name = "pyiceberg"

    def __init__(
        self, config: CatalogConfig, sandbox: Path, *, python: Path, version: str, timeout_s: float = 600.0
    ) -> None:
        self._config = config
        self._sandbox = sandbox
        self._python = python
        self._timeout_s = timeout_s
        self.version = version

    @staticmethod
    def discover(
        config: CatalogConfig, sandbox: Path, *, environment: Path | None = None, timeout_s: float = 600.0
    ) -> PyIcebergEngine:
        """Use the existing environment and record the PyIceberg version it reports."""
        python = environment_python(environment or default_environment_dir())
        if not python.is_file():
            raise EnvironmentProblemError(f"the PyIceberg environment is missing ({python}); run ensure_environment")
        engine = PyIcebergEngine(config, sandbox, python=python, version="unknown", timeout_s=timeout_s)
        result = engine._drive({"op": "version"})
        report = _parse_report(result)
        if report is None or "version" not in report:
            raise EnvironmentProblemError(f"cannot read the PyIceberg version: {result.tails()}")
        engine.version = str(report["version"])
        return engine

    def capabilities(self) -> frozenset[OpKind]:
        return _SUPPORTED

    def _drive(self, request: Mapping[str, Any]) -> ProcessResult:
        return run_sandboxed(
            [str(self._python), "-I", str(driver_path())],
            sandbox=self._sandbox,
            env={},
            timeout_s=self._timeout_s,
            stdin=json.dumps(request),
            secrets=self._config.secrets(),
        )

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
