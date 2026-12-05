"""The mutant runner: does the harness catch the bugs it claims to catch?

Each mutant is a source patch (``harness/mutants/Bxx-name.patch``) applied to a temporary
copy of the ``tidewater`` package, so production code carries no mutation flags. Every
search runs in a subprocess whose ``PYTHONPATH`` puts that copy first; the subprocess
reports which package file it imported, and a search that ran against anything else is an
error. The same searches run against an unpatched copy (the control) and must be clean.

A search is one directed seeded run (``harness.directed``) with a fixed step budget against
the reference engine in the model tier.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import tidewater
from tidewater.core.errors import EnvironmentProblemError, UsageError
from tidewater.core.outcome import EXIT_INVARIANT_VIOLATION, EXIT_OK
from tidewater.harness.directed import DEFAULT_STEPS, directed_script
from tidewater.harness.documents import SCHEMA_VERSION
from tidewater.harness.minimize import minimize
from tidewater.harness.ops import Op
from tidewater.harness.reference import reference_engine
from tidewater.harness.run import invariants_of, run_script
from tidewater.harness.world import WorldConfig
from tidewater.report.validate import validate_document

CONTROL = "control"
STATUS_RAN = "ran"
STATUS_NOT_APPLICABLE = "not_applicable"
DEFAULT_SEARCHES = 20
DEFAULT_WORKERS = 6
DEFAULT_SEARCH_TIMEOUT_S = 900
DEFAULT_MINIMIZE_TESTS = 30
_SEARCH_COMMAND = "search"
_MINIMIZE_COMMAND = "minimize"
_B13_DECISION = (
    "Not applicable (docs/adr/0005): no engine under test rewrites rows of a format v3 table, "
    "so there is no code that could lose row lineage; compaction of v3 tables is refused."
)
_PROOF_PATCH = "P01-proof-ignores-reachability.patch"
_MASKED_DECISION = (
    "Masked by the engine's deletion proof (docs/adr/0035): every delete is checked again against "
    "the table metadata as re-read at delete time, so this one mistake cannot remove a referenced "
    "file and no invariant is violated. The searches do catch it once the proof's reachability "
    "condition is removed as well; see the entry {twin}."
)


@dataclass(frozen=True, slots=True)
class MutantSpec:
    id: str
    name: str
    mistake: str
    expected: tuple[str, ...]
    decision: str = ""
    """For a mutant the searches do not find: the recorded decision."""
    patches: tuple[str, ...] = ()
    """Patch file names when the mutant is not the single patch named after it."""

    @property
    def file_stem(self) -> str:
        return self.id.replace("+", "-")

    @property
    def patch_names(self) -> tuple[str, ...]:
        return self.patches or (f"{self.id}-{self.name}.patch",)


MUTANTS: tuple[MutantSpec, ...] = (
    MutantSpec(
        "B01",
        "skip-position-delete-validation",
        "Skip validation of new position deletes against the rewrite group",
        ("I5",),
    ),
    MutantSpec(
        "B02",
        "new-sequence-number-for-replacements",
        "Commit replacement files with a new sequence number instead of the starting one",
        ("I5",),
    ),
    MutantSpec("B03", "orphans-ignore-grace", "Orphan cleanup ignores the grace window", ("I3", "I4")),
    MutantSpec("B04", "reachable-from-main-only", "Reachable set computed from main only", ("I2", "I3")),
    MutantSpec(
        "B05",
        "expiry-deletes-shared-files",
        "Expiry deletes a file still referenced through a manifest shared with a retained snapshot",
        ("I2", "I3"),
        _MASKED_DECISION.format(twin="B05+P01"),
    ),
    MutantSpec(
        "B06",
        "reachable-set-before-listing",
        "Orphan cleanup computes the reachable set before listing",
        ("I3",),
        _MASKED_DECISION.format(twin="B06+P01"),
    ),
    MutantSpec(
        "B07",
        "equality-delete-applies-to-same-sequence",
        "Equality-delete applicability uses <= instead of <",
        ("I1",),
    ),
    MutantSpec("B08", "positions-off-by-one", "Off-by-one when applying positions (1-based)", ("I1",)),
    MutantSpec("B09", "last-batch-dropped", "Last record batch of a bin dropped on flush", ("I1",)),
    MutantSpec("B10", "wrong-partition-value", "Rows written under the wrong partition value", ("I1", "I7")),
    MutantSpec(
        "B11",
        "retry-without-validation",
        "Retry rebuilds manifests without re-running validation",
        ("I5",),
    ),
    MutantSpec(
        "B12",
        "delete-after-ambiguous-commit",
        "Files deleted after an ambiguous commit that actually landed",
        ("I3",),
        _MASKED_DECISION.format(twin="B12+P01"),
    ),
    MutantSpec("B13", "row-lineage-not-preserved", "Row lineage columns not preserved (v3)", ("I6",), _B13_DECISION),
    MutantSpec(
        "B14",
        "summary-totals-ignore-removed-files",
        "Snapshot summary counts computed from planned rather than committed files",
        ("I7",),
    ),
    MutantSpec("B15", "conflict-reported-as-success", "Conflict swallowed and reported as success", ("I8",)),
    MutantSpec(
        "B16",
        "dangling-pass-removes-applicable-delete",
        "Dangling-delete pass removes a delete that still applies to a live file",
        ("I1", "I5"),
    ),
    MutantSpec(
        "B05+P01",
        "expiry-deletes-shared-files-without-proof",
        "B05 together with a deletion proof that ignores reachability",
        ("I2", "I3"),
        patches=("B05-expiry-deletes-shared-files.patch", _PROOF_PATCH),
    ),
    MutantSpec(
        "B06+P01",
        "reachable-set-before-listing-without-proof",
        "B06 together with a deletion proof that ignores reachability",
        ("I3",),
        patches=("B06-reachable-set-before-listing.patch", _PROOF_PATCH),
    ),
    MutantSpec(
        "B12+P01",
        "delete-after-ambiguous-commit-without-proof",
        "B12 together with a deletion proof that ignores reachability",
        ("I3",),
        patches=("B12-delete-after-ambiguous-commit.patch", _PROOF_PATCH),
    ),
)
NOT_APPLICABLE = frozenset({"B13"})


def default_patch_dir() -> Path:
    """``harness/mutants`` of the source checkout the package was imported from."""
    return Path(tidewater.__file__).resolve().parents[2] / "harness" / "mutants"


# --- the search, as it runs inside the subprocess -------------------------------------


def search(seed: int, steps: int, work: Path) -> dict[str, Any]:
    """One directed search against the reference engine. Returns a JSON-safe record."""
    started = time.perf_counter_ns()
    result = run_script(
        work / "warehouse", [reference_engine, reference_engine], WorldConfig(seed=seed), directed_script(seed, steps)
    )
    seconds = (time.perf_counter_ns() - started) / 1e9
    violation = result.violation
    return {
        "package": str(Path(tidewater.__file__).resolve()),
        "seed": seed,
        "detected": violation is not None,
        "invariant": violation.invariant if violation is not None else None,
        "invariants": invariants_of(result.violations),
        "summary": violation.summary if violation is not None else None,
        "steps": len(result.steps),
        "seconds": round(seconds, 3),
        "ops": [op.to_json() for op in result.ops],
    }


def minimize_record(record: dict[str, Any], work: Path, max_tests: int) -> dict[str, Any]:
    """Shrink the operations of a detecting search while the same invariant still fires."""
    recorded = [Op.from_json(raw) for raw in record["ops"]]
    smallest = minimize(
        work,
        [reference_engine, reference_engine],
        WorldConfig(seed=int(record["seed"])),
        recorded,
        str(record["invariant"]),
        max_tests=max_tests,
    )
    violation = smallest.result.violation
    return {
        "package": str(Path(tidewater.__file__).resolve()),
        "seed": record["seed"],
        "invariant": record["invariant"],
        "summary": violation.summary if violation is not None else record["summary"],
        "ops": [op.to_json() for op in smallest.ops],
        "replays": smallest.replays,
    }


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point of the search subprocess: ``python -m tidewater.harness.mutants search ...``."""
    parser = argparse.ArgumentParser(prog="tidewater.harness.mutants")
    parser.add_argument("command", choices=[_SEARCH_COMMAND, _MINIMIZE_COMMAND])
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--steps", type=int, default=DEFAULT_STEPS)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--record", type=Path)
    parser.add_argument("--max-tests", type=int, default=DEFAULT_MINIMIZE_TESTS)
    parser.add_argument("--out", type=Path, required=True)
    arguments = parser.parse_args(argv)
    if arguments.command == _SEARCH_COMMAND:
        answer = search(arguments.seed, arguments.steps, arguments.work)
    else:
        if arguments.record is None:
            raise UsageError("minimize needs --record")
        record = json.loads(arguments.record.read_text(encoding="utf-8"))
        answer = minimize_record(record, arguments.work, arguments.max_tests)
    arguments.out.write_text(json.dumps(answer), encoding="utf-8")
    return EXIT_OK


# --- the runner ------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class MutantOptions:
    searches: int = DEFAULT_SEARCHES
    budget_steps: int = DEFAULT_STEPS
    only: tuple[str, ...] | None = None
    workers: int = DEFAULT_WORKERS
    first_seed: int = 1
    patch_dir: Path | None = None
    work_dir: Path | None = None
    search_timeout_s: int = DEFAULT_SEARCH_TIMEOUT_S
    minimize_tests: int = DEFAULT_MINIMIZE_TESTS
    control: bool = True


@dataclass(slots=True)
class MutantOutcome:
    spec: MutantSpec
    status: str
    records: list[dict[str, Any]] = field(default_factory=list)
    counterexample: dict[str, Any] | None = None

    @property
    def detections(self) -> list[dict[str, Any]]:
        return [record for record in self.records if record["detected"]]

    @property
    def fired(self) -> list[str]:
        """Invariants reported first by the detecting searches, most frequent first."""
        counts: dict[str, int] = {}
        for record in self.detections:
            counts[record["invariant"]] = counts.get(record["invariant"], 0) + 1
        return sorted(counts, key=lambda invariant: (-counts[invariant], invariant))

    def document(self, counterexample_path: str | None) -> dict[str, Any]:
        found = self.detections
        document: dict[str, Any] = {
            "id": self.spec.id,
            "name": self.spec.name,
            "mistake": self.spec.mistake,
            "expected": list(self.spec.expected),
            "status": self.status,
            "searches": len(self.records),
            "detected": len(found),
            "fired": self.fired,
            "median_steps_to_detect": statistics.median(r["steps"] for r in found) if found else None,
            "median_seconds_to_detect": round(statistics.median(r["seconds"] for r in found), 3) if found else None,
            "counterexample": counterexample_path,
        }
        if self.spec.decision and not found:
            document["decision"] = self.spec.decision
        return document


@dataclass(slots=True)
class MutantsResult:
    options: MutantOptions
    mutants: list[MutantOutcome]
    control: list[dict[str, Any]]
    wall_seconds: float

    @property
    def control_violations(self) -> list[dict[str, Any]]:
        return [record for record in self.control if record["detected"]]

    @property
    def missed(self) -> list[MutantOutcome]:
        return [m for m in self.mutants if m.status == STATUS_RAN and not m.detections]

    @property
    def exit_code(self) -> int:
        """10 when the control found a violation in the unmutated package, otherwise 0."""
        return EXIT_INVARIANT_VIOLATION if self.control_violations else EXIT_OK

    def document(self, generated_at: str | None = None) -> dict[str, Any]:
        document: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "kind": "mutants",
            "searches_per_mutant": self.options.searches,
            "budget_steps": self.options.budget_steps,
            "mutants": [
                m.document(f"mutants/{m.spec.file_stem}.json" if m.counterexample is not None else None)
                for m in self.mutants
            ],
        }
        if generated_at is not None:
            document["generated_at"] = generated_at
        validate_document(document)
        return document

    def markdown(self) -> str:
        """The detection table for docs/HARNESS.md."""
        lines = [
            "| Mutant | Mistake | Expected | Detected | Fired | Median steps | Median seconds |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
        for outcome in self.mutants:
            row = outcome.document(None)
            if outcome.status == STATUS_NOT_APPLICABLE:
                detected = "not applicable"
            else:
                detected = f"{row['detected']} of {row['searches']}"
            steps = row["median_steps_to_detect"]
            seconds = row["median_seconds_to_detect"]
            cells = [
                outcome.spec.id,
                outcome.spec.mistake,
                ", ".join(outcome.spec.expected),
                detected,
                ", ".join(row["fired"]) or "none",
                "" if steps is None else f"{steps:g}",
                "" if seconds is None else f"{seconds:g}",
            ]
            lines.append("| " + " | ".join(cells) + " |")
        clean = len(self.control) - len(self.control_violations)
        lines.append("")
        lines.append(
            f"Control: {clean} of {len(self.control)} searches on the unmutated package ended with no violation. "
            f"Budget: {self.options.budget_steps} steps per search."
        )
        return "\n".join(lines) + "\n"

    def publish(self, evidence_dir: Path, generated_at: str | None = None) -> Path:
        """Write ``mutants.json``, the table ``mutants.md`` and one counterexample file per detected mutant."""
        (evidence_dir / "mutants").mkdir(parents=True, exist_ok=True)
        for outcome in self.mutants:
            if outcome.counterexample is not None:
                kept = {key: value for key, value in outcome.counterexample.items() if key != "package"}
                text = json.dumps(kept, indent=1, sort_keys=True) + "\n"
                (evidence_dir / "mutants" / f"{outcome.spec.file_stem}.json").write_text(text, encoding="utf-8")
        (evidence_dir / "mutants.md").write_text(self.markdown(), encoding="utf-8")
        target = evidence_dir / "mutants.json"
        target.write_text(json.dumps(self.document(generated_at), indent=1) + "\n", encoding="utf-8")
        return target


def chosen_mutants(only: Sequence[str] | None) -> list[MutantSpec]:
    if only is None:
        return list(MUTANTS)
    known = {spec.id: spec for spec in MUTANTS}
    unknown = sorted(set(only) - set(known))
    if unknown:
        raise UsageError(f"unknown mutant(s) {', '.join(unknown)}; known: {', '.join(known)}")
    return [known[identifier] for identifier in only]


def package_copy(target: Path, patches: Sequence[Path] = ()) -> Path:
    """Copy the imported ``tidewater`` package under ``target`` and apply ``patches`` to it.

    Returns the directory to put on ``PYTHONPATH``. A patch that does not apply cleanly is an
    error (``EnvironmentProblemError``), never a miss.
    """
    source = Path(tidewater.__file__).resolve().parent
    shutil.copytree(source, target / "tidewater", ignore=shutil.ignore_patterns("__pycache__"))
    for patch in patches:
        _apply(target, patch)
    return target


def _apply(target: Path, patch: Path) -> None:
    tool = shutil.which("patch")
    if tool is None:
        raise EnvironmentProblemError("the patch program is not installed; mutants need it")
    if not patch.is_file():
        raise EnvironmentProblemError(f"mutant patch {patch} does not exist")
    command = [tool, "-p2", "--batch", "--fuzz=0", "--no-backup-if-mismatch", "-d", str(target), "-i", str(patch)]
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise EnvironmentProblemError(f"mutant patch {patch.name} no longer applies: {done.stdout.strip()}")


class _Runner:
    """Launches search subprocesses against prepared package copies."""

    def __init__(self, options: MutantOptions, work: Path) -> None:
        self._options = options
        self._work = work
        self._count = 0

    def _run(self, package_dir: Path, arguments: Sequence[str], label: str) -> dict[str, Any]:
        self._count += 1
        out = self._work / f"answer-{label}.json"
        environment = {**os.environ, "PYTHONPATH": str(package_dir)}
        command = [sys.executable, "-m", "tidewater.harness.mutants", *arguments, "--out", str(out)]
        try:
            done = subprocess.run(
                command,
                capture_output=True,
                text=True,
                check=False,
                env=environment,
                cwd=self._work,
                timeout=self._options.search_timeout_s,
            )
        except subprocess.TimeoutExpired as err:
            raise EnvironmentProblemError(f"{label} did not finish in {self._options.search_timeout_s} s") from err
        if done.returncode != 0 or not out.is_file():
            raise EnvironmentProblemError(f"{label} failed with exit code {done.returncode}: {done.stderr[-2000:]}")
        answer: dict[str, Any] = json.loads(out.read_text(encoding="utf-8"))
        if not answer["package"].startswith(str(package_dir.resolve())):
            raise EnvironmentProblemError(f"{label} imported {answer['package']}, not the copy under {package_dir}")
        return answer

    def search(self, name: str, package_dir: Path, seed: int) -> dict[str, Any]:
        label = f"{name}-seed-{seed}"
        work = self._work / f"search-{label}"
        arguments = [
            _SEARCH_COMMAND,
            "--seed",
            str(seed),
            "--steps",
            str(self._options.budget_steps),
            "--work",
            str(work),
        ]
        try:
            return self._run(package_dir, arguments, label)
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def minimize(self, name: str, package_dir: Path, record: dict[str, Any]) -> dict[str, Any]:
        label = f"{name}-minimize"
        work = self._work / f"search-{label}"
        record_file = self._work / f"record-{name}.json"
        record_file.write_text(json.dumps(record), encoding="utf-8")
        arguments = [
            _MINIMIZE_COMMAND,
            "--record",
            str(record_file),
            "--work",
            str(work),
            "--max-tests",
            str(self._options.minimize_tests),
        ]
        try:
            return self._run(package_dir, arguments, label)
        finally:
            shutil.rmtree(work, ignore_errors=True)


def run_mutants(options: MutantOptions | None = None) -> MutantsResult:
    """Run every chosen mutant's searches and the control, in parallel subprocesses."""
    chosen_options = options if options is not None else MutantOptions()
    specs = chosen_mutants(chosen_options.only)
    patch_dir = chosen_options.patch_dir if chosen_options.patch_dir is not None else default_patch_dir()
    own_work = chosen_options.work_dir is None
    work = Path(tempfile.mkdtemp(prefix="tidewater-mutants-")) if own_work else chosen_options.work_dir
    if work is None:
        raise UsageError("no work directory")
    work.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter_ns()
    try:
        return _run_all(chosen_options, specs, patch_dir, work, started)
    finally:
        if own_work:
            shutil.rmtree(work, ignore_errors=True)


def _run_all(
    options: MutantOptions, specs: Sequence[MutantSpec], patch_dir: Path, work: Path, started: int
) -> MutantsResult:
    runner = _Runner(options, work)
    seeds = range(options.first_seed, options.first_seed + options.searches)
    live = [spec for spec in specs if spec.id not in NOT_APPLICABLE]
    copies = {
        spec.id: package_copy(work / f"package-{spec.file_stem}", [patch_dir / name for name in spec.patch_names])
        for spec in live
    }
    if options.control:
        copies[CONTROL] = package_copy(work / f"package-{CONTROL}")
    with ThreadPoolExecutor(max_workers=max(options.workers, 1)) as pool:
        pending = {
            name: [pool.submit(runner.search, name, copy, seed) for seed in seeds] for name, copy in copies.items()
        }
        records = {name: [future.result() for future in futures] for name, futures in pending.items()}
        first_hits = {
            spec.id: next((record for record in records[spec.id] if record["detected"]), None) for spec in live
        }
        shrinking = {
            name: pool.submit(runner.minimize, name, copies[name], record)
            for name, record in first_hits.items()
            if record is not None
        }
        counterexamples = {name: future.result() for name, future in shrinking.items()}
    outcomes = [
        MutantOutcome(spec, STATUS_NOT_APPLICABLE)
        if spec.id in NOT_APPLICABLE
        else MutantOutcome(spec, STATUS_RAN, records[spec.id], counterexamples.get(spec.id))
        for spec in specs
    ]
    wall = (time.perf_counter_ns() - started) / 1e9
    return MutantsResult(options, outcomes, records.get(CONTROL, []), round(wall, 1))


if __name__ == "__main__":
    sys.exit(main())
