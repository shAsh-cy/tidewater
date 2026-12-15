from pathlib import Path

import pytest

from tests.support.env import Env


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path / "env")
