"""Cost model: predicted object-store requests and dollars for each maintenance operation.

Every function is pure. Predictions count requests the maintenance engine itself sends to
the object store. Requests issued by the catalog service are excluded everywhere: with a
REST catalog the service writes the new ``metadata.json`` and reads the previous one, so
those requests are on the catalog's bill and are metered separately (the ``catalog``
listener of the counting proxy).

Shared rules used by every prediction:

- Reading ``n`` objects holding ``b`` bytes costs
  ``n * requests_per_file_read + max(0, ceil(b / read_ahead_bytes) - n)`` GET requests:
  a fixed number per object, plus extra ranged GETs when objects are larger on average
  than one read-ahead window.
- Writing one object of ``s`` bytes costs ``requests_per_file_write`` PUT requests when
  ``s <= single_put_limit_bytes``. A larger object is a multipart sequence: one create,
  ``ceil(s / multipart_part_bytes)`` part uploads and one complete. Output objects of one
  action are assumed to be equal in size.
- Manifests and manifest lists are small: one GET to read, one PUT to write, and
  ``metadata_object_bytes`` bytes each for the byte totals.
- Listing ``n`` objects costs ``max(1, ceil(n / list_page_size))`` list requests.
- Deletes are counted one request per object; the price table decides their class
  (free on R2 and S3).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from tidewater.core.errors import UsageError
from tidewater.core.plan import CostEstimate
from tidewater.core.protocols import StoreOp
from tidewater.meter.meter import Requests
from tidewater.meter.prices import DEFAULT_CLASSES, BillingClass, PriceTable
from tidewater.store.decorators import LIST_PAGE_SIZE
from tidewater.store.fileio import DEFAULT_READ_AHEAD_BYTES

_MIB = 1024 * 1024


@dataclass(frozen=True, slots=True)
class CostModel:
    """Coefficients of the cost model.

    Request coefficients:

    - ``read_ahead_bytes``: bytes one GET returns before the reader issues the next ranged
      GET for the same object. It is the reader's own constant
      (``store.fileio.DEFAULT_READ_AHEAD_BYTES``), so prediction and reader cannot drift.
    - ``requests_per_file_read``: Class B requests a reader issues per file scanned,
      independent of size (1.0 means one whole-object GET).
    - ``requests_per_file_write``: Class A requests to write one file that fits a single PUT.
    - ``single_put_limit_bytes``: largest object written with one PUT; larger ones go
      multipart with parts of ``multipart_part_bytes``.
    - ``list_page_size``: objects returned per list request (the counting store's
      ``LIST_PAGE_SIZE``, so prediction and measurement use one number).
    - ``metadata_object_bytes``: assumed size of one manifest or manifest list.

    Query-time coefficients, for ``files * per_file_open_ms + MiB scanned * per_mb_scan_ms``,
    calibrated later by the benchmarks (``bench/calibrate.py``);
    ``fit_r2`` is 0.0 until a fit has been made:

    - ``per_file_open_ms``: fixed time to open one data file.
    - ``per_mb_scan_ms``: time to scan one MiB of data.
    - ``avg_row_bytes``: average stored bytes per row, to convert rows to bytes.
    """

    read_ahead_bytes: int = DEFAULT_READ_AHEAD_BYTES
    requests_per_file_read: float = 1.0
    requests_per_file_write: float = 1.0
    single_put_limit_bytes: int = 64 * _MIB
    multipart_part_bytes: int = 16 * _MIB
    list_page_size: int = LIST_PAGE_SIZE
    metadata_object_bytes: int = 8192
    per_file_open_ms: float = 5.0
    per_mb_scan_ms: float = 2.0
    fit_r2: float = 0.0
    avg_row_bytes: float = 100.0
    note: str = "defaults; not calibrated"

    def __post_init__(self) -> None:
        positive = (self.read_ahead_bytes, self.single_put_limit_bytes, self.multipart_part_bytes, self.list_page_size)
        if min(positive) <= 0:
            raise UsageError("cost model sizes and the list page size must be positive")

    def to_coefficients(self) -> dict[str, float | str]:
        """The published coefficients, shaped like the report schema's ``Cost.coefficients``."""
        return {
            "per_file_open_ms": self.per_file_open_ms,
            "per_mb_scan_ms": self.per_mb_scan_ms,
            "fit_r2": self.fit_r2,
            "requests_per_file_read": self.requests_per_file_read,
            "requests_per_file_write": self.requests_per_file_write,
            "avg_row_bytes": self.avg_row_bytes,
            "note": self.note,
        }


@dataclass(frozen=True, slots=True)
class CompactionShape:
    """What one compaction action reads and writes.

    ``input_files`` and ``delete_files`` are the data and delete files read;
    ``output_files`` the data files written; ``manifests_read`` the manifests opened to
    plan and to rewrite; ``manifests_written`` the manifests of the new snapshot.
    """

    input_files: int
    input_bytes: int
    delete_files: int
    delete_bytes: int
    output_files: int
    output_bytes: int
    manifests_read: int
    manifests_written: int
    manifest_lists_read: int = 1


@dataclass(frozen=True, slots=True)
class ExpireShape:
    """Snapshot expiry: metadata read to find unreachable files, then deletes."""

    manifest_lists_read: int
    manifests_read: int
    files_deleted: int


@dataclass(frozen=True, slots=True)
class OrphanShape:
    """Orphan cleanup: a listing of the table location, a reachability read, then deletes."""

    objects_listed: int
    manifests_read: int
    files_deleted: int
    manifest_lists_read: int = 1


@dataclass(frozen=True, slots=True)
class DanglingShape:
    """Dangling-delete removal: a metadata-only rewrite that drops delete file entries.

    ``delete_files_read`` counts position delete files that do not name their data file in
    the manifest: the engine reads those to learn which data files they point at.
    """

    manifests_read: int
    manifests_written: int
    manifest_lists_read: int = 1
    delete_files_read: int = 0


Shape = CompactionShape | ExpireShape | OrphanShape | DanglingShape


def read_requests(files: int, nbytes: int, model: CostModel) -> int:
    """GET requests to read ``files`` objects holding ``nbytes`` bytes in total."""
    if files <= 0:
        return 0
    windows = math.ceil(nbytes / model.read_ahead_bytes)
    return math.ceil(files * model.requests_per_file_read) + max(0, windows - files)


def write_requests(files: int, nbytes: int, model: CostModel) -> tuple[int, int]:
    """(single PUT requests, multipart requests) to write ``files`` equal objects."""
    if files <= 0:
        return 0, 0
    per_file = math.ceil(nbytes / files)
    if per_file <= model.single_put_limit_bytes:
        return math.ceil(files * model.requests_per_file_write), 0
    parts = math.ceil(per_file / model.multipart_part_bytes)
    return 0, files * (parts + 2)


def list_requests(objects: int, model: CostModel) -> int:
    """List requests to enumerate ``objects`` objects; an empty prefix still costs one."""
    return max(1, math.ceil(objects / model.list_page_size))


def _estimate(
    counts: Mapping[StoreOp, int],
    bytes_read: int,
    bytes_written: int,
    terms: Mapping[str, float],
    prices: Sequence[PriceTable],
) -> CostEstimate:
    """Fold per-operation counts into billing classes under the first (primary) table.

    Without a price table the classes follow ``DEFAULT_CLASSES`` and ``dollars`` is empty:
    that is the unpriced prediction, the same arithmetic with nothing to multiply by.
    """
    by_class = {"a": 0, "b": 0, "free": 0}
    for op, count in counts.items():
        by_class[_primary_class(op, prices)] += count
    dollars = {}
    for table in prices:
        table_class = {"a": 0, "b": 0, "free": 0}
        for op, count in counts.items():
            table_class[table.classify(op)] += count
        dollars[table.id] = table.dollars(table_class["a"], table_class["b"])
    return CostEstimate(
        class_a=by_class["a"],
        class_b=by_class["b"],
        free_ops=by_class["free"],
        bytes_read=bytes_read,
        bytes_written=bytes_written,
        dollars=dollars,
        terms=dict(terms),
    )


def _primary_class(op: StoreOp, prices: Sequence[PriceTable]) -> BillingClass:
    return prices[0].classify(op) if prices else DEFAULT_CLASSES[op.value]


def _with_payback(estimate: CostEstimate, payback: float | None) -> CostEstimate:
    return CostEstimate(
        class_a=estimate.class_a,
        class_b=estimate.class_b,
        free_ops=estimate.free_ops,
        bytes_read=estimate.bytes_read,
        bytes_written=estimate.bytes_written,
        dollars=estimate.dollars,
        payback_reads=payback,
        terms=estimate.terms,
    )


def _compaction_estimate(shape: CompactionShape, prices: Sequence[PriceTable], model: CostModel) -> CostEstimate:
    puts, multipart = write_requests(shape.output_files, shape.output_bytes, model)
    commits = 1 if shape.manifests_written > 0 or shape.output_files > 0 else 0
    terms: dict[str, float] = {
        "data_file_gets": read_requests(shape.input_files, shape.input_bytes, model),
        "delete_file_gets": read_requests(shape.delete_files, shape.delete_bytes, model),
        "manifest_list_gets": shape.manifest_lists_read,
        "manifest_gets": shape.manifests_read,
        "output_puts": puts,
        "output_multipart_requests": multipart,
        "manifest_puts": shape.manifests_written,
        "manifest_list_puts": commits,
    }
    metadata_read = (shape.manifest_lists_read + shape.manifests_read) * model.metadata_object_bytes
    metadata_written = (shape.manifests_written + commits) * model.metadata_object_bytes
    counts = {
        StoreOp.GET: int(
            terms["data_file_gets"] + terms["delete_file_gets"] + terms["manifest_list_gets"] + terms["manifest_gets"]
        ),
        StoreOp.PUT: int(puts + shape.manifests_written + commits),
        StoreOp.MULTIPART: multipart,
    }
    return _estimate(
        counts,
        shape.input_bytes + shape.delete_bytes + metadata_read,
        shape.output_bytes + metadata_written,
        terms,
        prices,
    )


def predict_compaction(shape: CompactionShape, prices: Sequence[PriceTable], model: CostModel) -> CostEstimate:
    """Predict one compaction action. ``prices[0]`` classifies; every table gets a dollar figure.

    Terms (Class B on R2 and S3):

    - ``data_file_gets``: GETs for the input data files (read rule above).
    - ``delete_file_gets``: GETs for the delete files applied to them.
    - ``manifest_list_gets``: one GET per manifest list read (the starting snapshot's).
    - ``manifest_gets``: one GET per manifest read.

    Terms (Class A):

    - ``output_puts``: single PUTs for the output data files.
    - ``output_multipart_requests``: create, part and complete requests when an output file
      exceeds ``single_put_limit_bytes``.
    - ``manifest_puts``: one PUT per manifest written.
    - ``manifest_list_puts``: one PUT for the new snapshot's manifest list (0 when the
      action writes nothing).

    Excluded: the catalog's own requests (``metadata.json`` read and write on commit, table
    loads), commit retries, and the later deletion of the replaced files, which belongs to
    snapshot expiry. ``payback_reads`` is filled from the primary table; it is a ratio of
    dollars, so without a price table it is None.
    """
    estimate = _compaction_estimate(shape, prices, model)
    return _with_payback(estimate, payback_reads(shape, prices[0], model) if prices else None)


def predict_expire(shape: ExpireShape, prices: Sequence[PriceTable], model: CostModel) -> CostEstimate:
    """Predict one snapshot expiry with file cleanup.

    Terms: ``manifest_list_gets`` and ``manifest_gets`` (Class B), one GET each, for the
    manifest lists and manifests of both the expired and the retained snapshots, read to
    prove which files are no longer reachable; ``proof_heads`` (Class B), one HEAD per object
    about to be deleted, issued by the deletion proof; ``deletes`` (free), one per removed object.
    No Class A request: the only write is the catalog's ``metadata.json``, which is excluded.
    """
    terms: dict[str, float] = {
        "manifest_list_gets": shape.manifest_lists_read,
        "manifest_gets": shape.manifests_read,
        "proof_heads": shape.files_deleted,
        "deletes": shape.files_deleted,
    }
    gets = shape.manifest_lists_read + shape.manifests_read
    counts = {StoreOp.GET: gets, StoreOp.HEAD: shape.files_deleted, StoreOp.DELETE: shape.files_deleted}
    return _estimate(counts, gets * model.metadata_object_bytes, 0, terms, prices)


def predict_orphans(shape: OrphanShape, prices: Sequence[PriceTable], model: CostModel) -> CostEstimate:
    """Predict one orphan cleanup.

    Terms: ``list_pages`` (Class A), ``max(1, ceil(objects_listed / list_page_size))`` list
    requests over the table location; ``manifest_list_gets`` and ``manifest_gets`` (Class B)
    for the reachable set of every retained snapshot; ``deletes`` (free), one per orphan.
    ``proof_heads`` (Class B): the deletion proof looks every candidate up with HEAD just
    before deleting it, so one HEAD per deleted object is predicted.
    """
    pages = list_requests(shape.objects_listed, model)
    terms: dict[str, float] = {
        "list_pages": pages,
        "manifest_list_gets": shape.manifest_lists_read,
        "manifest_gets": shape.manifests_read,
        "proof_heads": shape.files_deleted,
        "deletes": shape.files_deleted,
    }
    gets = shape.manifest_lists_read + shape.manifests_read
    counts = {
        StoreOp.LIST: pages,
        StoreOp.GET: gets,
        StoreOp.HEAD: shape.files_deleted,
        StoreOp.DELETE: shape.files_deleted,
    }
    return _estimate(counts, gets * model.metadata_object_bytes, 0, terms, prices)


def predict_dangling(shape: DanglingShape, prices: Sequence[PriceTable], model: CostModel) -> CostEstimate:
    """Predict one dangling-delete removal.

    Whether a delete file still applies is decided from manifest entries (sequence numbers,
    partitions, referenced data files), so no data file is read. A position delete file
    whose manifest entry does not name its data file is read once to find the files it
    points at. Terms: ``manifest_list_gets``, ``manifest_gets`` and ``delete_file_gets``
    (Class B); ``manifest_puts`` and ``manifest_list_puts`` (Class A) for the rewritten
    delete manifests and the new manifest list (0 when nothing is rewritten).
    """
    commits = 1 if shape.manifests_written > 0 else 0
    terms: dict[str, float] = {
        "manifest_list_gets": shape.manifest_lists_read,
        "manifest_gets": shape.manifests_read,
        "delete_file_gets": shape.delete_files_read,
        "manifest_puts": shape.manifests_written,
        "manifest_list_puts": commits,
    }
    gets = shape.manifest_lists_read + shape.manifests_read + shape.delete_files_read
    puts = shape.manifests_written + commits
    counts = {StoreOp.GET: gets, StoreOp.PUT: puts}
    return _estimate(counts, gets * model.metadata_object_bytes, puts * model.metadata_object_bytes, terms, prices)


def _minimum_counts(shape: Shape, model: CostModel) -> dict[StoreOp, int]:
    """Fewest requests that can do the work of ``shape`` with whole-object reads and writes."""
    if isinstance(shape, CompactionShape):
        touched = shape.input_files + shape.delete_files
        if touched == 0:
            return {}
        writes = 2 if shape.output_files > 0 or shape.manifests_written > 0 else 0
        return {StoreOp.GET: touched + 2, StoreOp.PUT: shape.output_files + writes}
    if isinstance(shape, ExpireShape):
        return {
            StoreOp.GET: shape.manifest_lists_read + shape.manifests_read,
            StoreOp.DELETE: shape.files_deleted,
        }
    if isinstance(shape, OrphanShape):
        return {
            StoreOp.LIST: list_requests(shape.objects_listed, model),
            StoreOp.GET: shape.manifest_lists_read + shape.manifests_read,
            StoreOp.DELETE: shape.files_deleted,
        }
    writes = 2 if shape.manifests_written > 0 else 0
    return {StoreOp.GET: shape.manifest_lists_read + shape.manifests_read, StoreOp.PUT: writes}


def minimum_requests(shape: Shape, prices: PriceTable, model: CostModel) -> Requests:
    """The computed minimum for an operation, as a lower bound to compare engines against.

    Compaction: one GET per input data file and per delete file, one GET for the manifest
    list and one for a manifest; one PUT per output file, one manifest and one manifest
    list. Expiry and orphan cleanup: the metadata reads and list pages of the shape, which
    are already minimal, plus one delete per file. Dangling-delete removal: the metadata
    reads, one manifest PUT and one manifest-list PUT. Byte totals are not part of the
    minimum and are reported as zero.
    """
    by_class = {"a": 0, "b": 0, "free": 0}
    for op, count in _minimum_counts(shape, model).items():
        by_class[prices.classify(op)] += count
    return Requests(class_a=by_class["a"], class_b=by_class["b"], free_ops=by_class["free"])


def payback_reads(shape: CompactionShape, price_table: PriceTable, model: CostModel) -> float | None:
    """Full reads of the affected files after which the rewrite has paid for itself.

    One full read before the rewrite costs the GETs for the input data files and their
    delete files; after it, the GETs for the output files. The difference, priced as Class
    B requests, is the saving per read. The rewrite's request cost divided by that saving
    is the answer. ``None`` when a read is no cheaper afterwards. Storage cost and
    query time are not part of this figure.
    """
    before = read_requests(shape.input_files, shape.input_bytes, model) + read_requests(
        shape.delete_files, shape.delete_bytes, model
    )
    after = read_requests(shape.output_files, shape.output_bytes, model)
    saved = before - after
    if saved <= 0:
        return None
    rewrite = _compaction_estimate(shape, [price_table], model)
    saving_per_read = price_table.dollars(0, saved)
    if saving_per_read <= 0:
        return None
    return rewrite.dollars[price_table.id] / saving_per_read


_ERROR_FIELDS = ("class_a", "class_b", "free_ops", "bytes_read", "bytes_written")


def prediction_error(predicted: CostEstimate | Requests, measured: Requests) -> dict[str, float | None]:
    """Signed percent error per field: ``100 * (predicted - measured) / measured``.

    Positive means the model predicted more than was measured. When the measured value is
    zero the error is 0.0 if the prediction is also zero and ``None`` (undefined) otherwise.
    """
    errors: dict[str, float | None] = {}
    for name in _ERROR_FIELDS:
        want = float(getattr(measured, name))
        got = float(getattr(predicted, name))
        if want == 0:
            errors[name] = 0.0 if got == 0 else None
        else:
            errors[name] = 100.0 * (got - want) / want
    return errors
