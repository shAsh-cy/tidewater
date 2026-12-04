"""Configuration of the local service stack: state directory, ports and binaries."""

from __future__ import annotations

import json
import shutil
import socket
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from tidewater.core.errors import EnvironmentProblemError

S3_CLIENTS: tuple[str, ...] = ("engine", "writer", "reader", "catalog")
"""Labels of the S3 proxy listeners. ``catalog`` is the one Lakekeeper itself uses."""

CATALOG_CLIENTS: tuple[str, ...] = ("engine", "writer", "reader")
"""Labels of the catalog proxy listeners."""

_PORTS_FILE = "ports.json"
_POSTGRES_TOOLS: tuple[str, ...] = ("postgres", "initdb", "createdb", "pg_isready")


class BinariesMissingError(EnvironmentProblemError):
    """One or more stack binaries are not installed. ``missing`` holds their names."""

    def __init__(self, message: str, missing: tuple[str, ...]) -> None:
        super().__init__(message)
        self.missing = missing


def default_state_root() -> Path:
    return Path.home() / ".local" / "state" / "tidewater" / "stack"


@dataclass(frozen=True, slots=True)
class Binaries:
    """Absolute paths of the executables the stack runs."""

    postgres: Path
    initdb: Path
    createdb: Path
    pg_isready: Path
    lakekeeper: Path
    versitygw: Path


def _locate(name: str, fallback: Path, search_path: str | None) -> Path | None:
    found = shutil.which(name, path=search_path)
    if found is not None:
        return Path(found)
    return fallback if fallback.is_file() else None


def find_binaries(*, home: Path | None = None, search_path: str | None = None) -> Binaries:
    """Find every binary on ``PATH`` or in its user-local install location.

    Raises ``BinariesMissingError`` naming each missing binary and where it was looked for.
    ``search_path`` replaces ``PATH`` when given (an empty string searches nowhere).
    """
    opt = (home or Path.home()) / ".local" / "opt"
    fallbacks = {name: opt / "postgres" / "bin" / name for name in _POSTGRES_TOOLS}
    fallbacks["lakekeeper"] = opt / "lakekeeper" / "lakekeeper"
    fallbacks["versitygw"] = (home or Path.home()) / ".local" / "bin" / "versitygw"
    found: dict[str, Path] = {}
    missing: dict[str, Path] = {}
    for name, fallback in fallbacks.items():
        path = _locate(name, fallback, search_path)
        if path is None:
            missing[name] = fallback
        else:
            found[name] = path
    if missing:
        detail = "; ".join(f"{name} (not on PATH, not at {fallback})" for name, fallback in missing.items())
        raise BinariesMissingError(f"stack binaries not installed: {detail}", tuple(missing))
    return Binaries(**found)


def pick_free_ports(count: int) -> list[int]:
    """Ask the system for ``count`` distinct free TCP ports on localhost.

    The ports are free at the time of the call. Another process can still take one before
    it is bound; a service that fails to bind makes ``Stack.up`` fail cleanly.
    """
    sockets = [socket.socket(socket.AF_INET, socket.SOCK_STREAM) for _ in range(count)]
    try:
        for sock in sockets:
            sock.bind(("127.0.0.1", 0))
        return [int(sock.getsockname()[1]) for sock in sockets]
    finally:
        for sock in sockets:
            sock.close()


@dataclass(frozen=True, slots=True)
class StackPorts:
    postgres: int
    s3: int
    lakekeeper: int
    lakekeeper_metrics: int
    s3_proxy: Mapping[str, int]
    catalog_proxy: Mapping[str, int]

    @staticmethod
    def pick() -> StackPorts:
        ports = pick_free_ports(4 + len(S3_CLIENTS) + len(CATALOG_CLIENTS))
        s3_proxy = dict(zip(S3_CLIENTS, ports[4 : 4 + len(S3_CLIENTS)], strict=True))
        catalog_proxy = dict(zip(CATALOG_CLIENTS, ports[4 + len(S3_CLIENTS) :], strict=True))
        return StackPorts(ports[0], ports[1], ports[2], ports[3], s3_proxy, catalog_proxy)

    def to_dict(self) -> dict[str, object]:
        return {
            "postgres": self.postgres,
            "s3": self.s3,
            "lakekeeper": self.lakekeeper,
            "lakekeeper_metrics": self.lakekeeper_metrics,
            "s3_proxy": dict(self.s3_proxy),
            "catalog_proxy": dict(self.catalog_proxy),
        }

    @staticmethod
    def from_dict(raw: Mapping[str, object]) -> StackPorts:
        try:
            s3_proxy = raw["s3_proxy"]
            catalog_proxy = raw["catalog_proxy"]
            if not isinstance(s3_proxy, dict) or not isinstance(catalog_proxy, dict):
                raise TypeError("proxy ports must be objects")
            return StackPorts(
                postgres=int(str(raw["postgres"])),
                s3=int(str(raw["s3"])),
                lakekeeper=int(str(raw["lakekeeper"])),
                lakekeeper_metrics=int(str(raw["lakekeeper_metrics"])),
                s3_proxy={str(k): int(v) for k, v in s3_proxy.items()},
                catalog_proxy={str(k): int(v) for k, v in catalog_proxy.items()},
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise EnvironmentProblemError(f"stack ports file is malformed: {exc!r}") from exc


@dataclass(frozen=True, slots=True)
class StackConfig:
    """Where the stack keeps its state and how it is reached.

    ``ports`` of ``None`` means: reuse the ports recorded under the state root by an
    earlier ``up``, or pick free ones. The access keys are fixed local test credentials for
    a gateway that listens on localhost only and holds only generated data.
    ``startup_timeout_s`` bounds the wait for each service to become healthy and
    ``setup_timeout_s`` each one-shot setup command (initdb, createdb, migrate).
    ``tie_to_parent`` asks the kernel to terminate each service when the process that
    started it exits, which keeps a killed test run from leaving services behind; it must
    only be used when ``up`` is called from a thread that lives as long as the stack.
    """

    state_root: Path = field(default_factory=default_state_root)
    ports: StackPorts | None = None
    access_key_id: str = "twaccess"
    secret_access_key: str = field(default="twsecret12345", repr=False)
    region: str = "us-east-1"
    startup_timeout_s: float = 60.0
    setup_timeout_s: float = 180.0
    shutdown_timeout_s: float = 20.0
    tie_to_parent: bool = False

    def resolve_ports(self) -> StackPorts:
        """The explicit ports, else the recorded ones, else freshly picked ones (then recorded)."""
        if self.ports is not None:
            return self.ports
        ports_file = self.state_root / _PORTS_FILE
        if ports_file.is_file():
            return StackPorts.from_dict(json.loads(ports_file.read_text(encoding="utf-8")))
        ports = StackPorts.pick()
        self.state_root.mkdir(parents=True, exist_ok=True)
        ports_file.write_text(json.dumps(ports.to_dict(), sort_keys=True), encoding="utf-8")
        return ports

    def forget_ports(self) -> None:
        """Drop the recorded ports so the next ``up`` picks fresh ones."""
        (self.state_root / _PORTS_FILE).unlink(missing_ok=True)
