"""Fixture evidence documents for the report tests. Every document matches the schema."""

from __future__ import annotations

import gzip
import json
from pathlib import Path
from typing import Any

Document = dict[str, Any]


def requests(class_a: int, class_b: int, free: int = 0, read: int = 0, written: int = 0) -> Document:
    return {"class_a": class_a, "class_b": class_b, "free_ops": free, "bytes_read": read, "bytes_written": written}


def matrix() -> Document:
    return {
        "schema_version": "1.0",
        "kind": "matrix",
        "engines": [{"name": "tidewater", "version": "0.1.0"}, {"name": "engine-x", "version": "9.9"}],
        "scenarios": [
            {"name": "fragment-and-heal", "title": "Fragment and heal"},
            {"name": "late-delete", "title": "Late delete"},
        ],
        "cells": [
            {"engine": "tidewater", "scenario": "fragment-and-heal", "tier": "model", "status": "pass", "reason": ""},
            {"engine": "tidewater", "scenario": "fragment-and-heal", "tier": "engine", "status": "pass", "reason": ""},
            {
                "engine": "engine-x",
                "scenario": "late-delete",
                "tier": "engine",
                "status": "finding",
                "reason": "rows returned",
                "invariant": "I5",
            },
        ],
    }


def mutants() -> Document:
    def one(name: str, status: str, detected: int) -> Document:
        return {
            "id": name,
            "name": f"mutant {name}",
            "mistake": f"mistake of {name} | with a bar",
            "expected": ["I1", "I3"],
            "status": status,
            "searches": 3,
            "detected": detected,
            "fired": ["I1"] if detected else [],
            "median_steps_to_detect": 12.5 if detected else None,
        }

    return {
        "schema_version": "1.0",
        "kind": "mutants",
        "searches_per_mutant": 3,
        "budget_steps": 200,
        "mutants": [one("B01", "ran", 3), one("B02", "ran", 0), one("B03", "not_applicable", 0)],
    }


def soak() -> Document:
    return {
        "schema_version": "1.0",
        "kind": "soak",
        "steps": 5000,
        "seeds": 40,
        "violations": 0,
        "seconds": 12.5,
        "steps_per_second": 400.0,
    }


def stat(median: float, low: float, high: float) -> Document:
    return {"median": median, "min": low, "max": high}


def benchmarks(*, headline_ratio: float | None = 1.42) -> Document:
    return {
        "schema_version": "1.0",
        "kind": "benchmarks",
        "generated_at": "2026-12-04T10:00:00Z",
        "machine": {"cpu": "Test CPU", "cores": 6, "memory_gb": 11.5, "disk": "ext4 on /dev/sdc", "os": "Linux 6.6"},
        "runs": 5,
        "results": [
            {
                "id": "rewrite.no_deletes",
                "label": "Rewrite time per group, no deletes",
                "suite": "rewrite",
                "unit": "s",
                "stat": stat(1.42, 1.3, 1.6),
                "floor": stat(1.0, 0.9, 1.2),
                "ratio_to_floor": headline_ratio,
                "target_ratio": 1.3,
                "met": False,
                "stages": {"plan": 0.01, "read": 0.2, "upload": 0.05, "extra": 0.5},
            },
            {
                "id": "plan.time",
                "label": "Plan time",
                "suite": "plan",
                "unit": "s",
                "stat": stat(0.012, 0.011, 0.02),
                "floor": stat(0.01, 0.009, 0.011),
                "ratio_to_floor": 1.2,
                "target_ratio": 1.5,
                "met": True,
            },
            {
                "id": "memory.rewrite",
                "label": "Rewrite peak memory over baseline",
                "suite": "memory",
                "unit": "x target file size",
                "stat": stat(3.5, 3.4, 3.6),
                "floor": None,
                "ratio_to_floor": None,
                "target_ratio": 3.0,
                "met": False,
            },
            {
                "id": "memory.baseline",
                "label": "Baseline peak RSS",
                "suite": "memory",
                "unit": "MiB",
                "stat": stat(150.0, 149.0, 1510.0),
            },
        ],
        "engines": [
            {"engine": "none", "status": "ran", "data_files_before": 300, "data_files_after": 300},
            {
                "engine": "tidewater",
                "status": "ran",
                "wall_s": stat(2.5, 2.0, 3.0),
                "data_files_before": 300,
                "data_files_after": 4,
                "delete_files_before": 4,
                "delete_files_after": 0,
                "manifests_after": 2,
                "class_a": 12,
                "class_b": 310,
                "dollars_r2": 0.0001656,
                "bytes_rewritten": 1234567,
                "query_ms_before": stat(80.0, 70.0, 90.0),
                "query_ms_after": stat(20.0, 18.0, 25.0),
            },
            {"engine": "spark", "status": "not_run", "reason": "Spark is not installed"},
        ],
    }


def cost() -> Document:
    table = {
        "id": "r2",
        "label": "Cloudflare R2 Standard",
        "source_url": "https://developers.cloudflare.com/r2/pricing/",
        "verified_on": "2026-12-04",
        "verify_before_use": False,
        "class_a_per_million": 4.5,
        "class_b_per_million": 0.36,
        "storage_per_gb_month": 0.015,
        "free_class_a": 1000000,
        "free_class_b": 10000000,
        "free_storage_gb_month": 10,
    }
    return {
        "schema_version": "1.0",
        "kind": "cost",
        "price_tables": [table],
        "operations": [
            {
                "id": "model.compact",
                "label": "Compaction",
                "op": "compact",
                "scenario": "fragmented",
                "tier": "model",
                "predicted": requests(4, 20, written=1000),
                "measured": requests(5, 30, written=1100),
                "minimum": requests(3, 12),
                "payback_reads": 2.5,
            },
            {
                "id": "model.expire",
                "label": "Expiry",
                "op": "expire",
                "scenario": "fragmented",
                "predicted": requests(0, 4, free=3),
                "measured": requests(0, 4, free=3),
                "minimum": None,
                "payback_reads": None,
            },
        ],
        "coefficients": {
            "per_file_open_ms": 0.75,
            "per_mb_scan_ms": 3.25,
            "fit_r2": 0.987,
            "requests_per_file_read": 2.0,
            "requests_per_file_write": 1.0,
            "avg_row_bytes": 61.5,
            "note": "fit on this machine",
        },
        "prediction_error": {"class_a_median_abs_pct": 20.0, "class_b_median_abs_pct": 33.3},
    }


def scenario(name: str) -> Document:
    return {
        "schema_version": "1.0",
        "kind": "scenario",
        "name": name,
        "title": name.title(),
        "engine": "tidewater",
        "tier": "model",
        "target_file_size_bytes": 1024,
        "frames": [],
    }


def playback(name: str) -> Document:
    return {
        "schema_version": "1.0",
        "kind": "playback",
        "engine": "engine-x",
        "scenario": name,
        "tier": "engine",
        "steps": [],
        "violation": None,
    }


def write(path: Path, document: Document) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document), encoding="utf-8")


def write_raw(path: Path, header: Document) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as stream:
        stream.write(json.dumps(header) + "\n")
        stream.write(json.dumps({"record": 1}) + "\n")


def raw_header(suite: str) -> Document:
    return {
        "suite": suite,
        "runs": 5,
        "load_average": [1.5, 2.25, 3.0],
        "duration_s": 61.5,
        "records_written": 10,
        "truncated": False,
        "started_at": "2026-12-04T10:00:00Z",
    }


def full_evidence(root: Path) -> Path:
    """An evidence directory with every optional input present."""
    write(root / "matrix.json", matrix())
    write(root / "mutants.json", mutants())
    write(root / "soak.json", soak())
    write(root / "benchmarks.json", benchmarks())
    write(root / "cost.json", cost())
    write(root / "scenarios" / "b.json", scenario("second"))
    write(root / "scenarios" / "a.json", scenario("first"))
    write(root / "playbacks" / "p.json", playback("late-delete"))
    write_raw(root / "raw" / "rewrite.jsonl.gz", raw_header("rewrite"))
    return root
