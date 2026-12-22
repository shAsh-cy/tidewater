"""The terminal session on the landing page against the command it shows."""

from __future__ import annotations

import json

import pytest

from tests.tools.loading import load_tool

RECORD = load_tool("record_session")


@pytest.mark.model
def test_the_command_still_prints_what_the_landing_page_shows() -> None:
    session = json.loads(RECORD.SESSION.read_text(encoding="utf-8"))
    assert session["command"] == RECORD.COMMAND
    assert session["output"] == RECORD.run(session["command"])
