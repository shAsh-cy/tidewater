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
from collections.abc import Mapping, Sequence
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
EXIT_MISSED_DETECTION = 1
"""Exit code when a mutant with no recorded decision was detected in fewer searches than required."""
COUNT_DETECTED = "detected"
COUNT_OTHER = "other"
COUNT_CLEAN = "clean"
MAINTENANCE_LANE = "maintainer"
QUICK_SEEDS: tuple[tuple[str, tuple[int, ...]], ...] = (
    ("B09", (1, 2)),
    ("B14", (1, 2)),
    ("B01", (2, 4)),
    ("B04", (3, 4)),
)
"""The quick set: mutants that are reliably detected, each with seeds measured to detect it."""
_SEARCH_COMMAND = "search"
_MINIMIZE_COMMAND = "minimize"
_B13_DECISION = (
    "Not applicable (docs/adr/0005): no engine under test rewrites rows of a format v3 table, "
    "so there is no code that could lose row lineage; compaction of v3 tables is refused."
)
_PROOF_PATCH = "P01-proof-ignores-reachability.patch"
_STORE_PATCH = "S01-local-store-follows-rewritten-paths.patch"
_STORE_MASKED_DECISION = (
    "Masked by the local store (docs/adr/0071): the store refuses a location the filesystem would rewrite, "
    "so the delete of the alias fails and the live file stays. The searches catch the mistake once the store "
    "follows such paths as well; see the entry B21+S01. On an object store the alias is another key and "
    "names nothing."
)
_STORE_DECISION = (
    "Not detected by design: the path guard refuses the spelling before any request reaches the store, so "
    "this change alone has no effect. The row shows that the detections of B21+S01 need both patches."
)
_TOO_LITTLE_DECISION = (
    "Not expressible as a violation: with the age read as an absolute time the cutoff lies decades back and "
    "the expiry removes nothing. No invariant is violated by an expiry that does too little. The subject "
    "check of the scenarios (expire:removed-snapshot) reports such a run as not_exercised, and "
    "tests/engine/test_expiry.py covers the arithmetic. The opposite mistake, a timestamp read as an age, "
    "would remove snapshots younger than the requested age, which I2 reports."
)
_PROOF_DECISION = (
    "Not detected by design (docs/adr/0035): the proof's reachability condition is a second check behind "
    "the planning code, so removing it alone changes no behaviour until another mistake hands the proof a "
    "referenced file. The harness therefore does not test this check; tests/engine/test_proof.py does. "
    "The row shows that the detections of the compound entries come from their B patch."
)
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
    def required(self) -> int:
        """Searches that must detect the mutant; zero only with a recorded decision."""
        return 0 if self.decision or self.id in NOT_APPLICABLE else 1

    def count(self, record: Mapping[str, Any]) -> str:
        """How one search counts: detected only when an expected invariant fired at a maintenance step."""
        if not record["detected"]:
            return COUNT_CLEAN
        expected = set(self.expected) & set(record["invariants"])
        return COUNT_DETECTED if expected and record.get("lane") == MAINTENANCE_LANE else COUNT_OTHER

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
    MutantSpec(
        "B17",
        "ambiguity-forgotten-after-another-error",
        "After an ambiguous commit attempt a later error is reported as a definite failure, so the files are deleted",
        ("I1", "I2", "I3"),
    ),
    MutantSpec(
        "B18",
        "expiry-requires-only-the-table-uuid",
        "Expiry commits with the table UUID as its only requirement and does not check the committed metadata",
        ("I1", "I2", "I3"),
    ),
    MutantSpec(
        "B19",
        "assumed-gone-files-not-validated",
        "A delete file is dropped because an earlier group rewrote its data files, without checking the head",
        ("I1", "I5"),
    ),
    MutantSpec(
        "B20",
        "proof-ignores-overlapping-tables",
        "The deletion proof does not look for other tables at an overlapping location",
        ("I3",),
    ),
    MutantSpec(
        "B21",
        "guard-accepts-trailing-slash",
        "The path guard accepts a location that ends with a slash",
        ("I3",),
        decision=_STORE_MASKED_DECISION,
    ),
    MutantSpec(
        "B22",
        "expiry-age-read-as-timestamp",
        "Expiry reads the requested age as an absolute time",
        ("I2",),
        decision=_TOO_LITTLE_DECISION,
    ),
    MutantSpec(
        "B21+S01",
        "trailing-slash-alias-deleted",
        "B21 together with a local store that opens the file a rewritten path resolves to",
        ("I3",),
        patches=("B21-guard-accepts-trailing-slash.patch", _STORE_PATCH),
    ),
    MutantSpec(
        "S01",
        "local-store-follows-rewritten-paths",
        "The local store opens the file a rewritten path resolves to, with no other mistake",
        ("I3",),
        decision=_STORE_DECISION,
        patches=(_STORE_PATCH,),
    ),
    MutantSpec(
        "P01",
        "proof-ignores-reachability",
        "Deletion proof ignores reachability, with no other mistake",
        ("I3",),
        decision=_PROOF_DECISION,
        patches=(_PROOF_PATCH,),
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
        "lane": result.steps[-1]["lane"] if violation is not None and result.steps else None,
        "op": result.steps[-1]["op"] if violation is not None and result.steps else None,
        "work": work_counts(result.ops, result.steps),
        "summary": violation.summary if violation is not None else None,
        "steps": len(result.steps),
        "seconds": round(seconds, 3),
        "ops": [op.to_json() for op in result.ops],
    }


_WORK_KEYS = ("added_data_files", "added_delete_files", "removed_data_files", "removed_delete_files", "deleted_objects")


def work_counts(ops: Sequence[Op], steps: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, int]]:
    """Per maintenance operation: finished runs, and runs that changed the table or deleted an object."""
    counts: dict[str, dict[str, int]] = {}
    changed: dict[int, int] = {}
    for op, step in zip(ops, steps, strict=False):
        if step["lane"] != MAINTENANCE_LANE or "run" not in op.args or step["outcome"] == "skipped":
            continue
        run = int(op.args["run"])
        effect = sum(int(step[key]) for key in _WORK_KEYS) + (1 if step["snapshot_id"] is not None else 0)
        changed[run] = changed.get(run, 0) + effect
        if step["outcome"] == "ok":
            continue
        entry = counts.setdefault(str(step["op"]), {"runs": 0, "with_work": 0})
        entry["runs"] += 1
        entry["with_work"] += 1 if changed.pop(run) else 0
    return counts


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
    pinned: tuple[tuple[str, tuple[int, ...]], ...] = ()
    """Seeds to use for the named mutants instead of the range from ``first_seed``."""

    def seeds_for(self, name: str) -> tuple[int, ...]:
        return dict(self.pinned).get(name, tuple(range(self.first_seed, self.first_seed + self.searches)))


@dataclass(slots=True)
class MutantOutcome:
    spec: MutantSpec
    status: str
    records: list[dict[str, Any]] = field(default_factory=list)
    counterexample: dict[str, Any] | None = None

    @property
    def detections(self) -> list[dict[str, Any]]:
        return [record for record in self.records if self.spec.count(record) == COUNT_DETECTED]

    @property
    def others(self) -> list[dict[str, Any]]:
        """Searches with a violation that is not a detection: no expected invariant, or not at a maintenance step."""
        return [record for record in self.records if self.spec.count(record) == COUNT_OTHER]

    @property
    def below_minimum(self) -> bool:
        return self.status == STATUS_RAN and len(self.detections) < self.spec.required

    @property
    def fired(self) -> list[str]:
        """Every invariant that fired in the detecting searches, most frequent first."""
        return _by_frequency(self.detections)

    def results(self) -> list[dict[str, Any]]:
        """One entry per search: what fired, where, and how the search counts."""
        return [
            {
                "seed": record["seed"],
                "counted": self.spec.count(record),
                "invariants": list(record["invariants"]),
                "lane": record.get("lane"),
                "op": record.get("op"),
                "steps": record["steps"],
            }
            for record in self.records
        ]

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
            "other": len(self.others),
            "other_fired": _by_frequency(self.others),
            "required": self.spec.required,
            "results": self.results(),
            "median_steps_to_detect": statistics.median(r["steps"] for r in found) if found else None,
            "median_seconds_to_detect": round(statistics.median(r["seconds"] for r in found), 3) if found else None,
            "counterexample": counterexample_path,
        }
        if self.spec.decision and not found:
            document["decision"] = self.spec.decision
        return document


def _by_frequency(records: Sequence[Mapping[str, Any]]) -> list[str]:
    counts: dict[str, int] = {}
    for record in records:
        for invariant in record["invariants"]:
            counts[invariant] = counts.get(invariant, 0) + 1
    return sorted(counts, key=lambda invariant: (-counts[invariant], invariant))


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
    def below_minimum(self) -> list[MutantOutcome]:
        """Mutants with no recorded decision that fewer searches detected than they require."""
        return [m for m in self.mutants if m.below_minimum]

    @property
    def exit_code(self) -> int:
        """10 when the control found a violation in the unmutated package, 1 when a mutant with no
        recorded decision was detected in fewer searches than it requires, otherwise 0."""
        if self.control_violations:
            return EXIT_INVARIANT_VIOLATION
        return EXIT_MISSED_DETECTION if self.below_minimum else EXIT_OK

    def work(self) -> dict[str, dict[str, int]]:
        """How often each maintenance operation ran and had work, summed over the control searches."""
        totals: dict[str, dict[str, int]] = {}
        for record in self.control:
            for op, counts in record.get("work", {}).items():
                entry = totals.setdefault(op, {"runs": 0, "with_work": 0})
                entry["runs"] += counts["runs"]
                entry["with_work"] += counts["with_work"]
        return dict(sorted(totals.items()))

    def document(self, generated_at: str | None = None) -> dict[str, Any]:
        document: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "kind": "mutants",
            "searches_per_mutant": self.options.searches,
            "budget_steps": self.options.budget_steps,
            "control": {
                "searches": len(self.control),
                "violations": len(self.control_violations),
                "work": [{"op": op, **counts} for op, counts in self.work().items()],
            },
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
            "| Mutant | Mistake | Expected | Detected | Fired | Other | Median steps | Median seconds |",
            "| --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
        notes: list[str] = []
        for outcome in self.mutants:
            row = outcome.document(None)
            if outcome.status == STATUS_NOT_APPLICABLE:
                detected = "not applicable"
            else:
                detected = f"{row['detected']} of {row['searches']}"
            if "decision" in row:
                notes.append(f"[{len(notes) + 1}] {outcome.spec.id}: {row['decision']}")
                detected += f" [{len(notes)}]"
            other = f"{row['other']} ({', '.join(row['other_fired'])})" if row["other"] else "0"
            steps = row["median_steps_to_detect"]
            seconds = row["median_seconds_to_detect"]
            cells = [
                outcome.spec.id,
                outcome.spec.mistake,
                ", ".join(outcome.spec.expected),
                detected,
                ", ".join(row["fired"]) or "none",
                other,
                "" if steps is None else f"{steps:g}",
                "" if seconds is None else f"{seconds:g}",
            ]
            lines.append("| " + " | ".join(cells) + " |")
        clean = len(self.control) - len(self.control_violations)
        lines.append("")
        lines.append(
            "Detected: searches in which an expected invariant fired at a maintenance step. "
            "Other: searches with any other violation; they are not detections."
        )
        lines.append("")
        lines.append(
            f"Control: {clean} of {len(self.control)} searches on the unmutated package ended with no violation. "
            f"Budget: {self.options.budget_steps} steps per search."
        )
        work = self.work()
        if work:
            lines.extend(["", "Work in the control searches: finished maintenance runs, and how many of them"])
            lines.extend(["changed the table or deleted an object.", ""])
            lines.extend(["| Operation | Runs | With work |", "| --- | --- | --- |"])
            lines.extend(f"| {op} | {counts['runs']} | {counts['with_work']} |" for op, counts in work.items())
        for note in notes:
            lines.extend(["", note])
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


def _first_detection(spec: MutantSpec, records: Sequence[dict[str, Any]]) -> dict[str, Any] | None:
    """The first detecting search, set to be minimized on the expected invariant that fired in it."""
    for record in records:
        if spec.count(record) == COUNT_DETECTED:
            target = next(invariant for invariant in spec.expected if invariant in record["invariants"])
            return {**record, "invariant": target}
    return None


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
    live = [spec for spec in specs if spec.id not in NOT_APPLICABLE]
    copies = {
        spec.id: package_copy(work / f"package-{spec.file_stem}", [patch_dir / name for name in spec.patch_names])
        for spec in live
    }
    if options.control:
        copies[CONTROL] = package_copy(work / f"package-{CONTROL}")
    with ThreadPoolExecutor(max_workers=max(options.workers, 1)) as pool:
        pending = {
            name: [pool.submit(runner.search, name, copy, seed) for seed in options.seeds_for(name)]
            for name, copy in copies.items()
        }
        records = {name: [future.result() for future in futures] for name, futures in pending.items()}
        first_hits = {spec.id: _first_detection(spec, records[spec.id]) for spec in live}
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
