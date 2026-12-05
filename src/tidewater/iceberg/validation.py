"""Rewrite validation (plan section 3.3): what a concurrent commit may not have done.

Between the starting snapshot and the head, no snapshot may have (a) removed a file the work
depends on, or (b) added a position delete file or deletion vector that targets a file of
the rewrite group. Appends and equality deletes are not conflicts. And (c) every file the
change assumes an earlier commit removed must still be removed at the head.
"""

from __future__ import annotations

from collections.abc import Sequence

from tidewater.core.errors import ValidationConflictError
from tidewater.core.protocols import ObjectStore, TableState
from tidewater.core.types import FileContent, FileRef, RewriteValidation
from tidewater.iceberg.delete_index import position_delete_targets
from tidewater.iceberg.metadata import DEFAULT_LIMITS, MetadataLimits, SnapshotDelta, added_since

_FILE_PATH_FIELD_ID = 2147483546
_POSITIONAL = (FileContent.POSITION_DELETES, FileContent.DELETION_VECTOR)


def check_no_removed_files(delta: SnapshotDelta, validation: RewriteValidation) -> None:
    """Conflict when the snapshot removed a group file or a delete file the change drops."""
    watched = validation.group_paths | validation.removed_delete_paths
    gone = sorted(watched.intersection(delta.removed))
    if gone:
        raise ValidationConflictError(
            f"snapshot {delta.snapshot_id} removed {len(gone)} file(s) this change depends on",
            conflicting_snapshot_id=delta.snapshot_id,
            paths=tuple(gone),
        )


def bounds_may_include(delete_file: FileRef, group_paths: frozenset[str]) -> bool:
    """False only when the delete file's ``file_path`` bounds exclude every group path."""
    metrics = delete_file.metrics
    if metrics is None:
        return True
    lower = metrics.lower_bounds.get(_FILE_PATH_FIELD_ID)
    upper = metrics.upper_bounds.get(_FILE_PATH_FIELD_ID)
    if lower is None or upper is None:
        return True
    return any(lower <= path.encode() <= upper for path in group_paths)


def targeted_group_paths(delete_file: FileRef, group_paths: frozenset[str], store: ObjectStore) -> frozenset[str]:
    """The group files a new position delete file or deletion vector targets.

    ``referenced_data_file`` answers from metadata. Without it the file's own ``file_path``
    column is read, unless its bounds already exclude the group. A deletion vector without a
    referenced file is malformed and is treated as targeting the whole group.
    """
    if delete_file.referenced_data_file is not None:
        return group_paths & {delete_file.referenced_data_file}
    if delete_file.content is FileContent.DELETION_VECTOR:
        return group_paths
    if not bounds_may_include(delete_file, group_paths):
        return frozenset()
    return group_paths & position_delete_targets(store, delete_file)


def check_no_new_position_deletes(delta: SnapshotDelta, validation: RewriteValidation, store: ObjectStore) -> None:
    """Conflict when the snapshot added a position delete or deletion vector for a group file."""
    for added in delta.added:
        if added.content not in _POSITIONAL:
            continue
        hit = sorted(targeted_group_paths(added, validation.group_paths, store))
        if hit:
            raise ValidationConflictError(
                f"snapshot {delta.snapshot_id} added {added.content.value} {added.path} "
                f"for {len(hit)} file(s) being rewritten",
                conflicting_snapshot_id=delta.snapshot_id,
                paths=tuple(hit),
            )


def check_assumed_gone(deltas: Sequence[SnapshotDelta], validation: RewriteValidation, head_snapshot_id: int) -> None:
    """Conflict unless every assumed-gone file was removed since the start and not added again.

    The files were live at the starting snapshot. They are not live at the head exactly when
    a snapshot between the two removed them and no later one added them back. A branch
    rolled back to the starting snapshot has no snapshot in between, so nothing is gone.
    """
    if not validation.assumed_gone_paths:
        return
    gone: set[str] = set()
    for delta in deltas:
        gone.update(validation.assumed_gone_paths.intersection(delta.removed))
        gone.difference_update([added.path for added in delta.added])
    live = sorted(validation.assumed_gone_paths - gone)
    if live:
        raise ValidationConflictError(
            f"{len(live)} file(s) an earlier commit of this run removed are live again in snapshot "
            f"{head_snapshot_id}; the delete files this change drops still apply to them",
            conflicting_snapshot_id=head_snapshot_id,
            paths=tuple(live),
        )


def check_rewrite(
    state: TableState,
    store: ObjectStore,
    validation: RewriteValidation,
    head_snapshot_id: int | None,
    *,
    limits: MetadataLimits = DEFAULT_LIMITS,
) -> None:
    """Run section 3.3 validation against ``head_snapshot_id``. Reads only newer manifests."""
    if head_snapshot_id is None:
        raise ValidationConflictError(
            f"starting snapshot {validation.starting_snapshot_id} is gone: the branch has no snapshot"
        )
    deltas = added_since(state, store, validation.starting_snapshot_id, head_snapshot_id, limits=limits)
    for delta in deltas:
        check_no_removed_files(delta, validation)
        if validation.check_new_deletes:
            check_no_new_position_deletes(delta, validation, store)
    check_assumed_gone(deltas, validation, head_snapshot_id)
