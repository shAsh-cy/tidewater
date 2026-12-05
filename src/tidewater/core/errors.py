"""Typed exception hierarchy. Every failure the engine reports maps to one class here."""

from __future__ import annotations


class TidewaterError(Exception):
    """Base class for every error raised by Tidewater code."""


class UsageError(TidewaterError):
    """The caller passed arguments that cannot be acted on."""


class CommitConflictError(TidewaterError):
    """The catalog definitely rejected a commit because the ref moved. Retryable."""


class RetriesExhaustedError(CommitConflictError):
    """Definite conflicts persisted past the retry budget."""


class ValidationConflictError(TidewaterError):
    """A concurrent commit invalidated the work (section 3.3 validation). Not retried."""

    def __init__(
        self, message: str, *, conflicting_snapshot_id: int | None = None, paths: tuple[str, ...] = ()
    ) -> None:
        super().__init__(message)
        self.conflicting_snapshot_id = conflicting_snapshot_id
        self.paths = paths


class AmbiguousCommitError(TidewaterError):
    """The commit request was sent but its outcome is unknown (timeout, reset, 5xx)."""


class RefusedError(TidewaterError):
    """The engine declines the operation by design (unsupported format, stale plan)."""


class SafetyAbortError(TidewaterError):
    """A safety check failed; no destructive action was taken."""


class PathSafetyError(SafetyAbortError):
    """A path is outside the table location or cannot be normalized safely."""


class EnvironmentProblemError(TidewaterError):
    """A required tool, service or private API probe is missing or broken."""


class StoreError(TidewaterError):
    """An object-store call failed."""


class TransientStoreError(StoreError):
    """An object-store call failed in a way that may succeed when repeated."""


class PermanentStoreError(StoreError):
    """An object-store call failed and repeating it will not help."""


class ObjectNotFoundError(PermanentStoreError):
    """The object does not exist."""


class ReaderUnsupportedError(TidewaterError):
    """A reader cannot read this table state (for example equality deletes)."""


class ReadFailedError(TidewaterError):
    """A reader tried to read a table state and failed (a missing file, a corrupt manifest).

    Unlike ``ReaderUnsupportedError`` this is a result about the table, not a limit of the
    reader: a check records it as a failed read.
    """


class UntrustedMetadataError(SafetyAbortError):
    """Metadata exceeded a size or count limit, or is malformed."""
