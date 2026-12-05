# 0078: One cost vocabulary

Status: accepted

## Context

Cost was described twice. `engine/cost.py` had its own `CompactionShape`, a generic
`MetadataShape` for the three metadata operations, its own `list_requests` and
`payback_reads`, and a `RequestCountPredictor` that was the default of every engine
context. `meter/cost.py` had a shape per operation, the documented model and the prices.
`PricedCostPredictor` copied fields from one to the other by hand.

The quality review (M1, M3) showed what the copy lost. The expiry planner filled the
generic shape with the number of expired snapshots under the name "manifests" and no
delete count; the adapter mapped fields that were always zero, so the plan predicted no
HEAD and no delete for an operation that mostly does those. Orphan cleanup counted
manifest lists as manifests and the adapter added one more. Dangling removal passed a
count of delete files it reads that the adapter dropped. Payback meant requests over
requests in one module and dollars over dollars in the other.

## Decision

- The meter's shapes are the only ones: `CompactionShape`, `ExpireShape`, `OrphanShape`,
  `DanglingShape`. `engine/cost.py` holds the `CostPredictor` protocol in terms of them and
  nothing else. `MetadataShape`, the engine's `CompactionShape`, its `list_requests`, its
  `payback_reads` and `RequestCountPredictor` are removed.
- Each operation builds its own shape from what it will really do:
  - Compaction: the manifest list, every manifest of the view, two manifests written. The
    model adds the manifest list of the commit.
  - Expiry: the planner walks the expired and the retained snapshots the way the cleanup
    does, and passes the number of manifest lists and manifests those two walks read and
    the number of files that become unreachable.
  - Orphan cleanup: listed objects, manifests and manifest lists of the reachable set as
    separate counts, and the number of candidates.
  - Dangling removal: manifest list, manifests, one manifest written, and the position
    delete files it must open because their manifest entry names no data file
    (`DanglingShape.delete_files_read`, new, with the term `delete_file_gets`).
- `predict_orphans` takes an `OrphanShape` like its siblings.
- The unpriced predictor is the priced one without price tables:
  `PricedCostPredictor(prices=())`, which `unpriced_predictor()` returns and
  `EngineContext` uses by default. Without a table the model classifies requests by the
  object-store convention (`meter.prices.DEFAULT_CLASSES`), `dollars` is empty and
  `payback_reads` is None, because payback has one definition, a ratio of dollars.
- `CostModel.list_page_size` defaults to `store.decorators.LIST_PAGE_SIZE`.

## Rejected alternatives

- Keeping the generic shape and fixing the adapter. The shape has no place for "manifest
  lists" or "to delete", which is how the wrong numbers got in.
- Estimating the expiry delete count from snapshot summaries. Summaries count files added
  and removed per snapshot, not files that no retained snapshot still references; the
  number would be a guess under a precise-looking name.
- Keeping a request-over-request payback for the unpriced case. Two definitions of one
  word is the finding.

## Consequences

- Planning an expiry now reads the manifests of the expired and the retained snapshots.
  `tidewater plan` for expiry costs about what the cleanup's reads cost. Running an expiry
  without a plan is unchanged.
- Plans made without price tables carry other term names than before
  (`data_file_gets` and so on, the ones docs/COST_MODEL.md describes) and no payback.
  `tidewater explain` says so instead of "a scan needs no fewer requests".
- Predictions change, mostly for expiry (HEADs and deletes are now predicted) and by one
  or two metadata requests elsewhere, where a manifest list was counted twice. The
  published `evidence/cost.json` was produced with the old numbers and must be
  regenerated; this change does not touch it. The paragraph of docs/COST_MODEL.md that
  says the planner's estimate does not include the HEAD requests is stale after that.
- `predict_expire(shape, [], model)` no longer raises; it returns the unpriced estimate.
- Tests: `tests/engine/test_expiry.py`
  (`test_the_plan_predicts_what_the_cleanup_reads_and_deletes` compares the prediction
  with the requests a run sends), `tests/engine/test_planner.py`,
  `tests/engine/test_priced_cost.py`, `tests/meter/test_cost.py`.
