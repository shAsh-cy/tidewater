"""Details of the machine a benchmark ran on, and the load average when it started."""

from __future__ import annotations

import os
import platform
import shutil
from pathlib import Path

GIB = 1024**3


def cpu_model(cpuinfo: str) -> str:
    """The first ``model name`` of ``/proc/cpuinfo`` text, or the platform's processor name."""
    for line in cpuinfo.splitlines():
        if line.lower().startswith("model name"):
            return line.partition(":")[2].strip()
    return platform.processor() or "unknown"


def memory_gb(meminfo: str) -> float:
    """``MemTotal`` of ``/proc/meminfo`` text in GiB, 0.0 when absent."""
    for line in meminfo.splitlines():
        if line.startswith("MemTotal:"):
            return round(int(line.split()[1]) * 1024 / GIB, 2)
    return 0.0


def disk_description(mounts: str, directory: Path) -> str:
    """File system type and device of the mount holding ``directory``, with its free space."""
    target = str(directory.resolve())
    best = ("", "unknown", "unknown")
    for line in mounts.splitlines():
        parts = line.split()
        if len(parts) < 3:
            continue
        device, mount_point, fs_type = parts[0], parts[1], parts[2]
        inside = target == mount_point or target.startswith(mount_point.rstrip("/") + "/")
        if inside and len(mount_point) > len(best[0]):
            best = (mount_point, fs_type, device)
    free_gb = shutil.disk_usage(directory).free / GIB
    return f"{best[1]} on {best[2]} (mounted at {best[0] or 'unknown'}), {free_gb:.0f} GiB free"


def _read(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def machine_details(work_dir: Path) -> dict[str, object]:
    """The ``machine`` object of the benchmarks document. ``work_dir`` is where tables are written."""
    return {
        "cpu": cpu_model(_read("/proc/cpuinfo")),
        "cores": len(os.sched_getaffinity(0)),
        "memory_gb": memory_gb(_read("/proc/meminfo")),
        "disk": disk_description(_read("/proc/mounts"), work_dir),
        "os": f"{platform.system()} {platform.release()}",
    }


def load_average() -> list[float]:
    """The 1, 5 and 15 minute load averages, rounded."""
    return [round(value, 2) for value in os.getloadavg()]
