import gzip

import pytest

from tidewater.core.canonical import canonical_json, gzip_reproducible
from tidewater.core.outcome import Outcome, OutcomeKind
from tidewater.core.protocols import drive
from tidewater.core.types import OpKind, Phase


def test_canonical_json_sorts_keys_and_keeps_text_as_it_is() -> None:
    assert canonical_json({"b": [1, 2], "a": {"d": None, "c": "é"}}) == '{"a":{"c":"é","d":null},"b":[1,2]}'


def test_reproducible_gzip_carries_no_time_and_decodes_to_the_text() -> None:
    text = "one\ntwo é\n"
    packed = gzip_reproducible(text)
    assert packed == gzip_reproducible(text)
    assert packed[4:8] == b"\x00\x00\x00\x00"
    assert gzip.decompress(packed).decode() == text


class _Run:
    """A run of three phases that refuses its outcome before the last one has run."""

    def __init__(self) -> None:
        self.left = [Phase.PLAN, Phase.COMMIT, Phase.CLEANUP]
        self.ran: list[Phase] = []

    def step(self) -> Phase | None:
        if not self.left:
            return None
        self.ran.append(self.left.pop(0))
        return self.ran[-1]

    def outcome(self) -> Outcome:
        if self.left:
            raise AssertionError("the outcome was asked for before the run finished")
        return Outcome(OpKind.COMPACT, OutcomeKind.COMMITTED)


def test_drive_steps_a_run_to_its_end_and_then_asks_for_the_outcome() -> None:
    run = _Run()
    with pytest.raises(AssertionError):
        run.outcome()
    assert drive(run).kind is OutcomeKind.COMMITTED
    assert run.ran == [Phase.PLAN, Phase.COMMIT, Phase.CLEANUP]
