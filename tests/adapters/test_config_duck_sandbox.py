from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

from tests.adapters.conftest import needs_duckdb_iceberg
from tidewater.adapters import sandbox as sandbox_module
from tidewater.adapters.config import CatalogConfig
from tidewater.adapters.duck import open_session, qualified_table, quote_identifier, sql_literal
from tidewater.adapters.sandbox import BlackBoxRun, SandboxedSession, redact, run_sandboxed, scrubbed_environment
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


def test_secrets_stay_out_of_repr() -> None:
    assert "s3cr3t-value" not in repr(REST)
    assert "AKIDEXAMPLE" not in repr(REST)
    assert set(REST.secrets()) == {"s3cr3t-value", "AKIDEXAMPLE"}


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


def test_output_redaction_and_an_empty_stdin(tmp_path: Path) -> None:
    code = (
        "import os, sys; data = os.environ['KEY'] + sys.stdin.read(); "
        "print('got', data); print('err', data, file=sys.stderr); sys.exit(7)"
    )
    result = run_sandboxed(
        [sys.executable, "-c", code], sandbox=tmp_path, env={"KEY": "topsecret"}, timeout_s=30, secrets=["topsecret"]
    )
    assert result.returncode == 7
    assert result.stdout.strip() == "got ***"
    assert result.stderr.strip() == "err ***"
    assert result.tails() == "stdout: 'got ***' stderr: 'err ***'"
    assert redact("a-b", ["", "b"]) == "a-***"


@pytest.mark.model
def test_timeout_kills_the_whole_process_group(tmp_path: Path) -> None:
    marker = tmp_path / "grandchild.pid"
    code = (
        "import subprocess, sys, time; "
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(300)']); "
        f"open({str(marker)!r}, 'w').write(str(child.pid)); print('started', flush=True); time.sleep(300)"
    )
    result = run_sandboxed([sys.executable, "-c", code], sandbox=tmp_path, env={}, timeout_s=4)
    assert result.timed_out
    assert result.returncode is None
    assert "started" in result.stdout
    assert gone(int(marker.read_text()))


def test_program_that_cannot_start(tmp_path: Path) -> None:
    with pytest.raises(EnvironmentProblemError, match="cannot run"):
        run_sandboxed([str(tmp_path / "missing")], sandbox=tmp_path, env={}, timeout_s=5)


ECHO_SESSION = """
import os, sys
for line in sys.stdin:
    word = line.strip()
    if word == "quit":
        print("bye", file=sys.stderr)
        sys.exit(5)
    if word == "spawn":
        import subprocess
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)"])
        word = str(child.pid)
    if word == "hang":
        import time
        time.sleep(300)
    print("seen", word, file=sys.stderr, flush=True)
    print(word.upper() + " " + os.environ["KEY"], flush=True)
"""


def echo_session(tmp_path: Path) -> SandboxedSession:
    return SandboxedSession(
        [sys.executable, "-c", ECHO_SESSION],
        sandbox=tmp_path,
        env={"KEY": "topsecret"},
        secrets=["topsecret"],
    )


def gone(pid: int, within_s: float = 5.0) -> bool:
    """True once the process has ended (a SIGKILL takes effect a moment after it is sent)."""
    stat = Path(f"/proc/{pid}/stat")
    deadline = time.monotonic() + within_s
    while stat.exists() and stat.read_text().rpartition(")")[2].split()[0] != "Z":
        if time.monotonic() > deadline:
            return False
        time.sleep(0.01)
    return True


def test_a_session_answers_line_by_line_with_the_stderr_of_each_exchange(tmp_path: Path) -> None:
    session = echo_session(tmp_path)
    first = session.exchange("one", 30)
    second = session.exchange("two", 30)
    assert (first.returncode, first.stdout, first.stderr) == (0, "ONE ***\n", "seen one\n")
    assert (second.returncode, second.stdout, second.stderr) == (0, "TWO ***\n", "seen two\n")
    assert not first.timed_out
    assert first.duration_ms > 0
    assert session.alive

    ended = session.exchange("quit", 30)
    assert (ended.returncode, ended.stdout, ended.stderr, ended.timed_out) == (5, "", "bye\n", False)
    assert not session.alive
    session.close()


def test_a_session_that_does_not_answer_in_time_is_killed_with_its_process_group(tmp_path: Path) -> None:
    session = echo_session(tmp_path)
    grandchild = int(session.exchange("spawn", 60).stdout.split()[0])
    assert not gone(grandchild, within_s=0)
    result = session.exchange("hang", 1.0)
    assert (result.timed_out, result.returncode) == (True, None)
    assert not session.alive
    assert gone(grandchild)


def test_a_session_whose_child_closes_stdout_and_stays_is_killed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sandbox_module, "_EXIT_GRACE_S", 0.2)
    code = "import os, sys, time; sys.stdin.readline(); os.close(1); time.sleep(300)"
    session = SandboxedSession([sys.executable, "-c", code], sandbox=tmp_path, env={})
    pid = session.pid
    result = session.exchange("go", 60)
    assert (result.timed_out, result.returncode, result.stdout) == (True, None, "")
    assert gone(pid)
    assert not session.alive


def test_a_session_ends_its_child_when_closed_or_dropped(tmp_path: Path) -> None:
    closed = echo_session(tmp_path / "a")
    pid = closed.pid
    closed.close()
    closed.close()
    assert gone(pid)
    assert not closed.alive

    dropped = echo_session(tmp_path / "b")
    assert dropped.exchange("x", 30).returncode == 0
    pid = dropped.pid
    del dropped
    assert gone(pid)


def test_a_session_program_that_cannot_start(tmp_path: Path) -> None:
    with pytest.raises(EnvironmentProblemError, match="cannot run"):
        SandboxedSession([str(tmp_path / "missing")], sandbox=tmp_path, env={})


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
