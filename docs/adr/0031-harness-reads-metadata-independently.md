# 0031: The harness reads metadata and data with its own code

Status: accepted

## Context

The harness judges engines that are built on `tidewater.iceberg`. If the harness used the
same manifest reader, delete index and reachability walk to decide what a table contains,
one bug in that shared code would produce the same wrong answer on both sides and no
invariant would fire.

## Decision

The checking side of the harness does not call `tidewater.iceberg.metadata.load_view`,
`DeleteIndex`, `scan` or `reachability`:

- `harness/manifests.py` decodes manifest lists and manifests with fastavro directly from
  the object store. Manifests are immutable, so decoded files are cached by path.
- `harness/readers.py` has a reference reader that applies position deletes and equality
  deletes by the rules of the specification (partition scope and sequence number scope),
  written from the specification text and not from our delete index.
- I3 walks the metadata file, the metadata log, every snapshot's manifest list, manifests
  and live entries itself and compares against `store.head`.
- I7 recomputes summary counts and sequence number rules from the decoded entries.

The harness still uses `tidewater.iceberg` to create tables and to write (ADR 0030), and the
PyIceberg metadata model to parse `metadata.json`.

## Rejected alternatives

- Reuse `load_view` and `reachable`: less code, but the checker would share the engine's
  blind spots.
- Read manifests through PyIceberg's `ManifestFile` classes: `tidewater.iceberg` already
  does that through `compat`, so it is the same code path again.

## Consequences

About 400 lines of metadata reading exist twice in the repository, on purpose. A change to
the specification subset we support has to be made in both places; the reader panel will
show a disagreement if only one side is changed.

## Update: paths in the judge

`worldops.canonical`, which decides whether a delete hit a file outside the table location,
parses a location with `store.location.parse_location`, the same parser the production
code uses, so the scheme spellings are folded in one place. It then resolves `.` and `..`
segments, repeated slashes and a trailing slash itself. The production normalizer does not
resolve them and must not: there such a spelling is refused, or it names a different key.
The judge has to see through them to recognise a delete that reached a live file under
another spelling.


This makes the judge depend on one production function. It is syntax only, and no mutant
changes `store/location.py`; a mutant that did would need the judge to carry its own parser
again, because a judge must not share the mistake it is looking for.
