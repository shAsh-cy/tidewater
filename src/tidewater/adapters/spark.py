"""Apache Spark as an independent reader and as a baseline for compaction (docs/adr/0133).

Spark is optional. ``SparkInstallation.find`` raises ``EnvironmentProblemError`` naming what is
missing, and no gate needs it. One sandboxed driver process with one local JVM serves every
request of a ``SparkProcess``: starting Spark costs seconds, a read much less. The JVM has a
fixed heap limit and is killed with its process group by ``close``, or when the
``SparkProcess`` is no longer referenced.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow as pa

from tidewater.adapters.config import CatalogConfig
from tidewater.adapters.pyiceberg_engine import classify
from tidewater.adapters.sandbox import BlackBoxRun, ProcessResult, SandboxedSession
from tidewater.core.errors import EnvironmentProblemError, ReadFailedError
from tidewater.core.outcome import Outcome, OutcomeKind
from tidewater.core.protocols import MaintenanceRequest, MaintenanceRun, TableState
from tidewater.core.types import OpKind

JDK = "jdk-21.0.13.1+2"
SPARK = "spark-4.0.5-bin-hadoop3"
JARS = (
    "iceberg-spark-runtime-4.0_2.13-1.12.0.jar",
    "iceberg-aws-bundle-1.12.0.jar",
    "sqlite-jdbc-3.55.0.0.jar",
)
"""What has to be under ``~/.local/opt``. ``tools/checksums.txt`` has the hash and the source."""
HEAP = "1g"
_SESSION: Mapping[str, str] = {
    "spark.master": "local[2]",
    "spark.driver.memory": HEAP,
    "spark.driver.extraJavaOptions": "-XX:+UseSerialGC",
    "spark.ui.enabled": "false",
    "spark.sql.shuffle.partitions": "2",
    "spark.sql.session.timeZone": "UTC",
    "spark.sql.extensions": "org.apache.iceberg.spark.extensions.IcebergSparkSessionExtensions",
    "spark.sql.iceberg.executor-cache.enabled": "false",  # it keeps the rows of delete files by path
}
_LOCAL_IO = {"io-impl": "org.apache.iceberg.hadoop.HadoopFileIO"}


@dataclass(frozen=True, slots=True)
class SparkInstallation:
    """The directory that holds the pinned JDK, Spark and jars."""

    opt: Path

    @staticmethod
    def find(opt: Path | None = None) -> SparkInstallation:
        root = opt if opt is not None else Path.home() / ".local" / "opt"
        needed = (f"{JDK}/bin/java", f"{SPARK}/bin/spark-submit", *JARS)
        missing = [name for name in needed if not (root / name).is_file()]
        if missing:
            raise EnvironmentProblemError(f"Spark is not installed: {', '.join(missing)} not found in {root}")
        return SparkInstallation(root)

    def environment(self) -> dict[str, str]:
        return {
            "JAVA_HOME": str(self.opt / JDK),
            "SPARK_HOME": str(self.opt / SPARK),
            "SPARK_LOCAL_IP": "127.0.0.1",
        }

    def session(self) -> dict[str, str]:
        """The settings of the Spark session. They hold no secret."""
        return {**_SESSION, "spark.driver.extraClassPath": ":".join(str(self.opt / jar) for jar in JARS)}


class SparkProcess:
    """The driver process: started by the first request, and again after it died or timed out.

    A request raises ``EnvironmentProblemError`` when Spark does not start, so a result, good or
    bad, always comes from a Spark that ran.
    """

    def __init__(
        self,
        installation: SparkInstallation,
        sandbox: Path,
        *,
        secrets: Sequence[str] = (),
        timeout_s: float = 600.0,
    ) -> None:
        self.sandbox = sandbox.resolve()
        self._argv = [
            sys.executable,
            "-I",
            str(Path(__file__).with_name("spark_driver.py")),
            json.dumps(installation.session()),
        ]
        self._environment = installation.environment()
        self._secrets = tuple(secrets)
        self._timeout_s = timeout_s
        self._session: SandboxedSession | None = None
        self._version = ""

    @property
    def pid(self) -> int | None:
        """The id of the process group that holds the driver and its JVM, while it runs."""
        return self._session.pid if self._session is not None and self._session.alive else None

    def ask(self, request: Mapping[str, Any]) -> ProcessResult:
        return self._running().exchange(json.dumps(request), self._timeout_s)

    def warm_up(self) -> str:
        """Start Spark unless it runs, and return its version and that of Iceberg."""
        self._running()
        return self._version

    def _running(self) -> SandboxedSession:
        """The live session. A new one has answered with its version before it is handed out."""
        if self._session is not None and self._session.alive:
            return self._session
        session = SandboxedSession(self._argv, sandbox=self.sandbox, env=self._environment, secrets=self._secrets)
        result = session.exchange(json.dumps({"op": "version"}), self._timeout_s)
        answer = _answer(result)
        if "version" not in answer:
            session.close()
            raise EnvironmentProblemError(f"Spark did not start: {answer.get('detail') or result.tails()}")
        self._session, self._version = session, str(answer["version"])
        return session

    def close(self) -> None:
        if self._session is not None:
            self._session.close()


def _answer(result: ProcessResult) -> dict[str, Any]:
    """The driver's answer, or an empty one when it died or timed out."""
    return json.loads(result.stdout) if result.returncode == 0 else {}


def catalog_properties(config: CatalogConfig) -> dict[str, str]:
    """The properties of an Iceberg catalog in Spark for ``config``. Contains the secret key."""
    if config.kind == "rest":
        properties = {"type": "rest", "uri": config.uri, "warehouse": config.warehouse}
    else:
        properties = _sql_catalog(config.uri.replace("sqlite:///", "jdbc:sqlite:", 1), config.warehouse)
    return {**properties, **file_io(config)}


def _sql_catalog(uri: str, warehouse: str) -> dict[str, str]:
    return {
        "catalog-impl": "org.apache.iceberg.jdbc.JdbcCatalog",
        "uri": uri,
        "warehouse": warehouse,
        "clients": "1",
        "jdbc.schema-version": "V1",
        "cache-enabled": "false",
        "io.manifest.cache-enabled": "false",
    }


def file_io(config: CatalogConfig) -> dict[str, str]:
    """How Spark reaches the files: Iceberg's S3 client with the S3 settings, or local files."""
    if not config.uses_s3:
        return _LOCAL_IO
    return {
        "io-impl": "org.apache.iceberg.aws.s3.S3FileIO",
        "client.region": config.s3_region,
        "s3.endpoint": config.s3_endpoint,
        "s3.access-key-id": config.s3_access_key_id,
        "s3.secret-access-key": config.s3_secret_access_key,
        "s3.path-style-access": "true" if config.s3_path_style else "false",
    }


def mounted_file_io(named_root: str, real_root: str) -> dict[str, str]:
    """Local files, with ``real_root`` standing where the table's metadata says ``named_root``.

    Hadoop's mount table does the mapping, so Spark still opens every file the metadata names
    by itself. A path outside ``named_root`` does not exist for it.
    """
    mounts = "hadoop.fs.viewfs.mounttable"
    return {
        **_LOCAL_IO,
        "hadoop.fs.file.impl": "org.apache.hadoop.fs.viewfs.ViewFileSystemOverloadScheme",
        "hadoop.fs.file.impl.disable.cache": "true",
        "hadoop.fs.viewfs.overload.scheme.target.file.impl": "org.apache.hadoop.fs.LocalFileSystem",
        f"{mounts}.default.name.key": "tidewater",
        f"{mounts}.tidewater.link.{named_root}": f"file://{real_root}",
    }


class SparkReader:
    """Reads one table state from its metadata file with Spark and the Iceberg runtime.

    ``io`` says how Spark reaches the files: ``file_io`` or ``mounted_file_io``. Spark has
    support for every delete format of v2 and v3, so whatever ends a read is a failed read,
    except a Spark that does not start: that says nothing about the table.
    """

    name = "spark"

    def __init__(self, process: SparkProcess, io: Mapping[str, str]) -> None:
        self._process = process
        self._catalog = {**_sql_catalog("jdbc:sqlite::memory:", "file:///unused"), **io}

    def read(self, state: TableState, snapshot_id: int | None = None) -> pa.Table:
        output = self._process.sandbox / "rows.arrow"
        request = {
            "op": "read",
            "catalog": self._catalog,
            "metadata": state.metadata_location,
            "snapshot": snapshot_id,
            "output": str(output),
        }
        result = self._process.ask(request)
        answer = _answer(result)
        if answer.get("status") != "ok":
            raise ReadFailedError(f"{self.name}: {answer.get('detail') or result.tails()}")
        with pa.OSFile(str(output)) as file:
            rows: pa.Table = pa.ipc.open_file(file).read_all()
        output.unlink()
        return rows


class SparkEngine:
    """The compaction baseline: ``rewrite_data_files``, then ``rewrite_position_delete_files``.

    Both run with their defaults. It serves the comparison of the benchmarks and does nothing
    but compact whole tables; ``warm_up`` keeps the start of the JVM out of the measured time.
    """

    name = "spark"

    def __init__(self, process: SparkProcess, config: CatalogConfig) -> None:
        self._process = process
        self._config = config
        self.version = process.warm_up()

    @staticmethod
    def discover(config: CatalogConfig, sandbox: Path, *, timeout_s: float = 600.0) -> SparkEngine:
        """Raises ``EnvironmentProblemError`` when Spark is not installed or does not start."""
        installation = SparkInstallation.find()
        return SparkEngine(SparkProcess(installation, sandbox, secrets=config.secrets(), timeout_s=timeout_s), config)

    def capabilities(self) -> frozenset[OpKind]:
        return frozenset({OpKind.COMPACT})

    def _execute(self, request: MaintenanceRequest) -> Outcome:
        if request.op is not OpKind.COMPACT or request.partitions is not None or request.options:
            reason = "the Spark baseline only compacts whole tables with the defaults of the procedures"
            return Outcome(request.op, OutcomeKind.UNSUPPORTED, reason=reason)
        asked = {
            "op": "compact",
            "name": self._config.catalog_name,  # a SQL catalog stores its tables under this name
            "catalog": catalog_properties(self._config),
            "table": request.table,
        }
        return classify(request.op, self._process.ask(asked))

    def start(self, request: MaintenanceRequest) -> MaintenanceRun:
        return BlackBoxRun(lambda: self._execute(request))
