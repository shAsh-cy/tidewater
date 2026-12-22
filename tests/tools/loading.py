"""Loading a script of ``tools/`` as a module. The directory is a set of scripts, not a package."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path
from types import ModuleType

REPOSITORY = Path(__file__).resolve().parents[2]
TOOLS = REPOSITORY / "tools"


def load_tool(name: str) -> ModuleType:
    """The tool ``name``. Its own directory is on the path, as when it is run as a script."""
    if str(TOOLS) not in sys.path:
        sys.path.insert(0, str(TOOLS))
    return importlib.import_module(name)
