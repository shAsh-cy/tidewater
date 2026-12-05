"""The commands end to end on a local SQL catalog configured through environment variables."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import duckdb
import pyarrow as pa
import pytest
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.partitioning import UNPARTITIONED_PARTITION_SPEC
from pyiceberg.schema import Schema
from pyiceberg.types import LongType, NestedField, StringType

from tidewater.cli import wiring
from tidewater.cli.checksums import (
    STATUS_NOT_CHECKED,
    Recorded,
    check_all,
    check_one,
    default_checksums_file,
    default_download_directories,
    parse_checksums,
)
from tidewater.cli.common import exit_code, parse_ops, parse_settings
from tidewater.cli.main import COMMANDS, error_exit_code, main
from tidewater.core.errors import (
    CommitConflictError,
    EnvironmentProblemError,
    RefusedError,
    SafetyAbortError,
    UsageError,
    ValidationConflictError,
)
from tidewater.core.fakes import ManualClock, NullMeter, SeededIds
from tidewater.core.outcome import Outcome, OutcomeKind
from tidewater.core.types import FileRef, OpKind, SnapshotChange
from tidewater.engine.audit import active_file
from tidewater.engine.config import EngineConfig
from tidewater.engine.context import EngineContext
from tidewater.engine.engine import start_run
from tidewater.engine.run import drive
from tidewater.iceberg import compat
from tidewater.iceberg.catalog import PyIcebergCatalog
from tidewater.iceberg.committer import Committer
from tidewater.iceberg.datafile import write_data_file, write_position_delete_file
from tidewater.iceberg.metadata import load_view
from tidewater.store.local import LocalStore
from tidewater.store.s3 import S3Store

SCHEMA = Schema(NestedField(1, "k", LongType(), required=True), NestedField(2, "v", StringType(), required=False))
SECRET = "do-not-leak-this-secret-0451"
TABLE = "db.events"
DAY_MS = 24 * 3_600_000


@dataclass
class Warehouse:
    """What a test needs to write to the table the commands work on."""

    root: Path
    catalog: SqlCatalog
    facade: PyIcebergCatalog
    store: LocalStore
    clock: ManualClock
    committer: Committer
    counter: int = 0

    @property
    def location(self) -> str:
        return self.facade.load(TABLE).metadata.location

    def write(self, keys: range) -> FileRef:
        self.counter += 1
        rows = pa.table({"k": pa.array(list(keys), pa.int64()), "v": pa.array([f"v{k}" for k in keys])})
        return write_data_file(
            self.store, f"{self.location}/data/data-{self.counter:04d}.parquet", SCHEMA, 0, (), "", [rows]
        )

    def commit(self, change: SnapshotChange) -> None:
        self.clock.advance(1000)
        self.committer.commit(TABLE, change, run_id="writer")

    def append(self, keys: range) -> FileRef:
        ref = self.write(keys)
        self.commit(SnapshotChange(operation="append", add=(ref,)))
        return ref

    def delete_position(self, data_file: FileRef, position: int) -> None:
        self.counter += 1
        ref = write_position_delete_file(
            self.store,
            f"{self.location}/data/posdel-{self.counter:04d}.parquet",
            {data_file.path: [position]},
            referenced_data_file=data_file.path,
        )
        self.commit(SnapshotChange(operation="delete", add=(ref,)))

    def keys(self) -> list[int]:
        """The table's keys through PyIceberg and DuckDB, which must agree."""
        through_pyiceberg = sorted(self.catalog.load_table(TABLE).scan().to_arrow().column("k").to_pylist())
        connection = duckdb.connect()
        try:
            connection.execute("INSTALL iceberg")
            connection.execute("LOAD iceberg")
            location = self.facade.load(TABLE).metadata_location
            rows = connection.sql("SELECT k FROM iceberg_scan($1)", params=[location]).fetchall()
        finally:
            connection.close()
        assert sorted(row[0] for row in rows) == through_pyiceberg
        return through_pyiceberg

    def data_file_count(self) -> int:
        return len(load_view(self.facade.load(TABLE), self.store).data_files)

    def engine_context(self, **options: object) -> EngineContext:
        return EngineContext(
            self.facade, self.store, self.clock, SeededIds(5), NullMeter(), EngineConfig.from_options(options)
        )


@pytest.fixture
def warehouse(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Warehouse]:
    uri = f"sqlite:///{tmp_path}/catalog.db"
    location = f"file://{tmp_path}/warehouse"
    monkeypatch.setenv("PYICEBERG_HOME", str(tmp_path))
    monkeypatch.setenv("PYICEBERG_CATALOG__DEFAULT__TYPE", "sql")
    monkeypatch.setenv("PYICEBERG_CATALOG__DEFAULT__URI", uri)
    monkeypatch.setenv("PYICEBERG_CATALOG__DEFAULT__WAREHOUSE", location)
    monkeypatch.setenv("PYICEBERG_CATALOG__DEFAULT__S3__SECRET_ACCESS_KEY", SECRET)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    store = LocalStore()
    catalog = compat.sql_catalog("default", uri, location, store)
    catalog.create_namespace("db")
    catalog.create_table(TABLE, SCHEMA, partition_spec=UNPARTITIONED_PARTITION_SPEC, properties={"format-version": "2"})
    facade = PyIcebergCatalog(catalog, store)
    clock = ManualClock(start_ms=int(time.time() * 1000) - 10 * DAY_MS)
    committer = Committer(facade, store, clock, SeededIds(3), NullMeter())
    yield Warehouse(tmp_path, catalog, facade, store, clock, committer)
    catalog.close()


def fragmented(warehouse: Warehouse, files: int = 4) -> list[FileRef]:
    return [warehouse.append(range(start * 10, start * 10 + 10)) for start in range(files)]


def old_orphan(warehouse: Warehouse, name: str = "orphan.parquet") -> Path:
    path = Path(f"{warehouse.location}/data/{name}".removeprefix("file://"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"left behind")
    four_days_ago = time.time() - 4 * 24 * 3600
    os.utime(path, (four_days_ago, four_days_ago))
    return path


# --- doctor ------------------------------------------------------------------------------


def test_doctor_reports_versions_and_probes(warehouse: Warehouse, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert "python 3.13" in out
    assert "pyiceberg 0.12.0" in out
    assert "duckdb " in out
    assert "probe manifest-list-writer: ok" in out
    assert "FAILED" not in out


def test_doctor_exits_6_when_a_probe_fails(
    warehouse: Warehouse, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    broken = [compat.ProbeResult("manifest-writer", ok=False, detail="AttributeError: gone")]
    monkeypatch.setattr(compat, "run_probes", lambda: broken)
    assert main(["doctor"]) == 6
    assert "probe manifest-writer: FAILED: AttributeError: gone" in capsys.readouterr().out


# --- inspect -----------------------------------------------------------------------------


def test_inspect_prints_text_and_json(warehouse: Warehouse, capsys: pytest.CaptureFixture[str]) -> None:
    fragmented(warehouse)
    assert main(["inspect", TABLE]) == 0
    text = capsys.readouterr().out
    assert f"{TABLE} (format v2)" in text
    assert "data files: 4" in text
    assert "(unpartitioned): 4 file(s)" in text
    assert "sizes: under 1 MiB: 4" in text

    assert main(["inspect", TABLE, "--json", "--catalog", "default"]) == 0
    health = json.loads(capsys.readouterr().out)
    assert health["snapshot_count"] == 4
    assert health["partitions"][0]["rows"] == 40


# --- plan, explain, apply ----------------------------------------------------------------


def test_plan_explain_apply_end_to_end(warehouse: Warehouse, capsys: pytest.CaptureFixture[str]) -> None:
    fragmented(warehouse)
    plan_file = warehouse.root / "plan.json"

    assert main(["plan", TABLE, "--ops", "compact", "-o", str(plan_file)]) == 0
    assert "with 1 action(s)" in capsys.readouterr().out
    planned = json.loads(plan_file.read_text())
    assert planned["actions"][0]["op"] == "compact"
    assert len(planned["actions"][0]["inputs"]) == 4
    assert warehouse.data_file_count() == 4

    assert main(["explain", str(plan_file)]) == 0
    explained = capsys.readouterr().out
    assert f"plan {planned['sha256']} for {TABLE}" in explained
    assert "why: 4 file(s) under 96 MiB" in explained
    assert "payback: after" in explained

    assert main(["apply", str(plan_file), "--yes"]) == 0
    assert "compact: committed: 1 of 1 group(s) committed" in capsys.readouterr().out
    assert warehouse.data_file_count() == 1
    assert warehouse.keys() == list(range(40))
    snapshot = warehouse.facade.load(TABLE).metadata.current_snapshot()
    assert snapshot is not None
    assert compat.summary_properties(snapshot)["tidewater.plan-sha256"] == planned["sha256"]


def test_plan_files_contain_no_secrets(warehouse: Warehouse) -> None:
    fragmented(warehouse)
    old_orphan(warehouse)
    plan_file = warehouse.root / "plan.json"
    assert main(["plan", TABLE, "-o", str(plan_file), "--set", "max_delete_fraction=1.0"]) == 0
    text = plan_file.read_text()
    assert SECRET not in text
    assert "secret" not in text.lower()
    assert "sqlite" not in text
    assert {action["op"] for action in json.loads(text)["actions"]} == {"compact", "expire", "orphans"}


def test_apply_needs_yes(warehouse: Warehouse, capsys: pytest.CaptureFixture[str]) -> None:
    fragmented(warehouse)
    plan_file = warehouse.root / "plan.json"
    main(["plan", TABLE, "--ops", "compact", "-o", str(plan_file)])
    assert main(["apply", str(plan_file)]) == 2
    assert "pass --yes" in capsys.readouterr().err
    assert warehouse.data_file_count() == 4


def test_apply_with_allow_delete_removes_orphans_and_writes_the_audit_log(
    warehouse: Warehouse, capsys: pytest.CaptureFixture[str]
) -> None:
    fragmented(warehouse)
    orphan = old_orphan(warehouse)
    plan_file = warehouse.root / "plan.json"
    assert main(["plan", TABLE, "--ops", "orphans", "-o", str(plan_file), "--set", "max_delete_fraction=1.0"]) == 0

    limit = ["--set", "max_delete_fraction=1.0"]
    assert main(["apply", str(plan_file), "--yes", *limit]) == 4
    assert "orphans: refused: allow_delete is off" in capsys.readouterr().out
    assert orphan.exists()

    assert main(["apply", str(plan_file), "--yes", "--allow-delete", *limit]) == 0
    printed = capsys.readouterr().out
    assert "safety limits of this run: grace_ms=259200000, max_delete_fraction=1.0, allow_delete=True" in printed
    assert "orphans: committed: deleted 1 orphan file(s)" in printed
    head_line = next(line for line in printed.splitlines() if line.startswith("audit head "))
    assert head_line.startswith(f"audit head {TABLE}: line 1, sha256 ")
    assert not orphan.exists()
    assert warehouse.keys() == list(range(40))

    audit_dir = warehouse.root / "state" / "tidewater" / "audit"
    log = active_file(audit_dir, TABLE)
    assert str(orphan) in log.read_text()
    assert main(["doctor", "--verify-audit"]) == 0
    checked = capsys.readouterr().out
    assert "1 log(s), 0 problem(s)" in checked
    assert head_line in checked.splitlines()

    log.write_text(log.read_text().replace("orphan.parquet", "other.parquet"))
    log.open("a").write('{"prev":"0"}\n')
    assert main(["doctor", "--verify-audit", "--audit-dir", str(audit_dir)]) == 6
    assert "audit problem: db.events.jsonl:2: prev does not match" in capsys.readouterr().out


def test_plan_and_apply_expire_snapshots(warehouse: Warehouse, capsys: pytest.CaptureFixture[str]) -> None:
    fragmented(warehouse)
    plan_file = warehouse.root / "plan.json"
    assert main(["plan", TABLE, "--ops", "expire", "-o", str(plan_file), "--set", f"older_than_ms={DAY_MS}"]) == 0
    assert main(["apply", str(plan_file), "--yes", "--allow-delete"]) == 0
    assert "expire: committed: expired 3 snapshot(s)" in capsys.readouterr().out
    assert len(warehouse.facade.load(TABLE).metadata.snapshots) == 1
    assert warehouse.keys() == list(range(40))


def test_an_empty_plan_applies_with_exit_0(warehouse: Warehouse, capsys: pytest.CaptureFixture[str]) -> None:
    warehouse.append(range(5))
    plan_file = warehouse.root / "plan.json"
    assert main(["plan", TABLE, "--ops", "compact,dangling", "-o", str(plan_file)]) == 0
    assert main(["explain", str(plan_file)]) == 0
    assert "nothing to do" in capsys.readouterr().out
    assert main(["apply", str(plan_file), "--yes"]) == 0
    assert "the plan holds no actions" in capsys.readouterr().out


def test_a_plan_file_cannot_weaken_the_safety_limits(warehouse: Warehouse, capsys: pytest.CaptureFixture[str]) -> None:
    """Security review M4: apply ran with the limits recorded in the plan, and the plan hash
    is unkeyed, so an edited plan with the 20 percent check switched off was accepted."""
    warehouse.append(range(5))
    orphans = [old_orphan(warehouse, f"orphan-{number}.parquet") for number in range(6)]
    orphan = orphans[0]
    plan_file = warehouse.root / "plan.json"
    assert main(["plan", TABLE, "--ops", "orphans", "-o", str(plan_file), "--set", "max_delete_fraction=1.0"]) == 0
    capsys.readouterr()

    assert main(["apply", str(plan_file), "--yes", "--allow-delete"]) == 4
    captured = capsys.readouterr()
    assert "safety limits of this run: grace_ms=259200000, max_delete_fraction=0.2, allow_delete=True" in captured.out
    assert "the plan records weaker safety limits than this run: max_delete_fraction 1.0 is over 0.2" in captured.err
    assert orphan.exists()

    assert main(["apply", str(plan_file), "--yes", "--allow-delete", "--accept-weaker-plan-limits"]) == 5
    assert "orphans: safety-abort:" in capsys.readouterr().out
    assert all(path.exists() for path in orphans)

    assert main(["apply", str(plan_file), "--yes", "--allow-delete", "--set", "max_delete_fraction=1.0"]) == 0
    assert not any(path.exists() for path in orphans)


def test_the_command_line_cannot_set_the_unsafe_grace_switch_or_work_settings_on_apply(
    warehouse: Warehouse, capsys: pytest.CaptureFixture[str]
) -> None:
    fragmented(warehouse)
    plan_file = warehouse.root / "plan.json"
    unsafe = ["--set", "grace_ms=0", "--set", "unsafe_short_grace=true"]
    assert main(["plan", TABLE, "-o", str(plan_file), *unsafe]) == 2
    assert "--set unsafe_short_grace: this option cannot be set from the command line" in capsys.readouterr().err
    assert main(["plan", TABLE, "-o", str(plan_file), "--set", "grace_ms=0", "--set", "min_grace_ms=0"]) == 2
    assert "unknown engine option(s): min_grace_ms" in capsys.readouterr().err
    assert main(["plan", TABLE, "--ops", "compact", "-o", str(plan_file)]) == 0
    assert main(["apply", str(plan_file), "--yes", *unsafe]) == 2
    assert main(["apply", str(plan_file), "--yes", "--set", "target_file_size_bytes=1"]) == 2
    assert "only grace_ms, max_delete_fraction, plan_max_age_ms can be set here" in capsys.readouterr().err
    assert warehouse.data_file_count() == 4
    assert parse_settings(["grace_ms=7"], only=("grace_ms",)) == {"grace_ms": 7}


# --- exit codes --------------------------------------------------------------------------


def test_exit_2_for_usage_errors(warehouse: Warehouse, capsys: pytest.CaptureFixture[str]) -> None:
    plan_file = warehouse.root / "plan.json"
    assert main(["plan", TABLE, "--ops", "compact,shrink", "-o", str(plan_file)]) == 2
    assert main(["plan", "events", "-o", str(plan_file)]) == 2
    assert main(["plan", TABLE, "-o", str(plan_file), "--set", "nope=1"]) == 2
    assert main(["plan", TABLE, "-o", str(plan_file), "--set", "grace_ms=5"]) == 2
    assert main(["plan", "db.missing", "-o", str(plan_file)]) == 2
    assert main(["explain", str(warehouse.root / "absent.json")]) == 2
    plan_file.write_text("{not json")
    assert main(["explain", str(plan_file)]) == 2
    plan_file.write_text("[]")
    assert main(["apply", str(plan_file), "--yes"]) == 2
    assert "is not a plan file" in capsys.readouterr().err
    with pytest.raises(SystemExit) as info:
        main(["plan", TABLE])
    assert info.value.code == 2


def test_exit_2_for_a_plan_file_that_was_edited(warehouse: Warehouse, capsys: pytest.CaptureFixture[str]) -> None:
    fragmented(warehouse)
    plan_file = warehouse.root / "plan.json"
    main(["plan", TABLE, "--ops", "compact", "-o", str(plan_file)])
    edited = json.loads(plan_file.read_text())
    edited["actions"][0]["inputs"].pop()
    plan_file.write_text(json.dumps(edited))
    assert main(["apply", str(plan_file), "--yes"]) == 2
    assert "hash does not match" in capsys.readouterr().err
    assert warehouse.data_file_count() == 4


def test_exit_4_when_the_plan_is_stale(warehouse: Warehouse, capsys: pytest.CaptureFixture[str]) -> None:
    fragmented(warehouse)
    plan_file = warehouse.root / "plan.json"
    main(["plan", TABLE, "--ops", "compact", "-o", str(plan_file)])
    warehouse.append(range(100, 105))
    expired = drive(start_run(warehouse.engine_context(older_than_ms=0), TABLE, OpKind.EXPIRE))
    assert expired.kind is OutcomeKind.COMMITTED

    assert main(["apply", str(plan_file), "--yes"]) == 4
    assert "RefusedError" in capsys.readouterr().err
    assert warehouse.data_file_count() == 5


def test_exit_4_when_validation_loses_the_only_group(warehouse: Warehouse, capsys: pytest.CaptureFixture[str]) -> None:
    files = fragmented(warehouse)
    plan_file = warehouse.root / "plan.json"
    main(["plan", TABLE, "--ops", "compact", "-o", str(plan_file)])
    warehouse.delete_position(files[0], 0)

    assert main(["apply", str(plan_file), "--yes"]) == 4
    assert "compact: validation:" in capsys.readouterr().out
    assert warehouse.data_file_count() == 4
    assert warehouse.keys() == list(range(1, 40))


def test_exit_5_for_a_safety_abort(warehouse: Warehouse, capsys: pytest.CaptureFixture[str]) -> None:
    warehouse.append(range(5))
    orphans = [old_orphan(warehouse, f"orphan-{number}.parquet") for number in range(6)]
    plan_file = warehouse.root / "plan.json"
    assert main(["plan", TABLE, "--ops", "orphans", "-o", str(plan_file)]) == 5
    assert "SafetyAbortError: orphan cleanup would abort" in capsys.readouterr().err
    assert not plan_file.exists()
    assert all(path.exists() for path in orphans)


def test_exit_6_when_the_catalog_is_not_configured(warehouse: Warehouse, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["inspect", TABLE, "--catalog", "elsewhere"]) == 6
    assert "catalog 'elsewhere' is not configured" in capsys.readouterr().err


def test_exit_code_rules() -> None:
    assert error_exit_code(UsageError("x")) == 2
    assert error_exit_code(CommitConflictError("x")) == 3
    assert error_exit_code(ValidationConflictError("x")) == 4
    assert error_exit_code(RefusedError("x")) == 4
    assert error_exit_code(SafetyAbortError("x")) == 5
    assert error_exit_code(EnvironmentProblemError("x")) == 6
    assert exit_code([]) == 0
    committed = Outcome(OpKind.COMPACT, OutcomeKind.COMMITTED)
    conflict = Outcome(OpKind.EXPIRE, OutcomeKind.CONFLICT)
    aborted = Outcome(OpKind.ORPHANS, OutcomeKind.SAFETY_ABORT)
    assert exit_code([committed, conflict]) == 3
    assert exit_code([conflict, aborted, committed]) == 5


# --- parsing and wiring ------------------------------------------------------------------


def test_commands_are_listed_in_one_tuple() -> None:
    assert [command.__name__.rsplit(".", 1)[1] for command in COMMANDS] == [
        "doctor",
        "inspect_table",
        "plan",
        "explain",
        "apply",
        "check",
        "mutants",
        "soak",
        "bench",
        "stack",
        "report",
    ]
    assert all(callable(command.register) and callable(command.run) for command in COMMANDS)


def test_argument_parsing_rules() -> None:
    assert parse_ops("compact, expire") == (OpKind.COMPACT, OpKind.EXPIRE)
    with pytest.raises(UsageError):
        parse_ops(" , ")
    assert parse_settings(["retain_last=3", "allow_delete=true", "small_file_fraction=0.5"]) == {
        "retain_last": 3,
        "allow_delete": True,
        "small_file_fraction": 0.5,
    }
    for bad in ("retain_last", "=3", "retain_last=three"):
        with pytest.raises(UsageError):
            parse_settings([bad])
    assert wiring.table_identifier("db.t") == "db.t"
    with pytest.raises(UsageError):
        wiring.table_identifier(".t")


def test_store_is_chosen_from_the_catalog_properties(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    assert isinstance(wiring.build_store({"warehouse": "file:///tmp/w"}), LocalStore)
    assert isinstance(wiring.build_store({"warehouse": "/tmp/w"}), LocalStore)
    with pytest.raises(EnvironmentProblemError, match=r"s3\.endpoint, s3\.access-key-id"):
        wiring.build_store({"warehouse": "s3://bucket/w", "s3.secret-access-key": "k"})
    s3 = wiring.build_store(
        {
            "warehouse": "s3://bucket/w",
            "s3.endpoint": "http://127.0.0.1:9",
            "s3.access-key-id": "id",
            "s3.secret-access-key": "key",
        }
    )
    assert isinstance(s3, S3Store)
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert wiring.audit_directory() == tmp_path / ".local" / "state" / "tidewater" / "audit"


def test_a_catalog_that_cannot_be_loaded_is_an_environment_problem(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PYICEBERG_HOME", str(tmp_path))
    monkeypatch.setenv("PYICEBERG_CATALOG__BROKEN__TYPE", "no-such-type")
    monkeypatch.setenv("PYICEBERG_CATALOG__BROKEN__WAREHOUSE", f"file://{tmp_path}/w")
    with pytest.raises(EnvironmentProblemError, match="cannot load catalog 'broken'"), wiring.open_context("broken"):
        pass


def test_timestamps_in_this_file_are_recent() -> None:
    assert dt.datetime.now(tz=dt.UTC).year >= 2025


# --- download checksums (security review M6) ------------------------------------------------


def test_doctor_checks_recorded_downloads_it_can_find_and_says_so_for_the_rest(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    (downloads / "good.tar.gz").write_bytes(b"good bytes")
    (downloads / "bad.tar.gz").write_bytes(b"tampered")
    good = hashlib.sha256(b"good bytes").hexdigest()
    bad = hashlib.sha256(b"the real bytes").hexdigest()
    absent = "a" * 64
    recorded = tmp_path / "checksums.txt"
    recorded.write_text(
        "# comment\n\n"
        f"{good}  good.tar.gz  https://example.invalid/good.tar.gz\n"
        f"{absent}  absent.tar.gz  https://example.invalid/absent.tar.gz\n"
        "nothash  ignored.tar.gz\n"
    )
    arguments = ["doctor", "--checksums", str(recorded), "--downloads", str(downloads)]
    assert main(arguments) == 0
    printed = capsys.readouterr().out
    assert f"checksum good.tar.gz: ok: {downloads / 'good.tar.gz'} matches the recorded SHA-256" in printed
    assert f"checksum absent.tar.gz: not checked: the file was not found in {downloads}" in printed
    assert "ignored.tar.gz" not in printed

    recorded.write_text(recorded.read_text() + f"{bad}  bad.tar.gz\n")
    assert main(arguments) == 6
    assert "checksum bad.tar.gz: MISMATCH:" in capsys.readouterr().out

    assert main(["doctor", "--checksums", str(tmp_path / "missing.txt")]) == 0
    assert "checksum downloads: not checked:" in capsys.readouterr().out


def test_checksum_helpers(tmp_path: Path) -> None:
    assert parse_checksums(
        "# c\n" + "A" * 64 + "  dir/x.tgz  https://e.invalid/x\n" + "b" * 64 + "  y.tgz\nshort z\n"
    ) == [
        Recorded("a" * 64, "x.tgz", "https://e.invalid/x"),
        Recorded("b" * 64, "y.tgz", ""),
    ]
    assert check_all(None, [])[0].status == STATUS_NOT_CHECKED
    empty = tmp_path / "empty.txt"
    empty.write_text("# nothing\n")
    assert check_all(empty, [])[0].detail.endswith("records no file")
    assert "no directory" in check_one(Recorded("a" * 64, "x.tgz", ""), []).detail
    (tmp_path / "x.tgz").mkdir()
    assert check_one(Recorded("a" * 64, "x.tgz", ""), [tmp_path]).status == STATUS_NOT_CHECKED
    assert default_download_directories(tmp_path)[0] == tmp_path / ".local" / "opt"


def test_the_repository_checksums_file_is_found_and_parses() -> None:
    found = default_checksums_file()
    assert found is not None
    names = [entry.name for entry in parse_checksums(found.read_text())]
    assert "lakekeeper-x86_64-unknown-linux-gnu.tar.gz" in names
    assert all(entry.url.startswith("https://") for entry in parse_checksums(found.read_text()))
