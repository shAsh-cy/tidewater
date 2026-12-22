"""Check that what README.md, CONTRIBUTING.md and docs/ point at exists.

A pointer is a relative link, the target of a reference link, or the name of another document
as these files write it, such as docs/STATUS.md between backticks. Code fences are not read.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Sequence
from pathlib import Path

from tidewater.cli.common import add_summary_argument, write_summary

FENCE = re.compile(r"^[ \t>]*(`{3,}|~{3,})[^`\n]*$(?:.|\n)*?(?:^[ \t>]*\1|\Z)", re.MULTILINE)
LINK = re.compile(r"""\[[^\]]*\]\(<?([^)\s>]+)>?(?:\s+(?:"[^"]*"|'[^']*'))?\s*\)""")
REFERENCE = re.compile(r"^ {0,3}\[[^^\]][^\]]*\]:\s*<?([^\s>]+)", re.MULTILINE)
DOCUMENT = re.compile(r"`(?:\./)?(docs/[\w./-]+\.md)(?:[#:][^`\s]*)?`")
TEMPLATE = "docs/adr/NNNN-title.md"
"""How CONTRIBUTING.md says a decision is named."""


def pointers(path: Path) -> dict[str, Path]:
    """What the file points at, and where that has to be."""
    text = FENCE.sub("", path.read_text(encoding="utf-8"))
    found = {target: Path(target) for target in DOCUMENT.findall(text) if target != TEMPLATE}
    for target in LINK.findall(text) + REFERENCE.findall(text):
        if not target.startswith(("http://", "https://", "#", "mailto:")):
            found[target] = path.parent / target.split("#", 1)[0]
    return found


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    add_summary_argument(parser)
    args = parser.parse_args(argv)
    files = [path for path in (Path("README.md"), Path("CONTRIBUTING.md")) if path.exists()]
    files += sorted(Path("docs").rglob("*.md"))
    checked = 0
    broken = []
    for path in files:
        found = pointers(path)
        checked += len(found)
        broken += [f"{path}: broken link {target}" for target, place in found.items() if not place.exists()]
    write_summary(args.summary, {"links": checked})
    print("\n".join([*broken, f"checked {checked} links in {len(files)} files, {len(broken)} broken links"]))
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
