# 0101: A reader is told the size it already knows

Status: accepted

## Context

`store.fileio.RangeReader` opened an object by fetching its first 1 MiB. Parquet is read
from the end, so for any data file above 1 MiB the reader then sent a HEAD to learn the
size and a second GET for the footer, and a third for the column data. The latency audit
(M1) counted, per input file of a compaction: 1 GET and 0 HEAD for files of 63 KB and
801 KB, 3 GETs and 1 HEAD for files of 3.4 MB and 10.9 MB (`b_misc.py` in the audit's
scratch directory, a counting store around the local store).

The size of every data and delete file is in its manifest entry, which the engine has
read before it opens the file. Separately, `StoreOutputFile.__len__` sent a HEAD after
every manifest the engine wrote, to learn a length the writer had just produced (latency
L1: 2 HEADs per commit).

## Decision

- `open_input(store, path, size=...)` and `RangeReader(..., size=...)` take the size the
  caller believes the object has. `scan.read_data_file` and `delete_index.read_delete_parquet`
  pass `FileRef.size_bytes`.
- The size decides only what is fetched first. Up to the read-ahead the whole object is
  fetched in one GET. Above it the tail is fetched first, where the footer is.
- The default read-ahead, `DEFAULT_READ_AHEAD_BYTES`, goes from 1 MiB to 32 MiB, the value
  the cost model has always assumed. A reader that is given no size still starts with at
  most 1 MiB (`FIRST_FETCH_BYTES`), so opening a large object blindly stays cheap.
- A size from metadata is never used as the size. Each first fetch asks for one byte more
  than the declared size allows. An object of exactly that size answers with fewer bytes
  than were asked for, and that answer is how the reader learns where the object ends. If
  the declared size is wrong in either direction the answer does not show an end, and the
  reader learns the size with a HEAD, as before.
- The cost model's `read_ahead_bytes` defaults to the same constant, so the predicted
  GETs per file follow the reader.
- `StoreOutputFile` remembers the byte count its own stream stored and answers `len()`
  from it. A file it did not write still costs a HEAD.

Measured after the change with the same script: 1 GET and 0 HEAD per input file at all
four sizes, and no HEAD in the commit phase.

## Rejected alternatives

- Trust the declared size and skip the extra byte. A manifest entry with a wrong size
  (a writer bug, a truncated upload) would make the reader place the footer wrongly and
  fail, or read a prefix of a longer object as if it were the file. The extra byte costs
  nothing and keeps the store as the only authority on what an object contains.
- Always fetch the tail first, also without a size. It needs a suffix range request, which
  the `ObjectStore` protocol does not have, and adding it means every store and every
  test double changes for a case (no size known) that the engine no longer has.
- A smaller read-ahead with more requests. Compaction inputs are small files by
  definition and every byte of them is read anyway. One request per file is the minimum.

## Consequences

- One GET per input file up to 32 MiB. The reader's window is now up to 32 MiB per open
  file where it was 1 MiB, and compaction has one input file open at a time. The memory
  benchmark has to be measured again when the evidence is regenerated.
- A reader over a file larger than the read-ahead makes more than one GET, tail first.
- A caller that opens a file without a size still pays the first 1 MiB fetch and, for a
  larger file, the HEAD. Its later fetches are 32 MiB windows where they were 1 MiB.
