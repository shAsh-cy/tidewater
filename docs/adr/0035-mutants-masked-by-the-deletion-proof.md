# 0035: Mutants the deletion proof masks, and how the search is directed

Status: accepted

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
