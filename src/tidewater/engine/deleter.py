"""The only place the engine deletes a file that was ever part of a table or found in its location.

Order: proof, permission, audit line, delete. If the proof rejects any path, nothing is
deleted (docs/adr/0022).

One other delete exists and does not come through here: ``iceberg.committer`` removes the
manifests and manifest list of its own commit attempt after the catalog definitely rejected
that attempt. Those objects were written by the same call under names it generated, were
never referenced by any metadata, and are removed without proof, permission or audit line
(docs/adr/0014, 0070). ``store.fileio.StoreFileIO.delete`` exists for PyIceberg's FileIO
interface; nothing in this code base calls it and ``PyIcebergCatalog.commit`` does not use
the PyIceberg code path that would.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass

from tidewater.engine.audit import ACTION_DELETE_OBJECT, AuditRecord
from tidewater.engine.context import EngineContext
from tidewater.engine.proof import Reach, Rejection, prove


@dataclass(frozen=True, slots=True)
class DeleteReport:
    """What one delete call did. At most one of ``deleted``, ``would_delete`` and ``rejected`` is filled."""

    deleted: tuple[str, ...] = ()
    bytes_deleted: int = 0
    would_delete: tuple[str, ...] = ()
    would_delete_bytes: int = 0
    rejected: tuple[Rejection, ...] = ()

    def rejection_summary(self) -> str:
        first = self.rejected[0]
        return f"deletion proof rejected {len(self.rejected)} path(s); first: {first.path}: {first.reason}"


def delete_permitted(*, allow_delete: bool, own_writes: bool) -> bool:
    """Deleting table files needs ``allow_delete``. A run may always remove files it wrote
    itself in this run and never committed."""
    return allow_delete or own_writes


class Deleter:
    def __init__(self, ctx: EngineContext, identifier: str, run_id: str) -> None:
        self._ctx = ctx
        self._identifier = identifier
        self._run_id = run_id

    def delete(
        self,
        paths: Sequence[str],
        *,
        authorized: Collection[str],
        why: str,
        grace_ms: int | None = None,
        hint: Reach | None = None,
        own_writes: bool = False,
    ) -> DeleteReport:
        ctx = self._ctx
        proof = prove(ctx, self._identifier, paths, authorized=authorized, grace_ms=grace_ms, hint=hint)
        if proof.rejected:
            return DeleteReport(rejected=proof.rejected)
        survivors = proof.survivors
        total = sum(info.size_bytes for info in survivors)
        survivor_paths = tuple(info.path for info in survivors)
        if not delete_permitted(allow_delete=ctx.config.allow_delete, own_writes=own_writes):
            return DeleteReport(would_delete=survivor_paths, would_delete_bytes=total)
        now_ms = ctx.clock.now_ms()
        ctx.audit.append(
            self._identifier,
            [
                AuditRecord(
                    now_ms, self._run_id, ACTION_DELETE_OBJECT, info.path, {"why": why, "size": info.size_bytes}
                )
                for info in survivors
            ],
        )
        for info in survivors:
            ctx.store.delete(info.path)
        return DeleteReport(deleted=survivor_paths, bytes_deleted=total)
