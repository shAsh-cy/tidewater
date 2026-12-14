from __future__ import annotations

from pathlib import Path

import pytest

from tidewater.adapters import iceberg_go as ig
from tidewater.adapters.cli_engine import Installed, read_version
from tidewater.adapters.config import CatalogConfig
from tidewater.adapters.sandbox import ProcessResult
from tidewater.core.deterministic import ManualClock
from tidewater.core.errors import EnvironmentProblemError, UsageError
from tidewater.core.outcome import OutcomeKind
from tidewater.core.protocols import MaintenanceEngine, MaintenanceRequest
from tidewater.core.types import OpKind, Phase

REST = CatalogConfig(
    kind="rest",
    uri="http://127.0.0.1:1234/catalog",
    warehouse="wh",
    s3_endpoint="http://127.0.0.1:5678",
    s3_access_key_id="AKIDEXAMPLE",
    s3_secret_access_key="s3cr3t-value",
)


def finished(code: int | None, stdout: str = "", stderr: str = "", *, timed_out: bool = False) -> ProcessResult:
    return ProcessResult(code, stdout, stderr, timed_out, 1.0)


# Output observed with iceberg-go v0.8.0 against the local stack on 2026-12-04.
PLAN = (
    '{"data":"Compaction Plan: 6 files scanned, 6 to rewrite, 0 already optimal"}\n'
    '{"data":"  Groups:            1"}\n'
    '{"data":"  Est. output files: 1"}\n'
    '{"data":"  Input size:        5.4 KB"}\n'
)
COMPACTED = (
    PLAN
    + '{"data":"Compacting 1 groups (6 files)..."}\n'
    + '{"data":"Done. Rewrote 6 -\\u003e 1 files. Removed 2 delete files (2 position, 0 equality)."}\n'
    + '{"data":"  Size: 5.4 KB -\\u003e 921 B"}\n'
)
NOTHING = '{"data":"No files need compaction."}\n'
EXPIRED = '{"dry_run":false,"table":"ns.t","expired_snapshot_count":8,"expired_snapshots":[]}\n'
ORPHANS_NONE = '{"dry_run":false,"table":"ns.t","orphan_file_count":0,"total_size_bytes":0,"orphan_files":[]}\n'
ORPHANS_DRY = '{"dry_run":true,"table":"ns.t","orphan_file_count":3,"total_size_bytes":9,"orphan_files":[]}\n'
ORPHANS_DELETED = '{"dry_run":false,"table":"ns.t","orphan_file_count":3,"total_size_bytes":9,"orphan_files":[]}\n'
CONFLICT = "2026/12/04 22:22:00 commit failed: CommitFailedException: injected: commit rejected\n"
UNKNOWN = "2026/12/04 22:22:01 commit failed: ServiceUnavailableException: injected: response withheld\n"
MISSING = "2026/12/04 22:21:58 NoSuchTableException: Error getting tabular from catalog\n"


@pytest.mark.parametrize(
    ("op", "result", "kind"),
    [
        (OpKind.COMPACT, finished(0, COMPACTED), OutcomeKind.COMMITTED),
        (OpKind.COMPACT, finished(0, NOTHING), OutcomeKind.NOTHING_TO_DO),
        (OpKind.COMPACT, finished(0, PLAN), OutcomeKind.NOTHING_TO_DO),
        (OpKind.COMPACT, finished(0, "surprise\n[1, 2]\n"), OutcomeKind.FAILED),
        (OpKind.COMPACT, finished(1, PLAN, CONFLICT), OutcomeKind.CONFLICT),
        (OpKind.COMPACT, finished(1, PLAN, UNKNOWN), OutcomeKind.FAILED),
        (OpKind.COMPACT, finished(1, "", MISSING), OutcomeKind.FAILED),
        (OpKind.COMPACT, finished(None, PLAN, timed_out=True), OutcomeKind.FAILED),
        (OpKind.EXPIRE, finished(0, EXPIRED), OutcomeKind.COMMITTED),
        (OpKind.EXPIRE, finished(0, EXPIRED.replace("false", "true")), OutcomeKind.NOTHING_TO_DO),
        (OpKind.EXPIRE, finished(0, EXPIRED.replace(":8,", ":0,")), OutcomeKind.NOTHING_TO_DO),
        (OpKind.EXPIRE, finished(0, "No snapshots to expire.\n"), OutcomeKind.FAILED),
        (OpKind.ORPHANS, finished(0, ORPHANS_NONE), OutcomeKind.NOTHING_TO_DO),
        (OpKind.ORPHANS, finished(0, ORPHANS_DRY), OutcomeKind.NOTHING_TO_DO),
        (OpKind.ORPHANS, finished(0, ORPHANS_DELETED), OutcomeKind.COMMITTED),
        (OpKind.ORPHANS, finished(1, "", "orphan file scan failed: boom\n"), OutcomeKind.FAILED),
    ],
)
def test_classification(op: OpKind, result: ProcessResult, kind: OutcomeKind) -> None:
    outcome = ig.classify(op, result)
    assert outcome.kind is kind, outcome.reason
    assert outcome.op is op


def test_reason_quotes_the_cli_and_groups_are_counted() -> None:
    outcome = ig.classify(OpKind.COMPACT, finished(0, COMPACTED))
    assert "Rewrote 6" in outcome.reason
    assert outcome.planned_actions == 1
    assert "CommitFailedException: injected" in ig.classify(OpKind.COMPACT, finished(1, PLAN, CONFLICT)).reason
    assert ig.classify(OpKind.COMPACT, finished(None, timed_out=True)).reason.startswith("timed out")


def engine(tmp_path: Path, binary: Path | None = None) -> ig.IcebergGoEngine:
    return ig.IcebergGoEngine(
        REST,
        tmp_path / "sandbox",
        ManualClock(),
        installed=Installed(binary or Path("/opt/iceberg"), "v0.8.0"),
        timeout_s=30,
    )


def test_commands(tmp_path: Path) -> None:
    subject = engine(tmp_path)
    now = ManualClock().now_ms()
    tail = ["--output", "json", "--catalog", "rest", "--uri", REST.uri, "--warehouse", "wh"]
    compact = MaintenanceRequest(
        "ns.t", OpKind.COMPACT, options={"target_file_size_bytes": 1024, "rewrite_all": True, "sort": False}
    )
    assert subject.command(compact) == [
        "/opt/iceberg",
        *("compact", "run", "ns.t"),
        *("--rewrite-all", "--target-file-size", "1024"),
        *tail,
    ]
    analyze = MaintenanceRequest("ns.t", OpKind.COMPACT, options={"dry_run": True})
    assert subject.command(analyze) == ["/opt/iceberg", "compact", "analyze", "ns.t", *tail]
    expire = MaintenanceRequest("ns.t", OpKind.EXPIRE, options={"older_than_ms": now - 2500, "retain_last": 2})
    assert subject.command(expire) == [
        "/opt/iceberg",
        *("expire-snapshots", "ns.t", "--older-than", "3s", "--retain-last", "2", "--yes"),
        *tail,
    ]
    by_time = MaintenanceRequest("ns.t", OpKind.EXPIRE, options={"older_than_timestamp_ms": now - 2500})
    assert subject.command(by_time)[3:6] == ["--older-than", "3s", "--yes"]
    by_age = MaintenanceRequest("ns.t", OpKind.EXPIRE, options={"older_than_age_ms": 4001})
    assert subject.command(by_age)[3:6] == ["--older-than", "5s", "--yes"]
    preview = MaintenanceRequest("ns.t", OpKind.EXPIRE, options={"allow_delete": False})
    assert subject.command(preview) == ["/opt/iceberg", "expire-snapshots", "ns.t", "--dry-run", *tail]
    orphans = MaintenanceRequest("ns.t", OpKind.ORPHANS, options={"grace_ms": 0, "dry_run": True})
    assert subject.command(orphans) == [
        "/opt/iceberg",
        *("clean-orphan-files", "ns.t", "--older-than", "0s", "--dry-run"),
        *tail,
    ]
    assert "s3cr3t-value" not in " ".join(subject.command(compact))
    assert subject.capabilities() == frozenset({OpKind.COMPACT, OpKind.EXPIRE, OpKind.ORPHANS})
    assert ig.whole_seconds(-5) == "0s"
    assert ig.whole_seconds(1001) == "2s"


def test_needs_a_rest_catalog(tmp_path: Path) -> None:
    sql = CatalogConfig(kind="sql", uri="sqlite:///x.db", warehouse="file:///tmp/x")
    with pytest.raises(UsageError, match="REST catalog"):
        ig.IcebergGoEngine(sql, tmp_path, ManualClock(), installed=Installed(Path("/opt/iceberg"), "v0.8.0"))


FAKE = """#!/bin/sh
if [ "$1" = "--version" ]; then echo "iceberg v9.9.9"; exit 0; fi
echo "cwd: $(pwd) token: ${AWS_SESSION_TOKEN:-unset} region: $AWS_REGION" >&2
echo '{"data":"Compacting 2 groups (6 files)..."}'
echo '{"data":"Done. Rewrote 6 -> 2 files. Removed 0 delete files (0 position, 0 equality)."}'
echo "key: $AWS_ACCESS_KEY_ID secret: $AWS_SECRET_ACCESS_KEY" >&2
"""


def fake_cli(directory: Path, script: str = FAKE) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    binary = directory / "iceberg"
    binary.write_text(script)
    binary.chmod(0o755)
    return binary


def test_runs_in_the_sandbox_with_a_scrubbed_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AWS_SESSION_TOKEN", "leak-me")
    subject: MaintenanceEngine = engine(tmp_path, fake_cli(tmp_path / "bin"))
    run = subject.start(MaintenanceRequest("ns.t", OpKind.COMPACT))
    assert run.step() is Phase.COMMIT
    assert run.step() is None
    outcome = run.outcome()
    assert outcome.kind is OutcomeKind.COMMITTED, outcome.reason
    assert outcome.planned_actions == 2
    assert "s3cr3t-value" not in outcome.reason
    assert f"cwd: {tmp_path / 'sandbox'}" in outcome.reason
    assert "token: unset region: us-east-1" in outcome.reason
    assert "key: *** secret: ***" in outcome.reason
    assert (subject.name, subject.version) == ("iceberg-go", "v0.8.0")


def test_option_keys_without_a_flag_are_named_in_the_reason(tmp_path: Path) -> None:
    """Quality review M8: iceberg-go has no minimum input count, and said nothing about it."""
    subject = engine(tmp_path, fake_cli(tmp_path / "bin"))
    options = {"min_input_files": 2, "target_file_size_bytes": 1024, "dry_run": False}
    run = subject.start(MaintenanceRequest("ns.t", OpKind.COMPACT, options=options))
    run.step()
    outcome = run.outcome()
    assert outcome.kind is OutcomeKind.COMMITTED, outcome.reason
    assert outcome.reason.endswith("; ignored option(s) this engine has no setting for: min_input_files")
    twice = subject.start(
        MaintenanceRequest("ns.t", OpKind.EXPIRE, options={"older_than_age_ms": 1, "older_than_ms": 2})
    )
    twice.step()
    assert twice.outcome().kind is OutcomeKind.REFUSED


def test_operations_the_cli_lacks_are_unsupported_without_running(tmp_path: Path) -> None:
    subject = engine(tmp_path, tmp_path / "absent")
    for request in (
        MaintenanceRequest("ns.t", OpKind.DANGLING),
        MaintenanceRequest("ns.t", OpKind.COMPACT, partitions=("d=1",)),
    ):
        run = subject.start(request)
        while run.step() is not None:
            pass
        outcome = run.outcome()
        assert outcome.kind is OutcomeKind.UNSUPPORTED
        assert "iceberg-go CLI" in outcome.reason


def test_discovery(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(EnvironmentProblemError, match="iceberg-go CLI is not installed"):
        ig.locate_iceberg_go(home=tmp_path, search_path="")
    in_home = fake_cli(tmp_path / ".local" / "bin")
    assert ig.locate_iceberg_go(home=tmp_path, search_path="") == in_home
    on_path = fake_cli(tmp_path / "bin")
    assert ig.locate_iceberg_go(home=tmp_path, search_path=str(tmp_path / "bin")) == on_path
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:/usr/bin:/bin")
    found = ig.IcebergGoEngine.discover(REST, tmp_path / "sandbox", ManualClock())
    assert found.version == "v9.9.9"
    broken = fake_cli(tmp_path / "broken", "#!/bin/sh\nexit 1\n")
    with pytest.raises(EnvironmentProblemError, match="cannot read the iceberg-go version"):
        read_version(ig.IcebergGoCli(), broken, tmp_path / "sandbox")
