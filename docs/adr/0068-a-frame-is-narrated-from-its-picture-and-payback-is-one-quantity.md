# 0068: A time-lapse frame is narrated from its picture, and payback is one quantity

Status: accepted

## Context

UI review round 6 (docs/reviews/ui-round-6.md) found two places where the page stated two numbers
that did not agree, both on published evidence.

Frame 17 of 19 of `evidence/scenarios/tidewater-fragment-and-heal.json` is the compaction. Its
step carries `added_data_files` 1, `removed_data_files` 15 and `snapshot_seq` 18, while the frame
before it is snapshot 16 with 30 data files and this frame draws 2. The compaction committed once
per partition and the document keeps one frame for the run, with the counts of its last commit.
The page narrated the step ("added 1 data file and removed 15 data files (snapshot 18)") beside a
picture that went from 30 files to 2.

The payback headline read "2 full reads, which is 15 min at 100 reads per day". The model gives
1.04 reads. The count was rounded up to a whole read and the time was not, and at 100 reads per
day 15 minutes is one read, not two.

## Decision

A frame is narrated from what it draws. The data file counts of the sentence are the files of
this frame that the frame before did not draw, and the files of the frame before that this one
does not draw, matched by file id. When those equal the counts of the step and the frame spans
one snapshot, the sentence is the step's own. Otherwise the sentence carries the counts of the
picture and says how many commits the frame spans ("across 2 commits"), and the note names the
snapshots ("snapshots 17 and 18"). The span is the sequence numbers after the last frame that
committed a snapshot, up to this one. A frame whose step commits nothing says "no new snapshot".
The first frame and a step that did not succeed keep the step's sentence. A unit test reads the
published scenario and checks, for every frame, that added minus removed in the sentence equals
the change in the number of files drawn.

The payback is one quantity in two units. The headline states the exact read count to two
decimals and the time as that count times the interval between reads at the chosen rate. When the
break-even falls between two reads, the first whole read that covers the cost is named beside it:
"after 1.04 full reads (the 2nd read completes it), which is 15 min at 100 reads per day".
The comparison under the sliders uses the same exact count. A unit test checks the relation for
every setting of the panel, for the published coefficients and for the sample.

In the step list of a playback, consecutive steps in one lane that read the same and commit no
snapshot are one row with a count ("Steps 4-6 ... (3 identical steps)"). The lanes and the slider
keep one column and one position per step.

## Rejected alternatives

- One frame per snapshot. The document holds no table state between the two commits of the run,
  so the page would have to invent the intermediate picture.
- Keep the step's counts and add a note that the frame spans two commits. The sentence and the
  picture would still state different numbers.
- Round the time up to whole reads ("2 reads, 28 min 48 s"). It hides the break-even that the
  chart draws, and the chart label would then disagree with the headline.
- Group any consecutive steps that read alike. Two appends of one file each are two commits with
  two snapshots, and a reader may want to select either.

## Consequences

The time-lapse sentence can differ from the step's fields in the document; the fields are still
what the playback of the same run shows step by step. If the harness later writes one frame per
commit, or sums the counts over the run, the sentences stay the same and the rule becomes a
no-op. Delete file counts are still those of the step, because the picture draws data files only.
