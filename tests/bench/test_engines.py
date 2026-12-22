from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from bench.engines import (
    QUICK,
    Counts,
    EngineSample,
    QueryTimes,
    Workload,
    comparison,
    complete_of,
    guarded,
    not_run_output,
    queries,
    reason_of,
    status_of,
    table_name,
)
from bench.evidence import write_evidence
from bench.machine import machine_details
from bench.raw import RawLog
from bench.suite import Options

from bench import engines
from tests.stack.fake_upstream import Sending, fake_upstream
from tests.stack.test_own_listeners import store_proxy
from tidewater.adapters.config import CatalogConfig
from tidewater.core.errors import EnvironmentProblemError, StoreError
from tidewater.core.outcome import Outcome, OutcomeKind
from tidewater.core.plan import Requests
from tidewater.core.types import OpKind
from tidewater.meter.meter import RequestMeter
from tidewater.report.documents import load_evidence
from tidewater.stack import proxy
from tidewater.stack.config import BinariesMissingError, find_binaries
from tidewater.stack.stack import Stack


def sample(wall: float, class_a: int, query_after: float, reason: str = "") -> EngineSample:
    return EngineSample(
        status="ran",
        reason=reason,
        wall_s=wall,
        before=Counts(300, 300, 2),
        after=Counts(4, 0, 3),
        requests=Requests(class_a, 100, 0, 1000, 2000 * class_a),
        query_before=QueryTimes({"full_scan": 60.0, "one_partition": 30.0, "point_lookup": 10.0}, 900),
        query_after=QueryTimes({"full_scan": query_after, "one_partition": 5.0, "point_lookup": 5.0}, 900),
    )


def test_table_names_and_queries() -> None:
    assert table_name("iceberg-go") == "ns.t_iceberg_go"
    found = queries("ns.t_none", Workload(partitions=3, rows_per_partition=100))
    assert list(found) == ["full_scan", "one_partition", "point_lookup"]
    assert found["full_scan"] == 'SELECT count(*), sum(amount) FROM ice."ns"."t_none"'
    assert "ts >= TIMESTAMP '2026-11-03' AND ts < TIMESTAMP '2026-11-04'" in found["one_partition"]
    assert found["point_lookup"].endswith("WHERE k = 151")
    assert Workload(partitions=3, rows_per_partition=100).rows == 300


def test_status_follows_the_outcome_kind() -> None:
    def outcome(kind: OutcomeKind) -> Outcome:
        return Outcome(OpKind.COMPACT, kind, reason="its own words")

    assert status_of(outcome(OutcomeKind.COMMITTED)) == "ran"
    assert status_of(outcome(OutcomeKind.NOTHING_TO_DO)) == "ran"
    assert status_of(outcome(OutcomeKind.UNSUPPORTED)) == "not_run"
    assert status_of(outcome(OutcomeKind.REFUSED)) == "not_run"
    assert status_of(outcome(OutcomeKind.FAILED)) == "failed"
    assert status_of(outcome(OutcomeKind.CONFLICT)) == "failed"
    before = QueryTimes({"full_scan": 1.0}, 10)
    assert reason_of(outcome(OutcomeKind.COMMITTED), before, QueryTimes({"full_scan": 1.0}, 10)) == ""
    assert reason_of(outcome(OutcomeKind.FAILED), before, None) == "failed: its own words"
    changed = reason_of(outcome(OutcomeKind.COMMITTED), before, QueryTimes({"full_scan": 1.0}, 9))
    assert changed == "the full scan counted 10 rows before and 9 after"


def test_comparison_takes_medians_over_the_runs() -> None:
    row = comparison("tidewater", [sample(2.0, 10, 20.0), sample(4.0, 14, 30.0), sample(3.0, 12, 40.0)])
    assert row["status"] == "ran"
    assert row["wall_s"] == {"median": 3.0, "min": 2.0, "max": 4.0}
    assert (row["data_files_before"], row["data_files_after"]) == (300, 4)
    assert (row["delete_files_before"], row["delete_files_after"], row["manifests_after"]) == (300, 0, 3)
    assert (row["class_a"], row["class_b"]) == (12.0, 100.0)
    assert row["dollars_r2"] == pytest.approx(12 * 4.5e-6 + 100 * 0.36e-6)
    assert row["bytes_rewritten"] == 24000.0
    assert row["query_ms_before"]["median"] == 100.0
    assert row["query_ms_after"] == {"median": 40.0, "min": 30.0, "max": 50.0}
    assert "reason" not in row
    noted = comparison("x", [sample(1.0, 1, 1.0, reason="nothing-to-do: no candidates")])
    assert noted["reason"] == "nothing-to-do: no candidates"


def test_comparison_reports_an_engine_that_did_not_run_in_its_own_words() -> None:
    declined = EngineSample("not_run", reason="zamboni is not installed")
    assert comparison("zamboni", [declined]) == {
        "engine": "zamboni",
        "status": "not_run",
        "reason": "zamboni is not installed",
    }
    mixed = comparison("x", [sample(1.0, 1, 1.0), EngineSample("failed", reason="failed: timeout"), declined])
    assert mixed == {"engine": "x", "status": "failed", "reason": "failed: timeout (in 2 of 3 runs)"}
    incomplete = EngineSample("ran", wall_s=1.0)
    assert complete_of(incomplete) is None
    assert complete_of(EngineSample("ran", wall_s=1.0, requests=Requests())) is None
    assert comparison("x", [incomplete])["status"] == "failed"
    assert comparison("x", [])["status"] == "failed"
    assert sample(1.0, 1, 1.0).to_raw()["before"] == {"data_files": 300, "delete_files": 300, "manifests": 2}
    assert declined.to_raw()["before"] is None


def test_a_step_that_raises_is_that_engines_failure() -> None:
    def broken() -> EngineSample:
        raise StoreError("s3://bucket/key: 503")

    assert guarded(broken) == EngineSample("failed", reason="StoreError: s3://bucket/key: 503")
    assert guarded(lambda: EngineSample("ran")).status == "ran"


def test_without_the_stack_every_engine_is_not_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def missing() -> None:
        raise BinariesMissingError("not installed", ("lakekeeper", "versitygw"))

    monkeypatch.setattr(engines, "find_binaries", missing)
    output = engines.run(Options(1, quick=True, work_dir=tmp_path), RawLog("engines", 1, quick=True, started_at="t"))
    assert output.engines is not None
    assert [row["engine"] for row in output.engines] == [
        "none",
        "pyiceberg",
        "tidewater",
        "zamboni",
        "iceberg-go",
        "spark",
    ]
    assert {row["status"] for row in output.engines} == {"not_run"}
    assert output.engines[0]["reason"] == "the local service stack is not installed: lakekeeper, versitygw"
    assert not output.operations
    assert not_run_output("why").engines == [
        {"engine": name, "status": "not_run", "reason": "why"} for name in engines.MEASURED
    ]


def test_a_missing_spark_is_not_run_and_names_what_is_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class NoTable(engines.Clients):
        def __init__(self) -> None:
            self.configs = {"engine": CatalogConfig("rest", "http://c", "wh")}
            self.sandbox = tmp_path

        def build(self, table: str) -> None:
            raise AssertionError(f"{table} must not be built for an engine that cannot run")

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    sample = engines.run_third_party(NoTable(), "spark")
    assert sample.status == "not_run"
    assert sample.reason.startswith("Spark is not installed: jdk-21")


@pytest.mark.engine
def test_quick_engine_comparison_through_the_stack(tmp_path: Path) -> None:
    try:
        find_binaries()
    except BinariesMissingError as exc:
        pytest.skip(f"stack binaries not installed: {', '.join(exc.missing)}")
    raw = RawLog("engines", 1, quick=True, started_at="t")
    output = engines.run(Options(1, quick=True, work_dir=tmp_path / "work"), raw)
    assert output.engines is not None
    by_name = {row["engine"]: row for row in output.engines}
    assert list(by_name) == ["none", "pyiceberg", "tidewater", "zamboni", "iceberg-go", "spark"]

    untouched = by_name["none"]
    assert untouched["status"] == "ran"
    assert untouched["data_files_before"] == untouched["data_files_after"] >= QUICK.partitions
    assert untouched["delete_files_before"] >= 1
    assert (untouched["class_a"], untouched["class_b"]) == (0.0, 0.0)

    tidewater = by_name["tidewater"]
    assert tidewater["status"] == "ran", tidewater.get("reason")
    assert tidewater["data_files_before"] == untouched["data_files_before"]
    assert tidewater["data_files_after"] == QUICK.partitions
    assert tidewater["delete_files_after"] == 0
    assert tidewater["class_a"] > 0
    assert tidewater["class_b"] > 0
    assert tidewater["bytes_rewritten"] > 0
    assert tidewater["dollars_r2"] > 0
    assert tidewater["query_ms_before"]["median"] > 0
    assert tidewater["query_ms_after"]["median"] > 0
    assert "reason" not in tidewater

    for name in ("pyiceberg", "zamboni", "iceberg-go", "spark"):
        assert by_name[name]["status"] in ("ran", "not_run", "failed")
        if by_name[name]["status"] != "ran":
            assert by_name[name]["reason"]

    assert [operation["id"] for operation in output.operations] == ["engine.compact"]
    operation = output.operations[0]
    assert operation["tier"] == "engine"
    assert operation["measured"]["class_a"] == tidewater["class_a"]
    assert operation["predicted"]["class_b"] > 0
    assert operation["minimum"]["class_b"] <= operation["measured"]["class_b"]
    assert output.coefficients["requests_per_file_write"] == 1.0
    assert float(output.coefficients["requests_per_file_read"]) > 0
    assert {record["name"] for record in raw.records} == {f"engines.{name}" for name in engines.MEASURED}

    write_evidence(tmp_path / "evidence", [output], machine_details(tmp_path), 1, "t")
    evidence = load_evidence(tmp_path / "evidence")
    benchmarks = evidence.get("benchmarks")
    assert benchmarks is not None
    assert len(benchmarks["engines"]) == 6
    assert list((tmp_path / "work" / "engines" / "stack" / "run").glob("*.pid")) == []


def test_nothing_is_measured_while_a_request_is_still_under_way(monkeypatch: pytest.MonkeyPatch) -> None:
    """It would be missing in the count of one engine and could be added to that of the next."""
    monkeypatch.setattr(proxy, "SETTLE_LIMIT_S", 0.05)
    monkeypatch.setattr(engines.Clients, "counts", lambda *_args: Counts(1, 0, 1))
    with fake_upstream() as upstream, store_proxy(upstream) as s3:
        clients = object.__new__(engines.Clients)
        clients.stack, clients.meter = cast(Stack, SimpleNamespace(s3_proxy=s3)), RequestMeter()
        upstream.may_answer.clear()

        def compact() -> Outcome:
            Sending(s3.ports["engine0"], "DELETE", "/b/wh/data/a.parquet")
            assert upstream.arrived.acquire(timeout=10)
            return Outcome(OpKind.COMPACT, OutcomeKind.COMMITTED)

        with pytest.raises(EnvironmentProblemError, match="left a request unanswered"):
            clients.metered("x", compact)
        with pytest.raises(EnvironmentProblemError, match="left a request unanswered"):
            clients.reads_per_file("ns.t")
        upstream.may_answer.set()
