"""The static guard: model-tier code takes time and randomness from what is injected."""

from __future__ import annotations

import importlib.util
import sys
import textwrap
from pathlib import Path
from types import ModuleType

import pytest

REPOSITORY = Path(__file__).resolve().parents[2]


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_determinism", REPOSITORY / "tools" / "check_determinism.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up while it is executed
    spec.loader.exec_module(module)
    return module


guard = load()


def names(source: str) -> list[str]:
    return [finding.name for finding in guard.findings_in(textwrap.dedent(source), "x.py")]


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("import time\nstamp = time.time()\n", ["time.time"]),
        ("import time as clock\nstamp = clock.monotonic()\n", ["time.monotonic"]),
        ("from time import time\nstamp = time()\n", ["time.time", "time.time"]),
        ("from time import time as now\n\ndef f():\n    return now()\n", ["time.time", "time.time"]),
        ("import datetime\nd = datetime.datetime.now()\n", ["datetime.datetime.now"]),
        ("import datetime as dt\nd = dt.datetime.utcnow()\n", ["datetime.datetime.utcnow"]),
        ("from datetime import datetime\nd = datetime.now()\n", ["datetime.datetime.now"]),
        ("from datetime import date as day\nd = day.today()\n", ["datetime.date.today"]),
        ("import uuid\nfactory = uuid.uuid4\n", ["uuid.uuid4"]),
        ("from uuid import uuid4\n", ["uuid.uuid4"]),
        ("import os\nsalt = os.urandom(8)\n", ["os.urandom"]),
        ("from os import urandom\n", ["os.urandom"]),
        ("import random\nx = random.random()\ny = random.choice([1])\n", ["random.random", "random.choice"]),
        ("from random import shuffle\n", ["random.shuffle"]),
        ("import random\nr = random.SystemRandom()\n", ["random.SystemRandom"]),
        ("import secrets\nt = secrets.token_hex(4)\n", ["secrets.token_hex"]),
        ("import time\nstamp = time.time_ns()\n", ["time.time_ns"]),
        ("import tempfile\nd = tempfile.mkdtemp()\n", ["tempfile.mkdtemp"]),
        ("from tempfile import TemporaryDirectory as Temp\n", ["tempfile.TemporaryDirectory"]),
        ("import tempfile as t\nd = t.gettempdir()\nf = t.mkstemp()\n", ["tempfile.gettempdir", "tempfile.mkstemp"]),
        ("import os\nname = f'x.{os.getpid()}'\n", ["os.getpid"]),
    ],
)
def test_a_banned_name_is_found_however_it_was_imported(source: str, expected: list[str]) -> None:
    assert sorted(names(source)) == sorted(expected)


@pytest.mark.parametrize(
    "source",
    [
        "import time\nstarted = time.perf_counter_ns()\ntime.sleep(0)\n",
        "import random\nrng = random.Random(7)\nx = rng.random()\n",
        "from datetime import datetime, UTC\nd = datetime.fromtimestamp(0, UTC)\n",
        "import uuid\nu = uuid.UUID('12345678123456781234567812345678')\n",
        "import os\np = os.path.join('a', 'b')\n",
        "class Clock:\n    def time(self):\n        return 0\n\nnow = Clock().time()\n",
        "def f(time):\n    return time.time()\n",
        "from . import time\nx = time.time()\n",
    ],
)
def test_what_is_seeded_or_measures_a_duration_is_not_reported(source: str) -> None:
    assert names(source) == []


def test_the_line_of_a_finding_is_reported() -> None:
    (finding,) = guard.findings_in("import uuid\n\n\nx = uuid.uuid4()\n", "src/a.py")
    assert str(finding) == "src/a.py:4: uuid.uuid4"


class TestAllowlist:
    FOUND = ("import time\nstamp = time.time()\n", "src/a.py")

    def problems(self, allowlist: str) -> list[str]:
        return list(guard.check(guard.findings_in(*self.FOUND), allowlist))

    def test_a_reference_that_is_not_listed_fails(self) -> None:
        assert self.problems("") == ["src/a.py:2: time.time: not from the injected Clock or IdSource"]

    def test_a_listed_reference_with_a_reason_passes(self) -> None:
        assert self.problems("# why\n\nsrc/a.py::time.time  # the real clock\n") == []

    def test_an_entry_without_a_reason_fails_and_does_not_allow(self) -> None:
        problems = self.problems("src/a.py::time.time\n")
        assert "allow-list line 1: src/a.py::time.time has no reason" in problems
        assert any("not from the injected" in problem for problem in problems)

    def test_an_entry_that_matches_nothing_fails(self) -> None:
        text = "src/a.py::time.time  # the real clock\nsrc/b.py::uuid.uuid4  # left over\n"
        assert self.problems(text) == ["allow-list entry src/b.py::uuid.uuid4 matches nothing; remove it"]

    def test_a_malformed_entry_fails(self) -> None:
        assert self.problems("time.time  # no path\n")[0].startswith("allow-list line 1: expected")


def test_the_repository_passes_and_the_guard_would_catch_a_new_call(tmp_path: Path) -> None:
    assert guard.main([str(REPOSITORY)]) == 0
    scanned = tmp_path / "src" / "tidewater" / "harness"
    scanned.mkdir(parents=True)
    (scanned / "leak.py").write_text("from datetime import datetime\n\nSTARTED = datetime.now()\n")
    engine_tier = tmp_path / "src" / "tidewater" / "store"
    engine_tier.mkdir(parents=True)
    (engine_tier / "s3.py").write_text("import time\n\nNOW = time.time()\n")
    (tmp_path / "src" / "tidewater" / "core").mkdir()
    assert guard.main([str(tmp_path)]) == 1
    (scanned / "leak.py").write_text("X = 1\n")
    assert guard.main([str(tmp_path)]) == 0
