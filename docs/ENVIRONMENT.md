# Environment

Versions installed for this run on 2026-12-04. Nothing here needs root or Docker.

## Machine

AMD Ryzen 7 7840HS, 6 cores visible to WSL2 (Linux 6.6.87.2-microsoft-standard-WSL2),
11 GB memory, ext4 virtual disk.

## Tools

| Tool | Version | How installed |
|---|---|---|
| Go | 1.27.4 | already present |
| Node | 26.14.0 (npm 11.21.3) | already present |
| git | 2.43.0 | already present |
| GNU Make | 4.3 | already present |
| uv | 0.13.10 | already present (`~/.local/bin`) |
| Python | 3.13.18 | `uv python install 3.13` |
| PostgreSQL | 19.0 | `micromamba create -p ~/.local/opt/postgres -c conda-forge postgresql` (micromamba 2.10.0 in `~/.local/opt/micromamba`) |
| Lakekeeper | 0.15.1 | release binary into `~/.local/opt/lakekeeper`, checksum in `tools/checksums.txt` |
| versitygw | 1.11.0 | `GOBIN=~/.local/bin go install github.com/versity/versitygw/cmd/versitygw@v1.11.0` |
| Zamboni | 0.8.1 | `uv venv ~/.local/opt/zamboni-venv` then `uv pip install iceberg-zamboni` (brings PyIceberg 0.12.0, DuckDB 2.0.1, pyarrow 26.0.1) |
| Chromium for Playwright | Playwright 1.65.2 | `npx playwright install chromium` |

## Python packages (exact pins in `pyproject.toml`, hashes in `uv.lock`)

pyiceberg 0.12.0 (with pyiceberg-core 0.10.1), pyarrow 26.0.1, duckdb 2.0.1 (iceberg extension
f979b5b28a, downloaded by DuckDB on first `INSTALL iceberg`), hypothesis 6.170.28,
import-linter 2.17, pyroaring 1.2.0.

## Playwright system libraries

Chromium needs `libnspr4`, `libnss3` and `libasound2`, which are not installed system-wide.
They were unpacked without root from Ubuntu packages into
`~/.cache/ms-playwright/syslibs/root` (`apt-get download <package>` then `dpkg -x <deb> <dir>`).
`make e2e` and `make screenshots` add that directory to `LD_LIBRARY_PATH`.

## Installed during Phase 1

| Tool | Version | How installed |
|---|---|---|
| Stock PyIceberg environment | 0.12.0 | `uv venv ~/.local/opt/pyiceberg-venv` then `uv pip install "pyiceberg[pyarrow,pyiceberg-core]==0.12.0"`; `uv run python tools/pyiceberg_environment.py` creates it |
| iceberg-go CLI | 0.8.0 | `GOBIN=~/.local/bin go install github.com/apache/iceberg-go/cmd/iceberg@v0.8.0` (the build takes several minutes) |

## Spark (optional)

Installed on 2026-12-22 under `~/.local/opt`. No gate needs it; `tidewater doctor` says whether it is
complete, and `tools/checksums.txt` has the hashes and URLs (ADR 0133).

| Part | Version | Source and check before unpacking |
|---|---|---|
| Temurin JDK | 21.0.13.1+2 | was already present in `jdk-21.0.13.1+2`; the release archive from github.com/adoptium matched its published SHA-256, and the directory is identical to the content of that archive |
| Spark | 4.0.5 (`spark-4.0.5-bin-hadoop3`) | downloads.apache.org; published SHA-512 and PGP signature |
| `iceberg-spark-runtime-4.0_2.13` | 1.12.0 | Maven Central; published SHA-256 and PGP signature |
| `iceberg-aws-bundle` | 1.12.0 | Maven Central; published SHA-256 and PGP signature |
| `sqlite-jdbc` | 3.55.0.0 | Maven Central; published SHA-256 |

To install: check each file, unpack the two archives in `~/.local/opt` and put the jars beside them.
