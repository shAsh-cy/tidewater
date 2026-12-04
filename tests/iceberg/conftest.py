from pathlib import Path

import pytest

from tests.iceberg.support import Env


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path / "env")
