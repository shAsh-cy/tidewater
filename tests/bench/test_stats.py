from __future__ import annotations

import gzip
import json
from pathlib import Path

import pytest
from bench.machine import cpu_model, disk_description, load_average, machine_details, memory_gb
from bench.memory_child import main as memory_child_main
from bench.memory_child import peak_rss_kib
from bench.raw import RawLog
from bench.stats import Stat, fit_two_terms, median_abs, met_target, ratio, summarize
from bench.suite import Options, bench_result, median_by_key, scratch, timed

from tidewater.core.errors import EnvironmentProblemError, UsageError
from tidewater.report.documents import read_raw_header
from tidewater.report.validate import load_schema


def test_summarize_reports_median_min_and_max() -> None:
    assert summarize([3.0, 1.0, 2.0]) == Stat(2.0, 1.0, 3.0)
    assert summarize([4.0, 1.0]) == Stat(2.5, 1.0, 4.0)
    assert summarize([7]).to_dict() == {"median": 7.0, "min": 7.0, "max": 7.0}
    with pytest.raises(UsageError):
        summarize([])


def test_ratio_and_target() -> None:
    assert ratio(Stat(3.0, 1.0, 9.0), Stat(2.0, 1.0, 3.0)) == 1.5
    assert ratio(Stat(3.0, 1.0, 9.0), Stat(0.0, 0.0, 0.0)) is None
    assert met_target(1.3, 1.3) is True
    assert met_target(1.31, 1.3) is False
    assert met_target(None, 1.3) is None
    assert met_target(1.0, None) is None


def test_median_abs_skips_undefined_values() -> None:
    assert median_abs([-10.0, None, 30.0, 20.0]) == 20.0
    assert median_abs([None]) is None
    assert median_abs([]) is None


def test_fit_recovers_exact_coefficients() -> None:
    files = [1.0, 4.0, 16.0, 1.0, 4.0, 16.0]
    megabytes = [1.0, 1.0, 1.0, 8.0, 8.0, 8.0]
    times = [2.0 + 0.5 * f + 3.0 * m for f, m in zip(files, megabytes, strict=True)]
    fit = fit_two_terms(files, megabytes, times)
    assert fit.intercept == pytest.approx(2.0)
    assert fit.a == pytest.approx(0.5)
    assert fit.b == pytest.approx(3.0)
    assert fit.r2 == pytest.approx(1.0)
    assert fit.points == 6


def test_fit_r2_drops_with_noise_and_is_one_for_a_constant() -> None:
    interaction = fit_two_terms([0.0, 1.0, 0.0, 1.0], [0.0, 0.0, 1.0, 1.0], [0.0, 1.0, 1.0, 3.0])
    assert (interaction.intercept, interaction.a, interaction.b) == pytest.approx((-0.25, 1.5, 1.5))
    assert interaction.r2 == pytest.approx(1 - 0.25 / 4.75)
    files = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]
    megabytes = [5.0, 1.0, 4.0, 2.0, 6.0, 3.0]
    constant = fit_two_terms(files, megabytes, [4.0] * 6)
    assert constant.r2 == 1.0
    assert constant.a == pytest.approx(0.0, abs=1e-9)


def test_fit_refuses_too_few_points_and_singular_designs() -> None:
    with pytest.raises(UsageError, match="at least four points"):
        fit_two_terms([1.0, 2.0, 3.0], [1.0, 2.0, 4.0], [1.0, 2.0, 3.0])
    with pytest.raises(UsageError, match="at least four points"):
        fit_two_terms([1.0, 2.0, 3.0, 4.0], [1.0], [1.0, 2.0, 3.0, 4.0])
    with pytest.raises(UsageError, match="singular"):
        fit_two_terms([1.0, 2.0, 3.0, 4.0], [2.0, 4.0, 6.0, 8.0], [1.0, 2.0, 3.0, 4.0])


def test_bench_result_against_a_floor() -> None:
    result = bench_result("rewrite.x", "Label", "s", [3.0, 2.0, 4.0], floor=[2.0, 2.0, 2.0], target_ratio=1.3)
    assert result["suite"] == "rewrite"
    assert result["stat"] == {"median": 3.0, "min": 2.0, "max": 4.0}
    assert result["floor"] == {"median": 2.0, "min": 2.0, "max": 2.0}
    assert (result["ratio_to_floor"], result["met"]) == (1.5, False)
    assert "stages" not in result
    met = bench_result("rewrite.x", "Label", "s", [2.0], floor=[2.0], target_ratio=1.3, stages={"plan": 0.5})
    assert (met["met"], met["stages"]) == (True, {"plan": 0.5})


def test_bench_result_without_a_floor_judges_the_median_itself() -> None:
    over = bench_result("memory.x", "Label", "x target file size", [3.5, 3.2], target_ratio=3.0)
    assert (over["floor"], over["ratio_to_floor"], over["met"]) == (None, None, False)
    plain = bench_result("memory.y", "Label", "MiB", [100.0])
    assert (plain["target_ratio"], plain["met"]) == (None, None)
    unpublished_target = bench_result("rewrite.z", "Label", "s", [3.0], floor=[0.0], target_ratio=1.3)
    assert unpublished_target["met"] is None


def test_median_by_key_and_timed() -> None:
    assert median_by_key([{"a": 1.0, "b": 5.0}, {"a": 3.0, "b": 7.0}, {"a": 2.0, "b": 6.0}]) == {"a": 2.0, "b": 6.0}
    assert median_by_key([]) == {}
    seconds, value = timed(lambda: 41 + 1)
    assert value == 42
    assert seconds >= 0.0


def test_scratch_directory_is_fresh_and_removed(tmp_path: Path) -> None:
    options = Options(runs=1, quick=True, work_dir=tmp_path)
    (tmp_path / "s").mkdir()
    (tmp_path / "s" / "stale").write_text("x")
    with scratch(options, "s") as path:
        assert path.is_dir()
        assert list(path.iterdir()) == []
    assert not path.exists()


def test_machine_text_parsers(tmp_path: Path) -> None:
    assert cpu_model("processor : 0\nmodel name\t: Fast CPU 9000\n") == "Fast CPU 9000"
    assert cpu_model("")
    assert memory_gb("MemTotal:       8388608 kB\nMemFree: 1 kB\n") == 8.0
    assert memory_gb("") == 0.0
    mounts = f"/dev/root / ext4 rw 0 0\nshort\n/dev/data {tmp_path.parent} xfs rw 0 0\n"
    described = disk_description(mounts, tmp_path)
    assert described.startswith(f"xfs on /dev/data (mounted at {tmp_path.parent}), ")
    assert described.endswith(" GiB free")
    assert disk_description("", tmp_path).startswith("unknown on unknown (mounted at unknown)")


def test_machine_details_match_the_schema(tmp_path: Path) -> None:
    details = machine_details(tmp_path)
    required = load_schema()["definitions"]["Benchmarks"]["properties"]["machine"]["required"]
    assert sorted(details) == sorted(required)
    assert isinstance(details["cores"], int)
    assert details["cores"] >= 1
    assert len(load_average()) == 3


def test_raw_log_writes_a_header_and_records(tmp_path: Path) -> None:
    raw = RawLog("rewrite", 5, quick=False, started_at="2026-12-04T10:00:00Z", started_load=[1.0, 2.0, 3.0])
    raw.add("rewrite.no_deletes", 0, rewrite_s=1.5)
    raw.add("rewrite.no_deletes", 1, rewrite_s=1.6)
    path = raw.write(tmp_path / "raw", 12.345)
    assert path.name == "rewrite.jsonl.gz"
    with gzip.open(path, "rt") as stream:
        lines = [json.loads(line) for line in stream]
    assert lines[0] == {
        "format": 1,
        "suite": "rewrite",
        "runs": 5,
        "quick": False,
        "started_at": "2026-12-04T10:00:00Z",
        "load_average": [1.0, 2.0, 3.0],
        "duration_s": 12.35,
        "records_total": 2,
        "records_written": 2,
        "truncated": False,
    }
    assert [line["run"] for line in lines[1:]] == [0, 1]
    assert lines[1]["rewrite_s"] == 1.5
    assert "load_1m" in lines[1]
    assert read_raw_header(path) == lines[0]


def test_raw_log_drops_the_newest_records_at_the_cap() -> None:
    raw = RawLog("big", 1, quick=True, started_at="t", started_load=[0.0, 0.0, 0.0])
    for number in range(300):
        raw.add("x", number, payload=f"{number:04d}-{number * 7919 % 10007:05d}")
    full = raw.encode(1.0, max_bytes=1_000_000)
    capped = raw.encode(1.0, max_bytes=len(full) // 2)
    assert len(capped) <= len(full) // 2
    lines = [json.loads(line) for line in gzip.decompress(capped).decode().splitlines()]
    header = lines[0]
    assert header["truncated"] is True
    assert header["records_total"] == 300
    assert 0 < header["records_written"] < 300
    assert [line["run"] for line in lines[1:]] == list(range(header["records_written"]))
    with pytest.raises(UsageError, match="too small"):
        raw.encode(1.0, max_bytes=10)


def test_memory_child_reads_peak_rss_and_checks_its_arguments(capsys: pytest.CaptureFixture[str]) -> None:
    assert peak_rss_kib("Name:\tpython\nVmHWM:\t  123456 kB\nVmRSS:\t 1000 kB\n") == 123456
    with pytest.raises(EnvironmentProblemError):
        peak_rss_kib("Name:\tpython\n")
    assert memory_child_main(["sideways", "/nowhere", "db.t", "1"]) == 2
    assert memory_child_main([]) == 2
    assert "usage:" in capsys.readouterr().err
