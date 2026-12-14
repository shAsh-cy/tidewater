# 0092: A static guard keeps the wall clock and loose randomness out of the model tier

Status: accepted

## Context

CONTRIBUTING.md forbids `time.time()`, `uuid.uuid4()`, `random` and `datetime.now()` in
library code. The rule was kept by review. The date-shift test (ADR 0091) finds a leak that
reaches a result; a check of the source finds one before it does.

## Decision

`tools/check_determinism.py` runs in the fast gate. It parses every Python file under
`src/tidewater/harness/`, `src/tidewater/core/` and `src/tidewater/store/` (without
`store/s3.py`, which only the engine tier uses) with the `ast` module and reports every
reference to:

- `time.time`, `time.time_ns`, `time.monotonic`, `time.monotonic_ns`;
- `datetime.datetime.now`, `utcnow`, `today`, and `datetime.date.today`;
- `uuid.uuid1`, `uuid.uuid4`, `os.urandom`;
- any name of the modules `random` and `secrets`, except the class `random.Random`, which
  the caller seeds.

Names are resolved through the imports of the file, so `import time as t`, `from time
import time` and `from datetime import datetime as d` are found, and a reference without a
call (`default_factory=uuid.uuid4`) counts. `time.perf_counter` and `time.sleep` are not
reported: the first measures a duration, the second waits.

A reference is accepted only when `tools/determinism_allowlist.txt` names its file and the
banned name with a reason. An entry without a reason fails, and so does an entry that no
longer matches anything, so the list cannot outlive what it excuses. Today it holds the
three references of `store/clock.py`, the real clock and id source.

## What the guard does not see

- A call made inside a dependency. PyIceberg's own clock reads are handled in
  `iceberg/compat.py` (ADR 0090) and watched by the date-shift test.
- A name reached through `getattr`, `importlib` or an alias assigned from another name.
- File times taken from the file system (`stat`), which are not calls of the listed names.
  The local store reads them; the model tier wraps it in `VirtualClockStore`.
- Paths outside the three directories: the engine, the catalog layer, the adapters and the
  command line. They take the clock as an argument; ADR 0093 says how that is tested.
