# 0069: Request totals are those of maintenance, and a detail opens on the step that explains it

Status: accepted

## Context

UI review round 7 (docs/reviews/ui-round-7.md) found three places where a reader could not tell
what the page meant.

At frame 16 of 19 of the published time-lapse the totals read 30 data files, 16 manifests and
"0 requests" in Class A and in Class B. The scenario documents meter the requests of the
maintenance engine only; the writers are not metered. The sample scenarios counted writer requests
in the same fields, so the same labels held two meanings.

The six rows left undetected by decision are the whole gap between 21 and 27 in the headline of
the injected-bug table. After round 6 folded the decisions, no reason was on screen for them.

The detail of the not-exercised cell zamboni on merge-pressure has 48 steps and opened on step 1.
The steps that show why the subject did not occur are 23 and 43, the two dangling-delete runs that
ended with nothing to do.

## Decision

The request tiles sit under their own heading, "Maintenance requests so far", with a note that the
requests of the writers are not in these documents. Before the first maintenance frame a count of
zero reads "none yet". A count that is not zero is always shown, whatever came before it. The
sample generator no longer adds requests for writer steps, and a unit test checks that the
published scenario and every sample scenario hold zero requests before their first maintenance
frame.

A row with a decision shows its first sentence in the row, after "Why:", and the whole text
behind a "Full decision" disclosure when there is more. A row with no decision says so in a plain
line. The evidence strip adds "6 undetected by decision" under the count on wide screens, counted
from the table itself.

A playback opens on the first step that explains the result of its cell, unless the reader has
picked a step. For a violation that is the violating step. For a cell that was not exercised, the
facts in `missing` have the form "operation:fact"; the explaining steps are the maintenance steps
of that operation that ended a run (a step that only started or paused a run is left out). When no
fact names an operation of the playback, it is the last maintenance step that ended a run. Those
steps carry the pill "explains the status" in the step list. A pass has nothing to explain and
opens on step 1.

On a narrow screen the clock steps are left out of the step list and one row gives their number
and total; the lanes still draw each of them. On a wide screen the list is complete.

## Rejected alternatives

- Count writer requests. The page cannot: the documents do not hold them.
- Show "not metered" on writer frames and a number afterwards. The number after the first
  maintenance run is still maintenance only, so the label has to say so in every frame.
- Keep the decision fully open, as before round 6. Seven paragraphs filled the first screen.
- Tag every step of the named operation, including the ones that start a run. In the published
  cell that tags four rows where two carry the answer.
- Fold consecutive clock steps only. In the published playbacks a clock step never follows
  another, so nothing would fold.

## Consequences

A report whose totals did count writer requests would show them under the maintenance heading; the
schema says only "cumulative requests so far", so the meaning should be stated there. The rule for
explaining steps reads the text of `missing`; a fact that names no operation falls back to the
last maintenance step, which is a guess the pill makes visible. The strip clause is hidden on
narrow screens, where the one-line rows have no room for it.
