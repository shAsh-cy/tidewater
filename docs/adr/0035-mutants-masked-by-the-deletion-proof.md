# 0035: Mutants the deletion proof masks, and how the search is directed

Status: accepted, decisions 1 and 2 amended by 0130

## Context

The mutant runner (`harness/mutants.py`) applies one source patch per mutant to a copy of
the package and runs seeded searches against the reference engine. Three of the sixteen
planned mistakes delete a file the table still needs:

- B05: expiry deletes a file that a retained snapshot still references.
- B06: orphan cleanup computes the reachable set before it lists storage.
- B12: files of a rewrite are deleted after an ambiguous commit that landed.

With any one of these patches applied, no search violated an invariant. Reading the
timelines shows why: the engine passes every delete through `engine/proof.py`, which reads
the table metadata again at delete time and rejects any path that is reachable. The mutated
planner asks for the wrong delete, the proof refuses it, and the run ends as `safety-abort`
(B05, B06) or keeps the files (B12). Nothing wrong reaches storage, so there is nothing for
the harness to see. The mistake is real; the product has a second check that covers it.

A separate question came up with the plain seeded scheduler: mistakes that need four
particular operations in a row (a writer commit inside a compaction, a commit between an
orphan listing and its reachability check) were found too rarely for twenty searches.

## Decision

1. B05, B06 and B12 stay in the catalog as single-site patches and are published with the
   count the searches measured and a `decision` text that points here. They are not counted
   as detected.
2. To show that the harness itself would see these mistakes, three further entries apply
   the same patch together with `P01-proof-ignores-reachability.patch`, which makes the
   proof's reachability condition always pass: `B05+P01`, `B06+P01`, `B12+P01`. They are
   published in the same document under those ids.
3. Searches are directed (`harness/directed.py`): the unit of random choice is a motif, a
   short pattern with random parameters (a writer racing a compaction, a fault at the
   commit, cleanup inside and outside the grace window, a ref followed by expiry, a staged
   write committed right after a cleanup's first phase). Motifs are built from the same
   operations the curated scenarios use and know nothing about the engine or the mutant.
4. Two operations were added for the motifs: a conflict fault whose interloper deletes rows
   (a retried commit must validate again), and a clock advance that is allowed to outlive
   the half-grace guard (a writer slower than the grace window).
5. The control (the same searches against an unpatched copy) must be clean; a control
   violation makes the run exit with the invariant-violation code.
6. Each search runs in a subprocess with the patched copy first on `PYTHONPATH` and reports
   the package file it imported. A search that imported anything else is an error.

## Rejected alternatives

- Counting `safety-abort` as a detection: the abort is the engine protecting itself, not an
  invariant of the harness. An engine without that check would have deleted the file, and
  the compound entries measure exactly that case.
- Dropping the three mutants: the table would then claim less than was tried.
- Patching the proof instead of the planner for B05, B06 and B12: that is a different
  mistake (B03 already covers the proof's age condition).
- A scenario per mutant: it would encode each answer. Motifs are shared and weighted, and a
  mutant is found only if random composition reaches it.

## Consequences

- The published table has nineteen rows: sixteen planned mutants (B13 not applicable) and
  three compound ones. Readers must not sum them as nineteen independent mistakes.
- If the deletion proof is ever weakened, B05, B06 and B12 are the mutants that will start
  to be detected, and the compound entries show what the detection looks like.
- Detection rates depend on the motif weights and the step budget; both are recorded with
  the results (`evidence/mutants.json`).

## Update after the test-quality review

docs/reviews/tests.md (H2, M3, M4, L4) and the later fix pass changed the following.

- The harness does not test the proof's reachability check on its own. `P01` is published
  as a row of its own with a decision text: with only the proof weakened, the planners
  still ask for correct deletes, so nothing wrong happens and no search can see it. The
  check is covered by the unit tests of `engine/proof.py`, not by the harness.
- The earlier statement about B12 was too strong. "The proof keeps the files" holds only
  while an ambiguous commit has landed by the time the proof reads the table. With a
  commit that lands later (`ambiguous-late`, ADR 0038) the proof sees the files as
  unreachable; what protects them then is the rule that nothing is deleted after an
  ambiguous commit, which is the rule B12 removes. Whether the searches reach that case is
  shown by the measured count of the B12 row. The searches do reach it, so B12 carries no
  decision text and the gate requires it to be detected like any other mutant.
- A search counts as a detection only when one of the mutant's expected invariants fired at
  a maintenance step. Any other violation is published in the column "Other" with the
  invariants that fired; the per-search list is in `evidence/mutants.json` (`results`).
- `tidewater mutants` exits 1 when a mutant without a decision text was detected in fewer
  searches than its required minimum (1), and 10 on a control violation. `--quick` runs
  four reliably detected mutants on pinned seeds (`mutants.QUICK_SEEDS`).
- Six mutants remove the fixes of the earlier reviews (B17 to B22). B21 is masked by the
  local store, which refuses a location the filesystem would rewrite; `B21+S01` applies it
  together with a store that follows such paths, and `S01` alone is published to show that
  the detections need both. B22 has a decision text: an expiry that does too little
  violates no invariant.
- The table therefore has more rows than mistakes; the rows `B05+P01`, `B06+P01`,
  `B12+P01`, `B21+S01`, `S01` and `P01` are not independent mistakes.
- The control publishes how often each maintenance operation had work in its searches.

## Update: B05, B06, B22 and P01 are observable

ADR 0130 replaces parts of this record.

- "Nothing wrong reaches storage, so there is nothing for the harness to see" was too
  strong for B05 and B06. Storage does not change, but the outcome names files for removal
  that the table references. I8 now judges that. The abort itself is still no detection.
- "With only the proof weakened, nothing wrong happens" was wrong. A commit that lands after
  the reachability check and before the deletes is caught by the proof alone. `staged_race`
  now places commits there, and `P01` loses live files.
- An expiry that does too little violates I9 when the request said what had to go (B22).
- These four entries have no decision text any more: the gate requires a detection. The
  detections of `B05+P01` and `B06+P01` can no longer be credited to the B patch alone,
  because `P01` is detected by itself.
- I8 is an expected invariant of every row whose planner names files in use: B04, B05, B06
  and the compounds `B05+P01` and `B06+P01`. A search in which it fires alone is a detection.
- B21 and S01 stay undetected; ADR 0130 has the argument.
