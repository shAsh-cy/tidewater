"""Suite ``memory``: peak resident memory of a rewrite, over a measured baseline.

What is measured, exactly: ``VmHWM`` (peak resident set) of a fresh Python process (see
``bench.memory_child``). The baseline process imports the engine and opens the table
(catalog, table metadata, every manifest of the current snapshot). The rewrite process does
the same and then compacts the whole table as one group into files of the target size. The
published figure is (rewrite peak minus baseline peak) divided by the target file size; the
target is at most 3. Peak RSS includes memory the allocator holds but no longer uses.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from bench.model import Layout, ModelEnv
from bench.raw import RawLog
from bench.rewrite import BenchmarkFailedError
from bench.suite import Options, SuiteOutput, bench_result, scratch
from tidewater.core.units import MIB

FULL = Layout(partitions=1, files_per_partition=96, rows_per_file=25_000)
FULL_TARGET_BYTES = 32 * MIB
QUICK = Layout(partitions=1, files_per_partition=6, rows_per_file=2_000)
QUICK_TARGET_BYTES = 128 * 1024
MEMORY_TARGET = 3.0
CHILD_TIMEOUT_S = 600
REPO_ROOT = Path(__file__).resolve().parent.parent


def run_child(mode: str, root: Path, identifier: str, target_bytes: int) -> dict[str, Any]:
    """Run one child process and return the JSON report of its last output line."""
    command = [sys.executable, "-m", "bench.memory_child", mode, str(root), identifier, str(target_bytes)]
    done = subprocess.run(command, capture_output=True, text=True, timeout=CHILD_TIMEOUT_S, check=False, cwd=REPO_ROOT)
    lines = done.stdout.strip().splitlines()
    if done.returncode != 0 or not lines:
        raise BenchmarkFailedError(f"memory child ({mode}) exited with {done.returncode}: {done.stderr[-500:]}")
    report: dict[str, Any] = json.loads(lines[-1])
    return report


def measure(root: Path, layout: Layout, target_bytes: int) -> tuple[float, float, dict[str, Any]]:
    """(baseline peak MiB, rewrite peak MiB, the rewrite child's report) for one fresh table."""
    with ModelEnv(root) as env:
        identifier = env.build("memory", layout)
    baseline = run_child("baseline", root, identifier, target_bytes)
    rewrite = run_child("rewrite", root, identifier, target_bytes)
    if rewrite.get("outcome") != "committed":
        raise BenchmarkFailedError(f"the rewrite in the memory child did not commit: {rewrite.get('reason')}")
    return baseline["max_rss_kib"] / 1024, rewrite["max_rss_kib"] / 1024, rewrite


def run(options: Options, raw: RawLog) -> SuiteOutput:
    layout, target = (QUICK, QUICK_TARGET_BYTES) if options.quick else (FULL, FULL_TARGET_BYTES)
    baselines: list[float] = []
    rewrites: list[float] = []
    for number in range(options.runs):
        with scratch(options, f"memory-{number}") as root:
            baseline_mib, rewrite_mib, report = measure(root, layout, target)
        baselines.append(baseline_mib)
        rewrites.append(rewrite_mib)
        raw.add(
            "memory.rewrite",
            number,
            baseline_mib=baseline_mib,
            rewrite_mib=rewrite_mib,
            target_bytes=target,
            files_added=report.get("files_added"),
        )
    target_mib = target / MIB
    over = [(rewrite - baseline) / target_mib for rewrite, baseline in zip(rewrites, baselines, strict=True)]
    size = f"{target_mib:g} MiB"
    return SuiteOutput(
        results=[
            bench_result(
                "memory.rewrite_over_baseline",
                f"Rewrite peak RSS minus baseline peak RSS, in units of the target file size ({size})",
                "x target file size",
                over,
                target_ratio=MEMORY_TARGET,
            ),
            bench_result(
                "memory.baseline_rss", "Peak RSS of a process that imports and opens the table", "MiB", baselines
            ),
            bench_result(
                "memory.rewrite_rss", f"Peak RSS of a process that rewrites into {size} files", "MiB", rewrites
            ),
        ]
    )
