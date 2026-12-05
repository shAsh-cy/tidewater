"""The reference model: what the table must contain, now and at every committed snapshot.

Only committed writer operations change it. The live rows are what the head of main must
read as, whatever the table's own metadata says about parents. Maintenance never changes
logical content, so a snapshot the harness did not write itself is adopted with the state of
its parent; that state is used for time travel (I2) only. Every row
version (key and revision) that a committed operation deleted or replaced is remembered with
the step that removed it; reading such a version in a later snapshot is a resurrection.
"""

from __future__ import annotations

from collections.abc import Sequence

import pyarrow as pa
import pyarrow.compute as pc

from tidewater.core.errors import UsageError
from tidewater.harness.canonical import KEY, canonicalize, empty_table, version_ids

_DEAD_SCHEMA = pa.schema([pa.field("version", pa.int64()), pa.field("step", pa.int64())])


class Model:
    """Live rows, per-snapshot states and the record of removed row versions."""

    def __init__(self) -> None:
        self._live = empty_table()
        self._states: dict[int, pa.Table] = {}
        self._steps: dict[int, int] = {}
        self._dead = _DEAD_SCHEMA.empty_table()
        self._writers: set[int] = set()
        self._anchor: int | None = None

    @property
    def live(self) -> pa.Table:
        """What main must read as now: derived from the committed writer operations alone."""
        return self._live

    @property
    def anchor(self) -> int | None:
        """The snapshot main must be, or descend from through maintenance snapshots only:
        the last writer commit, or the target of the last rollback."""
        return self._anchor

    def is_writer(self, snapshot_id: int) -> bool:
        return snapshot_id in self._writers

    def rollback(self, snapshot_id: int, step: int) -> None:
        """Main was deliberately moved back to ``snapshot_id``: its rows are the live rows again.

        Row versions the rollback brings back are no longer removed ones; row versions it
        takes away are removed at ``step``.
        """
        before = self._live
        self._live = self.state_at(snapshot_id)
        self._anchor = snapshot_id
        back = pa.array(version_ids(self._live), pa.int64())
        if self._dead.num_rows:
            self._dead = self._dead.filter(pc.invert(pc.is_in(self._dead.column("version"), value_set=back)))
        gone = [version for version in version_ids(before) if version not in set(back.to_pylist())]
        if gone:
            removed = pa.table({"version": gone, "step": pa.repeat(pa.scalar(step, pa.int64()), len(gone))})
            self._dead = pa.concat_tables([self._dead, removed.cast(_DEAD_SCHEMA)])

    def live_keys(self) -> list[int]:
        keys: list[int] = self._live.column(KEY).to_pylist()
        return keys

    def rows_for(self, keys: Sequence[int]) -> pa.Table:
        """The live rows whose key is in ``keys``."""
        return self._live.filter(self._mask(keys))

    def knows(self, snapshot_id: int) -> bool:
        return snapshot_id in self._states

    def state_at(self, snapshot_id: int | None) -> pa.Table:
        """Rows the snapshot must read as. ``None`` is the table before its first snapshot."""
        if snapshot_id is None:
            return empty_table()
        try:
            return self._states[snapshot_id]
        except KeyError:
            raise UsageError(f"the model has no state for snapshot {snapshot_id}") from None

    def step_of(self, snapshot_id: int) -> int:
        return self._steps[snapshot_id]

    def snapshot_ids(self) -> list[int]:
        return list(self._states)

    def apply_append(self, rows: pa.Table, snapshot_id: int, step: int) -> None:
        added = canonicalize(rows)
        clash = pc.any(self._mask(added.column(KEY).to_pylist())).as_py()
        if clash:
            raise UsageError("an append reuses a key that is live; keys are unique")
        self._live = canonicalize(pa.concat_tables([self._live, added]))
        self._record(snapshot_id, step)

    def apply_delete(self, keys: Sequence[int], snapshot_id: int, step: int) -> None:
        self._remove(keys, step)
        self._record(snapshot_id, step)

    def apply_upsert(self, rows: pa.Table, snapshot_id: int, step: int) -> None:
        replacement = canonicalize(rows)
        self._remove(replacement.column(KEY).to_pylist(), step)
        self._live = canonicalize(pa.concat_tables([self._live, replacement]))
        self._record(snapshot_id, step)

    def adopt(self, snapshot_id: int, parent_id: int | None, step: int) -> None:
        """Register a snapshot written by maintenance: same rows as its parent."""
        self._states[snapshot_id] = self.state_at(parent_id)
        self._steps[snapshot_id] = step

    def dead_steps(self, versions: Sequence[int]) -> dict[int, int]:
        """For each given version id that was removed: the step that removed it."""
        if not versions or self._dead.num_rows == 0:
            return {}
        hit = self._dead.filter(pc.is_in(self._dead.column("version"), value_set=pa.array(versions, pa.int64())))
        return dict(zip(hit.column("version").to_pylist(), hit.column("step").to_pylist(), strict=True))

    def _mask(self, keys: Sequence[int]) -> pa.Array:
        return pc.is_in(self._live.column(KEY), value_set=pa.array(keys, pa.int64()))

    def _remove(self, keys: Sequence[int], step: int) -> None:
        mask = self._mask(keys)
        gone = self._live.filter(mask)
        if gone.num_rows:
            versions = version_ids(gone)
            removed = pa.table({"version": versions, "step": pa.repeat(pa.scalar(step, pa.int64()), len(versions))})
            self._dead = pa.concat_tables([self._dead, removed])
        self._live = self._live.filter(pc.invert(mask))

    def _record(self, snapshot_id: int, step: int) -> None:
        self._states[snapshot_id] = self._live
        self._steps[snapshot_id] = step
        self._writers.add(snapshot_id)
        self._anchor = snapshot_id
