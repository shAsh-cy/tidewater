from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.support.env import Env


@pytest.fixture
def env(tmp_path: Path) -> Iterator[Env]:
    env = Env(tmp_path / "env")
    yield env
    env.raw_catalog.close()
