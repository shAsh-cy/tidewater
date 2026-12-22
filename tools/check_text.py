"""Check tracked text for banned characters and words (CONTRIBUTING.md, plain public text).

The home directory of a user is looked for in every tracked file, generated ones included."""

from __future__ import annotations

import re
import sys
from pathlib import Path

from tracked import tracked_texts

BANNED_WORDS = ("blazing", "seamless", "revolutionary", "powerful", "robust", "cutting-edge")
CREDIT = re.compile(r"co-authored-by|generated with|\bclaude\b|\banthropic\b|\bchatgpt\b|\bcopilot\b", re.IGNORECASE)
BEFORE = r"(?<=\\[nrtbf])|(?<=\\u[0-9a-f]{4})|(?<=%[0-9a-f]{2})|(?<=(?<![\w-])-[a-z])|(?-i:(?<=-[A-Z]))"
"""A path begins after an escape or a flag of one letter, although a letter or a digit is before it.
Of the flags, one in lower case only where a word begins: `/x-a/home/y` is a path of its own."""
HOME = re.compile(
    rf"(?:{BEFORE}|(?<![\w.~}}-]))(?<!:/)/home\\?/[\w.-]*\w"  # not /srv/home/x, https://host/home/page, s3://home/x
    rf"|(?:/mnt/[a-z]|(?:{BEFORE}|\b)[a-z]:)[\\/]+Users[\\/]+[\w.-]*\w",
    re.IGNORECASE,
)
"""A home directory, with or without a path below it, also as JSON escapes it."""
EMOJI = re.compile("[\U0001f300-\U0001faff☀-➿⭐⬆⬇]")
TEXT_SUFFIXES = {
    ".py",
    ".md",
    ".ts",
    ".tsx",
    ".js",
    ".mjs",
    ".json",
    ".toml",
    ".html",
    ".css",
    ".yml",
    ".yaml",
    ".txt",
    ".sh",
    ".patch",
    "",
}
SELF_EXEMPT = {"tools/check_text.py", "tools/git-hooks/commit-msg", "CONTRIBUTING.md"}
SKIP_PREFIXES = ("web/package-lock.json", "uv.lock", "web/src/generated/", "evidence/")


def problems_in(path: Path, text: str) -> list[str]:
    found: list[str] = []
    for number, line in enumerate(text.splitlines(), start=1):
        lowered = line.lower()
        if "—" in line:
            found.append(f"{path}:{number}: em dash")
        if EMOJI.search(line):
            found.append(f"{path}:{number}: emoji")
        found.extend(f"{path}:{number}: banned word {word!r}" for word in BANNED_WORDS if word in lowered)
        if CREDIT.search(line):
            found.append(f"{path}:{number}: AI credit")
    return found


def home_paths_in(name: str, text: str) -> list[str]:
    return [
        f"{name}:{number}: home directory of a user"
        for number, line in enumerate(text.splitlines(), start=1)
        if HOME.search(line)
    ]


def main() -> int:
    found: list[str] = []
    for name, text in tracked_texts():
        found.extend(home_paths_in(name, text))
        path = Path(name)
        if name in SELF_EXEMPT or name.startswith(SKIP_PREFIXES) or path.suffix not in TEXT_SUFFIXES:
            continue
        found.extend(problems_in(path, text))
    for line in found:
        print(line)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
