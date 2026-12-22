# 0137: The beginner guide is the source of its own test

Status: accepted

## Context

`docs/BEGINNERS.md` is for readers who cannot tell a stale command from a mistake of their own. The
guide has commands, their output and five changes to the code. All three go stale with the code.

## Decision

- `tools/guide_test.py` reads the blocks out of the guide and runs them in a clone of the last commit.
  There is no second list of commands. Blocks in `sh` are run, blocks in `diff` are applied with
  `git apply`, and a block in `text` is the output of the command before it.
- A block is left out only when the paragraph above it starts with `Not tested:` or `Not run by the
  test:` and gives a reason. The reader sees the same sentence. A block in any other language fails, and
  so does a fence or indented code that the test does not read as a block.
- A command that goes on until it is stopped stands under a paragraph that starts with `Runs until you
  press Ctrl and C`. The test waits for the output the guide shows, sends that signal, and fails when
  the command ended before it, does not end after it, or ends with a failure of its own.
- An output is compared line by line. `...` marks what was left out. A number stands for any number,
  because counts change with the scenarios, but zero is only equal to zero: "0 runs violated an
  invariant" must not fit "1 runs". Exit codes and `N of M` are compared exactly. Another result that
  must be exact is checked by the command itself.
- A change needs an edit, a proof and an undo with `git diff --exit-code` and a clean `git status`, which
  also sees new and staged files. The reader makes the changes in a second clone, and so does the test.
- A fast test checks that the edits still apply at the lines they name, so a commit that moves the code
  under them fails `check-fast` and not only `make guide-test`.
- `--record` writes the times of a passing run into the guide. No time is written by hand.

## Rejected alternatives

- Marks in HTML comments or after the language of a fence: the reader would not see why a command was
  not run.
- Patches and expected outputs in files of their own: the text and the test could differ.

## Consequences

- The test needs the package caches or the network, because it runs `make setup` in two clones.
- What is not committed is not tested.
- A changed word in the output of a command fails the test until the guide shows the new one.
