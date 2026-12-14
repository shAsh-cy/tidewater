"""The process whose peak memory the ``memory`` suite measures.

``python -m bench.memory_child MODE ROOT IDENTIFIER TARGET_BYTES`` opens the warehouse at
ROOT and loads the table. In mode ``baseline`` it stops there; in mode ``rewrite`` it then
compacts the table with the given target file size. Both modes import the same modules.
The last line printed is JSON with ``max_rss_kib``: the peak resident set size of this
process, read from ``VmHWM`` in ``/proc/self/status``. ``ru_maxrss`` is not used because a
child started by fork and exec inherits the parent's high-water mark through it.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from bench.model import ModelEnv
from tidewater.core.errors import EnvironmentProblemError
from tidewater.core.protocols import drive
from tidewater.core.types import OpKind
from tidewater.engine.engine import start_run

MODES = ("baseline", "rewrite")
CHILD_SEED = 99
MAX_GROUP_BYTES = 1 << 40
"""Large enough that the whole partition is one group, so one rewrite streams every input."""


def peak_rss_kib(status: str) -> int:
    """``VmHWM`` of ``/proc/<pid>/status`` text, in KiB."""
    for line in status.splitlines():
        if line.startswith("VmHWM:"):
            return int(line.split()[1])
    raise EnvironmentProblemError("VmHWM is not in /proc/self/status; peak memory cannot be measured here")


def main(argv: list[str]) -> int:
    if len(argv) != 4 or argv[0] not in MODES:
        print("usage: python -m bench.memory_child baseline|rewrite ROOT IDENTIFIER TARGET_BYTES", file=sys.stderr)
        return 2
    mode, root, identifier, target = argv[0], Path(argv[1]), argv[2], int(argv[3])
    report: dict[str, object] = {"mode": mode}
    with ModelEnv(root, seed=CHILD_SEED, create=False) as env:
        view = env.view(identifier)
        report["data_files"] = len(view.data_files)
        if mode == "rewrite":
            ctx = env.ctx(target_file_size_bytes=target, max_group_bytes=MAX_GROUP_BYTES)
            outcome = drive(start_run(ctx, identifier, OpKind.COMPACT))
            report["outcome"] = outcome.kind.value
            report["reason"] = outcome.reason
            report["files_added"] = len(outcome.files_added)
    report["max_rss_kib"] = peak_rss_kib(Path("/proc/self/status").read_text(encoding="utf-8"))
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
