"""Markdown tables rendered from evidence documents, and the generated regions of docs.

A markdown file marks a region with ``<!-- generated:NAME -->`` and
``<!-- /generated:NAME -->``. ``refresh_markdown`` replaces what is between the markers with
the table of that name, so no number in the docs is typed by hand. A region whose source
file does not exist says so.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from tidewater.core.errors import UsageError
from tidewater.report.disclosure import PENDING
from tidewater.report.documents import SINGLE_DOCUMENTS, Evidence, load_evidence

NOT_AVAILABLE = "n/a"
GATES_REGION = "gates"
"""The region ``tools/gate_status.py`` fills from the gate stamps. It has no evidence document."""
GUIDE_REGION = "guide-times"
"""The region ``tools/guide_test.py`` fills with the times of the guide's commands."""
OTHER_TOOLS = (GATES_REGION, GUIDE_REGION)
_REGION = re.compile(r"(<!-- generated:([a-z0-9-]+) -->)(.*?)(<!-- /generated:\2 -->)", re.DOTALL)
_OPENING = re.compile(r"<!-- generated:([a-z0-9-]+) -->")
_STAGE_ORDER = ("plan", "read", "decode_delete_encode", "upload", "validate", "manifest_write", "commit", "cleanup")


def not_generated(kind: str) -> str:
    return f"Not generated: `evidence/{SINGLE_DOCUMENTS[kind]}` does not exist."


def number(value: float | None) -> str:
    """A number for a table cell: whole numbers in full, others to about three figures."""
    if value is None:
        return NOT_AVAILABLE
    if isinstance(value, int) or float(value).is_integer():
        return f"{int(value):,}"
    size = abs(value)
    if size >= 100:
        return f"{value:,.0f}"
    if size >= 10:
        return f"{value:.1f}"
    if size >= 1:
        return f"{value:.2f}"
    return f"{value:.3g}"


def _cell(text: object) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def markdown_table(headers: Sequence[str], rows: Sequence[Sequence[object]]) -> str:
    lines = [
        "| " + " | ".join(headers) + " |",
        "|" + "|".join("---" for _ in headers) + "|",
        *("| " + " | ".join(_cell(value) for value in row) + " |" for row in rows),
    ]
    return "\n".join(lines)


def _stat(stat: Mapping[str, float] | None) -> str:
    if stat is None:
        return NOT_AVAILABLE
    return f"{number(stat['median'])} ({number(stat['min'])} to {number(stat['max'])})"


def _ratio(value: float | None) -> str:
    return NOT_AVAILABLE if value is None else f"{number(value)}x"


# --- harness documents ---------------------------------------------------------------------


def _matrix_cell(cells: Sequence[Mapping[str, Any]]) -> str:
    parts = []
    for cell in sorted(cells, key=lambda found: str(found["tier"]), reverse=True):
        detail = f" {cell['invariant']}" if cell.get("invariant") else ""
        if cell.get("disclosure") == PENDING:
            detail = f", {cell['reason']}"
        parts.append(f"{cell['status']}{detail} ({cell['tier']})")
    return ", ".join(parts) if parts else "not_run"


def render_matrix(evidence: Evidence) -> str:
    matrix = evidence.get("matrix")
    if matrix is None:
        return not_generated("matrix")
    engines = [engine["name"] for engine in matrix["engines"]]
    by_key: dict[tuple[str, str], list[Mapping[str, Any]]] = {}
    for cell in matrix["cells"]:
        by_key.setdefault((cell["scenario"], cell["engine"]), []).append(cell)
    rows = [
        [scenario["title"], *(_matrix_cell(by_key.get((scenario["name"], engine), [])) for engine in engines)]
        for scenario in matrix["scenarios"]
    ]
    return markdown_table(["Scenario", *engines], rows)


def render_mutants(evidence: Evidence) -> str:
    mutants = evidence.get("mutants")
    if mutants is None:
        return not_generated("mutants")
    rows = [
        [
            mutant["id"],
            mutant["mistake"],
            ", ".join(mutant["expected"]),
            mutant["status"],
            f"{mutant['detected']} of {mutant['searches']}",
            number(mutant.get("other", 0)),
            number(mutant.get("median_steps_to_detect")),
            mutant.get("decision", ""),
        ]
        for mutant in mutants["mutants"]
    ]
    headers = ["Id", "Mistake", "Expected", "Status", "Detected", "Other", "Median steps to detect", "Decision"]
    return markdown_table(headers, rows)


def render_matrix_exceptions(evidence: Evidence) -> str:
    """Every cell that is not a pass, and how many cells of each engine are one."""
    matrix = evidence.get("matrix")
    if matrix is None:
        return not_generated("matrix")
    rows = [
        [cell["scenario"], cell["engine"], cell["tier"], cell["status"], cell["reason"]]
        for cell in matrix["cells"]
        if cell["status"] != "pass"
    ]
    passes = []
    for name in (engine["name"] for engine in matrix["engines"]):
        statuses = [cell["status"] for cell in matrix["cells"] if cell["engine"] == name]
        passes.append(f"{name} {statuses.count('pass')} of {len(statuses)}")
    counts = f"Cells that pass: {', '.join(passes)}."
    return f"{markdown_table(['Scenario', 'Engine', 'Tier', 'Status', 'Reason'], rows)}\n\n{counts}" if rows else counts


def render_soak(evidence: Evidence) -> str:
    soak = evidence.get("soak")
    if soak is None:
        return not_generated("soak")
    return (
        f"The published soak (`evidence/soak.json`): {number(soak['steps'])} steps on {number(soak['seeds'])} seeds in "
        f"{number(soak['seconds'])} s, {number(soak['steps_per_second'])} steps per second, "
        f"{number(soak['violations'])} violations."
    )


def render_mutant_counts(evidence: Evidence) -> str:
    mutants = evidence.get("mutants")
    if mutants is None:
        return not_generated("mutants")
    ran = [mutant for mutant in mutants["mutants"] if mutant["status"] == "ran"]
    others = [mutant["id"] for mutant in mutants["mutants"] if mutant["status"] != "ran"]
    detected = [mutant for mutant in ran if mutant["detected"]]
    parts = [
        f"{len(ran) + len(others)} are defined and {len(ran)} ran"
        + (f" (not {', '.join(others)})." if others else "."),
        f"Of these, {len(detected)} were detected in at least one search by an invariant they were expected to "
        f"violate, and {len(ran) - len(detected)} in none.",
    ]
    if detected:
        least = min(detected, key=lambda mutant: mutant["detected"] / mutant["searches"])
        parts.append(f"The lowest rate above zero is {least['detected']} of {least['searches']}.")
    if control := mutants.get("control"):
        parts.append(
            f"The unmodified engine violated an invariant in {control['violations']} of {control['searches']} "
            "control searches."
        )
    return " ".join(parts)


def render_control_work(evidence: Evidence) -> str:
    """How often each maintenance operation had work in the control searches of the mutant run."""
    mutants = evidence.get("mutants")
    if mutants is None:
        return not_generated("mutants")
    work = mutants.get("control", {}).get("work")
    if not work:
        return "The mutant run counted no control work."
    control = mutants["control"]
    least = min(work, key=lambda one: one["with_work"])
    table = markdown_table(
        ["Operation", "Finished runs", "With work"],
        [[one["op"], number(one["runs"]), number(one["with_work"])] for one in work],
    )
    return (
        f"Measured in the {control['searches']} control searches of the published run "
        f"({mutants['budget_steps']} steps each):\n\n{table}\n\n"
        f"The operation that had work least often is `{least['op']}`: {least['with_work']} runs in "
        f"{control['searches']} searches."
    )


def render_summary(evidence: Evidence) -> str:
    """The summary metrics as ``summary.json`` holds them; run the bundle builder first."""
    if evidence.summary is None:
        return "Not generated: `evidence/summary.json` does not exist."
    rows = []
    for metric in evidence.summary["metrics"]:
        value = "not generated" if metric["value"] is None else number(metric["value"])
        if metric.get("of") is not None:
            value = f"{value} of {number(metric['of'])}"
        rows.append([metric["label"], value, metric["unit"], f"`evidence/{metric['source']}`"])
    return markdown_table(["Metric", "Value", "Unit", "Source"], rows)


# --- benchmarks ----------------------------------------------------------------------------


def _met(result: Mapping[str, Any]) -> str:
    met = result.get("met")
    if met is None:
        return "no target"
    return "yes" if met else "no"


def _target(result: Mapping[str, Any]) -> str:
    target = result.get("target_ratio")
    return "none" if target is None else f"at most {number(target)}"


def render_benchmarks(evidence: Evidence) -> str:
    benchmarks = evidence.get("benchmarks")
    if benchmarks is None:
        return not_generated("benchmarks")
    rows = [
        [
            f"`{result['id']}`",
            result["label"],
            result["unit"],
            _stat(result["stat"]),
            _stat(result.get("floor")),
            _ratio(result.get("ratio_to_floor")),
            _target(result),
            _met(result),
        ]
        for result in benchmarks["results"]
    ]
    headers = ["Id", "Measure", "Unit", "Median (min to max)", "Floor, median (min to max)", "Ratio", "Target", "Met"]
    return markdown_table(headers, rows)


def _missed_line(result: Mapping[str, Any]) -> str:
    target = number(result.get("target_ratio"))
    ratio = result.get("ratio_to_floor")
    if ratio is None:
        measured = f"measured {number(result['stat']['median'])} {result['unit']}"
    else:
        measured = f"measured {number(ratio)}x the floor"
    return f"- `{result['id']}` ({result['label']}): {measured}; the target is at most {target}. Missed."


def render_missed_targets(evidence: Evidence) -> str:
    benchmarks = evidence.get("benchmarks")
    if benchmarks is None:
        return not_generated("benchmarks")
    missed = [_missed_line(result) for result in benchmarks["results"] if result.get("met") is False]
    return "\n".join(missed) if missed else "No target was missed in this run."


def render_stages(evidence: Evidence) -> str:
    benchmarks = evidence.get("benchmarks")
    if benchmarks is None:
        return not_generated("benchmarks")
    staged = [result for result in benchmarks["results"] if result.get("stages")]
    if not staged:
        return "No result carries a stage breakdown."
    names = {name for result in staged for name in result["stages"]}
    ordered = [name for name in _STAGE_ORDER if name in names] + sorted(names - set(_STAGE_ORDER))
    rows = [[f"`{result['id']}`", *(number(result["stages"].get(name)) for name in ordered)] for result in staged]
    return markdown_table(["Id", *(f"{name} (s)" for name in ordered)], rows)


def render_machine(evidence: Evidence) -> str:
    benchmarks = evidence.get("benchmarks")
    if benchmarks is None:
        return not_generated("benchmarks")
    machine = benchmarks["machine"]
    rows = [
        ["CPU", machine["cpu"]],
        ["Cores visible", number(machine["cores"])],
        ["Memory (GB)", number(machine["memory_gb"])],
        ["Disk", machine["disk"]],
        ["OS", machine["os"]],
        ["Runs per benchmark", number(benchmarks["runs"])],
        ["Generated at", benchmarks.get("generated_at", NOT_AVAILABLE)],
    ]
    return markdown_table(["Item", "Value"], rows)


def render_runs(evidence: Evidence) -> str:
    """One row per raw file: the suite, the load average when it started and how long it took."""
    if not evidence.raw_headers:
        return "Not generated: `evidence/raw/` holds no raw benchmark output."
    rows = [
        [
            header.get("suite", NOT_AVAILABLE),
            number(header.get("runs")),
            ", ".join(number(value) for value in header.get("load_average", [])),
            number(header.get("duration_s")),
            number(header.get("records_written")),
            "yes" if header.get("truncated") else "no",
            header.get("started_at", NOT_AVAILABLE),
        ]
        for header in evidence.raw_headers
    ]
    total = sum(float(header.get("duration_s") or 0.0) for header in evidence.raw_headers)
    rows.append(["all suites", "", "", number(total), "", "", ""])
    headers = ["Suite", "Runs", "Load average at start (1, 5, 15 min)", "Duration (s)", "Raw records", "Truncated"]
    return markdown_table([*headers, "Started at"], rows)


def _before_after(row: Mapping[str, Any], name: str) -> str:
    before, after = row.get(f"{name}_before"), row.get(f"{name}_after")
    if before is None and after is None:
        return NOT_AVAILABLE
    return f"{number(before)} to {number(after)}"


def render_engines(evidence: Evidence) -> str:
    benchmarks = evidence.get("benchmarks")
    if benchmarks is None:
        return not_generated("benchmarks")
    if not benchmarks["engines"]:
        return "The engine comparison was not part of this run."
    rows = [
        [
            row["engine"],
            row["status"],
            _stat(row.get("wall_s")),
            _before_after(row, "data_files"),
            _before_after(row, "delete_files"),
            number(row.get("manifests_after")),
            number(row.get("class_a")),
            number(row.get("class_b")),
            NOT_AVAILABLE if row.get("dollars_r2") is None else f"{row['dollars_r2']:.6f}",
            number(row.get("bytes_rewritten")),
            _stat(row.get("query_ms_before")),
            _stat(row.get("query_ms_after")),
            row.get("reason", ""),
        ]
        for row in benchmarks["engines"]
    ]
    headers = [
        "Engine",
        "Status",
        "Wall s",
        "Data files",
        "Delete files",
        "Manifests after",
        "Class A",
        "Class B",
        "Dollars at R2 prices",
        "Bytes written",
        "Query ms before",
        "Query ms after",
        "Engine's message",
    ]
    return markdown_table(headers, rows)


# --- cost ----------------------------------------------------------------------------------


def _triple(operation: Mapping[str, Any], name: str) -> str:
    minimum = operation.get("minimum")
    least = NOT_AVAILABLE if minimum is None else number(minimum[name])
    return f"{number(operation['predicted'][name])} / {number(operation['measured'][name])} / {least}"


def charged_over_minimum(operation: Mapping[str, Any]) -> float | None:
    """Measured Class A plus Class B requests over the computed minimum, or None without one."""
    minimum = operation.get("minimum")
    if minimum is None:
        return None
    least = minimum["class_a"] + minimum["class_b"]
    if least <= 0:
        return None
    return float(operation["measured"]["class_a"] + operation["measured"]["class_b"]) / float(least)


def render_cost_operations(evidence: Evidence) -> str:
    cost = evidence.get("cost")
    if cost is None:
        return not_generated("cost")
    if not cost["operations"]:
        return "No operation was measured in this run."
    rows = [
        [
            f"`{operation['id']}`",
            operation["label"],
            operation.get("tier", NOT_AVAILABLE),
            _triple(operation, "class_a"),
            _triple(operation, "class_b"),
            f"{number(operation['predicted']['free_ops'])} / {number(operation['measured']['free_ops'])}",
            f"{number(operation['predicted']['bytes_written'])} / {number(operation['measured']['bytes_written'])}",
            _ratio(charged_over_minimum(operation)),
            number(operation.get("payback_reads")),
        ]
        for operation in cost["operations"]
    ]
    headers = [
        "Id",
        "Operation",
        "Tier",
        "Class A: predicted / measured / minimum",
        "Class B: predicted / measured / minimum",
        "Free: predicted / measured",
        "Bytes written: predicted / measured",
        "Measured over minimum",
        "Payback (full reads)",
    ]
    return markdown_table(headers, rows)


def render_cost_coefficients(evidence: Evidence) -> str:
    cost = evidence.get("cost")
    if cost is None:
        return not_generated("cost")
    coefficients = cost["coefficients"]
    names = (
        ("per_file_open_ms", "Time to open one data file (ms)"),
        ("per_mb_scan_ms", "Time to scan one MiB (ms)"),
        ("fit_r2", "R squared of the fit"),
        ("requests_per_file_read", "Class B requests per data file read"),
        ("requests_per_file_write", "Class A requests per file written"),
        ("avg_row_bytes", "Average stored bytes per row"),
    )
    rows: list[list[object]] = [[label, number(coefficients[name])] for name, label in names]
    error_names = (
        ("class_a_median_abs_pct", "Median absolute prediction error, Class A (percent)"),
        ("class_b_median_abs_pct", "Median absolute prediction error, Class B (percent)"),
        ("bytes_written_median_abs_pct", "Median absolute prediction error, bytes written (percent)"),
    )
    errors = cost.get("prediction_error", {})
    rows.extend([label, number(errors.get(name))] for name, label in error_names)
    table = markdown_table(["Coefficient", "Value"], rows)
    note = coefficients.get("note")
    return f"{table}\n\nNote recorded with the fit: {note}" if note else table


def render_price_tables(evidence: Evidence) -> str:
    cost = evidence.get("cost")
    if cost is None:
        return not_generated("cost")
    rows = [
        [
            table["label"],
            number(table["class_a_per_million"]),
            number(table["class_b_per_million"]),
            number(table["storage_per_gb_month"]),
            table["verified_on"],
            "yes" if table["verify_before_use"] else "no",
            table["source_url"],
        ]
        for table in cost["price_tables"]
    ]
    headers = [
        "Price table",
        "Class A per million (USD)",
        "Class B per million (USD)",
        "Storage per GB-month (USD)",
        "Verified on",
        "Verify before use",
        "Source",
    ]
    return markdown_table(headers, rows)


# --- regions -------------------------------------------------------------------------------

Renderer = Callable[[Evidence], str]

RENDERERS: Mapping[str, Renderer] = {
    "summary": render_summary,
    "matrix": render_matrix,
    "matrix-exceptions": render_matrix_exceptions,
    "soak": render_soak,
    "mutants": render_mutants,
    "mutant-counts": render_mutant_counts,
    "control-work": render_control_work,
    "benchmarks": render_benchmarks,
    "benchmark-missed-targets": render_missed_targets,
    "benchmark-stages": render_stages,
    "benchmark-machine": render_machine,
    "benchmark-runs": render_runs,
    "engine-comparison": render_engines,
    "cost-operations": render_cost_operations,
    "cost-coefficients": render_cost_coefficients,
    "price-tables": render_price_tables,
}
"""Region name to the function that renders it."""


def region_names(text: str) -> list[str]:
    return _OPENING.findall(text)


def replace_regions(text: str, render: Callable[[str], str | None]) -> str:
    """Replace the body of every generated region with ``render(name)``; None leaves it as it is.

    Raises UsageError for an opening marker without its closing marker.
    """
    closed = [match.group(2) for match in _REGION.finditer(text)]
    opened = region_names(text)
    if sorted(opened) != sorted(closed):
        unclosed = sorted(set(opened) - set(closed)) or opened
        raise UsageError(f"generated region without a closing marker: {', '.join(unclosed)}")

    def substitute(match: re.Match[str]) -> str:
        body = render(match.group(2))
        return match.group(0) if body is None else f"{match.group(1)}\n{body}\n{match.group(4)}"

    return _REGION.sub(substitute, text)


def render_region(name: str, evidence: Evidence) -> str:
    renderer = RENDERERS.get(name)
    if renderer is None:
        raise UsageError(f"unknown generated region {name!r}; known: {', '.join(sorted(RENDERERS))}")
    return renderer(evidence)


def refresh_markdown(path: Path, evidence: Evidence) -> bool:
    """Fill every generated region of one markdown file. Returns whether the file changed."""
    before = path.read_text(encoding="utf-8")
    after = replace_regions(before, lambda name: None if name in OTHER_TOOLS else render_region(name, evidence))
    if after == before:
        return False
    path.write_text(after, encoding="utf-8")
    return True


def refresh_docs(evidence_dir: Path, paths: Sequence[Path]) -> list[Path]:
    """Fill the generated regions of ``paths`` from ``evidence_dir``. Returns the files changed."""
    evidence = load_evidence(evidence_dir)
    return [path for path in paths if refresh_markdown(path, evidence)]
