"""Text of third-party tools as it may be published."""

from __future__ import annotations

import re
from pathlib import Path

_MIN_NAME = 3
"""A directory name shorter than this is not searched for on its own: it would match too much."""


def public_text(text: str, home: Path | None = None) -> str:
    """Cut the home directory of the user who ran the harness out of ``text``.

    Outcome reasons carry the output of third-party tools, and a stack trace names the paths
    the tool is installed under. Evidence files are published, so the prefix becomes ``~``.
    Captured output is truncated, so a path may have lost its beginning; what is left of the
    prefix up to the user's directory name is cut as well.
    """
    directory = home if home is not None else Path.home()
    prefix = str(directory)
    if len(prefix) <= 1:
        return text
    text = text.replace(prefix, "~")
    # Cut inside the prefix: a few letters of it are left, at the beginning of the captured output. One
    # letter counts only before a hidden directory: "7/9" is a count.
    ends = "|".join(re.escape(prefix[start:]) for start in range(1, len(prefix)))
    long = "|".join(re.escape(prefix[start:]) for start in range(1, len(prefix) - 1))
    text = re.sub(rf"(?:^|(?<=['\"]))(?:(?:{ends})(?=/\.)|(?:{long})(?=/))", "~", text)
    if len(directory.name) < _MIN_NAME:
        return text
    return re.sub(rf"[^\s\"']*/{re.escape(directory.name)}(?=/)", "~", text)
