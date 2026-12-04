from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.engine.support import Env


@pytest.fixture
def env(tmp_path: Path) -> Iterator[Env]:
    env = Env(tmp_path / "env")
    yield env
    env.raw_catalog.close()
