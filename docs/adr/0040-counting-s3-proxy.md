# 0040: Counting S3 proxy built on the standard library

Status: accepted

## Context

Third-party engines run as black boxes. To compare what they cost, every object-store
request they make has to be counted outside the engine, and tests need a way to pause an
engine at a chosen point of its work. ADR 0003 fixes the local stack (versitygw in front of
a POSIX directory). Facts measured on this machine with that stack:

- Clients sign requests with SigV4 against the address they connect to. versitygw accepts a
  request forwarded with the original `Host` header unchanged, so a proxy does not need the
  credentials and never re-signs.
- PyIceberg (through pyarrow) uploads every object as a multipart upload with the
  `aws-chunked` framing: a 1125 byte parquet file arrived as an UploadPart of 1176 body
  bytes with `x-amz-decoded-content-length: 1125`. DuckDB uses plain PutObject.
- DuckDB cleans up after a failed commit with multi-object deletes (`POST ?delete`).
- Lakekeeper tells every client the storage endpoint the warehouse was created with.

## Decision

`tidewater.stack.forward` is a streaming HTTP/1.1 reverse proxy on `http.server` and
`http.client` only. `tidewater.stack.proxy.S3Proxy` puts the S3 knowledge on top of it.

- One listener port per client identity (`engine`, `writer`, `reader`, `catalog`). The
  port a request arrives on is the identity; nothing in the request is trusted for it.
- Requests are classified from method, path and query into a `StoreOp` and an S3 API name
  and recorded in the `Meter` under the scope `<client>` or `<client>:<operation>`.
- Bodies are streamed in 64 KiB chunks. Headers pass through unchanged, including `Host`.
- Bytes: `bytes_in` and `bytes_out` are body bytes on the wire; `payload_bytes` is the
  object data (`x-amz-decoded-content-length` when present). The meter gets payload bytes
  for writes and response bytes for reads.
- For a multi-object delete the first 4 MiB of the request body are kept so the keys can
  be listed in the record. The request still counts as one request.
- `hold(client, predicate)` parks the first matching request before it is forwarded until
  `release()` or a timeout. This is how a test stops a black-box engine between writing its
  files and committing.
- One upstream connection per client connection, kept alive. A request without a body is
  repeated once when a reused upstream connection turns out to be closed.
- The catalog proxy rewrites the advertised storage endpoint in catalog answers so that
  each client is sent to its own S3 listener (see ADR 0041).

## Rejected alternatives

- mitmproxy or another proxy package: a new dependency with its own event loop and TLS
  machinery for a job that needs plain HTTP on localhost.
- Counting inside the store layer: only sees Tidewater's own engine, not the black boxes.
- Parsing versitygw access logs: no hold gate, and attribution by client would need one
  set of credentials per client plus log parsing after the fact.
- Re-signing in the proxy: needs the secret in the proxy and breaks streaming signatures.
- Identity from the access key: every client would need its own account in the gateway.

## Consequences

- Counts are per request as S3 bills them; retries by a client are counted, as they would
  be billed.
- Per-request overhead, measured with boto3 GETs of a 5 KB object alternating between the
  gateway and the proxy on this machine while it was under load from other work
  (1 minute load average about 28): median 7.7 ms direct and 11.6 ms through the proxy in
  one run, 5.7 ms and 8.3 ms in another, so about 2.6 to 3.9 ms added per request. With an
  8 MB object: 89 ms direct, 106 ms proxied. `tools/engine_smoke.py` prints the figures
  with the load average on every run. Latency recorded by the meter includes this overhead
  and must not be read as store latency.
- Path-style addressing only. Virtual-hosted buckets would need Host parsing.
- The thread-per-connection server is fine for the tens of connections a scenario opens;
  it is not meant for load tests.
- Records are kept in memory; long scenarios should call `clear_records()` between steps
  or use the meter's export.
