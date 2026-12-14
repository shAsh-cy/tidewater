"""Zamboni as a black-box maintenance engine, driven through its ``zamboni`` CLI.

The adapter reports what Zamboni reported: the exit status and the summary line it prints
decide the outcome kind. The table is never inspected here. The mapping, with the observed
output of version 0.8.1, is recorded in docs/adr/0042.
"""

from __future__ import annotations

import math
import re
import shutil
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from tidewater.adapters.cli_engine import CliEngine
from tidewater.adapters.config import CatalogConfig
from tidewater.adapters.options import EXPIRY_CUTOFF_KEYS, expiry_age_ms
from tidewater.adapters.sandbox import ProcessResult
from tidewater.core.errors import EnvironmentProblemError
from tidewater.core.outcome import Outcome, OutcomeKind
from tidewater.core.protocols import MaintenanceRequest
from tidewater.core.types import OpKind
from tidewater.engine.config import DAY_MS

_SUBCOMMANDS: Mapping[OpKind, str] = {
    OpKind.COMPACT: "compact",
    OpKind.EXPIRE: "expire",
    OpKind.ORPHANS: "remove-orphans",
    OpKind.DANGLING: "remove-dangling-deletes",
}
HONOURED_OPTIONS: Mapping[OpKind, tuple[str, ...]] = {
    OpKind.COMPACT: ("target_file_size_bytes", "min_input_files", "skip_partitions_newer_than_windows"),
    OpKind.EXPIRE: (*EXPIRY_CUTOFF_KEYS, "retain_last"),
    OpKind.ORPHANS: ("grace_ms",),
    OpKind.DANGLING: (),
}
"""Option keys this adapter turns into a flag, per operation. Any other key is named in the
outcome reason as ignored."""
_WORK_DONE: Mapping[OpKind, re.Pattern[str]] = {
    OpKind.COMPACT: re.compile(r"rewrote (\d+) file\(s\)"),
    OpKind.EXPIRE: re.compile(r"expired (\d+) snapshot\(s\)"),
    OpKind.ORPHANS: re.compile(r"deleted (\d+) file\(s\)"),
    OpKind.DANGLING: re.compile(r"removed (\d+) delete file\(s\)"),
}
_NOTHING_MARKERS: tuple[str, ...] = ("no delete files", "is disabled in the table config", "dry run --")
_DANGLING_COUNTED = re.compile(r"\d+ delete file\(s\), \d+ dangling\b")
"""Zamboni 0.8.1 counts the delete files and stops there when none is dangling, or when it
retains every dangling one (its manifest also holds a delete file that still applies). With
no "removed N delete file(s)" line after it, the run changed nothing."""
_GROUPS = re.compile(r"across (\d+) compaction group\(s\)")
_DOCUMENTED_BLOCKERS = re.compile(r"\[blocker\] (format-version-1|format-version-3|equality-deletes)\b")
_UNSUPPORTED_OPERATION = re.compile(r"[\w.-]+ cannot \w")
"""How Zamboni 0.8.1 words its ``UnsupportedOperation``: ``<engine> cannot <operation>: ...``."""
_CONFLICT_ERRORS: Mapping[str, OutcomeKind] = {
    "CommitFailedException": OutcomeKind.CONFLICT,
    "ConcurrentModification": OutcomeKind.VALIDATION,
    "ValidationException": OutcomeKind.VALIDATION,
}
_VERSION = re.compile(r"zamboni (\S+)")
EXIT_USAGE = 2
EXIT_REFUSED = 3
EXIT_ABORTED = 4


def locate_zamboni(*, home: Path | None = None, search_path: str | None = None) -> Path:
    """Find the ``zamboni`` executable on PATH or in its dedicated virtual environment."""
    found = shutil.which("zamboni", path=search_path)
    if found is not None:
        return Path(found)
    fallback = (home or Path.home()) / ".local" / "opt" / "zamboni-venv" / "bin" / "zamboni"
    if not fallback.is_file():
        raise EnvironmentProblemError(f"zamboni is not installed (not on PATH, not at {fallback})")
    return fallback


def whole_days(duration_ms: float) -> int:
    """Zamboni takes ages in whole days. Round up, so it never acts on younger files than asked."""
    return max(0, math.ceil(duration_ms / DAY_MS))


def _last_error_name(stderr: str) -> str:
    """Class name of the exception that ended a Python traceback, or an empty string."""
    for line in reversed(stderr.strip().splitlines()):
        head = line.split(":", 1)[0].strip()
        if head and " " not in head:
            return head.rsplit(".", 1)[-1]
    return ""


def classify(op: OpKind, result: ProcessResult) -> Outcome:
    """Map one finished ``zamboni`` run to an outcome, quoting its own output in the reason.

    - timeout: failed.
    - exit 0: committed when the summary line reports work done (files rewritten, snapshots
      expired, files deleted, delete files removed), nothing-to-do when it reports zero, a
      dry run, or a disabled operation; failed when the output has no summary line.
    - exit 3: Zamboni refused. Unsupported when it names a blocker it documents as
      unsupported (format version 1 or 3, equality deletes) or its message starts with
      ``<engine> cannot <operation>`` (its ``UnsupportedOperation``); refused otherwise,
      so a refusal this adapter does not know is never reported as a capability gap.
    - exit 4: Zamboni's own safety abort ("aborted, nothing deleted").
    - exit 1 with a traceback: conflict for ``CommitFailedException``, validation for
      ``ConcurrentModification`` and ``ValidationException``, failed otherwise.
    - anything else, including exit 2 (usage or configuration error): failed.
    """
    if result.timed_out:
        return Outcome(op, OutcomeKind.FAILED, reason=f"timed out; {result.tails()}")
    code = result.returncode
    reason = f"exit {code}; {result.tails()}"
    if code == 0:
        return _classify_success(op, result, reason)
    if code == EXIT_REFUSED:
        documented = _DOCUMENTED_BLOCKERS.search(result.stderr) is not None
        cannot = _UNSUPPORTED_OPERATION.match(result.stderr.lstrip()) is not None
        kind = OutcomeKind.UNSUPPORTED if documented or cannot else OutcomeKind.REFUSED
        return Outcome(op, kind, reason=reason)
    if code == EXIT_ABORTED:
        return Outcome(op, OutcomeKind.SAFETY_ABORT, reason=reason)
    kind = _CONFLICT_ERRORS.get(_last_error_name(result.stderr), OutcomeKind.FAILED)
    return Outcome(op, kind, reason=reason)


def _classify_success(op: OpKind, result: ProcessResult, reason: str) -> Outcome:
    done = _WORK_DONE[op].search(result.stdout)
    if done is not None and int(done[1]) > 0 and "dry run --" not in result.stdout:
        groups = _GROUPS.search(result.stdout)
        return Outcome(op, OutcomeKind.COMMITTED, reason=reason, planned_actions=int(groups[1]) if groups else 1)
    nothing_dangling = op is OpKind.DANGLING and _DANGLING_COUNTED.search(result.stdout) is not None
    if done is not None or nothing_dangling or any(marker in result.stdout for marker in _NOTHING_MARKERS):
        return Outcome(op, OutcomeKind.NOTHING_TO_DO, reason=reason)
    return Outcome(op, OutcomeKind.FAILED, reason=f"unrecognized output; {reason}")


class ZamboniCli:
    """What ``CliEngine`` needs to know about the ``zamboni`` command line."""

    name = "zamboni"
    cli_phrase = "zamboni's CLI"
    version_pattern = _VERSION
    honoured_options = HONOURED_OPTIONS

    def locate(self) -> Path:
        return locate_zamboni()

    def environment(self, config: CatalogConfig, sandbox: Path) -> dict[str, str]:
        return {
            "ZAMBONI_S3_ACCESS_KEY_ID": config.s3_access_key_id,
            "ZAMBONI_S3_SECRET_ACCESS_KEY": config.s3_secret_access_key,
            "ZAMBONI_ROOT": str(sandbox / "zamboni-root"),
            "ZAMBONI_CACHE_DIR": str(sandbox / "zamboni-cache"),
        }

    def arguments(self, request: MaintenanceRequest, config: CatalogConfig, now_ms: int) -> list[str]:
        options = request.options
        deletes = request.op in (OpKind.EXPIRE, OpKind.ORPHANS)
        dry_run = bool(options.get("dry_run")) or (deletes and options.get("allow_delete") is False)
        arguments = [
            _SUBCOMMANDS[request.op],
            request.table,
            *("--uri", config.uri, "--warehouse", config.warehouse),
            *("--s3-endpoint", config.s3_endpoint, "--s3-region", config.s3_region),
            "--s3-path-style-access" if config.s3_path_style else "--no-s3-path-style-access",
            *_option_flags(request.op, options, now_ms),
        ]
        return arguments if dry_run else [*arguments, "--yes"]

    def classify(self, op: OpKind, result: ProcessResult) -> Outcome:
        return classify(op, result)


def _option_flags(op: OpKind, options: Mapping[str, Any], now_ms: int) -> list[str]:
    flags: list[str] = []
    if op is OpKind.COMPACT:
        flags += ["--skip-partitions-newer-than-windows", str(options.get("skip_partitions_newer_than_windows", 0))]
        for key, flag in (
            ("target_file_size_bytes", "--target-file-size-bytes"),
            ("min_input_files", "--min-input-files"),
        ):
            if key in options:
                flags += [flag, str(int(options[key]))]
    if op is OpKind.EXPIRE:
        age_ms = expiry_age_ms(options, now_ms)
        if age_ms is not None:
            flags += ["--max-snapshot-age-days", str(whole_days(age_ms))]
        if "retain_last" in options:
            flags += ["--min-snapshots-to-keep", str(int(options["retain_last"]))]
    if op is OpKind.ORPHANS and "grace_ms" in options:
        flags += ["--older-than-days", str(whole_days(float(options["grace_ms"])))]
    return flags


class ZamboniEngine(CliEngine):
    """``core.protocols.MaintenanceEngine`` for Zamboni against a REST catalog.

    Request options used: ``target_file_size_bytes`` and ``min_input_files`` (compact),
    the expiry cutoff as ``older_than_age_ms`` or ``older_than_timestamp_ms`` (the
    deprecated ``older_than_ms`` is read as a timestamp) and ``retain_last`` (expire),
    ``grace_ms`` (orphans), ``allow_delete`` (expire and orphans run as a dry run when it is
    false) and ``dry_run``. Any other key is ignored and named in the outcome reason
    (``HONOURED_OPTIONS``). Compaction always passes ``--skip-partitions-newer-than-windows 0``
    unless the option ``skip_partitions_newer_than_windows`` says otherwise, because the
    harness asks for the table to be compacted now, including today's partition.
    """

    tool = ZamboniCli()
