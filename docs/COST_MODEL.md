# Cost model

The planner predicts the object-store requests and the dollars of every action before it
runs. The benchmarks then run the action and publish the prediction next to what the meter
counted. This page defines the terms; every number in a `generated` region is written by
`python -m bench` from `evidence/cost.json`.

The code is `src/tidewater/meter/cost.py` (the model), `src/tidewater/meter/prices.py` with
`price_tables.toml` (billing classes and prices) and `src/tidewater/engine/priced_cost.py`
(how the planner calls it).

## What is counted

Requests the maintenance engine itself sends to the object store, by billing class:

- Class A: PUT, COPY, multipart requests and LIST.
- Class B: GET and HEAD.
- Free: DELETE.

Requests issued by the catalog service are excluded everywhere. With a REST catalog the
service writes the new `metadata.json` and reads the previous one; those requests are on the
catalog's bill and are metered on a separate listener of the counting proxy.

## Terms

Shared rules:

- Reading `n` objects holding `b` bytes costs `n * requests_per_file_read` GET requests,
  plus extra ranged GETs when objects are larger on average than one read-ahead window.
- Writing one object costs `requests_per_file_write` PUT requests while it fits a single
  PUT; a larger object is one create, one request per part and one complete.
- A manifest or a manifest list is one GET to read and one PUT to write.
- Listing costs one request per page of results, and at least one.
- A delete is one request per object, and free under both price tables.

Compaction of one group: GETs for the input data files and the delete files applied to
them, one GET for the starting snapshot's manifest list and one per manifest read; PUTs for
the output files, for each manifest written and for the new manifest list.

Snapshot expiry with cleanup: one GET per manifest list and manifest read to prove which
files are no longer reachable; one free delete per removed object.

Orphan cleanup: the list pages over the table location, the GETs for the reachable set, one
free delete per orphan.

Dangling-delete removal: the GETs for the manifest list and manifests, and the PUTs for the
rewritten manifests and the new manifest list. No data or delete file is read.

Computed minimum: the fewest requests that can do the work with whole-object reads and
writes (`minimum_requests`). It is a lower bound to compare an engine against, not a
prediction.

Payback: the number of full reads of the affected files after which a rewrite has paid for
itself in request cost. One full read costs the GETs for the input data files and their
delete files before the rewrite and the GETs for the output files after it; the rewrite's
dollar cost divided by the dollars saved per read is the payback. For an operation with
several groups the figure is the total cost over the total saving per read. Storage cost
and query time are not part of it.

## Predicted against measured

Model tier: one fragmented table with position deletes, a dangling delete file and a few
orphan objects goes through the four operations in the order the engine applies them. Each
operation is planned first (the prediction) and then applies that plan (the measurement).
Engine tier: the Tidewater compaction of the engine comparison, with requests counted by
the S3 proxy.

<!-- generated:cost-operations -->
| Id | Operation | Tier | Class A: predicted / measured / minimum | Class B: predicted / measured / minimum | Free: predicted / measured | Bytes written: predicted / measured | Measured over minimum | Payback (full reads) |
|---|---|---|---|---|---|---|---|---|
| `model.compact` | Compaction of every partition | model | 20 / 32 / 12 | 260 / 323 / 172 | 0 / 0 | 8,172,599 / 8,156,308 | 1.93x | 3.19 |
| `model.dangling` | Dangling-delete removal | model | 3 / 2 / 2 | 12 / 14 / 11 | 0 / 0 | 24,576 / 6,838 | 1.23x | n/a |
| `model.expire` | Snapshot expiry with file cleanup | model | 0 / 0 / 0 | 27 / 318 / 76 | 0 / 238 | 0 / 0 | 4.18x | n/a |
| `model.orphans` | Orphan cleanup | model | 1 / 1 / 1 | 7 / 11 / 6 | 5 / 5 | 0 / 0 | 1.71x | n/a |
| `engine.compact` | Compaction of every partition through the counting S3 proxy | engine | 20 / 20 / 12 | 408 / 467 / 400 | 0 / 0 | 4,815,183 / 4,902,967 | 1.18x | 1.70 |
<!-- /generated:cost-operations -->

"Measured over minimum" compares Class A plus Class B requests. Byte predictions for
metadata use an assumed size per manifest, so they differ from measured bytes by design.

Where the requests above the minimum go, from the meter's events by stage for the same
scenario:

- Compaction: the table has several partitions and each one is a group with its own
  commit. Every commit reads the manifest list and the manifests again to validate, and
  sends HEAD requests before its metadata PUTs. The minimum counts one manifest list and one
  manifest per group.
- Snapshot expiry: the engine sends one HEAD before every delete, and reads the manifests
  of the expired snapshots to prove what is unreachable. The minimum counts the manifest
  reads only. The planner's estimate does not include the HEAD requests, which is why its
  Class B prediction is far below the measurement.
- Orphan cleanup: one HEAD before every delete, as for expiry.

## Coefficients and prediction error

<!-- generated:cost-coefficients -->
| Coefficient | Value |
|---|---|
| Time to open one data file (ms) | 0.247 |
| Time to scan one MiB (ms) | 4.82 |
| R squared of the fit | 0.984 |
| Class B requests per data file read | 1 |
| Class A requests per file written | 1 |
| Average stored bytes per row | 30.9 |
| Median absolute prediction error, Class A (percent) | 0 |
| Median absolute prediction error, Class B (percent) | 19.5 |
| Median absolute prediction error, bytes written (percent) | 0.2 |

Note recorded with the fit: least squares over 15 layouts on local disk, DuckDB full-scan aggregate on one thread, median of 11 scans per layout; fixed term 9.194 ms per query is not part of the two coefficients; local disk understates object-store per-request latency
<!-- /generated:cost-coefficients -->

The prediction error is the median over the operations above of the absolute percent
difference between predicted and measured, per field. Operations where the measured value
is zero and the predicted value is not are left out of that field's median.

### Query-time coefficients

The query-time model is `fixed + files * per_file_open_ms + MiB * per_mb_scan_ms`. It is
calibrated by `python -m bench calibrate`: a grid of layouts holds the same kind of rows in
different numbers of parquet files and different total sizes on local disk; DuckDB scans
each layout on one thread with an aggregate that reads every column; the time of a layout
is the median of its scans; the coefficients come from ordinary least squares over the
grid. The fixed term and the number of layouts are in the note above. See
`docs/adr/0051-query-cost-calibration.md`.

Limits of these two coefficients:

- They were measured on local disk. Local disk has no per-request latency, so
  `per_file_open_ms` understates what an object store adds for every file: there, opening
  a file costs at least one network round trip, which is usually tens of milliseconds and
  dominates the figure measured here. Treat the published value as a lower bound and
  calibrate against the real store before using it for a decision.
- They describe work on one thread. A reader that scans files in parallel finishes sooner
  in wall time by roughly its effective parallelism.
- They are specific to this machine, this row shape and zstd parquet.

### Request coefficients

`requests_per_file_read` is measured in the engine tier: the GET and HEAD requests DuckDB
sent for data and delete files during one full scan of the unmaintained table, divided by
the number of live data and delete files. `requests_per_file_write` is the Class A
requests the Tidewater engine sent for data files divided by the data files it added. When
the engine suite has not run, both keep the model's defaults.

## Prices

<!-- generated:price-tables -->
| Price table | Class A per million (USD) | Class B per million (USD) | Storage per GB-month (USD) | Verified on | Verify before use | Source |
|---|---|---|---|---|---|---|
| Cloudflare R2 Standard | 4.50 | 0.36 | 0.015 | 2026-12-04 | no | https://developers.cloudflare.com/r2/pricing/ |
| Amazon S3 Standard (us-east-1) | 5 | 0.4 | 0.023 | unverified | yes | https://aws.amazon.com/s3/pricing/ |
<!-- /generated:price-tables -->

Dollar figures on the benchmark pages price fractions of a billing unit and apply no free
tier, so that small runs can be compared. A table marked "verify before use" has not been
checked against its source page.
