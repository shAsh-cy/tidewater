"""What a DuckDB connection keeps of the tables it has read (docs/adr/0140)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.harness.engines import correct_engine
from tidewater.adapters.duck import DuckConnection, open_local_session
from tidewater.harness import readers
from tidewater.harness.soak import SoakConfig, run_soak

HELD = "SELECT coalesce(sum(memory_usage_bytes), 0) FROM duckdb_memory()"


def test_each_seed_of_a_soak_has_a_connection_of_its_own(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A connection grows with every manifest it reads. One for the whole soak took all memory."""
    held: list[int] = []
    unclosed: list[DuckConnection] = []

    class Session:
        def __init__(self) -> None:
            assert not unclosed, "the connection of the seed before is still open"
            self._inner = open_local_session()
            unclosed.append(self._inner)
            held.append(self._memory())

        def _memory(self) -> int:
            return int(self._inner.sql(HELD).fetchall()[0][0])

        def sql(self, query: str) -> Any:
            return self._inner.sql(query)

        def close(self) -> None:
            assert self._memory() > held[-1], "DuckDB keeps nothing any more, and a connection can be shared"
            self._inner.close()
            unclosed.remove(self._inner)

    monkeypatch.setattr(readers, "open_local_session", Session)
    config = SoakConfig(max_steps=10, steps_per_seed=4, workloads=("cdc",))
    result = run_soak([correct_engine], config, tmp_path / "work", tmp_path / "progress.jsonl")
    assert len(held) == len(result.records) > 1
    assert held == [0] * len(held)
    assert not unclosed
