from __future__ import annotations

import json
from pathlib import Path

import pytest

from tidewater.core.errors import (
    AmbiguousCommitError,
    CommitConflictError,
    PathSafetyError,
    RefusedError,
    RetriesExhaustedError,
    SafetyAbortError,
    TidewaterError,
    TransientStoreError,
    UsageError,
    ValidationConflictError,
)
from tidewater.core.outcome import OutcomeKind
from tidewater.core.types import OpKind
from tidewater.engine.audit import (
    GENESIS,
    AuditRecord,
    FileAuditLog,
    MemoryAuditLog,
    active_file,
    chained_line,
    file_stem,
    line_hash,
    needs_rollover,
    segment_files,
    tables_in,
    verify,
)
from tidewater.engine.config import DAY_MS, MIB, EngineConfig, grace_too_short
from tidewater.engine.cost import (
    CompactionShape,
    MetadataShape,
    RequestCountPredictor,
    list_requests,
    payback_reads,
)
from tidewater.engine.outcomes import (
    failed_group,
    failed_outcome,
    failure_kind,
    failure_reason,
    may_delete_written_files,
)

# --- config ------------------------------------------------------------------------------


def test_config_defaults() -> None:
    config = EngineConfig()
    assert config.target_file_size_bytes == 128 * MIB
    assert config.small_file_fraction == 0.75
    assert config.min_input_files == 2
    assert config.delete_ratio_threshold == 0.1
    assert config.retain_last == 1
    assert config.grace_ms == 3 * DAY_MS
    assert config.min_grace_ms == DAY_MS
    assert config.max_delete_fraction == 0.2
    assert config.plan_max_age_ms == DAY_MS
    assert config.allow_delete is False
    assert config.unsafe_short_grace is False
    assert config.group_capacity_bytes == 128 * MIB
    assert EngineConfig(max_group_bytes=5).group_capacity_bytes == 5
    policy = config.retry_policy()
    assert (policy.max_retries, policy.min_wait_ms, policy.max_wait_ms, policy.total_timeout_ms) == (
        4,
        100,
        10_000,
        60_000,
    )


def test_from_options_overrides_a_base_and_round_trips_through_a_plan() -> None:
    base = EngineConfig(min_input_files=5)
    config = EngineConfig.from_options({"retain_last": 3, "small_file_fraction": 1}, base)
    assert (config.min_input_files, config.retain_last, config.small_file_fraction) == (5, 3, 1)
    assert EngineConfig.from_options(json.loads(json.dumps(config.to_dict()))) == config
    assert EngineConfig.from_options({}) == EngineConfig()
    assert EngineConfig.from_options({"older_than_ms": None, "max_group_bytes": 10}).max_group_bytes == 10


@pytest.mark.parametrize(
    "options",
    [
        {"nope": 1},
        {"allow_delete": 1},
        {"retain_last": True},
        {"retain_last": "3"},
        {"older_than_ms": 1.5},
        {"small_file_fraction": "half"},
    ],
)
def test_from_options_rejects_unknown_keys_and_wrong_types(options: dict[str, object]) -> None:
    with pytest.raises(UsageError):
        EngineConfig.from_options(options)


@pytest.mark.parametrize(
    "options",
    [
        {"target_file_size_bytes": 0},
        {"retain_last": 0},
        {"small_file_fraction": 1.5},
        {"max_delete_fraction": -0.1},
        {"retry_max_retries": -1},
        {"max_group_bytes": 0},
        {"older_than_ms": -1},
        {"grace_ms": DAY_MS - 1},
    ],
)
def test_config_values_are_validated(options: dict[str, object]) -> None:
    with pytest.raises(UsageError):
        EngineConfig.from_options(options)


def test_short_grace_needs_the_unsafe_switch() -> None:
    assert grace_too_short(10, 100, unsafe_short_grace=False)
    assert not grace_too_short(10, 100, unsafe_short_grace=True)
    assert not grace_too_short(100, 100, unsafe_short_grace=False)
    assert EngineConfig(grace_ms=0, unsafe_short_grace=True).grace_ms == 0


# --- cost --------------------------------------------------------------------------------


def test_request_count_predictor_for_compaction() -> None:
    shape = CompactionShape(
        input_files=14,
        input_bytes=1400,
        delete_files=3,
        delete_bytes=30,
        output_files=2,
        output_bytes=1300,
        manifests_read=5,
        manifests_written=3,
    )
    cost = RequestCountPredictor().compaction(shape)
    assert (cost.class_a, cost.class_b, cost.free_ops) == (5, 22, 0)
    assert (cost.bytes_read, cost.bytes_written) == (1430, 1300)
    assert cost.payback_reads == pytest.approx(27 / 15)
    assert cost.dollars == {}
    assert cost.terms["put_output_files"] == 2


def test_request_count_predictor_for_metadata_operations() -> None:
    predictor = RequestCountPredictor()
    orphans = predictor.orphans(MetadataShape(manifests_read=7, listed_objects=2500, deleted_objects=40))
    assert (orphans.class_a, orphans.class_b, orphans.free_ops) == (3, 7, 40)
    expire = predictor.expire(MetadataShape(manifests_read=4, manifests_written=1, deleted_objects=9))
    assert (expire.class_a, expire.class_b, expire.free_ops) == (1, 4, 9)
    dangling = predictor.dangling(MetadataShape(manifests_read=2, files_read=3, manifests_written=2))
    assert (dangling.class_a, dangling.class_b) == (2, 5)
    assert dangling.payback_reads is None


def test_cost_rules() -> None:
    assert [list_requests(n) for n in (0, 1, 1000, 1001)] == [1, 1, 1, 2]
    assert payback_reads(30, 10, 4) == 5
    assert payback_reads(30, 4, 4) is None
    assert payback_reads(30, 1, 2) is None


# --- outcomes ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("error", "kind"),
    [
        (CommitConflictError("x"), OutcomeKind.CONFLICT),
        (RetriesExhaustedError("x"), OutcomeKind.CONFLICT),
        (ValidationConflictError("x"), OutcomeKind.VALIDATION),
        (RefusedError("x"), OutcomeKind.REFUSED),
        (SafetyAbortError("x"), OutcomeKind.SAFETY_ABORT),
        (PathSafetyError("x"), OutcomeKind.SAFETY_ABORT),
        (AmbiguousCommitError("x"), OutcomeKind.FAILED),
        (TransientStoreError("x"), OutcomeKind.FAILED),
        (UsageError("x"), OutcomeKind.FAILED),
    ],
)
def test_every_failure_has_a_classified_kind_and_none_is_success(error: TidewaterError, kind: OutcomeKind) -> None:
    assert failure_kind(error) is kind
    assert failure_kind(error) not in (OutcomeKind.COMMITTED, OutcomeKind.NOTHING_TO_DO)
    outcome = failed_outcome(OpKind.COMPACT, error, planned_actions=2)
    assert (outcome.kind, outcome.planned_actions, outcome.snapshot_ids) == (kind, 2, ())
    assert failed_group("g", error).kind is kind


def test_written_files_may_be_deleted_only_after_a_definite_failure() -> None:
    assert may_delete_written_files(ValidationConflictError("x"))
    assert may_delete_written_files(RetriesExhaustedError("x"))
    assert may_delete_written_files(TransientStoreError("x"))
    assert not may_delete_written_files(AmbiguousCommitError("x"))
    assert "commit outcome unknown" in failure_reason(AmbiguousCommitError("timeout"))
    assert failure_reason(RefusedError("no")) == "RefusedError: no"


# --- audit -------------------------------------------------------------------------------


def record(number: int, action: str = "delete-object") -> AuditRecord:
    return AuditRecord(ts_ms=1000 + number, run_id="run-1", action=action, target=f"file:///t/data/{number}.parquet")


def test_every_line_holds_the_hash_of_the_line_before(tmp_path: Path) -> None:
    log = FileAuditLog(tmp_path)
    log.append("db.t", [record(1), record(2)])
    log.append("db.t", [record(3)])
    log.append("db.t", [])
    lines = active_file(tmp_path, "db.t").read_text().splitlines()
    parsed = [json.loads(line) for line in lines]
    assert [entry["prev"] for entry in parsed] == [GENESIS, line_hash(lines[0]), line_hash(lines[1])]
    assert parsed[0] == {
        "action": "delete-object",
        "detail": {},
        "prev": GENESIS,
        "run_id": "run-1",
        "table": "db.t",
        "target": "file:///t/data/1.parquet",
        "ts_ms": 1001,
    }
    assert verify(tmp_path, "db.t") == []
    assert tables_in(tmp_path) == ["db.t"]
    assert verify(tmp_path, "db.other") == []
    assert tables_in(tmp_path / "missing") == []


def test_a_new_log_object_continues_the_chain_on_disk(tmp_path: Path) -> None:
    FileAuditLog(tmp_path).append("db.t", [record(1)])
    FileAuditLog(tmp_path).append("db.t", [record(2)])
    assert verify(tmp_path, "db.t") == []
    assert len(active_file(tmp_path, "db.t").read_text().splitlines()) == 2


def test_memory_log_builds_the_same_chain(tmp_path: Path) -> None:
    memory = MemoryAuditLog()
    memory.append("db.t", [record(1)])
    memory.append("db.t", [record(2)])
    FileAuditLog(tmp_path).append("db.t", [record(1), record(2)])
    assert memory.lines("db.t") == active_file(tmp_path, "db.t").read_text().splitlines()
    assert memory.lines("db.other") == []
    assert memory.lines("db.t")[0] == chained_line(GENESIS, "db.t", record(1))


def test_verify_finds_a_changed_a_removed_and_a_broken_line(tmp_path: Path) -> None:
    log = FileAuditLog(tmp_path)
    log.append("db.t", [record(n) for n in range(1, 5)])
    path = active_file(tmp_path, "db.t")
    original = path.read_text().splitlines()

    changed = [original[0], original[1].replace("2.parquet", "9.parquet"), *original[2:]]
    path.write_text("\n".join(changed) + "\n")
    assert verify(tmp_path, "db.t") == ["db.t.jsonl:3: prev does not match the hash of the line before"]

    path.write_text("\n".join([original[0], *original[2:]]) + "\n")
    assert verify(tmp_path, "db.t") == ["db.t.jsonl:2: prev does not match the hash of the line before"]

    path.write_text("\n".join(original[1:]) + "\n")
    assert verify(tmp_path, "db.t") == ["db.t.jsonl:1: prev does not match the hash of the line before"]

    path.write_text(original[0] + "\nnot json\n" + '{"no":"prev"}\n' + '{"prev": "x"}\n')
    problems = verify(tmp_path, "db.t")
    assert problems[0] == "db.t.jsonl:2: not valid JSON"
    assert problems[1] == "db.t.jsonl:3: no prev field"
    assert problems[2] == "db.t.jsonl:4: not in canonical form"


def test_the_log_rolls_over_at_the_size_cap_and_the_chain_spans_files(tmp_path: Path) -> None:
    line_size = len(chained_line(GENESIS, "db.t", record(1))) + 1
    log = FileAuditLog(tmp_path, max_bytes=2 * line_size + 10)
    for number in range(1, 8):
        log.append("db.t", [record(number)])
    segments = segment_files(tmp_path, "db.t")
    assert [path.name for path in segments] == ["db.t.000001.jsonl", "db.t.000002.jsonl", "db.t.000003.jsonl"]
    assert all(path.stat().st_size <= 2 * line_size + 10 for path in segments)
    first_of_second = json.loads(segments[1].read_text().splitlines()[0])
    assert first_of_second["prev"] == line_hash(segments[0].read_text().splitlines()[-1])
    assert verify(tmp_path, "db.t") == []
    assert tables_in(tmp_path) == ["db.t"]

    FileAuditLog(tmp_path, max_bytes=2 * line_size + 10).append("db.t", [record(8), record(9)])
    assert verify(tmp_path, "db.t") == []

    segments[0].unlink()
    assert verify(tmp_path, "db.t") == []
    segment_files(tmp_path, "db.t")[1].unlink()
    problems = verify(tmp_path, "db.t")
    assert problems[0] == "db.t: segment 000003 is missing"
    assert len(problems) == 2


def test_the_chain_continues_from_a_segment_when_the_active_file_is_gone(tmp_path: Path) -> None:
    line_size = len(chained_line(GENESIS, "db.t", record(1))) + 1
    log = FileAuditLog(tmp_path, max_bytes=line_size + 5)
    log.append("db.t", [record(1), record(2)])
    active_file(tmp_path, "db.t").unlink()
    log.append("db.t", [record(3)])
    (segment,) = segment_files(tmp_path, "db.t")
    assert json.loads(active_file(tmp_path, "db.t").read_text())["prev"] == line_hash(segment.read_text().strip())
    assert verify(tmp_path, "db.t") == []


def test_rollover_rule_and_file_names(tmp_path: Path) -> None:
    assert not needs_rollover(0, 500, 100)
    assert needs_rollover(60, 50, 100)
    assert not needs_rollover(50, 50, 100)
    assert file_stem("db.t") == "db.t"
    unsafe = file_stem("../etc/passwd")
    assert "/" not in unsafe
    assert not unsafe.startswith(".")
    assert file_stem("a/b") != file_stem("a_b")
    FileAuditLog(tmp_path).append("ns/weird table", [record(1)])
    assert verify(tmp_path, "ns/weird table") == []
    assert [path.parent for path in tmp_path.iterdir()] == [tmp_path]
