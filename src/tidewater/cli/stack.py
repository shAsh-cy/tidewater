"""``tidewater stack up|down|status``: the engine tier's local services."""

from __future__ import annotations

import argparse

from tidewater.cli.common import Subparsers
from tidewater.core.fakes import NullMeter
from tidewater.core.outcome import EXIT_ENVIRONMENT, EXIT_OK
from tidewater.stack.config import StackConfig
from tidewater.stack.stack import Stack
from tidewater.store.clock import SystemClock


def register(subparsers: Subparsers) -> None:
    parser = subparsers.add_parser("stack", help="start, stop or show the local PostgreSQL, Lakekeeper and versitygw")
    parser.add_argument("action", choices=("up", "down", "status"))
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    stack = Stack(StackConfig(), NullMeter(), SystemClock())
    if args.action == "up":
        stack.up()
    elif args.action == "down":
        stack.down()
    status = stack.status()
    for name, running in sorted(status.services.items()):
        print(f"{name}: {'running' if running else 'stopped'}")
    print("The counting proxies run inside the harness process and stop with it.")
    if args.action == "up" and not all(status.services.values()):
        return EXIT_ENVIRONMENT
    return EXIT_OK
