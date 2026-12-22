"""Types of the evidence documents. Generated from schema.json; do not edit.

Regenerate with ``uv run python tools/gen_report_types.py``.
"""

from typing import Literal, NotRequired, TypedDict

type SchemaVersion = Literal["1.0"]


type Tier = Literal["model", "engine"]


# Whether the details of a violation may be published. Written by the evidence writer
# (docs/adr/0125).
type Disclosure = Literal["public", "pending"]


type InvariantId = Literal["I1", "I2", "I3", "I4", "I5", "I6", "I7", "I8", "I9", "reader-disagreement"]


class Stat(TypedDict):
    median: float
    min: float
    max: float


class Requests(TypedDict):
    class_a: float
    class_b: float
    free_ops: float
    bytes_read: float
    bytes_written: float


class Metric(TypedDict):
    id: str
    label: str
    value: float | None
    # Denominator when the metric is a count out of a total.
    of: NotRequired[float | None]
    unit: str
    # Path of the generated file the value comes from, relative to evidence/.
    source: str


class Summary(TypedDict):
    schema_version: SchemaVersion
    kind: Literal["summary"]
    generated_at: str
    tidewater_version: NotRequired[str]
    metrics: list[Metric]


# One data file as a tuple: [id, bytes, rows, deleted_rows, delete_files].
type FileBox = list[int]


class PartitionState(TypedDict):
    partition: str
    files: list[FileBox]


class Totals(TypedDict):
    data_files: int
    delete_files: int
    manifests: int
    bytes: int
    # Cumulative Class A requests of the maintenance engine so far. Writer requests are not
    # metered.
    class_a: int
    # Cumulative Class B requests of the maintenance engine so far. Writer requests are not
    # metered.
    class_b: int
    free_ops: int


# One step of a scenario. Narration is generated from these fields, never stored as prose.
class Step(TypedDict):
    index: int
    lane: Literal["writer", "maintainer", "storage"]
    op: Literal[
        "append",
        "delete",
        "upsert",
        "merge",
        "compact",
        "expire",
        "orphans",
        "dangling",
        "crash",
        "ambiguous-commit",
        "conflict",
        "store-fault",
        "advance-clock",
        "tag",
        "branch",
        "read",
        "move-ref",
        "drop-ref",
        "rollback",
        "plant",
        "neighbour",
        "hostile",
    ]
    # Engine or writer name, for example DuckDB or tidewater.
    by: str
    # Maintenance phase when the step is one phase of a run.
    phase: NotRequired[str | None]
    # committed, nothing-to-do, conflict, validation, refused, safety-abort, unsupported, failed,
    # crashed or ok.
    outcome: str
    reason: NotRequired[str]
    partition: NotRequired[str | None]
    # Decimal string; snapshot ids do not fit a JavaScript number.
    snapshot_id: NotRequired[str | None]
    # Ordinal of the snapshot within the scenario, starting at 1.
    snapshot_seq: NotRequired[int | None]
    sim_time_ms: NotRequired[int]
    added_data_files: NotRequired[int]
    added_delete_files: NotRequired[int]
    removed_data_files: NotRequired[int]
    removed_delete_files: NotRequired[int]
    deleted_objects: NotRequired[int]
    # For advance-clock: how far the clock moved.
    amount_ms: NotRequired[int]
    violation: NotRequired[bool]


# Table state after a step that changed it.
class Frame(TypedDict):
    step: Step
    partitions: list[PartitionState]
    totals: Totals


class Scenario(TypedDict):
    schema_version: SchemaVersion
    kind: Literal["scenario"]
    name: str
    title: str
    description: NotRequired[str]
    engine: str
    tier: Tier
    target_file_size_bytes: int
    focus_partition: NotRequired[str | None]
    frames: list[Frame]


class EngineInfo(TypedDict):
    name: str
    version: str
    note: NotRequired[str]


class CellFaultsItem(TypedDict):
    fault: str
    # What the REST specification lets a client conclude from this answer to a commit.
    meaning: Literal["unknown", "failure"]
    fired: bool
    # Runs of this fault that ended with a violation.
    violated: int
    runs: NotRequired[int]
    invariant: NotRequired[InvariantId | None]


class Cell(TypedDict):
    engine: str
    scenario: str
    tier: Tier
    # observed: a violation that did not repeat; its playback is kept. not_exercised: no
    # violation, but the scenario's declared subject did not occur. Neither is a pass.
    status: Literal["pass", "finding", "observed", "not_exercised", "unsupported", "not_run"]
    reason: str
    invariant: NotRequired[InvariantId | None]
    # On a finding or an observed violation. A pending cell holds its engine, scenario, tier and
    # status only.
    disclosure: NotRequired[Disclosure]
    # For findings: pending report, reported, fixed.
    finding_status: NotRequired[str | None]
    seeds: NotRequired[int]
    # File name under evidence/playbacks/ without extension.
    playback: NotRequired[str | None]
    # What the scenario exists to test for this cell.
    subject: NotRequired[str]
    # Parts of the subject that did not occur.
    missing: NotRequired[list[str]]
    # For scenarios that run their faults separately: one entry per fault.
    faults: NotRequired[list[CellFaultsItem]]


class MatrixScenariosItem(TypedDict):
    name: str
    title: str
    description: NotRequired[str]


class Matrix(TypedDict):
    schema_version: SchemaVersion
    kind: Literal["matrix"]
    generated_at: NotRequired[str]
    engines: list[EngineInfo]
    scenarios: list[MatrixScenariosItem]
    cells: list[Cell]


class AffectedRow(TypedDict):
    key: str
    detail: Literal["resurrected", "missing", "unexpected", "changed"]
    deleted_at_step: NotRequired[int | None]
    seen_at_step: NotRequired[int | None]


class Violation(TypedDict):
    invariant: InvariantId
    step: int
    summary: str
    reader: NotRequired[str | None]
    rows: list[AffectedRow]
    paths: NotRequired[list[str]]


class Playback(TypedDict):
    schema_version: SchemaVersion
    kind: Literal["playback"]
    engine: str
    engine_version: NotRequired[str]
    scenario: str
    tier: Tier
    seed: NotRequired[int]
    steps: list[Step]
    # On a playback with a violation. A pending one is not published.
    disclosure: NotRequired[Disclosure]
    violation: Violation | None


class PriceTable(TypedDict):
    id: str
    label: str
    source_url: str
    verified_on: str
    verify_before_use: bool
    class_a_per_million: float
    class_b_per_million: float
    storage_per_gb_month: float
    free_class_a: float
    free_class_b: float
    free_storage_gb_month: float


class CostOperation(TypedDict):
    id: str
    label: str
    op: str
    scenario: str
    tier: NotRequired[Tier]
    predicted: Requests
    measured: Requests
    # Computed minimum requests for the operation.
    minimum: NotRequired[Requests | None]
    payback_reads: NotRequired[float | None]


# Published coefficients of the cost model, used by the what-if panel.
class CostCoefficients(TypedDict):
    per_file_open_ms: float
    per_mb_scan_ms: float
    fit_r2: float
    # Class B requests a reader issues per data file scanned.
    requests_per_file_read: float
    # Class A requests to write one file.
    requests_per_file_write: float
    avg_row_bytes: float
    note: NotRequired[str]


class CostPredictionError(TypedDict):
    class_a_median_abs_pct: NotRequired[float]
    class_b_median_abs_pct: NotRequired[float]
    bytes_written_median_abs_pct: NotRequired[float]


class Cost(TypedDict):
    schema_version: SchemaVersion
    kind: Literal["cost"]
    generated_at: NotRequired[str]
    price_tables: list[PriceTable]
    operations: list[CostOperation]
    # Published coefficients of the cost model, used by the what-if panel.
    coefficients: CostCoefficients
    prediction_error: NotRequired[CostPredictionError]


class MutantResultsItem(TypedDict):
    seed: int
    counted: Literal["detected", "other", "clean"]
    invariants: list[InvariantId]
    lane: NotRequired[str | None]
    op: NotRequired[str | None]
    steps: int


class Mutant(TypedDict):
    id: str
    name: str
    mistake: str
    expected: list[InvariantId]
    status: Literal["ran", "not_applicable"]
    searches: int
    detected: int
    # Every invariant that fired in the detecting searches, most frequent first.
    fired: list[InvariantId]
    # Searches with a violation that is not a detection: no expected invariant fired, or not at a
    # maintenance step.
    other: NotRequired[int]
    other_fired: NotRequired[list[InvariantId]]
    # Detecting searches below which the run exits non-zero.
    required: NotRequired[int]
    results: NotRequired[list[MutantResultsItem]]
    median_steps_to_detect: NotRequired[float | None]
    median_seconds_to_detect: NotRequired[float | None]
    # For misses and not-applicable mutants: the recorded decision.
    decision: NotRequired[str]
    counterexample: NotRequired[str | None]


class MutantsControlWorkItem(TypedDict):
    op: str
    runs: int
    with_work: int


class MutantsControl(TypedDict):
    searches: int
    violations: int
    # Per maintenance operation in the control searches: finished runs and runs that had work.
    work: list[MutantsControlWorkItem]


class Mutants(TypedDict):
    schema_version: SchemaVersion
    kind: Literal["mutants"]
    generated_at: NotRequired[str]
    searches_per_mutant: int
    budget_steps: int
    control: NotRequired[MutantsControl]
    mutants: list[Mutant]


class BenchResult(TypedDict):
    id: str
    label: str
    suite: str
    unit: str
    stat: Stat
    floor: NotRequired[Stat | None]
    ratio_to_floor: NotRequired[float | None]
    target_ratio: NotRequired[float | None]
    met: NotRequired[bool | None]
    # Median seconds by stage.
    stages: NotRequired[dict[str, float]]


class EngineComparison(TypedDict):
    engine: str
    status: Literal["ran", "not_run", "failed"]
    reason: NotRequired[str]
    wall_s: NotRequired[Stat]
    data_files_before: NotRequired[int]
    data_files_after: NotRequired[int]
    delete_files_before: NotRequired[int]
    delete_files_after: NotRequired[int]
    manifests_after: NotRequired[int]
    class_a: NotRequired[float]
    class_b: NotRequired[float]
    dollars_r2: NotRequired[float]
    bytes_rewritten: NotRequired[float]
    query_ms_before: NotRequired[Stat]
    query_ms_after: NotRequired[Stat]


class BenchmarksMachine(TypedDict):
    cpu: str
    cores: int
    memory_gb: float
    disk: str
    os: str


class Benchmarks(TypedDict):
    schema_version: SchemaVersion
    kind: Literal["benchmarks"]
    generated_at: NotRequired[str]
    machine: BenchmarksMachine
    runs: int
    results: list[BenchResult]
    engines: list[EngineComparison]


class Soak(TypedDict):
    schema_version: SchemaVersion
    kind: Literal["soak"]
    generated_at: NotRequired[str]
    steps: int
    seeds: int
    violations: int
    seconds: float
    steps_per_second: float
    scenarios_per_second_per_core: NotRequired[float]
    workloads: NotRequired[list[str]]
    # steps, time, memory or interrupted.
    stopped_by: NotRequired[str]


class Bundle(TypedDict):
    schema_version: SchemaVersion
    kind: Literal["bundle"]
    summary: Summary
    scenarios: NotRequired[list[Scenario]]
    matrix: NotRequired[Matrix]
    playbacks: NotRequired[list[Playback]]
    cost: NotRequired[Cost]
    mutants: NotRequired[Mutants]
    benchmarks: NotRequired[Benchmarks]
    soak: NotRequired[Soak]


# Any document the schema accepts.
type AnyDocument = Summary | Scenario | Matrix | Playback | Cost | Mutants | Benchmarks | Soak | Bundle
