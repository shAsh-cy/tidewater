"""Driver that holds one Spark session. Executed in a sandbox, not imported by Tidewater.

It serves requests until its stdin ends: one JSON object per line in, one per line out, as
``pyiceberg_driver.py`` does. ``argv[1]`` is a JSON object with the settings of the session;
it holds no secret, because catalog properties arrive in the requests. It needs the standard
library, pyarrow, and the PySpark that ``SPARK_HOME`` brings along.

``read`` registers a metadata file in a catalog that lives in the memory of the session,
writes the rows of one snapshot to an Arrow file and takes the table out of that catalog
again. It writes nothing to the table. ``compact`` runs Iceberg's two Spark procedures,
``rewrite_data_files`` and ``rewrite_position_delete_files``, with their defaults.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

_CATALOG_CLASS = "org.apache.iceberg.spark.SparkCatalog"
_READS = "reads"


def sql_text(value: str) -> str:
    """A Spark SQL string literal. Spark reads backslash escapes inside quotes."""
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def quoted(table: str) -> str:
    return ".".join(f"`{part.replace('`', '``')}`" for part in table.split("."))


def message_of(error: BaseException) -> str:
    """The error in one or two lines: a Java error and its root cause without the stack."""
    java = getattr(error, "java_exception", None) or getattr(error, "_origin", None)
    if java is None:
        return f"{type(error).__name__}: {error}"
    first = root = java
    while (cause := root.getCause()) is not None:
        root = cause
    texts = dict.fromkeys(str(found.toString()).split("\n", 1)[0] for found in (first, root))
    return "; caused by ".join(texts)


class SparkDriver:
    """One Spark session, and the name it gave to each set of catalog properties."""

    def __init__(self, settings: dict[str, str]) -> None:
        from pyspark.sql import SparkSession  # type: ignore[import-not-found]  # noqa: PLC0415 - comes with SPARK_HOME, on the path once main has run

        builder = SparkSession.builder
        for key, value in settings.items():
            builder = builder.config(key, value)
        self._spark = builder.getOrCreate()
        self._catalogs: dict[str, str] = {}

    def _catalog(self, request: dict[str, Any]) -> str:
        """The name of the catalog with the request's properties; configured at its first use."""
        properties = request["catalog"]
        known = json.dumps(properties, sort_keys=True)
        if known not in self._catalogs:
            name = request.get("name", f"catalog{len(self._catalogs)}")
            self._spark.conf.set(f"spark.sql.catalog.{name}", _CATALOG_CLASS)
            for key, value in properties.items():
                self._spark.conf.set(f"spark.sql.catalog.{name}.{key}", value)
            self._catalogs[known] = name
        return self._catalogs[known]

    def version(self, _request: dict[str, Any]) -> dict[str, Any]:
        iceberg = self._spark.sparkContext._jvm.org.apache.iceberg.IcebergBuild.version()
        return {"status": "ok", "version": f"{self._spark.version} with Iceberg {iceberg}"}

    def read(self, request: dict[str, Any]) -> dict[str, Any]:
        import pyarrow as pa  # noqa: PLC0415 (a broken environment is reported as an answer)

        catalog = self._catalog(request)
        table = f"{catalog}.{_READS}.state"
        self._spark.sql(f"CREATE NAMESPACE IF NOT EXISTS {catalog}.{_READS}")
        self._spark.sql(
            f"CALL {catalog}.system.register_table("
            f"table => {sql_text(table)}, metadata_file => {sql_text(request['metadata'])})"
        )
        try:
            snapshot = request["snapshot"]
            travel = "" if snapshot is None else f" VERSION AS OF {int(snapshot)}"
            rows = self._spark.sql(f"SELECT * FROM {table}{travel}").toArrow()  # noqa: S608 (fixed names and an integer)
        finally:
            self._spark.sql(f"DROP TABLE {table}")
        with pa.ipc.new_file(request["output"], rows.schema) as writer:
            writer.write_table(rows)
        return {"status": "ok"}

    def compact(self, request: dict[str, Any]) -> dict[str, Any]:
        catalog = self._catalog(request)
        table = sql_text(f"{catalog}.{quoted(request['table'])}")
        found: dict[str, int] = {}
        for procedure in ("rewrite_data_files", "rewrite_position_delete_files"):
            result = self._spark.sql(f"CALL {catalog}.system.{procedure}(table => {table})").first()
            found |= {name: int(value) for name, value in result.asDict().items()}
        detail = ", ".join(f"{name} {value}" for name, value in found.items())
        changed = found["rewritten_data_files_count"] or found["rewritten_delete_files_count"]
        return {"status": "committed" if changed else "nothing-to-do", "detail": detail}

    def answer(self, request: dict[str, Any]) -> dict[str, Any]:
        """The answer to one request. Whatever Spark raises ends the request, not the session."""
        operations = {"version": self.version, "read": self.read, "compact": self.compact}
        try:
            return operations[request["op"]](request)
        except Exception as error:  # noqa: BLE001 - every error is an answer
            return {"status": "failed", "detail": message_of(error)}


def main() -> int:
    # The JVM inherits this process's stdout. The answers get a descriptor of their own, and
    # whatever else is printed goes to stderr.
    answers = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)
    python = Path(os.environ["SPARK_HOME"]) / "python"
    sys.path[:0] = [str(python), *(str(path) for path in sorted((python / "lib").glob("py4j-*-src.zip")))]
    driver = SparkDriver(json.loads(sys.argv[1]))
    for line in sys.stdin:
        print(json.dumps(driver.answer(json.loads(line))), file=answers, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
