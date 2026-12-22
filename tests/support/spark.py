"""One Spark process for the tests of a module, or a skip that says why there is none."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from tidewater.adapters.spark import SparkInstallation, SparkProcess
from tidewater.core.errors import EnvironmentProblemError


def running_spark(sandbox: Path) -> Iterator[SparkProcess]:
    """The body of a fixture. The process runs when the fixture is ready and ends with it."""
    try:
        process = SparkProcess(SparkInstallation.find(), sandbox)
        process.warm_up()
    except EnvironmentProblemError as err:
        pytest.skip(str(err))
    yield process
    process.close()
