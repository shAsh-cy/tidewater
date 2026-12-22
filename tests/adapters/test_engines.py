from __future__ import annotations

import ast
import inspect
import io
import json
import sys
import threading
import time
from pathlib import Path

import pytest
from pyiceberg.exceptions import CommitFailedException, ValidationException
from pyiceberg.table import Table
from pyiceberg.table.update import snapshot, validate

from tests.adapters.conftest import Local, rows
from tidewater.adapters import iceberg_go, pyiceberg_driver
from tidewater.adapters import pyiceberg_engine as pe
from tidewater.adapters import zamboni as zb
from tidewater.adapters.cli_engine import Installed, read_version
from tidewater.adapters.config import CatalogConfig
from tidewater.adapters.options import ignored_keys, with_ignored
from tidewater.adapters.sandbox import ProcessResult
from tidewater.adapters.writers import PyIcebergWriter
from tidewater.core.deterministic import ManualClock
from tidewater.core.errors import EnvironmentProblemError, UsageError
from tidewater.core.outcome import Outcome, OutcomeKind
from tidewater.core.protocols import DeleteMode, MaintenanceEngine, MaintenanceRequest
from tidewater.core.types import OpKind, Phase
from tidewater.core.units import DAY_MS

REST = CatalogConfig(
    kind="rest",
    uri="http://127.0.0.1:1234/catalog",
    warehouse="wh",
    s3_endpoint="http://127.0.0.1:5678",
    s3_access_key_id="AKIDEXAMPLE",
    s3_secret_access_key="s3cr3t-value",
)


def finished(code: int | None, stdout: str = "", stderr: str = "", *, timed_out: bool = False) -> ProcessResult:
    return ProcessResult(code, stdout, stderr, timed_out, 1.0)


# Zamboni output observed with version 0.8.1 against the local stack on 2026-12-04.
COMPACTED = "ns.t2: rewrote 9 file(s) (4629 bytes) into 1 (1498 bytes) across 1 compaction group(s)\n"
COMPACT_NOTHING = (
    "ns.t2: rewrote 0 file(s) (0 bytes) into 0 (0 bytes) across no groups\n"
    "  skipped spec=0 partition=(): 1 candidate file(s) < min_input_files=2\n"
)
COMPACT_DRY = (
    "ns.t2: would rewrite 4 file(s) (100 bytes) across 1 compaction group(s)\n"
    "\n  dry run -- re-run with --yes to rewrite and commit.\n"
)
V3_BLOCKED = (
    "cannot compact ns.t3:\n  [blocker] format-version-3: Format version 3 tables carry row lineage: a rewritten "
    "row must keep its original _row_id and _last_updated_sequence_number.\n"
)
POLICY_BLOCKED = "cannot compact ns.t2:\n  [warning] dangling-delete-files: 2 position delete file(s) will be left\n"
TRACEBACK = 'Traceback (most recent call last):\n  File "x.py", line 1, in <module>\n    raise exception(response)\n'


@pytest.mark.parametrize(
    ("op", "result", "kind"),
    [
        (OpKind.COMPACT, finished(0, COMPACTED), OutcomeKind.COMMITTED),
        (OpKind.COMPACT, finished(0, COMPACT_NOTHING), OutcomeKind.NOTHING_TO_DO),
        (OpKind.COMPACT, finished(0, COMPACT_DRY), OutcomeKind.NOTHING_TO_DO),
        (OpKind.COMPACT, finished(0, "something new\n"), OutcomeKind.FAILED),
        (OpKind.COMPACT, finished(3, "", V3_BLOCKED), OutcomeKind.UNSUPPORTED),
        (OpKind.COMPACT, finished(3, "", POLICY_BLOCKED), OutcomeKind.REFUSED),
        (OpKind.DANGLING, finished(3, "", "trino cannot remove dangling deletes\n"), OutcomeKind.UNSUPPORTED),
        # Quality review M6: a refusal the adapter does not know is refused, not a capability gap.
        (OpKind.EXPIRE, finished(3, "", "refusing to expire: table is locked by policy\n"), OutcomeKind.REFUSED),
        (OpKind.COMPACT, finished(3, "", "blocked: some new reason\n"), OutcomeKind.REFUSED),
        (OpKind.COMPACT, finished(3, "", ""), OutcomeKind.REFUSED),
        (OpKind.COMPACT, finished(3, "", "cannot compact ns.t: [blocker] new-thing: x\n"), OutcomeKind.REFUSED),
        (OpKind.ORPHANS, finished(3, "", "the policy says this table cannot be cleaned\n"), OutcomeKind.REFUSED),
        (OpKind.COMPACT, finished(2, "", "error: this configuration cannot run compact\n"), OutcomeKind.FAILED),
        (
            OpKind.COMPACT,
            finished(1, "", TRACEBACK + "pyiceberg.exceptions.CommitFailedException: CommitFailedException: x\n"),
            OutcomeKind.CONFLICT,
        ),
        (
            OpKind.COMPACT,
            finished(1, "", TRACEBACK + "zamboni.committer.ConcurrentModification: table changed\n"),
            OutcomeKind.VALIDATION,
        ),
        (
            OpKind.COMPACT,
            finished(1, "", TRACEBACK + "pyiceberg.exceptions.ValidationException: deleted\n"),
            OutcomeKind.VALIDATION,
        ),
        (
            OpKind.COMPACT,
            finished(1, "", TRACEBACK + "pyiceberg.exceptions.NoSuchTableError: NoSuchTableException: gone\n"),
            OutcomeKind.FAILED,
        ),
        (OpKind.COMPACT, finished(1, "", ""), OutcomeKind.FAILED),
        (OpKind.COMPACT, finished(None, "partial", "", timed_out=True), OutcomeKind.FAILED),
        (
            OpKind.EXPIRE,
            finished(0, "ns.t2: expired 9 snapshot(s), retained 1, deleted 18 file(s)\n"),
            OutcomeKind.COMMITTED,
        ),
        (
            OpKind.EXPIRE,
            finished(0, "ns.t2: expired 0 snapshot(s), retained 1, deleted 0 file(s)\n"),
            OutcomeKind.NOTHING_TO_DO,
        ),
        (OpKind.EXPIRE, finished(4, "", "aborted, nothing deleted: still referenced\n"), OutcomeKind.SAFETY_ABORT),
        (
            OpKind.EXPIRE,
            finished(0, "ns.t2: expire_snapshots is disabled in the table config\n"),
            OutcomeKind.NOTHING_TO_DO,
        ),
        (
            OpKind.ORPHANS,
            finished(0, "ns.t2: scanned 29 file(s), 20 referenced, 9 unreferenced\n  deleted 9 file(s) (4.5KiB)\n"),
            OutcomeKind.COMMITTED,
        ),
        (
            OpKind.ORPHANS,
            finished(0, "ns.t2: scanned 20 file(s), 20 referenced, 0 unreferenced\n  deleted 0 file(s) (0B)\n"),
            OutcomeKind.NOTHING_TO_DO,
        ),
        (
            OpKind.DANGLING,
            finished(0, "ns.t2: 2 delete file(s), 2 dangling\n  removed 2 delete file(s) (1.7KiB)\n"),
            OutcomeKind.COMMITTED,
        ),
        (OpKind.DANGLING, finished(0, "ns.t2: no delete files\n"), OutcomeKind.NOTHING_TO_DO),
        (OpKind.DANGLING, finished(0, "ns.t2: 16 delete file(s), 0 dangling\n"), OutcomeKind.NOTHING_TO_DO),
        (
            OpKind.DANGLING,
            finished(
                0, "ns.t2: 49 delete file(s), 3 dangling\n  3 dangling file(s) retained: their manifest also holds\n"
            ),
            OutcomeKind.NOTHING_TO_DO,
        ),
        (OpKind.COMPACT, finished(0, "ns.t2: 16 delete file(s), 0 dangling\n"), OutcomeKind.FAILED),
    ],
)
def test_zamboni_classification(op: OpKind, result: ProcessResult, kind: OutcomeKind) -> None:
    outcome = zb.classify(op, result)
    assert outcome.kind is kind
    assert outcome.op is op
    assert result.tails() in outcome.reason


def test_zamboni_reason_quotes_the_engines_own_wording() -> None:
    outcome = zb.classify(OpKind.COMPACT, finished(3, "", V3_BLOCKED))
    assert "Format version 3 tables carry row lineage" in outcome.reason
    assert outcome.reason.startswith("exit 3; ")
    assert zb.classify(OpKind.COMPACT, finished(0, COMPACTED)).planned_actions == 1
    assert zb.classify(OpKind.COMPACT, finished(None, timed_out=True)).reason.startswith("timed out")


def test_whole_days_round_up() -> None:
    assert [zb.whole_days(ms) for ms in (-5, 0, 1, DAY_MS, DAY_MS + 1, 3 * DAY_MS)] == [0, 0, 1, 1, 2, 3]


def zamboni(tmp_path: Path, binary: Path | None = None) -> zb.ZamboniEngine:
    return zb.ZamboniEngine(
        REST,
        tmp_path / "sandbox",
        ManualClock(),
        installed=Installed(binary or Path("/opt/zamboni"), "0.8.1"),
        timeout_s=30,
    )


def test_zamboni_commands(tmp_path: Path) -> None:
    engine = zamboni(tmp_path)
    common = [
        *("--uri", "http://127.0.0.1:1234/catalog", "--warehouse", "wh"),
        *("--s3-endpoint", "http://127.0.0.1:5678", "--s3-region", "us-east-1", "--s3-path-style-access"),
    ]
    compact = MaintenanceRequest("ns.t", OpKind.COMPACT, options={"target_file_size_bytes": 1024, "min_input_files": 2})
    assert engine.command(compact) == [
        "/opt/zamboni",
        "compact",
        "ns.t",
        *common,
        *("--skip-partitions-newer-than-windows", "0", "--target-file-size-bytes", "1024", "--min-input-files", "2"),
        "--yes",
    ]
    now = ManualClock().now_ms()
    expire = MaintenanceRequest("ns.t", OpKind.EXPIRE, options={"older_than_ms": now - DAY_MS - 1, "retain_last": 3})
    assert engine.command(expire)[-5:] == ["--max-snapshot-age-days", "2", "--min-snapshots-to-keep", "3", "--yes"]
    by_time = MaintenanceRequest("ns.t", OpKind.EXPIRE, options={"older_than_timestamp_ms": now - DAY_MS - 1})
    assert engine.command(by_time)[-3:] == ["--max-snapshot-age-days", "2", "--yes"]
    by_age = MaintenanceRequest("ns.t", OpKind.EXPIRE, options={"older_than_age_ms": 3 * DAY_MS})
    assert engine.command(by_age)[-3:] == ["--max-snapshot-age-days", "3", "--yes"]
    orphans = MaintenanceRequest("ns.t", OpKind.ORPHANS, options={"grace_ms": 3 * DAY_MS, "allow_delete": False})
    assert engine.command(orphans)[-2:] == ["--older-than-days", "3"]
    allowed = MaintenanceRequest("ns.t", OpKind.ORPHANS, options={"grace_ms": 0, "allow_delete": True})
    assert engine.command(allowed)[-3:] == ["--older-than-days", "0", "--yes"]
    dangling = MaintenanceRequest("ns.t", OpKind.DANGLING, options={"dry_run": True})
    assert engine.command(dangling) == ["/opt/zamboni", "remove-dangling-deletes", "ns.t", *common]
    windows = MaintenanceRequest("ns.t", OpKind.COMPACT, options={"skip_partitions_newer_than_windows": 1})
    assert engine.command(windows)[-3:] == ["--skip-partitions-newer-than-windows", "1", "--yes"]
    assert not any("s3cr3t" in part or "AKID" in part for part in engine.command(compact))
    assert engine.capabilities() == frozenset(OpKind)


def test_zamboni_needs_a_rest_catalog(tmp_path: Path) -> None:
    with pytest.raises(UsageError):
        zb.ZamboniEngine(
            CatalogConfig(kind="sql", uri="sqlite://", warehouse="w"),
            tmp_path,
            ManualClock(),
            installed=Installed(Path("/x"), "0"),
        )


FAKE_ZAMBONI = """#!/bin/sh
if [ "$1" = "--version" ]; then echo "zamboni 9.9.9 (pyiceberg 0.12.0, python 3.13.18)"; exit 0; fi
echo "args: $*" >&2
echo "key: $ZAMBONI_S3_ACCESS_KEY_ID secret: $ZAMBONI_S3_SECRET_ACCESS_KEY" >&2
echo "home: $HOME aws: ${AWS_SECRET_ACCESS_KEY:-unset}" >&2
echo "$2: rewrote 4 file(s) (10 bytes) into 1 (9 bytes) across 2 compaction group(s)"
"""


def fake_zamboni(directory: Path, script: str = FAKE_ZAMBONI) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    binary = directory / "zamboni"
    binary.write_text(script)
    binary.chmod(0o755)
    return binary


def test_zamboni_runs_in_the_sandbox_with_a_scrubbed_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "leak-me")
    binary = fake_zamboni(tmp_path / "bin")
    engine: MaintenanceEngine = zamboni(tmp_path, binary)
    run = engine.start(MaintenanceRequest("ns.t", OpKind.COMPACT))
    assert run.step() is Phase.COMMIT
    assert run.step() is None
    outcome = run.outcome()
    assert outcome.kind is OutcomeKind.COMMITTED
    assert outcome.planned_actions == 2
    assert "aws: unset" in outcome.reason
    assert f"home: {tmp_path / 'sandbox' / 'home'}" in outcome.reason
    assert "key: *** secret: ***" in outcome.reason
    assert "s3cr3t-value" not in outcome.reason
    assert (engine.name, engine.version) == ("zamboni", "0.8.1")


def test_option_keys_an_adapter_has_no_setting_for_are_named_in_the_reason(tmp_path: Path) -> None:
    """Quality review M8: such keys were dropped without a word."""
    engine = zamboni(tmp_path, fake_zamboni(tmp_path / "bin"))
    options = {"min_input_files": 2, "max_delete_fraction": 0.5, "rewrite_all": True, "allow_delete": True}
    run = engine.start(MaintenanceRequest("ns.t", OpKind.COMPACT, options=options))
    run.step()
    outcome = run.outcome()
    assert outcome.kind is OutcomeKind.COMMITTED
    assert outcome.reason.endswith(
        "; ignored option(s) this engine has no setting for: max_delete_fraction, rewrite_all"
    )
    clean = engine.start(MaintenanceRequest("ns.t", OpKind.COMPACT, options={"min_input_files": 2}))
    clean.step()
    assert "ignored option" not in clean.outcome().reason

    py = pe.PyIcebergEngine(REST, tmp_path / "py", python=tmp_path / "absent", version="0")
    preview = py.start(MaintenanceRequest("ns.t", OpKind.COMPACT, options={"dry_run": True}))
    preview.step()
    assert preview.outcome().kind is OutcomeKind.REFUSED
    assert "no dry run" in preview.outcome().reason
    assert ignored_keys({"b": 1, "a": 2, "kept": 3}, ("kept",)) == ["a", "b"]
    bare = Outcome(OpKind.COMPACT, OutcomeKind.FAILED)
    assert with_ignored(bare, ["x"]).reason == "ignored option(s) this engine has no setting for: x"
    assert with_ignored(bare, []) is bare


def test_zamboni_partition_filter_is_unsupported(tmp_path: Path) -> None:
    run = zamboni(tmp_path).start(MaintenanceRequest("ns.t", OpKind.COMPACT, partitions=("d=1",)))
    run.step()
    assert run.outcome().kind is OutcomeKind.UNSUPPORTED


def test_a_cutoff_given_twice_is_refused_without_running(tmp_path: Path) -> None:
    """Quality review H1: an age and a timestamp in one request have no single meaning."""
    options = {"older_than_age_ms": 0, "older_than_ms": 5}
    request = MaintenanceRequest("ns.t", OpKind.EXPIRE, options=options)
    go = iceberg_go.IcebergGoEngine(
        REST, tmp_path / "go", ManualClock(), installed=Installed(tmp_path / "absent", "v0")
    )
    py = pe.PyIcebergEngine(REST, tmp_path / "py", python=tmp_path / "absent", version="0")
    for engine in (zamboni(tmp_path, tmp_path / "absent"), go, py):
        run = engine.start(request)
        run.step()
        outcome = run.outcome()
        assert outcome.kind is OutcomeKind.REFUSED
        assert "more than once (older_than_age_ms, older_than_ms)" in outcome.reason
    by_age = py.start(MaintenanceRequest("ns.t", OpKind.EXPIRE, options={"older_than_age_ms": 0}))
    by_age.step()
    assert by_age.outcome().kind is OutcomeKind.REFUSED
    assert "give older_than_timestamp_ms, not older_than_age_ms" in by_age.outcome().reason


def test_zamboni_discovery(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(EnvironmentProblemError, match="zamboni is not installed"):
        zb.locate_zamboni(home=tmp_path, search_path="")
    in_venv = fake_zamboni(tmp_path / ".local/opt/zamboni-venv/bin")
    assert zb.locate_zamboni(home=tmp_path, search_path="") == in_venv
    on_path = fake_zamboni(tmp_path / "bin")
    assert zb.locate_zamboni(home=tmp_path, search_path=str(tmp_path / "bin")) == on_path
    assert read_version(zb.ZamboniCli(), on_path, tmp_path / "sandbox") == "9.9.9"

    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:/usr/bin:/bin")
    engine = zb.ZamboniEngine.discover(REST, tmp_path / "sandbox", ManualClock())
    assert engine.version == "9.9.9"

    broken = fake_zamboni(tmp_path / "broken", "#!/bin/sh\nexit 1\n")
    with pytest.raises(EnvironmentProblemError, match="cannot read the zamboni version"):
        read_version(zb.ZamboniCli(), broken, tmp_path / "sandbox")


# PyIceberg engine


@pytest.mark.parametrize(
    ("result", "kind"),
    [
        (
            finished(0, json.dumps({"status": "committed", "detail": "d", "snapshot_ids": [5, 6]})),
            OutcomeKind.COMMITTED,
        ),
        (finished(0, 'noise\n{"status": "nothing-to-do", "detail": "empty"}\n'), OutcomeKind.NOTHING_TO_DO),
        (finished(0, '{"status": "conflict", "detail": "CommitFailedException"}'), OutcomeKind.CONFLICT),
        (finished(0, '{"status": "validation", "detail": "ValidationException"}'), OutcomeKind.VALIDATION),
        (finished(0, '{"status": "unsupported", "detail": "equality deletes"}'), OutcomeKind.UNSUPPORTED),
        (finished(0, '{"status": "failed", "detail": "bad"}'), OutcomeKind.FAILED),
        (finished(0, '{"status": "mystery"}'), OutcomeKind.FAILED),
        (finished(0, "[1, 2]"), OutcomeKind.FAILED),
        (finished(0, "not json"), OutcomeKind.FAILED),
        (finished(0, ""), OutcomeKind.FAILED),
        (finished(1, '{"status": "committed"}', "Traceback"), OutcomeKind.FAILED),
        (finished(None, "", "", timed_out=True), OutcomeKind.FAILED),
    ],
)
def test_pyiceberg_classification(result: ProcessResult, kind: OutcomeKind) -> None:
    assert pe.classify(OpKind.COMPACT, result).kind is kind


def test_pyiceberg_committed_outcome_carries_snapshot_ids() -> None:
    report = json.dumps({"status": "committed", "detail": "recipe", "snapshot_ids": [5, 6]})
    outcome = pe.classify(OpKind.COMPACT, finished(0, report))
    assert (outcome.snapshot_ids, outcome.planned_actions) == ((5, 6), 1)
    assert outcome.reason.startswith("recipe")
    assert pe.classify(OpKind.EXPIRE, finished(0, report)).snapshot_ids == ()


def counting_environment(tmp_path: Path) -> Path:
    """An environment on the project interpreter (same PyIceberg pin) that logs each launch."""
    environment = tmp_path / "env"
    (environment / "bin").mkdir(parents=True, exist_ok=True)
    wrapper = environment / "bin" / "python"
    wrapper.write_text(f'#!/bin/sh\necho launch >> "{tmp_path / "launches.log"}"\nexec "{sys.executable}" "$@"\n')
    wrapper.chmod(0o755)
    return environment


def launches(tmp_path: Path) -> int:
    """How many driver processes were started through ``counting_environment``."""
    log = tmp_path / "launches.log"
    return len(log.read_text().splitlines()) if log.exists() else 0


def pyiceberg_engine(local: Local, tmp_path: Path) -> pe.PyIcebergEngine:
    return pe.PyIcebergEngine.discover(
        local.config, tmp_path / "sandbox", environment=counting_environment(tmp_path), timeout_s=120
    )


def run_once(engine: MaintenanceEngine, request: MaintenanceRequest) -> tuple[OutcomeKind, str, tuple[int, ...]]:
    run = engine.start(request)
    assert run.step() is Phase.COMMIT
    assert run.step() is None
    outcome = run.outcome()
    return outcome.kind, outcome.reason, outcome.snapshot_ids


@pytest.mark.model
def test_pyiceberg_engine_end_to_end_on_a_local_catalog(local: Local, tmp_path: Path) -> None:
    identifier = local.create("t")
    writer = PyIcebergWriter(local.catalog)
    for start in range(0, 40, 10):
        writer.append(identifier, rows(start, start + 10))
    writer.delete(identifier, [5], DeleteMode.POSITION)
    before = local.catalog.load_table(identifier)
    expected = before.scan().to_arrow().sort_by("k")
    assert len(before.inspect.files()) == 4

    engine = pyiceberg_engine(local, tmp_path)
    assert (engine.name, engine.version) == ("pyiceberg", "0.12.0")
    assert engine.capabilities() == frozenset({OpKind.COMPACT, OpKind.EXPIRE})

    kind, reason, snapshot_ids = run_once(engine, MaintenanceRequest(identifier, OpKind.COMPACT))
    assert kind is OutcomeKind.COMMITTED, reason
    assert "table.overwrite(table.scan().to_arrow())" in reason
    after = local.catalog.load_table(identifier)
    assert after.scan().to_arrow().sort_by("k") == expected
    assert len(after.inspect.files()) == 1
    assert set(snapshot_ids) <= set(local.snapshot_ids(identifier))
    assert snapshot_ids[-1] == local.snapshot_ids(identifier)[-1]

    snapshots_before = len(local.snapshot_ids(identifier))
    cutoff = max(s.timestamp_ms for s in after.metadata.snapshots) + 1
    options = {"older_than_ms": cutoff, "retain_last": 1}
    kind, reason, _ = run_once(engine, MaintenanceRequest(identifier, OpKind.EXPIRE, options=options))
    assert kind is OutcomeKind.COMMITTED, reason
    assert "retain_last ignored" in reason
    assert "metadata only" in reason
    assert len(local.snapshot_ids(identifier)) == 1 < snapshots_before
    assert local.catalog.load_table(identifier).scan().to_arrow().sort_by("k") == expected

    kind, reason, _ = run_once(engine, MaintenanceRequest(identifier, OpKind.EXPIRE, options=options))
    assert kind is OutcomeKind.NOTHING_TO_DO, reason
    kind, reason, _ = run_once(engine, MaintenanceRequest(identifier, OpKind.EXPIRE))
    assert kind is OutcomeKind.FAILED
    assert "older_than_ms" in reason
    assert launches(tmp_path) == 1, "one driver process serves discovery and every request (docs/adr/0111)"
    engine.close()


@pytest.mark.model
def test_pyiceberg_engine_unsupported_and_failed_requests(local: Local, tmp_path: Path) -> None:
    identifier = local.create("empty")
    engine = pyiceberg_engine(local, tmp_path)
    kind, reason, _ = run_once(engine, MaintenanceRequest(identifier, OpKind.ORPHANS))
    assert (kind, reason) == (OutcomeKind.UNSUPPORTED, "PyIceberg 0.12.0 has no orphan file cleanup API")
    kind, reason, _ = run_once(engine, MaintenanceRequest(identifier, OpKind.DANGLING))
    assert kind is OutcomeKind.UNSUPPORTED
    assert "dangling" in reason
    kind, _, _ = run_once(engine, MaintenanceRequest(identifier, OpKind.COMPACT, partitions=("d=1",)))
    assert kind is OutcomeKind.UNSUPPORTED
    kind, reason, _ = run_once(engine, MaintenanceRequest(identifier, OpKind.COMPACT))
    assert kind is OutcomeKind.NOTHING_TO_DO, reason
    kind, reason, _ = run_once(engine, MaintenanceRequest("ns.missing", OpKind.COMPACT))
    assert kind is OutcomeKind.FAILED
    assert reason.startswith("exit 1; stdout: '' stderr: ")
    assert "NoSuchTableError" in reason
    kind, reason, _ = run_once(engine, MaintenanceRequest(identifier, OpKind.COMPACT))
    assert kind is OutcomeKind.NOTHING_TO_DO, reason
    assert "NoSuchTableError" not in reason, "a request reports only what the driver wrote during it"
    assert launches(tmp_path) == 1, "an error PyIceberg raised ends the request, not the driver"
    engine.close()


@pytest.mark.model
def test_the_version_is_read_once_per_sandbox_and_the_driver_starts_at_the_first_request(
    local: Local, tmp_path: Path
) -> None:
    identifier = local.create("empty")
    first = pyiceberg_engine(local, tmp_path)
    assert (first.version, launches(tmp_path)) == ("0.12.0", 1)
    first.close()

    second = pyiceberg_engine(local, tmp_path)
    assert (second.version, launches(tmp_path)) == ("0.12.0", 1), "the sandbox already holds the answer"
    assert run_once(second, MaintenanceRequest(identifier, OpKind.ORPHANS))[0] is OutcomeKind.UNSUPPORTED
    assert launches(tmp_path) == 1, "a request that is refused without the driver starts none"
    assert run_once(second, MaintenanceRequest(identifier, OpKind.COMPACT))[0] is OutcomeKind.NOTHING_TO_DO
    assert run_once(second, MaintenanceRequest(identifier, OpKind.COMPACT))[0] is OutcomeKind.NOTHING_TO_DO
    assert launches(tmp_path) == 2
    assert second.warm_up() > 0
    assert launches(tmp_path) == 2, "warming up a running driver starts nothing"
    second.close()
    assert run_once(second, MaintenanceRequest(identifier, OpKind.COMPACT))[0] is OutcomeKind.NOTHING_TO_DO
    assert launches(tmp_path) == 3, "a closed engine starts its driver again when asked"
    second.close()

    other = tmp_path / "other-env"
    (other / "bin").mkdir(parents=True)
    (other / "bin" / "python").write_text("#!/bin/sh\nexit 3\n")
    (other / "bin" / "python").chmod(0o755)
    with pytest.raises(EnvironmentProblemError, match="cannot read the PyIceberg version"):
        pe.PyIcebergEngine.discover(local.config, tmp_path / "sandbox", environment=other)


FAKE_SLOW_DRIVER = """#!/bin/sh
echo launch >> "{log}"
while read line; do sleep 3; echo '{{"status": "nothing-to-do", "detail": "slow"}}'; done
"""


@pytest.mark.model
def test_requests_at_the_same_time_run_side_by_side_and_later_ones_reuse_the_drivers(
    local: Local, tmp_path: Path
) -> None:
    python = tmp_path / "python"
    python.write_text(FAKE_SLOW_DRIVER.format(log=tmp_path / "launches.log"))
    python.chmod(0o755)
    engine = pe.PyIcebergEngine(local.config, tmp_path / "sandbox", python=python, version="0", timeout_s=60)
    request = MaintenanceRequest("ns.t", OpKind.COMPACT)
    kinds: list[OutcomeKind] = []
    threads = [threading.Thread(target=lambda: kinds.append(run_once(engine, request)[0])) for _ in range(2)]
    first, second = threads
    first.start()
    while launches(tmp_path) < 1:
        time.sleep(0.01)
    second.start()
    for thread in threads:
        thread.join(timeout=120)
    assert kinds == [OutcomeKind.NOTHING_TO_DO, OutcomeKind.NOTHING_TO_DO]
    assert launches(tmp_path) == 2, "the second request did not wait for the first"
    assert run_once(engine, request)[0] is OutcomeKind.NOTHING_TO_DO
    assert launches(tmp_path) == 2, "a later request reuses a driver that is free"
    engine.close()


FAKE_HANGING_PYTHON = """#!/bin/sh
echo launch >> "{log}"
sleep 300
"""


@pytest.mark.model
def test_a_driver_that_does_not_answer_is_killed_and_the_next_request_starts_another(
    local: Local, tmp_path: Path
) -> None:
    python = tmp_path / "python"
    python.write_text(FAKE_HANGING_PYTHON.format(log=tmp_path / "launches.log"))
    python.chmod(0o755)
    engine = pe.PyIcebergEngine(local.config, tmp_path / "sandbox", python=python, version="0", timeout_s=3)
    for expected in (1, 2):
        kind, reason, _ = run_once(engine, MaintenanceRequest("ns.t", OpKind.COMPACT))
        assert kind is OutcomeKind.FAILED
        assert reason.startswith("timed out")
        assert launches(tmp_path) == expected
    with pytest.raises(EnvironmentProblemError, match="cannot read the PyIceberg version"):
        engine.warm_up()


def driver_request(local: Local, op: str, table: str, **options: object) -> dict[str, object]:
    return {
        "op": op,
        "table": table,
        "catalog_name": local.config.catalog_name,
        "properties": local.config.pyiceberg_properties(),
        "options": options,
    }


def test_driver_functions_in_process(local: Local) -> None:
    identifier = local.create("t", rows(0, 10))
    PyIcebergWriter(local.catalog).append(identifier, rows(10, 20))
    assert pyiceberg_driver.run({"op": "version"})["version"] == "0.12.0"
    compacted = pyiceberg_driver.run(driver_request(local, "compact", identifier))
    assert compacted["status"] == "committed"
    assert len(compacted["snapshot_ids"]) >= 1
    assert pyiceberg_driver.run(driver_request(local, "compact", local.create("empty")))["status"] == "nothing-to-do"
    assert pyiceberg_driver.run(driver_request(local, "expire", identifier))["status"] == "failed"
    kept = pyiceberg_driver.run(driver_request(local, "expire", identifier, older_than_ms=0))
    assert (kept["status"], kept["snapshot_ids"]) == ("nothing-to-do", [])
    by_time = pyiceberg_driver.run(driver_request(local, "expire", identifier, older_than_timestamp_ms=0))
    assert (by_time["status"], by_time["snapshot_ids"]) == ("nothing-to-do", [])
    assert pyiceberg_driver.run(driver_request(local, "orphans", identifier))["status"] == "unsupported"


def test_driver_maps_engine_errors(local: Local, monkeypatch: pytest.MonkeyPatch) -> None:
    identifier = local.create("t", rows(0, 10))

    def failing(error: Exception) -> None:
        def overwrite(self: Table, *args: object, **kwargs: object) -> None:
            raise error

        monkeypatch.setattr(Table, "overwrite", overwrite)

    failing(CommitFailedException("branch main has changed"))
    assert pyiceberg_driver.run(driver_request(local, "compact", identifier))["status"] == "conflict"
    failing(ValueError("PyIceberg does not yet support equality deletes"))
    report = pyiceberg_driver.run(driver_request(local, "compact", identifier))
    assert (report["status"], "equality deletes" in report["detail"]) == ("unsupported", True)
    failing(ValueError("something else"))
    assert pyiceberg_driver.run(driver_request(local, "compact", identifier))["status"] == "failed"


CONFLICTING_CHANGE = [
    "Added data files were found matching the filter for snapshots {7}!",
    "Deleted data files were found matching the filter for snapshots {7}!",
    "Data files were concurrently deleted: ['s3://b/data/a.parquet']",
    "Found new conflicting delete files that can apply to records matching AlwaysTrue(): ['s3://b/d.parquet']",
    "Cannot commit, found new delete for replace data file DataFile[file_path='s3://b/data/a.parquet']",
]
OTHER_REFUSALS = [
    "Missing required files to delete: s3://b/data/a.parquet",
    "No summary found for snapshot 7!",
    "No matching snapshot found.",
    "Cannot find starting snapshot 7",
]


@pytest.mark.parametrize(
    ("text", "status"),
    [
        *((text, "validation") for text in CONFLICTING_CHANGE),
        *((text, "crashed") for text in [*OTHER_REFUSALS, "a text of a later version", ""]),
    ],
)
def test_only_a_refusal_because_of_another_change_is_a_validation(
    local: Local, monkeypatch: pytest.MonkeyPatch, text: str, status: str
) -> None:
    def overwrite(self: Table, *args: object, **kwargs: object) -> None:
        raise ValidationException(text)

    monkeypatch.setattr(Table, "overwrite", overwrite)
    request = driver_request(local, "compact", local.create("t", rows(0, 10)))
    report = pyiceberg_driver.answer(json.dumps(request))
    assert report["status"] == status
    if status == "validation":
        assert report["detail"] == f"ValidationException: {text}"


def test_every_validation_text_of_this_pyiceberg_is_sorted() -> None:
    """A new version with a new or changed text fails here before it is reported wrongly."""
    begins = []
    for module in (validate, snapshot):
        for node in ast.walk(ast.parse(inspect.getsource(module))):
            if isinstance(node, ast.Call) and ast.unparse(node.func) == "ValidationException":
                (text,) = node.args
                first = text.values[0] if isinstance(text, ast.JoinedStr) else text
                assert isinstance(first, ast.Constant)
                begins.append(str(first.value))
    assert {begin for begin in begins if begin.startswith(pyiceberg_driver.ANOTHER_CHANGE)} == set(
        pyiceberg_driver.ANOTHER_CHANGE
    )
    others = {begin for begin in begins if not begin.startswith(pyiceberg_driver.ANOTHER_CHANGE)}
    assert all(any(text.startswith(begin) for text in OTHER_REFUSALS) for begin in others)
    assert len(others) == len(OTHER_REFUSALS)


def test_driver_main_answers_one_json_line_per_request_line(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO('{"op": "version"}\n\nnot json\n{"op": "version"}'))
    assert pyiceberg_driver.main() == 0
    captured = capsys.readouterr()
    answers = [json.loads(line) for line in captured.out.splitlines()]
    assert [answer["status"] for answer in answers] == ["ok", "crashed", "ok"]
    assert "JSONDecodeError" in captured.err


def test_discover_needs_the_environment(local: Local, tmp_path: Path) -> None:
    with pytest.raises(EnvironmentProblemError, match="environment is missing"):
        pe.PyIcebergEngine.discover(local.config, tmp_path / "sandbox", environment=tmp_path / "nope")
    broken = tmp_path / "broken"
    (broken / "bin").mkdir(parents=True)
    (broken / "bin" / "python").write_text("#!/bin/sh\nexit 3\n")
    (broken / "bin" / "python").chmod(0o755)
    with pytest.raises(EnvironmentProblemError, match="cannot read the PyIceberg version"):
        pe.PyIcebergEngine.discover(local.config, tmp_path / "sandbox", environment=broken)
    assert pe.default_environment_dir() == Path.home() / ".local/opt/pyiceberg-venv"


FAKE_UV = """#!/bin/sh
echo "$@" >> "{log}"
if [ "$1" = "venv" ]; then for last; do :; done; mkdir -p "$last/bin"; touch "$last/bin/python"; exit 0; fi
exit {pip_status}
"""


def fake_uv(tmp_path: Path, pip_status: int) -> Path:
    directory = tmp_path / "uvbin"
    directory.mkdir(exist_ok=True)
    uv = directory / "uv"
    uv.write_text(FAKE_UV.format(log=tmp_path / "uv.log", pip_status=pip_status))
    uv.chmod(0o755)
    return directory


def test_ensure_environment_creates_it_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", f"{fake_uv(tmp_path, 0)}:/usr/bin:/bin")
    environment = tmp_path / "opt" / "pyiceberg-venv"
    python = pe.ensure_environment(environment)
    assert python == environment / "bin" / "python"
    commands = (tmp_path / "uv.log").read_text().splitlines()
    assert commands[0].startswith("venv --python ")
    assert commands[1] == f"pip install --python {python} {pe.PYICEBERG_REQUIREMENT}"
    assert pe.ensure_environment(environment) == python
    assert len((tmp_path / "uv.log").read_text().splitlines()) == 2
    assert not (tmp_path / "opt" / ".pyiceberg-venv-setup").exists()


def test_ensure_environment_reports_failures(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", f"{fake_uv(tmp_path, 1)}:/usr/bin:/bin")
    with pytest.raises(EnvironmentProblemError, match="pip install failed"):
        pe.ensure_environment(tmp_path / "opt" / "venv-a")
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    with pytest.raises(EnvironmentProblemError, match="uv is needed"):
        pe.ensure_environment(tmp_path / "opt" / "venv-b")
