"""The planner: always a dry run. It reads metadata and never writes to store or catalog.

Compaction planning works from manifest entries alone (docs/adr/0021): per partition it
selects candidates, packs them first-fit decreasing into groups, and asks the cost
predictor for each group's cost. Cost arithmetic lives in the predictor, not here.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from tidewater.core.plan import Action, Plan
from tidewater.core.protocols import Stage, TableState
from tidewater.core.types import FileRef, OpKind, TableView
from tidewater.core.units import MIB
from tidewater.engine import dangling, expiry, orphans
from tidewater.engine.config import EngineConfig
from tidewater.engine.context import EngineContext
from tidewater.engine.cost import CompactionShape
from tidewater.engine.planfile import assemble_plan
from tidewater.iceberg.committer import refuse_unsupported_format
from tidewater.iceberg.delete_index import DeleteIndex
from tidewater.iceberg.metadata import load_view

_COMMIT_MANIFESTS_WRITTEN = 2
"""Estimate for the cost model: the new data manifest and one rewritten manifest. The cost
model adds the manifest list of the commit itself."""

PartitionKey = tuple[int, tuple[Any, ...]]


@dataclass(frozen=True, slots=True)
class Candidate:
    """A data file with the delete files that apply to it and its estimated deleted fraction."""

    file: FileRef
    deletes: tuple[FileRef, ...]
    delete_ratio: float


def is_small(file: FileRef, config: EngineConfig) -> bool:
    return file.size_bytes < config.small_file_fraction * config.target_file_size_bytes


def is_delete_heavy(delete_ratio: float, config: EngineConfig) -> bool:
    return delete_ratio > config.delete_ratio_threshold


def estimated_delete_ratio(file: FileRef, deletes: Sequence[FileRef], shared_by: Mapping[str, int]) -> float:
    """Estimated fraction of the file's rows that its delete files remove, from metadata alone.

    Each delete file's record count is split evenly over the data files it applies to. It is
    exact for a position delete file that names one data file and an estimate otherwise.
    """
    if file.record_count <= 0 or not deletes:
        return 0.0
    removed = sum(delete.record_count / max(1, shared_by.get(delete.path, 1)) for delete in deletes)
    return min(1.0, removed / file.record_count)


def describe_files(view: TableView, partitions: Sequence[str] | None) -> list[Candidate]:
    """Every data file in scope with its applicable deletes, in view order."""
    index = DeleteIndex(view)
    wanted = None if partitions is None else frozenset(partitions)
    files = [file for file in view.data_files if wanted is None or file.partition_path in wanted]
    deletes = {file.path: index.deletes_for(file) for file in files} if view.delete_files else {}
    shared_by = Counter(delete.path for applied in deletes.values() for delete in applied)
    return [
        Candidate(file, deletes.get(file.path, ()), estimated_delete_ratio(file, deletes.get(file.path, ()), shared_by))
        for file in files
    ]


def is_candidate(candidate: Candidate, config: EngineConfig) -> bool:
    return is_small(candidate.file, config) or is_delete_heavy(candidate.delete_ratio, config)


def pack(candidates: Sequence[Candidate], capacity_bytes: int) -> list[list[Candidate]]:
    """First-fit decreasing by file size; ties by path, so the result is deterministic.

    A file larger than the capacity gets a bin of its own.
    """
    bins: list[list[Candidate]] = []
    used: list[int] = []
    for candidate in sorted(candidates, key=lambda c: (-c.file.size_bytes, c.file.path)):
        size = candidate.file.size_bytes
        for index, taken in enumerate(used):
            if taken + size <= capacity_bytes:
                bins[index].append(candidate)
                used[index] = taken + size
                break
        else:
            bins.append([candidate])
            used.append(size)
    return bins


def worth_rewriting(group: Sequence[Candidate], config: EngineConfig) -> bool:
    """Merging needs at least ``min_input_files``; a delete-heavy file is rewritten even alone."""
    if len(group) >= config.min_input_files:
        return True
    return any(is_delete_heavy(candidate.delete_ratio, config) for candidate in group)


def group_reason(group: Sequence[Candidate], delete_files: int, config: EngineConfig) -> str:
    limit = config.small_file_fraction * config.target_file_size_bytes / MIB
    small = sum(1 for candidate in group if is_small(candidate.file, config))
    heavy = sum(1 for candidate in group if is_delete_heavy(candidate.delete_ratio, config))
    parts = [f"{small} file(s) under {limit:g} MiB"]
    if heavy:
        parts.append(f"{heavy} file(s) with more than {config.delete_ratio_threshold:.0%} of rows deleted")
    parts.append(f"{delete_files} delete file(s) apply")
    return "; ".join(parts)


def _group_action(ctx: EngineContext, view: TableView, action_id: str, group: Sequence[Candidate]) -> Action:
    config = ctx.config
    ordered = sorted(group, key=lambda c: (c.file.data_sequence_number, c.file.path))
    deletes = {delete.path: delete for candidate in ordered for delete in candidate.deletes}
    input_bytes = sum(candidate.file.size_bytes for candidate in ordered)
    kept = sum(candidate.file.size_bytes * (1.0 - candidate.delete_ratio) for candidate in ordered)
    output_bytes = int(kept)
    shape = CompactionShape(
        input_files=len(ordered),
        input_bytes=input_bytes,
        delete_files=len(deletes),
        delete_bytes=sum(delete.size_bytes for delete in deletes.values()),
        output_files=max(1, math.ceil(output_bytes / config.target_file_size_bytes)),
        output_bytes=output_bytes,
        manifests_read=len(view.manifests),
        manifests_written=_COMMIT_MANIFESTS_WRITTEN,
        manifest_lists_read=1,
    )
    return Action(
        id=action_id,
        op=OpKind.COMPACT,
        partition_path=ordered[0].file.partition_path,
        inputs=tuple(candidate.file.path for candidate in ordered),
        delete_inputs=tuple(sorted(deletes)),
        input_bytes=input_bytes,
        input_rows=sum(candidate.file.record_count for candidate in ordered),
        cost=ctx.cost.compaction(shape),
        reason=group_reason(ordered, len(deletes), config),
    )


def compaction_actions(ctx: EngineContext, view: TableView, partitions: Sequence[str] | None = None) -> list[Action]:
    """One action per rewrite group, partitions in sorted order, groups in packing order."""
    config = ctx.config
    by_partition: dict[PartitionKey, list[Candidate]] = defaultdict(list)
    for candidate in describe_files(view, partitions):
        if is_candidate(candidate, config):
            by_partition[(candidate.file.spec_id, candidate.file.partition)].append(candidate)
    ordered = sorted(by_partition.values(), key=lambda found: (found[0].file.spec_id, found[0].file.partition_path))
    actions: list[Action] = []
    for found in ordered:
        for group in pack(found, config.group_capacity_bytes):
            if worth_rewriting(group, config):
                actions.append(_group_action(ctx, view, f"compact-{len(actions) + 1:04d}", group))
    return actions


_VIEW_OPS = (OpKind.COMPACT, OpKind.DANGLING)
"""The operations planned from the live files of the head. Expiry and orphan cleanup walk
snapshots instead and never look at that view."""


def _view_actions(
    ctx: EngineContext, state: TableState, ops: Sequence[OpKind], partitions: Sequence[str] | None
) -> list[Action]:
    """Compaction and dangling-delete actions. The head view is loaded once, and only for them."""
    wanted = [op for op in _VIEW_OPS if op in ops]
    if not wanted:
        return []
    refuse_unsupported_format(state)
    view = load_view(state, ctx.store)
    actions: list[Action] = []
    for op in wanted:
        actions.extend(
            dangling.plan_actions(ctx, view) if op is OpKind.DANGLING else compaction_actions(ctx, view, partitions)
        )
    return actions


def plan(ctx: EngineContext, identifier: str, ops: Sequence[OpKind], partitions: Sequence[str] | None = None) -> Plan:
    """Plan ``ops`` for the table as it is now. ``partitions`` narrows compaction."""
    with ctx.meter.scope("plan", Stage.PLAN):
        state = ctx.catalog.load(identifier)
        actions = _view_actions(ctx, state, ops, partitions)
        if OpKind.EXPIRE in ops:
            actions.extend(expiry.plan_actions(ctx, state))
        if OpKind.ORPHANS in ops:
            actions.extend(orphans.plan_actions(ctx, state.identifier))
        return assemble_plan(ctx, state, actions)
