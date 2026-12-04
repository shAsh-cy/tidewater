from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from tests.adapters.conftest import needs_duckdb_iceberg
from tidewater.adapters.config import CatalogConfig
from tidewater.adapters.duck import open_session, qualified_table, quote_identifier, sql_literal
from tidewater.adapters.sandbox import BlackBoxRun, redact, run_sandboxed, scrubbed_environment
from tidewater.core.errors import EnvironmentProblemError, UsageError
from tidewater.core.outcome import Outcome, OutcomeKind
from tidewater.core.types import OpKind, Phase
from tidewater.stack.stack import Endpoints

REST = CatalogConfig(
    kind="rest",
    uri="http://127.0.0.1:1234/catalog",
    warehouse="wh",
    s3_endpoint="http://127.0.0.1:5678",
    s3_access_key_id="AKIDEXAMPLE",
    s3_secret_access_key="s3cr3t-value",
)

# config


def test_pyiceberg_properties_for_rest_with_s3() -> None:
    assert REST.pyiceberg_properties() == {
        "type": "rest",
        "uri": "http://127.0.0.1:1234/catalog",
        "warehouse": "wh",
        "s3.endpoint": "http://127.0.0.1:5678",
        "s3.access-key-id": "AKIDEXAMPLE",
        "s3.secret-access-key": "s3cr3t-value",
        "s3.region": "us-east-1",
        "s3.path-style-access": "true",
    }


def test_sql_config_has_no_s3_properties() -> None:
    config = CatalogConfig(kind="sql", uri="sqlite:////tmp/c.db", warehouse="file:///tmp/w")
    assert config.pyiceberg_properties() == {"type": "sql", "uri": "sqlite:////tmp/c.db", "warehouse": "file:///tmp/w"}
    assert not config.uses_s3
    assert config.secrets() == ()


def test_secrets_stay_out_of_repr_and_redacted_form() -> None:
    assert "s3cr3t-value" not in repr(REST)
    assert "AKIDEXAMPLE" not in repr(REST)
    text = json.dumps(REST.redacted())
    assert "s3cr3t-value" not in text
    assert "AKIDEXAMPLE" not in text
    assert REST.redacted()["s3_endpoint"] == "http://127.0.0.1:5678"
    assert set(REST.secrets()) == {"s3cr3t-value", "AKIDEXAMPLE"}


def test_password_in_a_database_uri_is_redacted() -> None:
    config = CatalogConfig(kind="sql", uri="postgresql://user:hunter2@db.internal:5432/cat?x=1", warehouse="w")
    assert config.redacted()["uri"] == "postgresql://user:***@db.internal:5432/cat?x=1"
    plain = CatalogConfig(kind="sql", uri="postgresql://user:pw@db/cat", warehouse="w")
    assert plain.redacted()["uri"] == "postgresql://user:***@db/cat"


def test_unknown_kind_is_rejected() -> None:
    with pytest.raises(UsageError):
        CatalogConfig(kind="hive", uri="x", warehouse="w")  # type: ignore[arg-type]  # the invalid value is the point


def test_for_stack_uses_the_clients_proxy_endpoints() -> None:
    endpoints = Endpoints("engine", "http://127.0.0.1:1/catalog", "http://127.0.0.1:2", "key", "secret", "us-east-1")
    config = CatalogConfig.for_stack(endpoints, "scenario")
    assert (config.kind, config.uri, config.warehouse, config.s3_endpoint) == (
        "rest",
        "http://127.0.0.1:1/catalog",
        "scenario",
        "http://127.0.0.1:2",
    )
    assert config.s3_secret_access_key == "secret"


# duck


def test_sql_text_helpers() -> None:
    assert quote_identifier("amt_2") == '"amt_2"'
    assert sql_literal("o'neil") == "'o''neil'"
    assert qualified_table("ns.t") == 'ice."ns"."t"'
    assert qualified_table("a.b.t", "cat") == 'cat."a"."b"."t"'
    for bad in ('x"; DROP TABLE t; --', "a b", "", "1abc"):
        with pytest.raises(UsageError):
            quote_identifier(bad)
    with pytest.raises(UsageError):
        qualified_table("just_a_table")


def test_only_a_rest_catalog_can_be_attached() -> None:
    with pytest.raises(UsageError):
        open_session(CatalogConfig(kind="sql", uri="sqlite://", warehouse="w"), attach=True)


@needs_duckdb_iceberg
def test_open_session_creates_the_s3_secret() -> None:
    session = open_session(REST, attach=False)
    try:
        secrets = session.execute("SELECT name, type FROM duckdb_secrets()").fetchall()
    finally:
        session.close()
    assert secrets == [("tidewater_s3", "s3")]


def test_missing_extensions_are_an_environment_problem(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    with pytest.raises(EnvironmentProblemError, match="DuckDB extensions are not available"):
        open_session(CatalogConfig(kind="sql", uri="sqlite://", warehouse="w"), attach=False)


# sandbox


def test_environment_is_scrubbed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "leak-me")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "leak-me-too")
    code = "import json, os; print(json.dumps(dict(os.environ))); print(os.getcwd())"
    result = run_sandboxed([sys.executable, "-c", code], sandbox=tmp_path, env={"ENGINE_SETTING": "1"}, timeout_s=30)
    assert result.returncode == 0
    env_line, cwd = result.stdout.strip().splitlines()
    env = json.loads(env_line)
    assert "leak-me" not in env_line
    assert env["ENGINE_SETTING"] == "1"
    assert env["HOME"] == str(tmp_path / "home")
    assert env["TMPDIR"] == str(tmp_path / "tmp")
    assert set(env) - {"LC_CTYPE"} == set(scrubbed_environment(tmp_path, {"ENGINE_SETTING": "1"}))
    assert cwd == str(tmp_path / "work")
    assert not result.timed_out
    assert result.duration_ms > 0


def test_stdin_and_output_redaction(tmp_path: Path) -> None:
    code = "import sys; data = sys.stdin.read(); print('got', data); print('err', data, file=sys.stderr); sys.exit(7)"
    result = run_sandboxed(
        [sys.executable, "-c", code], sandbox=tmp_path, env={}, timeout_s=30, stdin="topsecret", secrets=["topsecret"]
    )
    assert result.returncode == 7
    assert result.stdout.strip() == "got ***"
    assert result.stderr.strip() == "err ***"
    assert result.tails() == "stdout: 'got ***' stderr: 'err ***'"
    assert redact("a-b", ["", "b"]) == "a-***"


def test_timeout_kills_the_whole_process_group(tmp_path: Path) -> None:
    marker = tmp_path / "grandchild.pid"
    code = (
        "import subprocess, sys, time; "
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(300)']); "
        f"open({str(marker)!r}, 'w').write(str(child.pid)); print('started', flush=True); time.sleep(300)"
    )
    result = run_sandboxed([sys.executable, "-c", code], sandbox=tmp_path, env={}, timeout_s=1.5)
    assert result.timed_out
    assert result.returncode is None
    assert "started" in result.stdout
    grandchild = int(marker.read_text())
    stat = Path(f"/proc/{grandchild}/stat")
    assert not stat.exists() or stat.read_text().rpartition(")")[2].split()[0] == "Z"


def test_program_that_cannot_start(tmp_path: Path) -> None:
    with pytest.raises(EnvironmentProblemError, match="cannot run"):
        run_sandboxed([str(tmp_path / "missing")], sandbox=tmp_path, env={}, timeout_s=5)


def test_black_box_run_steps_once() -> None:
    calls: list[int] = []

    def execute() -> Outcome:
        calls.append(1)
        return Outcome(OpKind.COMPACT, OutcomeKind.COMMITTED)

    run = BlackBoxRun(execute)
    with pytest.raises(UsageError):
        run.outcome()
    assert run.step() is Phase.COMMIT
    assert run.step() is None
    assert run.step() is None
    assert run.outcome().kind is OutcomeKind.COMMITTED
    assert calls == [1]
