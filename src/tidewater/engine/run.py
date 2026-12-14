"""A maintenance call as a queue of phases (core.protocols.MaintenanceRun).

Each step runs one phase and names the steps that follow it. Other writers commit between
any two steps, so a step keeps no assumption about the table beyond what validation checks.

Only TidewaterError is handled here: it ends the run with a classified outcome. Anything
else, including a simulated crash that derives from BaseException, leaves ``step`` untouched.
There is no ``finally`` and no handler that deletes or commits on the way out: a crashed run
is abandoned and what it wrote stays behind for orphan cleanup.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Mapping, Sequence
from typing import Protocol

from tidewater.core.errors import TidewaterError, UsageError
from tidewater.core.outcome import Outcome
from tidewater.core.protocols import Meter, Stage
from tidewater.core.types import OpKind, Phase

type Step = tuple[Phase, Callable[[], Sequence[Step]]]

_STAGE_OF_PHASE: Mapping[Phase, Stage] = {
    Phase.PLAN: Stage.PLAN,
    Phase.READ: Stage.READ,
    Phase.WRITE: Stage.WRITE,
    Phase.VALIDATE: Stage.MANIFEST,
    Phase.COMMIT: Stage.COMMIT,
    Phase.CLEANUP: Stage.DELETE,
}

DONE: tuple[Step, ...] = ()
"""Returned by a step after which nothing follows."""


class Operation(Protocol):
    """One maintenance operation as steps. ``abort`` records a failure that ends the run."""

    op: OpKind

    def first_steps(self) -> Sequence[Step]: ...

    def abort(self, error: TidewaterError) -> None: ...

    def outcome(self) -> Outcome: ...


class PhasedRun:
    def __init__(self, operation: Operation, meter: Meter) -> None:
        self._operation = operation
        self._meter = meter
        self._queue: deque[Step] = deque(operation.first_steps())
        self._finished = False

    def step(self) -> Phase | None:
        if not self._queue:
            self._finished = True
            return None
        phase, action = self._queue.popleft()
        try:
            with self._meter.scope(self._operation.op.value, _STAGE_OF_PHASE[phase]):
                following = action()
        except TidewaterError as error:
            self._operation.abort(error)
            self._queue.clear()
            return phase
        self._queue.extendleft(reversed(following))
        return phase

    def outcome(self) -> Outcome:
        if not self._finished:
            raise UsageError("the run has not finished; call step() until it returns None")
        return self._operation.outcome()


def drive(run: PhasedRun) -> Outcome:
    """Run every phase back to back and return the outcome."""
    while run.step() is not None:
        pass
    return run.outcome()
