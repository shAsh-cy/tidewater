from __future__ import annotations

from pathlib import Path

from tidewater.stack.checksums import (
    Checked,
    Recorded,
    Status,
    check_all,
    check_one,
    default_checksums_file,
    default_download_directories,
    parse_checksums,
)


def test_every_line_that_holds_something_is_an_entry_or_a_not_checked_result() -> None:
    text = (
        "# c\n\n"
        + "A" * 64
        + "  dir/x.tgz  https://e.invalid/x\n"
        + "b" * 64
        + "  y.tgz\n"
        + "c" * 63
        + "  truncated.tgz  https://e.invalid/t\n"
        + "short\n"
    )
    assert parse_checksums(text) == [
        Recorded("a" * 64, "x.tgz", "https://e.invalid/x"),
        Recorded("b" * 64, "y.tgz", ""),
        Checked("truncated.tgz", Status.NOT_CHECKED, "line 5 is not a SHA-256 entry"),
        Checked("line 6", Status.NOT_CHECKED, "line 6 is not a SHA-256 entry"),
    ]


def test_a_malformed_line_is_reported_beside_the_checked_files(tmp_path: Path) -> None:
    recorded = tmp_path / "checksums.txt"
    recorded.write_text("g" * 64 + "  mistyped.tgz\n" + "a" * 64 + "  absent.tgz\n")
    results = check_all(recorded, [tmp_path])
    assert [(result.name, result.status) for result in results] == [
        ("mistyped.tgz", Status.NOT_CHECKED),
        ("absent.tgz", Status.NOT_CHECKED),
    ]
    assert results[0].line() == "checksum mistyped.tgz: not checked: line 1 is not a SHA-256 entry"


def test_checksum_helpers(tmp_path: Path) -> None:
    assert check_all(None, [])[0].status is Status.NOT_CHECKED
    empty = tmp_path / "empty.txt"
    empty.write_text("# nothing\n")
    assert check_all(empty, [])[0].detail.endswith("records no file")
    assert "no directory" in check_one(Recorded("a" * 64, "x.tgz", ""), []).detail
    (tmp_path / "x.tgz").mkdir()
    assert check_one(Recorded("a" * 64, "x.tgz", ""), [tmp_path]).status is Status.NOT_CHECKED
    assert default_download_directories(tmp_path)[0] == tmp_path / ".local" / "opt"


def test_the_repository_checksums_file_is_found_and_parses() -> None:
    found = default_checksums_file()
    assert found is not None
    entries = parse_checksums(found.read_text())
    assert all(isinstance(entry, Recorded) for entry in entries), "tools/checksums.txt has a malformed line"
    names = [entry.name for entry in entries]
    assert "lakekeeper-x86_64-unknown-linux-gnu.tar.gz" in names
    assert all(entry.url.startswith("https://") for entry in entries if isinstance(entry, Recorded))
