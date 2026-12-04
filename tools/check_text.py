"""Check tracked text for banned characters and words (CONTRIBUTING.md, plain public text)."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

BANNED_WORDS = ("blazing", "seamless", "revolutionary", "powerful", "robust", "cutting-edge")
CREDIT = re.compile(r"co-authored-by|generated with|\bclaude\b|\banthropic\b|\bchatgpt\b|\bcopilot\b", re.IGNORECASE)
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


def main() -> int:
    tracked = subprocess.run(["git", "ls-files"], check=True, capture_output=True, text=True).stdout.splitlines()
    found: list[str] = []
    for name in tracked:
        path = Path(name)
        if name in SELF_EXEMPT or name.startswith(SKIP_PREFIXES) or path.suffix not in TEXT_SUFFIXES:
            continue
        if not path.is_file():
            continue
        found.extend(problems_in(path, path.read_text(encoding="utf-8", errors="replace")))
    for line in found:
        print(line)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
