"""The maintenance engine shared by the adapters that drive a command-line tool.

One request is one run of the tool in the sandbox: that is the tool's own interface. What
differs between tools (the flags, the environment variables, how the output is read) is a
``CliTool``; everything else is ``CliEngine``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar, Protocol, Self

from tidewater.adapters.config import CatalogConfig
from tidewater.adapters.options import ALWAYS_ACCEPTED, cutoff_conflict, ignored_keys, refused, with_ignored
from tidewater.adapters.sandbox import BlackBoxRun, ProcessResult, run_sandboxed
from tidewater.core.errors import EnvironmentProblemError, UsageError
from tidewater.core.outcome import Outcome, OutcomeKind
from tidewater.core.protocols import Clock, MaintenanceRequest, MaintenanceRun
from tidewater.core.types import OpKind

VERSION_TIMEOUT_S = 60.0


class CliTool(Protocol):
    """The parts of a command-line adapter that belong to one tool."""

    @property
    def name(self) -> str:
        """The engine name, as published."""

    @property
    def cli_phrase(self) -> str:
        """How a reason names the tool's command line, for example ``the iceberg-go CLI``."""

    @property
    def version_pattern(self) -> re.Pattern[str]:
        """Matches the output of ``--version``; group 1 is the version."""

    @property
    def honoured_options(self) -> Mapping[OpKind, tuple[str, ...]]:
        """The option keys the tool has a flag for, per operation it has a command for."""

    def locate(self) -> Path:
        """The installed executable. Raises ``EnvironmentProblemError`` when there is none."""

    def environment(self, config: CatalogConfig, sandbox: Path) -> dict[str, str]:
        """The variables the tool reads, credentials among them."""

    def arguments(self, request: MaintenanceRequest, config: CatalogConfig, now_ms: int) -> list[str]:
        """Everything after the executable for one request. No secret is among them."""

    def classify(self, op: OpKind, result: ProcessResult) -> Outcome:
        """Map one finished run to an outcome."""


@dataclass(frozen=True, slots=True)
class Installed:
    """One installed executable and the version it reported."""

    binary: Path
    version: str


def read_version(tool: CliTool, binary: Path, sandbox: Path) -> str:
    """The version ``<binary> --version`` reports."""
    result = run_sandboxed([str(binary), "--version"], sandbox=sandbox, env={}, timeout_s=VERSION_TIMEOUT_S)
    match = tool.version_pattern.search(result.stdout)
    if result.returncode != 0 or match is None:
        raise EnvironmentProblemError(
            f"cannot read the {tool.name} version: exit {result.returncode}; {result.tails()}"
        )
    return match[1]


class CliEngine:
    """``core.protocols.MaintenanceEngine`` over a ``CliTool`` and a REST catalog.

    A subclass names its tool and nothing else. A request for an operation the tool has no
    command for, or for named partitions, is unsupported without a run; an expiry cutoff
    given twice is refused. Option keys the tool has no flag for are named in the reason.
    """

    tool: ClassVar[CliTool]

    def __init__(
        self, config: CatalogConfig, sandbox: Path, clock: Clock, *, installed: Installed, timeout_s: float = 600.0
    ) -> None:
        if config.kind != "rest":
            raise UsageError(f"the {self.tool.name} adapter drives a REST catalog")
        self._config = config
        self._sandbox = sandbox
        self._clock = clock
        self._binary = installed.binary
        self._timeout_s = timeout_s
        self.name = self.tool.name
        self.version = installed.version

    @classmethod
    def discover(cls, config: CatalogConfig, sandbox: Path, clock: Clock, *, timeout_s: float = 600.0) -> Self:
        """Locate the installed tool and record the version it reports."""
        binary = cls.tool.locate()
        installed = Installed(binary, read_version(cls.tool, binary, sandbox))
        return cls(config, sandbox, clock, installed=installed, timeout_s=timeout_s)

    def capabilities(self) -> frozenset[OpKind]:
        return frozenset(self.tool.honoured_options)

    def command(self, request: MaintenanceRequest) -> list[str]:
        """The full argument list for one request. Secrets travel in the environment only."""
        return [str(self._binary), *self.tool.arguments(request, self._config, self._clock.now_ms())]

    def _execute(self, request: MaintenanceRequest) -> Outcome:
        tool = self.tool
        if request.op not in tool.honoured_options:
            reason = f"{tool.cli_phrase} {self.version} has no command for {request.op.value}"
            return Outcome(request.op, OutcomeKind.UNSUPPORTED, reason=reason)
        if request.partitions is not None:
            reason = f"{tool.cli_phrase} has no option to restrict an operation to named partitions"
            return Outcome(request.op, OutcomeKind.UNSUPPORTED, reason=reason)
        conflict = cutoff_conflict(request.options)
        if conflict is not None:
            return refused(request.op, conflict)
        result = run_sandboxed(
            self.command(request),
            sandbox=self._sandbox,
            env=tool.environment(self._config, self._sandbox),
            timeout_s=self._timeout_s,
            secrets=self._config.secrets(),
        )
        ignored = ignored_keys(request.options, (*tool.honoured_options[request.op], *ALWAYS_ACCEPTED))
        return with_ignored(tool.classify(request.op, result), ignored)

    def start(self, request: MaintenanceRequest) -> MaintenanceRun:
        return BlackBoxRun(lambda: self._execute(request))
