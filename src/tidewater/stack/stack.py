"""The local service stack of the engine tier.

``Stack.up`` starts PostgreSQL, versitygw (S3 over a local directory) and Lakekeeper (the
Iceberg REST catalog) as child processes, then the counting S3 proxy and the catalog proxy
as threads of the calling process. Clients never talk to versitygw or Lakekeeper directly:
each kind of client gets its own proxy listener so its requests are attributed to it.
"""

from __future__ import annotations

import http.client
import json
import re
import shutil
import signal
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote

from tidewater.core.errors import EnvironmentProblemError, UsageError
from tidewater.core.protocols import Clock, Meter
from tidewater.stack.catalog_proxy import CatalogProxy
from tidewater.stack.config import CATALOG_CLIENTS, Binaries, StackConfig, StackPorts, find_binaries
from tidewater.stack.forward import LOCALHOST
from tidewater.stack.process import ServiceProcess, ServiceSpec, base_environment, run_to_completion, wait_until
from tidewater.stack.proxy import S3Proxy

_CATALOG = "catalog"
"""The S3 proxy listener Lakekeeper itself uses. It has no counterpart on the catalog proxy."""
_DATABASE = "lakekeeper"
_DB_USER = "tw"
_PROJECT_ID = "00000000-0000-0000-0000-000000000000"
_WAREHOUSE_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
_SERVICES: tuple[str, ...] = ("postgres", "versitygw", "lakekeeper")


@dataclass(frozen=True, slots=True)
class Warehouse:
    """One scenario's warehouse: a Lakekeeper warehouse on its own bucket directory."""

    name: str
    warehouse_id: str
    bucket: str
    key_prefix: str
    bucket_dir: Path


@dataclass(frozen=True, slots=True)
class Endpoints:
    """What one kind of client needs to reach the stack through its own proxy listeners."""

    client: str
    catalog_uri: str
    s3_endpoint: str
    access_key_id: str
    secret_access_key: str = field(repr=False)
    region: str


@dataclass(frozen=True, slots=True)
class StackStatus:
    """Which services are running, and whether the in-process proxies are listening."""

    services: Mapping[str, bool]
    proxies: bool
    ports: StackPorts | None

    @property
    def up(self) -> bool:
        return self.proxies and all(self.services.values())


def http_json(port: int, method: str, path: str, body: Mapping[str, Any] | None = None) -> tuple[int, Any]:
    """One JSON request to a service on localhost. Returns (status, parsed body or None)."""
    connection = http.client.HTTPConnection(LOCALHOST, port, timeout=30)
    try:
        payload = None if body is None else json.dumps(body)
        connection.request(method, path, body=payload, headers={"Content-Type": "application/json"})
        response = connection.getresponse()
        text = response.read().decode(errors="replace")
    finally:
        connection.close()
    try:
        return response.status, json.loads(text) if text else None
    except ValueError:
        return response.status, text


def _local(port: int) -> str:
    return f"http://{LOCALHOST}:{port}"


def _answers(port: int, path: str, *, ok_only: bool) -> bool:
    try:
        status, _ = http_json(port, "GET", path)
    except (OSError, http.client.HTTPException):
        return False
    return status == 200 or not ok_only


class Stack:
    """Start, inspect and stop the local services. ``up`` and ``down`` are idempotent."""

    def __init__(self, config: StackConfig, meter: Meter, clock: Clock, *, binaries: Binaries | None = None) -> None:
        self.config = config
        self._binaries = binaries
        self._meter = meter
        self._clock = clock
        self._ports: StackPorts | None = None
        self._services: dict[str, ServiceProcess] = {}
        self._s3_proxy: S3Proxy | None = None
        self._catalog_proxy: CatalogProxy | None = None
        self._warehouses: dict[str, Warehouse] = {}

    def __enter__(self) -> Stack:
        self.up()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.down()

    @property
    def ports(self) -> StackPorts:
        if self._ports is None:
            raise UsageError("the stack is not up")
        return self._ports

    @property
    def s3_proxy(self) -> S3Proxy:
        if self._s3_proxy is None:
            raise UsageError("the stack is not up")
        return self._s3_proxy

    @property
    def catalog_proxy(self) -> CatalogProxy:
        if self._catalog_proxy is None:
            raise UsageError("the stack is not up")
        return self._catalog_proxy

    def _environment(self) -> dict[str, str]:
        return base_environment(self.config.state_root)

    def _specs(self, binaries: Binaries, ports: StackPorts) -> dict[str, ServiceSpec]:
        root = self.config.state_root
        database_url = f"postgres://{_DB_USER}@{LOCALHOST}:{ports.postgres}/{_DATABASE}"
        postgres_argv = [
            str(binaries.postgres),
            *("-D", str(root / "pgdata"), "-p", str(ports.postgres)),
            *("-c", f"listen_addresses={LOCALHOST}", "-c", "unix_socket_directories="),
            *("-c", "fsync=off", "-c", "synchronous_commit=off", "-c", "full_page_writes=off"),
        ]
        gateway_env = {"ROOT_ACCESS_KEY": self.config.access_key_id, "ROOT_SECRET_KEY": self.config.secret_access_key}
        gateway_argv = [str(binaries.versitygw), "--port", f"{LOCALHOST}:{ports.s3}", "posix", str(root / "s3root")]
        catalog_env = {
            "LAKEKEEPER__PG_DATABASE_URL_READ": database_url,
            "LAKEKEEPER__PG_DATABASE_URL_WRITE": database_url,
            "LAKEKEEPER__PG_ENCRYPTION_KEY": "local-test-key",
            "LAKEKEEPER__LISTEN_PORT": str(ports.lakekeeper),
            "LAKEKEEPER__METRICS_PORT": str(ports.lakekeeper_metrics),
            "LAKEKEEPER__BIND_IP": LOCALHOST,
        }
        env = self._environment()
        return {
            "postgres": ServiceSpec("postgres", postgres_argv, env, stop_signal=signal.SIGINT),
            "versitygw": ServiceSpec("versitygw", gateway_argv, {**env, **gateway_env}),
            "lakekeeper": ServiceSpec("lakekeeper", [str(binaries.lakekeeper), "serve"], {**env, **catalog_env}),
        }

    def _handle(self, name: str) -> ServiceProcess:
        """The service started by this object, else a handle that finds it by its pid file."""
        known = self._services.get(name)
        if known is not None:
            return known
        return ServiceProcess(ServiceSpec(name, [name]), self.config.state_root, self._clock)

    def _start(self, spec: ServiceSpec, healthy: Callable[[], bool]) -> None:
        service = ServiceProcess(spec, self.config.state_root, self._clock, tie_to_parent=self.config.tie_to_parent)
        self._services[spec.name] = service
        service.start()
        ready = wait_until(self._clock, self.config.startup_timeout_s, lambda: healthy() or not service.running())
        if not ready or not service.running() or not healthy():
            raise EnvironmentProblemError(
                f"{spec.name} did not become healthy within {self.config.startup_timeout_s:.0f} s; "
                f"log tail: {service.log_tail()}"
            )

    def _setup(self, name: str, argv: list[str], env: Mapping[str, str], *, tolerate: str | None = None) -> None:
        result = run_to_completion(name, argv, env, self.config.state_root, self.config.setup_timeout_s)
        if result.returncode != 0 and not (tolerate and tolerate in result.stderr):
            raise EnvironmentProblemError(f"{name} failed with status {result.returncode}: {result.stderr[-2000:]}")

    def _start_postgres(self, binaries: Binaries, spec: ServiceSpec, ports: StackPorts) -> None:
        env = self._environment()
        data = self.config.state_root / "pgdata"
        if not (data / "PG_VERSION").is_file():
            self._setup(
                "initdb", [str(binaries.initdb), "-D", str(data), "-U", _DB_USER, "--auth=trust", "-E", "UTF8"], env
            )
        address = ["-h", LOCALHOST, "-p", str(ports.postgres)]
        ready = [str(binaries.pg_isready), *address, "-U", _DB_USER, "-d", "postgres"]
        self._start(spec, lambda: run_to_completion("pg_isready", ready, env, data, 10).returncode == 0)
        self._setup(
            "createdb", [str(binaries.createdb), *address, "-U", _DB_USER, _DATABASE], env, tolerate="already exists"
        )

    def _start_catalog(self, binaries: Binaries, spec: ServiceSpec, ports: StackPorts) -> None:
        self._setup("lakekeeper migrate", [str(binaries.lakekeeper), "migrate"], spec.env)
        self._start(spec, lambda: _answers(ports.lakekeeper, "/health", ok_only=True))
        status, info = http_json(ports.lakekeeper, "GET", "/management/v1/info")
        if status != 200 or not isinstance(info, dict):
            raise EnvironmentProblemError(f"lakekeeper info request failed with status {status}: {info}")
        if not info.get("bootstrapped"):
            status, body = http_json(
                ports.lakekeeper, "POST", "/management/v1/bootstrap", {"accept-terms-of-use": True}
            )
            if status != 204:
                raise EnvironmentProblemError(f"lakekeeper bootstrap failed with status {status}: {body}")

    def _start_proxies(self, ports: StackPorts) -> None:
        self._s3_proxy = S3Proxy((LOCALHOST, ports.s3), self._meter, clock=self._clock)
        self._catalog_proxy = CatalogProxy((LOCALHOST, ports.lakekeeper))
        self._s3_proxy.add_listener(_CATALOG, ports.s3_proxy[_CATALOG])
        for client in CATALOG_CLIENTS:
            self.open_client(client, s3_port=ports.s3_proxy[client], catalog_port=ports.catalog_proxy[client])

    def open_client(self, client: str, *, s3_port: int = 0, catalog_port: int = 0) -> Endpoints:
        """Give ``client`` its own listener on both proxies, or on neither when one cannot listen.

        Port 0 lets the system choose, at the moment the port is bound.
        """
        s3, catalog = self.s3_proxy, self.catalog_proxy
        port = s3.add_listener(client, s3_port)
        try:
            catalog.add_listener(client, catalog_port)
        except EnvironmentProblemError:
            s3.remove_listener(client)
            raise
        catalog.set_endpoint_rewrite(client, _local(s3.ports[_CATALOG]), _local(port))
        return self.endpoints(client)

    def hang_up(self, client: str) -> None:
        """Cut everything ``client`` has open on both proxies and end its holds. It can connect again."""
        self.s3_proxy.hang_up(client)
        self.catalog_proxy.hang_up(client)

    def close_client(self, client: str) -> None:
        """Close the listeners of ``client`` with its connections, holds and faults."""
        try:
            self.s3_proxy.remove_listener(client)
        finally:
            self.catalog_proxy.remove_listener(client)

    def up(self) -> None:
        """Start everything that is not running yet. On failure, stop what was started."""
        if self._s3_proxy is not None and self._catalog_proxy is not None:
            return
        binaries = self._binaries or find_binaries()
        ports = self.config.resolve_ports()
        specs = self._specs(binaries, ports)
        (self.config.state_root / "s3root").mkdir(parents=True, exist_ok=True)
        started = False
        try:
            self._start_postgres(binaries, specs["postgres"], ports)
            self._start(specs["versitygw"], lambda: _answers(ports.s3, "/", ok_only=False))
            self._start_proxies(ports)
            self._start_catalog(binaries, specs["lakekeeper"], ports)
            self._ports = ports
            started = True
        finally:
            if not started:
                self.down()

    def down(self) -> None:
        """Stop the proxies and every service, including ones started by an earlier process."""
        if self._s3_proxy is not None:
            self._s3_proxy.stop()
        if self._catalog_proxy is not None:
            self._catalog_proxy.stop()
        self._s3_proxy = None
        self._catalog_proxy = None
        for name in reversed(_SERVICES):
            self._handle(name).stop(self.config.shutdown_timeout_s)
        self._services = {}
        self._warehouses = {}
        self._ports = None

    def status(self) -> StackStatus:
        running = {name: self._handle(name).running() for name in _SERVICES}
        return StackStatus(running, self._s3_proxy is not None and self._catalog_proxy is not None, self._ports)

    def endpoints(self, client: str) -> Endpoints:
        """Catalog URI and S3 endpoint of the proxy listeners labelled ``client``."""
        catalog_ports = self.catalog_proxy.ports
        if client not in catalog_ports:
            raise UsageError(f"unknown client {client!r}; known: {sorted(catalog_ports)}")
        return Endpoints(
            client=client,
            catalog_uri=f"{_local(catalog_ports[client])}/catalog",
            s3_endpoint=_local(self.s3_proxy.ports[client]),
            access_key_id=self.config.access_key_id,
            secret_access_key=self.config.secret_access_key,
            region=self.config.region,
        )

    def create_warehouse(self, name: str) -> Warehouse:
        """Create a bucket directory and a Lakekeeper warehouse on it.

        The warehouse's storage endpoint is the ``catalog`` listener of the S3 proxy, so the
        catalog's own object-store requests are counted under that label.
        """
        if not _WAREHOUSE_NAME.fullmatch(name):
            raise UsageError(f"warehouse name {name!r} must match {_WAREHOUSE_NAME.pattern}")
        ports = self.ports
        bucket = f"tw-{name}"
        bucket_dir = self.config.state_root / "s3root" / bucket
        if name in self._warehouses or bucket_dir.exists():
            raise UsageError(f"warehouse {name!r} already exists")
        bucket_dir.mkdir(parents=True)
        request = self._warehouse_request(name, bucket)
        status, body = http_json(ports.lakekeeper, "POST", "/management/v1/warehouse", request)
        if status != 201 or not isinstance(body, dict):
            shutil.rmtree(bucket_dir, ignore_errors=True)
            raise EnvironmentProblemError(f"creating warehouse {name!r} failed with status {status}: {body}")
        warehouse = Warehouse(name, str(body["warehouse-id"]), bucket, "wh", bucket_dir)
        self._warehouses[name] = warehouse
        return warehouse

    def _warehouse_request(self, name: str, bucket: str) -> dict[str, Any]:
        """The Lakekeeper request that creates warehouse ``name`` on ``bucket`` behind the S3 proxy."""
        return {
            "warehouse-name": name,
            "project-id": _PROJECT_ID,
            "storage-profile": {
                "type": "s3",
                "bucket": bucket,
                "key-prefix": "wh",
                "region": self.config.region,
                "endpoint": _local(self.ports.s3_proxy[_CATALOG]),
                "path-style-access": True,
                "flavor": "s3-compat",
                "sts-enabled": False,
                "remote-signing-enabled": False,
            },
            "storage-credential": {
                "type": "s3",
                "credential-type": "access-key",
                "aws-access-key-id": self.config.access_key_id,
                "aws-secret-access-key": self.config.secret_access_key,
            },
            "delete-profile": {"type": "hard"},
        }

    def drop_warehouse(self, name: str) -> None:
        """Delete the Lakekeeper warehouse with everything in it and wipe its bucket directory."""
        warehouse = self._warehouses.pop(name, None)
        if warehouse is None:
            raise UsageError(f"unknown warehouse {name!r}")
        try:
            self._empty_warehouse(warehouse)
            path = f"/management/v1/warehouse/{warehouse.warehouse_id}?force=true"
            status, body = http_json(self.ports.lakekeeper, "DELETE", path)
            if status not in (200, 204):
                raise EnvironmentProblemError(f"dropping warehouse {name!r} failed with status {status}: {body}")
        finally:
            shutil.rmtree(warehouse.bucket_dir, ignore_errors=True)

    def _empty_warehouse(self, warehouse: Warehouse) -> None:
        """Drop every namespace with its tables. Files are not purged here; the bucket is wiped."""
        base = f"/catalog/v1/{warehouse.warehouse_id}/namespaces"
        status, listing = http_json(self.ports.lakekeeper, "GET", f"{base}?pageSize=1000")
        if status != 200 or not isinstance(listing, dict):
            raise EnvironmentProblemError(f"listing namespaces of {warehouse.name!r} failed with status {status}")
        for levels in listing.get("namespaces", []):
            encoded = quote("\x1f".join(levels), safe="")
            status, body = http_json(self.ports.lakekeeper, "DELETE", f"{base}/{encoded}?recursive=true&force=true")
            if status not in (200, 204):
                raise EnvironmentProblemError(f"dropping namespace {levels} failed with status {status}: {body}")
