"""Reproduction directories: ``out/repro/<id>/`` with a script that replays the failure.

The script needs only the ``tidewater`` package and the module that holds the engine factory.
It builds a fresh warehouse, replays the recorded operations and exits with code 10 when the
invariant is violated again, 0 when it is not.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tidewater.core.errors import UsageError
from tidewater.core.outcome import EXIT_INVARIANT_VIOLATION, EXIT_OK
from tidewater.harness.canonical import rows_as_json
from tidewater.harness.ops import Op
from tidewater.harness.run import RunResult, load_factory, replay
from tidewater.harness.world import WorldConfig

SPEC_FILE = "repro.json"
SCRIPT_FILE = "repro.py"
_SCRIPT = '''"""Replays a recorded failing interleaving against a fresh warehouse.

Run it with the tidewater package installed: python repro.py
Exit code 10 means the invariant was violated again; 0 means it was not.
"""

import sys
from pathlib import Path

from tidewater.harness.repro import main

if __name__ == "__main__":
    sys.exit(main(Path(__file__).resolve().parent))
'''


@dataclass(frozen=True, slots=True)
class ReproSpec:
    """What a replay needs: the engines by name, the world settings and the operations."""

    engines: tuple[str, ...]
    config: WorldConfig
    invariant: str
    ops: tuple[Op, ...]

    def to_json(self) -> dict[str, Any]:
        return {
            "engines": list(self.engines),
            "seed": self.config.seed,
            "grace_ms": self.config.grace_ms,
            "max_skew_ms": self.config.max_skew_ms,
            "readers": list(self.config.readers),
            "sample_every": self.config.sample_every,
            "invariant": self.invariant,
            "ops": [op.to_json() for op in self.ops],
        }

    @staticmethod
    def from_json(raw: dict[str, Any]) -> ReproSpec:
        config = WorldConfig(
            seed=int(raw["seed"]),
            grace_ms=int(raw["grace_ms"]),
            max_skew_ms=int(raw["max_skew_ms"]),
            readers=tuple(raw["readers"]),
            sample_every=int(raw.get("sample_every", 1)),
        )
        return ReproSpec(
            engines=tuple(raw["engines"]),
            config=config,
            invariant=str(raw["invariant"]),
            ops=tuple(Op.from_json(op) for op in raw["ops"]),
        )


def repro_id(spec: ReproSpec, engine: str) -> str:
    digest = hashlib.sha256(json.dumps(spec.to_json(), sort_keys=True).encode()).hexdigest()[:12]
    safe_engine = "".join(character if character.isalnum() else "-" for character in engine)
    return f"{spec.invariant}-{safe_engine}-{digest}"


def _write_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def emit_repro(out_root: Path, spec: ReproSpec, result: RunResult) -> Path:
    """Write the reproduction directory for a failing ``result`` and return its path."""
    violation = result.violation
    if violation is None:
        raise UsageError("a reproduction needs a run that violated an invariant")
    directory = out_root / repro_id(spec, result.engine)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / SCRIPT_FILE).write_text(_SCRIPT, encoding="utf-8")
    _write_json(directory / SPEC_FILE, spec.to_json())
    _write_json(directory / "violation.json", violation.to_document())
    _write_json(directory / "timeline.json", list(result.steps))
    evidence = result.evidence
    _write_json(directory / "expected.json", rows_as_json(evidence.expected) if evidence is not None else [])
    _write_json(directory / "actual.json", rows_as_json(evidence.actual) if evidence is not None else [])
    return directory


def load_spec(directory: Path) -> ReproSpec:
    try:
        raw = json.loads((directory / SPEC_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        raise UsageError(f"cannot read {directory / SPEC_FILE}: {err}") from err
    return ReproSpec.from_json(raw)


def rerun(directory: Path, work_root: Path) -> RunResult:
    """Replay the recorded operations of ``directory`` in a fresh warehouse under ``work_root``."""
    spec = load_spec(directory)
    engines = [load_factory(name) for name in spec.engines]
    return replay(work_root / "warehouse", engines, spec.config, spec.ops)


def reproduces(directory: Path, work_root: Path) -> bool:
    spec = load_spec(directory)
    result = rerun(directory, work_root)
    return any(violation.invariant == spec.invariant for violation in result.violations)


def main(directory: Path, argv: Sequence[str] | None = None) -> int:
    """Entry point of the emitted script. ``--keep`` leaves the warehouse in place."""
    arguments = list(sys.argv[1:] if argv is None else argv)
    work_root = Path(tempfile.mkdtemp(prefix="tidewater-repro-"))
    spec = load_spec(directory)
    try:
        result = rerun(directory, work_root)
        hits = [violation for violation in result.violations if violation.invariant == spec.invariant]
        for violation in result.violations:
            sys.stdout.write(f"{violation.invariant} at step {violation.step}: {violation.summary}\n")
        if not hits:
            sys.stdout.write(f"not reproduced: {spec.invariant} did not fire in {len(result.steps)} steps\n")
            return EXIT_OK
        sys.stdout.write(f"reproduced: {spec.invariant} after {len(result.steps)} steps\n")
        return EXIT_INVARIANT_VIOLATION
    finally:
        if "--keep" in arguments:
            sys.stdout.write(f"warehouse kept at {work_root}\n")
        else:
            shutil.rmtree(work_root, ignore_errors=True)
