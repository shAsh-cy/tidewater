"""``python -m bench <suite> --runs 5``: run benchmark suites and publish their evidence.

``all`` runs every suite; ``report`` runs none and only rebuilds the summary, the bundle and
the generated regions of the docs from the evidence that exists.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path

from bench.engines import run as run_engines
from bench.runner import MODEL_SUITES, SuiteRun, run_suites
from bench.suite import Options, Suite
from tidewater.cli.common import add_summary_argument, write_summary
from tidewater.core.errors import TidewaterError
from tidewater.report.budget import measure_budget
from tidewater.report.build import build_bundle
from tidewater.report.tables import refresh_docs
from tidewater.store.clock import SystemClock

ALL_SUITES: Mapping[str, Suite] = {**MODEL_SUITES, "engines": run_engines}
DOCS = (Path("docs/BENCHMARKS.md"), Path("docs/COST_MODEL.md"))


def parser() -> argparse.ArgumentParser:
    found = argparse.ArgumentParser(prog="python -m bench", description=__doc__)
    found.add_argument("suite", choices=[*ALL_SUITES, "all", "report"])
    found.add_argument("--runs", type=int, default=5, help="runs per benchmark (default 5)")
    found.add_argument("--quick", action="store_true", help="one run on small tables; for tests, not for publishing")
    found.add_argument("--evidence", type=Path, default=Path("evidence"), help="evidence directory")
    found.add_argument("--work-dir", type=Path, default=None, help="where tables are written (default: a temp dir)")
    found.add_argument("--no-docs", action="store_true", help="do not refresh the generated regions of the docs")
    add_summary_argument(found)
    return found


def counts(done: Sequence[SuiteRun]) -> dict[str, int]:
    """What the suites measured. The comparison names an engine that is not installed as not run."""
    rows = [row for run in done for row in run.output.engines or ()]
    not_run = sum(row["status"] == "not_run" for row in rows)
    return {
        "results": sum(len(run.output.results) for run in done),
        "engine rows run": len(rows) - not_run,
        "engine rows not run": not_run,
    }


def publish(evidence_dir: Path, *, docs: bool) -> None:
    """Rebuild summary and bundle, refresh the docs, and report the evidence size."""
    result = build_bundle(evidence_dir, SystemClock())
    if result.missing:
        print(f"not generated: {', '.join(result.missing)}")
    if docs:
        present = [path for path in DOCS if path.is_file()]
        for path in refresh_docs(evidence_dir, present):
            print(f"refreshed {path}")
    budget = measure_budget(evidence_dir)
    print(f"evidence size: {budget.total_bytes} bytes of {budget.total_budget_bytes} allowed")
    for problem in budget.problems():
        print(f"budget: {problem}")


def main(argv: Sequence[str] | None = None) -> int:
    args = parser().parse_args(argv)
    runs = 1 if args.quick else args.runs
    names = list(ALL_SUITES) if args.suite == "all" else [args.suite]
    try:
        if args.suite != "report":
            with tempfile.TemporaryDirectory(prefix="tidewater-bench-") as temporary:
                options = Options(runs=runs, quick=args.quick, work_dir=args.work_dir or Path(temporary))
                done = run_suites(names, ALL_SUITES, options, args.evidence, SystemClock())
            for run in done:
                print(f"{run.name}: {run.seconds:.1f} s")
            write_summary(args.summary, counts(done))
            print(f"total: {sum(run.seconds for run in done):.1f} s")
        publish(args.evidence, docs=not args.no_docs)
    except TidewaterError as err:
        print(f"bench failed: {type(err).__name__}: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
