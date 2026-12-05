"""iceberg-go as a black-box maintenance engine, driven through its ``iceberg`` CLI.

The adapter reports what the CLI reported: its exit status and the JSON it prints decide
the outcome kind. The table is never inspected here. The mapping, with the observed output
of version 0.8.0, is recorded in docs/adr/0045.
"""

from __future__ import annotations

import json
import math
import re
import shutil
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from tidewater.adapters.config import CatalogConfig
from tidewater.adapters.options import (
    ALWAYS_ACCEPTED,
    EXPIRY_CUTOFF_KEYS,
    cutoff_conflict,
    expiry_age_ms,
    ignored_keys,
    refused,
    with_ignored,
)
from tidewater.adapters.sandbox import BlackBoxRun, ProcessResult, run_sandboxed
from tidewater.core.errors import EnvironmentProblemError, UsageError
from tidewater.core.outcome import Outcome, OutcomeKind
from tidewater.core.protocols import Clock, MaintenanceRequest, MaintenanceRun
from tidewater.core.types import OpKind

_SUBCOMMANDS: Mapping[OpKind, tuple[str, ...]] = {
    OpKind.COMPACT: ("compact", "run"),
    OpKind.EXPIRE: ("expire-snapshots",),
    OpKind.ORPHANS: ("clean-orphan-files",),
}
HONOURED_OPTIONS: Mapping[OpKind, tuple[str, ...]] = {
    OpKind.COMPACT: ("target_file_size_bytes", "rewrite_all", "sort", "partial_progress"),
    OpKind.EXPIRE: (*EXPIRY_CUTOFF_KEYS, "retain_last"),
    OpKind.ORPHANS: ("grace_ms",),
}
"""Option keys this adapter turns into a flag, per operation. Any other key is named in the
outcome reason as ignored."""
_COUNT_FIELDS: Mapping[OpKind, str] = {
    OpKind.EXPIRE: "expired_snapshot_count",
    OpKind.ORPHANS: "orphan_file_count",
}
_REWROTE = re.compile(r"Done\. Rewrote (\d+) -> (\d+) files")
_GROUPS = re.compile(r"Compacting (\d+) groups")
_NOTHING_TO_COMPACT = "No files need compaction."
_PLAN = "Compaction Plan:"
_VERSION = re.compile(r"^iceberg (v\d\S*)", re.MULTILINE)


def locate_iceberg_go(*, home: Path | None = None, search_path: str | None = None) -> Path:
    """Find the ``iceberg`` executable on PATH or where ``go install`` with GOBIN=~/.local/bin puts it."""
    found = shutil.which("iceberg", path=search_path)
    if found is not None:
        return Path(found)
    fallback = (home or Path.home()) / ".local" / "bin" / "iceberg"
    if not fallback.is_file():
        raise EnvironmentProblemError(f"the iceberg-go CLI is not installed (not on PATH, not at {fallback})")
    return fallback


def whole_seconds(duration_ms: float) -> str:
    """A Go duration in whole seconds. Rounded up, so the CLI never acts on younger things than asked."""
    return f"{max(0, math.ceil(duration_ms / 1000))}s"


def _json_lines(stdout: str) -> list[dict[str, Any]]:
    """The JSON objects the CLI printed, one per line. Lines that are not JSON objects are skipped."""
    found: list[dict[str, Any]] = []
    for line in stdout.splitlines():
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict):
            found.append(value)
    return found


def classify(op: OpKind, result: ProcessResult) -> Outcome:
    """Map one finished ``iceberg`` run to an outcome, quoting its own output in the reason.

    - timeout: failed.
    - exit 0, compaction: committed when it prints ``Done. Rewrote N -> M files``;
      nothing-to-do for ``No files need compaction.`` and for a plan without a run
      (``compact analyze``); failed when neither is present.
    - exit 0, expire and orphans: the JSON result decides. Committed when its count is above
      zero and ``dry_run`` is false, nothing-to-do otherwise; failed without a JSON result.
    - any other exit: conflict when the error names ``CommitFailedException`` (the catalog
      answered 409), failed otherwise. A commit whose answer was lost is failed, not
      conflict: the CLI cannot know whether it was applied.
    """
    if result.timed_out:
        return Outcome(op, OutcomeKind.FAILED, reason=f"timed out; {result.tails()}")
    reason = f"exit {result.returncode}; {result.tails()}"
    if result.returncode != 0:
        kind = OutcomeKind.CONFLICT if "CommitFailedException" in result.stderr else OutcomeKind.FAILED
        return Outcome(op, kind, reason=reason)
    documents = _json_lines(result.stdout)
    if op is OpKind.COMPACT:
        return _classify_compaction("\n".join(str(d.get("data", "")) for d in documents), reason)
    counted = next((d for d in documents if _COUNT_FIELDS[op] in d), None)
    if counted is None:
        return Outcome(op, OutcomeKind.FAILED, reason=f"unrecognized output; {reason}")
    changed = int(counted[_COUNT_FIELDS[op]]) > 0 and counted.get("dry_run") is False
    return Outcome(op, OutcomeKind.COMMITTED if changed else OutcomeKind.NOTHING_TO_DO, reason=reason)


def _classify_compaction(text: str, reason: str) -> Outcome:
    if _REWROTE.search(text) is not None:
        groups = _GROUPS.search(text)
        return Outcome(
            OpKind.COMPACT, OutcomeKind.COMMITTED, reason=reason, planned_actions=int(groups[1]) if groups else 1
        )
    if _NOTHING_TO_COMPACT in text or _PLAN in text:
        return Outcome(OpKind.COMPACT, OutcomeKind.NOTHING_TO_DO, reason=reason)
    return Outcome(OpKind.COMPACT, OutcomeKind.FAILED, reason=f"unrecognized output; {reason}")


class IcebergGoEngine:
    """``core.protocols.MaintenanceEngine`` for the iceberg-go CLI against a REST catalog.

    Request options used: ``target_file_size_bytes``, ``rewrite_all``, ``sort`` and
    ``partial_progress`` (compact), the expiry cutoff as ``older_than_age_ms`` or
    ``older_than_timestamp_ms`` (the deprecated ``older_than_ms`` is read as a timestamp)
    and ``retain_last`` (expire), ``grace_ms`` (orphans), ``allow_delete`` (expire and orphans
    run with ``--dry-run`` when it is false) and ``dry_run`` (compaction then runs
    ``compact analyze``). Any other key is ignored and named in the outcome reason
    (``HONOURED_OPTIONS``). The CLI has no command for dangling deletes and no partition filter.
    The storage endpoint is the one the catalog advertises for the table; only the
    credentials and the region are passed, in the environment.
    """

    name = "iceberg-go"

    def __init__(
        self,
        config: CatalogConfig,
        sandbox: Path,
        clock: Clock,
        *,
        binary: Path,
        version: str,
        timeout_s: float = 600.0,
    ) -> None:
        if config.kind != "rest":
            raise UsageError("the iceberg-go adapter drives a REST catalog")
        self._config = config
        self._sandbox = sandbox
        self._clock = clock
        self._binary = binary
        self._timeout_s = timeout_s
        self.version = version

    @staticmethod
    def discover(config: CatalogConfig, sandbox: Path, clock: Clock, *, timeout_s: float = 600.0) -> IcebergGoEngine:
        """Locate the installed ``iceberg`` CLI and record the version it reports."""
        binary = locate_iceberg_go()
        return IcebergGoEngine(
            config, sandbox, clock, binary=binary, version=read_version(binary, sandbox), timeout_s=timeout_s
        )

    def capabilities(self) -> frozenset[OpKind]:
        return frozenset(_SUBCOMMANDS)

    def _environment(self) -> dict[str, str]:
        return {
            "AWS_ACCESS_KEY_ID": self._config.s3_access_key_id,
            "AWS_SECRET_ACCESS_KEY": self._config.s3_secret_access_key,
            "AWS_REGION": self._config.s3_region,
        }

    def _compact_arguments(self, options: Mapping[str, Any]) -> list[str]:
        if options.get("dry_run"):
            return ["compact", "analyze"]
        flags = [flag for key, flag in _COMPACT_SWITCHES if options.get(key)]
        return ["compact", "run", *flags]

    def _delete_arguments(self, op: OpKind, options: Mapping[str, Any]) -> list[str]:
        arguments = [*_SUBCOMMANDS[op]]
        if op is OpKind.EXPIRE:
            age_ms = expiry_age_ms(options, self._clock.now_ms())
            if age_ms is not None:
                arguments += ["--older-than", whole_seconds(age_ms)]
            if "retain_last" in options:
                arguments += ["--retain-last", str(int(options["retain_last"]))]
        elif "grace_ms" in options:
            arguments += ["--older-than", whole_seconds(float(options["grace_ms"]))]
        dry_run = bool(options.get("dry_run")) or options.get("allow_delete") is False
        return [*arguments, "--dry-run" if dry_run else "--yes"]

    def command(self, request: MaintenanceRequest) -> list[str]:
        """The full argument list for one request. Secrets travel in the environment only."""
        options = request.options
        if request.op is OpKind.COMPACT:
            arguments = self._compact_arguments(options)
            if "target_file_size_bytes" in options:
                arguments += ["--target-file-size", str(int(options["target_file_size_bytes"]))]
        else:
            arguments = self._delete_arguments(request.op, options)
        head, flags = arguments[: len(_SUBCOMMANDS[request.op])], arguments[len(_SUBCOMMANDS[request.op]) :]
        return [
            str(self._binary),
            *head,
            request.table,
            *flags,
            *("--output", "json", "--catalog", "rest"),
            *("--uri", self._config.uri, "--warehouse", self._config.warehouse),
        ]

    def _execute(self, request: MaintenanceRequest) -> Outcome:
        if request.op not in _SUBCOMMANDS:
            reason = f"the iceberg-go CLI {self.version} has no command for {request.op.value}"
            return Outcome(request.op, OutcomeKind.UNSUPPORTED, reason=reason)
        if request.partitions is not None:
            reason = "the iceberg-go CLI has no option to restrict an operation to named partitions"
            return Outcome(request.op, OutcomeKind.UNSUPPORTED, reason=reason)
        conflict = cutoff_conflict(request.options)
        if conflict is not None:
            return refused(request.op, conflict)
        result = run_sandboxed(
            self.command(request),
            sandbox=self._sandbox,
            env=self._environment(),
            timeout_s=self._timeout_s,
            secrets=self._config.secrets(),
        )
        ignored = ignored_keys(request.options, (*HONOURED_OPTIONS[request.op], *ALWAYS_ACCEPTED))
        return with_ignored(classify(request.op, result), ignored)

    def start(self, request: MaintenanceRequest) -> MaintenanceRun:
        return BlackBoxRun(lambda: self._execute(request))


_COMPACT_SWITCHES: tuple[tuple[str, str], ...] = (
    ("rewrite_all", "--rewrite-all"),
    ("sort", "--sort"),
    ("partial_progress", "--partial-progress"),
)


def read_version(binary: Path, sandbox: Path) -> str:
    """The version ``iceberg --version`` reports, for example ``v0.8.0``."""
    result = run_sandboxed([str(binary), "--version"], sandbox=sandbox, env={}, timeout_s=60)
    match = _VERSION.search(result.stdout)
    if result.returncode != 0 or match is None:
        raise EnvironmentProblemError(f"cannot read the iceberg-go version: exit {result.returncode}; {result.tails()}")
    return match[1]
