"""Every knob of the engine, with its default, in one frozen value."""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from tidewater.core.errors import UsageError
from tidewater.iceberg.committer import RetryPolicy

MIB = 1024 * 1024
HOUR_MS = 3_600_000
DAY_MS = 24 * HOUR_MS
MIN_GRACE_MS = DAY_MS
"""The shortest orphan grace window. A constant: no option, plan file or flag changes it."""
SAFETY_LIMIT_KEYS = ("grace_ms", "max_delete_fraction", "unsafe_short_grace")
"""Options that bound what may be deleted. ``apply`` takes them from its caller, never from a plan."""
EXPIRY_CUTOFF_KEYS = ("older_than_age_ms", "older_than_timestamp_ms", "older_than_ms")
_NOT_FROM_A_PLAN = (*SAFETY_LIMIT_KEYS, "allow_delete", "plan_max_age_ms", "min_grace_ms")


@dataclass(frozen=True, slots=True)
class EngineConfig:
    """Engine settings. Durations are in milliseconds, sizes in bytes.

    The expiry cutoff is one of ``older_than_age_ms`` (an age: snapshots committed more than
    that long before the clock's now are candidates) and ``older_than_timestamp_ms`` (an
    absolute time: snapshots committed before it are candidates). ``older_than_ms`` is the
    deprecated name of the age. At most one of the three may be set. None of them means the
    table property ``history.expire.max-snapshot-age-ms`` or, without it, five days.
    ``max_group_bytes`` is the input size of one rewrite group (one commit); None means the
    target file size.
    ``grace_ms`` may not be under ``MIN_GRACE_MS`` unless ``unsafe_short_grace`` is set, which
    only code can do (tests and the harness); the command line refuses it.
    """

    target_file_size_bytes: int = 128 * MIB
    small_file_fraction: float = 0.75
    min_input_files: int = 2
    delete_ratio_threshold: float = 0.1
    max_group_bytes: int | None = None
    older_than_ms: int | None = None
    older_than_age_ms: int | None = None
    older_than_timestamp_ms: int | None = None
    retain_last: int = 1
    grace_ms: int = 3 * DAY_MS
    unsafe_short_grace: bool = False
    max_delete_fraction: float = 0.2
    plan_max_age_ms: int = DAY_MS
    retry_max_retries: int = 4
    retry_min_wait_ms: int = 100
    retry_max_wait_ms: int = 10_000
    retry_total_timeout_ms: int = 60_000
    allow_delete: bool = False
    row_batch_size: int = 65_536

    def __post_init__(self) -> None:
        for problem in _problems(self):
            raise UsageError(problem)

    @property
    def group_capacity_bytes(self) -> int:
        return self.max_group_bytes if self.max_group_bytes is not None else self.target_file_size_bytes

    def snapshot_age_ms(self, now_ms: int) -> int | None:
        """The expiry cutoff as an age at ``now_ms``, or None when no option gives one."""
        if self.older_than_timestamp_ms is not None:
            return now_ms - self.older_than_timestamp_ms
        return self.older_than_age_ms if self.older_than_age_ms is not None else self.older_than_ms

    def retry_policy(self) -> RetryPolicy:
        return RetryPolicy(
            max_retries=self.retry_max_retries,
            min_wait_ms=self.retry_min_wait_ms,
            max_wait_ms=self.retry_max_wait_ms,
            total_timeout_ms=self.retry_total_timeout_ms,
        )

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)

    @staticmethod
    def from_options(options: Mapping[str, Any], base: EngineConfig | None = None) -> EngineConfig:
        """``base`` (or the defaults) with ``options`` on top. Unknown keys and wrong types are refused."""
        start = base if base is not None else EngineConfig()
        known = {field.name: field for field in dataclasses.fields(EngineConfig)}
        unknown = sorted(set(options) - set(known))
        if unknown:
            raise UsageError(f"unknown engine option(s): {', '.join(unknown)}")
        for name, value in options.items():
            if not _type_ok(known[name].default, value):
                raise UsageError(f"engine option {name} has the wrong type: {value!r}")
        return dataclasses.replace(start, **dict(options))

    def safety_limits(self) -> dict[str, Any]:
        return {name: getattr(self, name) for name in SAFETY_LIMIT_KEYS}

    def for_plan(self, recorded: Mapping[str, Any], *, allow_delete: bool) -> EngineConfig:
        """The config a plan is applied with: its work settings, this config's safety limits.

        What bounds deletion (``SAFETY_LIMIT_KEYS``, ``allow_delete``, the plan age) never
        comes from the plan file, which anybody who can edit a file can change.
        """
        work = {name: value for name, value in recorded.items() if name not in _NOT_FROM_A_PLAN}
        return EngineConfig.from_options({**work, **self.safety_limits(), "allow_delete": allow_delete})


def weaker_limits(recorded: Mapping[str, Any], own: EngineConfig) -> list[str]:
    """How the safety limits recorded in a plan are weaker than ``own``, one text per limit.

    A value of the wrong type counts as weaker: a plan file is untrusted input.
    """
    found: list[str] = []
    grace = recorded.get("grace_ms", own.grace_ms)
    if not _is_number(grace) or grace < own.grace_ms:
        found.append(f"grace_ms {grace!r} is under {own.grace_ms}")
    fraction = recorded.get("max_delete_fraction", own.max_delete_fraction)
    if not _is_number(fraction) or fraction > own.max_delete_fraction:
        found.append(f"max_delete_fraction {fraction!r} is over {own.max_delete_fraction}")
    if recorded.get("unsafe_short_grace", False) is not False and not own.unsafe_short_grace:
        found.append("unsafe_short_grace is set")
    return found


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _type_ok(default: object, value: object) -> bool:
    """The option value has the type of the field, judged by the field's default."""
    if isinstance(default, bool):
        return isinstance(value, bool)
    if isinstance(value, bool):
        return False
    if default is None:
        return value is None or isinstance(value, int)
    if isinstance(default, int):
        return isinstance(value, int)
    return isinstance(value, int | float)


def _problems(config: EngineConfig) -> list[str]:
    problems: list[str] = []
    positive = ("target_file_size_bytes", "min_input_files", "retain_last", "row_batch_size", "plan_max_age_ms")
    problems.extend(f"{name} must be at least 1" for name in positive if getattr(config, name) < 1)
    fractions = ("small_file_fraction", "delete_ratio_threshold", "max_delete_fraction")
    problems.extend(f"{name} must be between 0 and 1" for name in fractions if not 0 <= getattr(config, name) <= 1)
    not_negative = ("grace_ms", "retry_max_retries", "retry_min_wait_ms", "retry_max_wait_ms")
    problems.extend(f"{name} must not be negative" for name in not_negative if getattr(config, name) < 0)
    if config.max_group_bytes is not None and config.max_group_bytes < 1:
        problems.append("max_group_bytes must be at least 1")
    given = [name for name in EXPIRY_CUTOFF_KEYS if getattr(config, name) is not None]
    problems.extend(f"{name} must not be negative" for name in given if getattr(config, name) < 0)
    if len(given) > 1:
        problems.append(f"the expiry cutoff is given more than once ({', '.join(given)}); give one")
    if grace_too_short(config.grace_ms, MIN_GRACE_MS, unsafe_short_grace=config.unsafe_short_grace):
        problems.append(
            f"grace_ms {config.grace_ms} is below the minimum of {MIN_GRACE_MS}; "
            "a shorter grace window can delete files of writers that have not committed yet"
        )
    return problems


def grace_too_short(grace_ms: int, min_grace_ms: int, *, unsafe_short_grace: bool) -> bool:
    """A grace window under the minimum is refused unless the caller opted out (tests only)."""
    return grace_ms < min_grace_ms and not unsafe_short_grace
