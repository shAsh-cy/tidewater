# 0075: Safety limits belong to the invocation, not to the plan file

Status: accepted

## Context

Three settings bound what orphan cleanup may delete: the grace window (`grace_ms`), the
largest fraction of a listing that may be deleted (`max_delete_fraction`), and the 24 hour
floor under the grace window. The security review (M4) found each of them to be an ordinary
option:

- the floor was an option itself (`min_grace_ms`), so `grace_ms=0, min_grace_ms=0` was
  accepted without the switch that is meant to guard a short grace;
- that switch (`unsafe_short_grace`, "tests only") could be set with `--set`;
- `apply` ran with the config recorded in the plan file. The plan hash is unkeyed, so a
  plan edited to carry `max_delete_fraction=1.0` or a zero grace, with the hash computed
  again, was applied as written. Nothing at apply time showed that the limits were weaker.

## Decision

- The floor is the constant `engine.config.MIN_GRACE_MS`. `min_grace_ms` is no longer an
  option; passing it is an unknown-option usage error.
- `unsafe_short_grace` stays a field of `EngineConfig` for code (tests, the harness). The
  command line refuses it in `--set` (`cli.common.NOT_SETTABLE`).
- `apply` takes the safety limits (`grace_ms`, `max_delete_fraction`,
  `unsafe_short_grace`), `allow_delete` and the plan age limit from its own invocation
  (`ctx.config` and its arguments), and only the work settings from the plan
  (`EngineConfig.for_plan`). `tidewater apply` gains `--set` for exactly `grace_ms`,
  `max_delete_fraction` and `plan_max_age_ms`, and prints the limits it runs with.
- A plan whose recorded limits are weaker than those of the invocation
  (`engine.config.weaker_limits`) is refused with the differences named, unless
  `accept_weaker_plan_limits` (`--accept-weaker-plan-limits`) is given. With the flag the
  plan runs, still under the invocation's limits.

## Rejected alternatives

- Sign the plan file. A key would have to live somewhere the planner and the applier both
  reach and an editor of the plan does not; the project has no such place, and the plan
  would still be the wrong owner of a safety limit.
- Silently replace the plan's limits with the invocation's. The run would be safe, and an
  operator who planned with a wider limit on purpose would get an abort that the plan
  preview did not show. Refusing with the reason is clearer; the flag is there for the
  operator who wants the narrower limits.
- Let the flag switch to the plan's limits. Then the flag would be the plan-file weakness
  again with one more word on the command line. To run with wider limits the operator
  passes them to `apply`.
- Fix `max_delete_fraction` as a constant too. Small tables legitimately need more than 20
  percent (one orphan next to three files), and the harness sets 1.0 through request
  options for that reason.

## Consequences

- A plan made with `--set max_delete_fraction=...` or a longer or shorter grace needs the
  same `--set` on `apply`, or the flag. Plan files written before this change still apply:
  their `min_grace_ms` entry is ignored.
- Programmatic callers of `engine.apply.apply` pass the limits in the context's config.
  The harness does not call `apply`.
- `EngineConfig.to_dict()` has no `min_grace_ms` key any more, so the config recorded in
  new plan files and their hashes differ from old ones.
- A caller that passes request options to the engine (the harness) can still set
  `max_delete_fraction=1.0` and `unsafe_short_grace`. Those are code paths, not files or
  command lines; the threat model says so.
- Tests: `tests/engine/test_apply.py` (section "safety limits belong to the apply
  invocation"), `tests/cli/test_commands.py`, `tests/engine/test_units.py`.
