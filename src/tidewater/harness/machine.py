"""A Hypothesis ``RuleBasedStateMachine`` over the world.

Every rule builds one recorded operation and applies it; the world checks every invariant
after each. A violation fails the example, Hypothesis shrinks it, and the operations of the
smallest failing example are handed back so that a reproduction can be written from them.

This module imports Hypothesis, which is a development dependency. Nothing else in the
harness imports it, so replaying a reproduction needs only the ``tidewater`` package.
"""

from __future__ import annotations

import shutil
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar

from hypothesis import HealthCheck, seed, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, precondition, rule, run_state_machine_as_test

from tidewater.core.protocols import DeleteMode, StoreOp
from tidewater.core.types import OpKind
from tidewater.core.units import DAY_MS, HOUR_MS, MINUTE_MS
from tidewater.harness import ops
from tidewater.harness.faults import FaultKind
from tidewater.harness.invariants import Violation
from tidewater.harness.ops import Op
from tidewater.harness.readers import DuckDBReader
from tidewater.harness.run import InvariantViolatedError
from tidewater.harness.world import EngineFactory, World, WorldConfig

MAX_RUNS = 2
MAX_REFS = 2
_PICKS = st.lists(st.integers(0, 10_000), min_size=1, max_size=5)
_MODES = st.sampled_from([DeleteMode.POSITION, DeleteMode.EQUALITY])
_ARMABLE = st.sampled_from([kind for kind in FaultKind if kind is not FaultKind.CLOCK_SKEW])
_STORE_OPS = st.sampled_from([StoreOp.PUT, StoreOp.GET, StoreOp.HEAD, StoreOp.LIST, StoreOp.DELETE])
_ADVANCES = st.sampled_from([MINUTE_MS, HOUR_MS, DAY_MS, 4 * DAY_MS])


@dataclass(frozen=True, slots=True)
class MachineConfig:
    seed: int = 0
    max_examples: int = 20
    steps: int = 30
    faults: bool = True
    world: WorldConfig = field(default_factory=WorldConfig)


@dataclass(slots=True)
class MachineFailure:
    ops: tuple[Op, ...]
    violations: tuple[Violation, ...]


@dataclass(slots=True)
class _Holder:
    """Where the machine leaves the failure of the example Hypothesis ran last."""

    failure: MachineFailure | None = None
    examples: int = 0


@dataclass(frozen=True, slots=True)
class _Setup:
    """What the rules of one run work with."""

    engines: Sequence[EngineFactory]
    config: MachineConfig
    holder: _Holder
    duckdb_reader: DuckDBReader


class HarnessMachine(RuleBasedStateMachine):
    """The rules. ``setup`` is set on the subclass ``build_machine`` makes for one run."""

    setup: ClassVar[_Setup]

    def __init__(self) -> None:
        super().__init__()
        setup = self.setup
        setup.holder.examples += 1
        self.root = Path(tempfile.mkdtemp(prefix="tidewater-machine-"))
        self.world = World(
            self.root / "warehouse", setup.engines, setup.config.world, duckdb_reader=setup.duckdb_reader
        )
        self.next_run = 1
        self.faults = setup.config.faults
        self.refs = 0

    def teardown(self) -> None:
        self.world.close()
        shutil.rmtree(self.root, ignore_errors=True)

    def apply(self, op: Op) -> None:
        result = self.world.apply(op)
        if result.violations:
            self.setup.holder.failure = MachineFailure(tuple(self.world.ops), tuple(self.world.violations))
            raise InvariantViolatedError(result.violations)

    def picked(self, picks: Sequence[int]) -> list[int]:
        live = self.world.model.live_keys()
        return sorted({live[pick % len(live)] for pick in picks})

    @rule(
        rows=st.integers(1, 12),
        files=st.integers(1, 4),
        days=st.lists(st.integers(0, 3), min_size=1, max_size=3),
        pyiceberg=st.booleans(),
    )
    def do_append(self, rows: int, files: int, days: list[int], pyiceberg: bool) -> None:
        via = ops.VIA_PYICEBERG if pyiceberg else ops.VIA_DIRECT
        self.apply(ops.append(self.world.next_key, rows, days=days, files=files, via=via))

    @precondition(lambda self: bool(self.world.model.live_keys()))
    @rule(picks=_PICKS, mode=_MODES)
    def do_delete(self, picks: list[int], mode: DeleteMode) -> None:
        self.apply(ops.delete(self.picked(picks), mode=mode))

    @precondition(lambda self: bool(self.world.model.live_keys()))
    @rule(picks=_PICKS, mode=_MODES)
    def do_upsert(self, picks: list[int], mode: DeleteMode) -> None:
        self.apply(ops.upsert(self.picked(picks), mode=mode))

    @precondition(lambda self: not self.world.staged_ids())
    @rule(rows=st.integers(1, 6))
    def do_stage(self, rows: int) -> None:
        self.apply(ops.stage(1, self.world.next_key, rows))

    @precondition(lambda self: bool(self.world.staged_ids()))
    @rule()
    def do_commit_staged(self) -> None:
        self.apply(ops.commit_staged(self.world.staged_ids()[0]))

    @precondition(lambda self: len(self.world.runs_in_flight()) < MAX_RUNS and self.world.model.live_keys())
    @rule(kind=st.sampled_from(list(OpKind)), engine=st.integers(0, 1), retain=st.integers(1, 3))
    def do_start(self, kind: OpKind, engine: int, retain: int) -> None:
        options: dict[OpKind, dict[str, Any]] = {
            OpKind.COMPACT: {"min_input_files": 2},
            OpKind.EXPIRE: {"older_than_age_ms": 0, "retain_last": retain, "allow_delete": True},
            OpKind.ORPHANS: {
                "grace_ms": self.world.config.grace_ms,
                "max_delete_fraction": 1.0,
                "allow_delete": True,
            },
            OpKind.DANGLING: {},
        }
        run, self.next_run = self.next_run, self.next_run + 1
        self.apply(ops.start(run, kind, engine=engine, options=options[kind]))

    @precondition(lambda self: bool(self.world.runs_in_flight()))
    @rule(pick=st.integers(0, MAX_RUNS))
    def do_step(self, pick: int) -> None:
        runs = self.world.runs_in_flight()
        self.apply(ops.step(runs[pick % len(runs)]))

    @precondition(lambda self: bool(self.world.runs_in_flight()))
    @rule(pick=st.integers(0, MAX_RUNS))
    def do_finish(self, pick: int) -> None:
        runs = self.world.runs_in_flight()
        self.apply(ops.finish(runs[pick % len(runs)]))

    @rule(amount=_ADVANCES)
    def do_advance(self, amount: int) -> None:
        self.apply(ops.advance(amount))

    @precondition(lambda self: self.refs < MAX_REFS and self.world.model.live_keys())
    @rule(back=st.integers(0, 3), as_branch=st.booleans())
    def do_pin(self, back: int, as_branch: bool) -> None:
        self.refs += 1
        make = ops.branch if as_branch else ops.tag
        self.apply(make(f"ref-{self.refs}", back=back))

    @precondition(lambda self: self.faults)
    @rule(fault=_ARMABLE, engine=st.integers(0, 1), store_op=_STORE_OPS, rows=st.integers(1, 3))
    def do_arm(self, fault: FaultKind, engine: int, store_op: StoreOp, rows: int) -> None:
        self.apply(ops.arm(fault, engine=engine, store_op=store_op, first_key=self.world.next_key, rows=rows))

    @precondition(lambda self: self.faults)
    @rule(skew=st.integers(-1, 1))
    def do_skew(self, skew: int) -> None:
        self.apply(ops.arm(FaultKind.CLOCK_SKEW, skew_ms=skew * self.world.config.max_skew_ms))

    @rule()
    def do_read(self) -> None:
        self.apply(ops.read())


def build_machine(
    engines: Sequence[EngineFactory], config: MachineConfig, holder: _Holder, duckdb_reader: DuckDBReader
) -> type[RuleBasedStateMachine]:
    """The machine class for these engines: the rules with this run's setup."""
    setup = _Setup(engines, config, holder, duckdb_reader)
    return type("HarnessMachine", (HarnessMachine,), {"setup": setup})


@dataclass(frozen=True, slots=True)
class MachineResult:
    examples: int
    failure: MachineFailure | None


def run_machine(engines: Sequence[EngineFactory], config: MachineConfig | None = None) -> MachineResult:
    """Run the state machine. No example database: ``config.seed`` decides which examples are
    tried, and so whether an invariant is violated.

    The result holds the shrunk failure when one was, otherwise None. How far it is shrunk
    depends on the machine too: Hypothesis stops shrinking after 300 s. Under load the failure
    can have more operations, and the count of examples, which takes in the shrinking, differs.
    """
    chosen = config if config is not None else MachineConfig()
    holder = _Holder()
    duckdb_reader = DuckDBReader()
    machine = seed(chosen.seed)(build_machine(engines, chosen, holder, duckdb_reader))
    run_settings = settings(
        max_examples=chosen.max_examples,
        stateful_step_count=chosen.steps,
        deadline=None,
        database=None,
        suppress_health_check=list(HealthCheck),
        print_blob=False,
        report_multiple_bugs=False,
    )
    try:
        run_state_machine_as_test(machine, settings=run_settings)
    except InvariantViolatedError:
        return MachineResult(holder.examples, holder.failure)
    finally:
        duckdb_reader.close()
    return MachineResult(holder.examples, None)
