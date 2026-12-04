"""The cost calls the planner needs, and a default that counts requests.

The planner never does cost arithmetic itself. The meter package's price model implements
``CostPredictor`` at integration; ``RequestCountPredictor`` is the stand-in that needs no
price table.

Request classes follow the object-store convention: class A requests change or list
(PUT, LIST), class B requests read (GET, HEAD), deletes are free.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from tidewater.core.plan import CostEstimate
from tidewater.store.decorators import LIST_PAGE_SIZE


@dataclass(frozen=True, slots=True)
class CompactionShape:
    """One rewrite group as the cost model sees it."""

    input_files: int
    input_bytes: int
    delete_files: int
    delete_bytes: int
    output_files: int
    output_bytes: int
    manifests_read: int
    manifests_written: int


@dataclass(frozen=True, slots=True)
class MetadataShape:
    """A metadata-only operation: what it reads, writes, lists and deletes."""

    manifests_read: int = 0
    files_read: int = 0
    manifests_written: int = 0
    listed_objects: int = 0
    deleted_objects: int = 0


class CostPredictor(Protocol):
    def compaction(self, shape: CompactionShape) -> CostEstimate: ...

    def expire(self, shape: MetadataShape) -> CostEstimate: ...

    def orphans(self, shape: MetadataShape) -> CostEstimate: ...

    def dangling(self, shape: MetadataShape) -> CostEstimate: ...


def list_requests(listed_objects: int) -> int:
    """One LIST request per page of 1000 objects, and one for an empty prefix."""
    return max(1, -(-listed_objects // LIST_PAGE_SIZE))


def payback_reads(requests_spent: int, reads_before: int, reads_after: int) -> float | None:
    """Table scans after which the rewrite has saved as many requests as it cost.

    None when a scan needs no fewer requests afterwards.
    """
    saved = reads_before - reads_after
    if saved <= 0:
        return None
    return requests_spent / saved


@dataclass(frozen=True, slots=True)
class RequestCountPredictor:
    """Counts requests: one GET per file or manifest read, one PUT per file or manifest written,
    one LIST per 1000 objects, deletes free. It has no prices, so ``dollars`` stays empty."""

    def compaction(self, shape: CompactionShape) -> CostEstimate:
        gets = shape.input_files + shape.delete_files + shape.manifests_read
        puts = shape.output_files + shape.manifests_written
        scan_before = shape.input_files + shape.delete_files
        return CostEstimate(
            class_a=puts,
            class_b=gets,
            bytes_read=shape.input_bytes + shape.delete_bytes,
            bytes_written=shape.output_bytes,
            payback_reads=payback_reads(gets + puts, scan_before, shape.output_files),
            terms={
                "get_input_files": shape.input_files,
                "get_delete_files": shape.delete_files,
                "get_manifests": shape.manifests_read,
                "put_output_files": shape.output_files,
                "put_manifests": shape.manifests_written,
                "scan_requests_before": scan_before,
                "scan_requests_after": shape.output_files,
            },
        )

    def expire(self, shape: MetadataShape) -> CostEstimate:
        return _metadata_estimate(shape, lists=0)

    def orphans(self, shape: MetadataShape) -> CostEstimate:
        return _metadata_estimate(shape, lists=list_requests(shape.listed_objects))

    def dangling(self, shape: MetadataShape) -> CostEstimate:
        return _metadata_estimate(shape, lists=0)


def _metadata_estimate(shape: MetadataShape, *, lists: int) -> CostEstimate:
    return CostEstimate(
        class_a=shape.manifests_written + lists,
        class_b=shape.manifests_read + shape.files_read,
        free_ops=shape.deleted_objects,
        terms={
            "get_manifests": shape.manifests_read,
            "get_files": shape.files_read,
            "put_manifests": shape.manifests_written,
            "list_requests": lists,
            "free_deletes": shape.deleted_objects,
        },
    )
