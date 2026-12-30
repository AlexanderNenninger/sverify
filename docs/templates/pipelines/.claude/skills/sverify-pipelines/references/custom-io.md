# Your own sources and sinks, and credentials

Read from an API, a database or a folder of files, and write to anything,
with the same exactly-once writes and contracts as Delta and Iceberg.

## A source: `read(since)` returns new rows and a cursor

`from_query(fn, cursor_on=...)` covers the high-water-mark case: `fn(since)`
returns the rows whose `cursor_on` is above `since` (all of them when `since`
is None), and the next read starts from the greatest value read.

```python
import pyarrow as pa
import pyarrow.compute as pc
from ibis import _

import sverify as sv
from sverify.io import from_query

events = pa.table({"id": [1, 2], "ts": [10, 20], "amount": [30, 5]})


def events_after(since):
    return (
        events
        if since is None
        else events.filter(pc.call_function("greater", [events["ts"], since]))
    )


@sv.transform(requires={"events": [_.amount >= 0]}, ensures=[_.amount > 10])
def big(events):
    return events.filter(events.amount > 10)


node = big(from_query(events_after, cursor_on="ts", name="events"))
node.refresh()
events = pa.concat_tables([events, pa.table({"id": [3], "ts": [30], "amount": [50]})])
print(node.refresh())
# big:
#   events@v1→v2: 1 insert(s), 0 delete(s); Δ trusted as rows appended to events v1→v2, assuming rows only arrive with a greater ts; reads events in place at v2, its deletes found against the table it holds
# ...
```

Each read that changes something is a new version. The report repeats what
the batches assume; `refresh(audit=True)` reads `fn(None)` up to the cursor
and raises `sverify.errors.AuditError` where a row arrived late, below the
cursor. The first audit after a restart finds such a row only if the rows
that the sink stored would differ with it. Other helpers:

* `from_frame(fn, name=...)`: `fn()` returns the whole table on every
  refresh; each read is diffed against the last, so the change is exact.
* `from_files(path, format="parquet", name=...)`: the files new in a
  directory (local, `s3://`, ...) since the last refresh, appended.

For anything else, subclass `Source`. `read` returns a `Batch` (an Arrow
table, a Polars or pandas DataFrame) with a cursor and a kind: `"append"`
(new rows), `"snapshot"` (the whole table, diffed) or `"changes"` (rows
added, and `deletes=` rows removed):

```python
from sverify.io import Batch, Source


class Events(Source):
    """An append-only log read by offset: the offset lasts across restarts."""

    SCHEMA = pa.schema([("id", pa.int64()), ("ts", pa.int64()), ("amount", pa.int64())])

    def __init__(self, log):
        super().__init__("events", assumes="events are only appended", schema=self.SCHEMA)
        self.log = log

    def _table(self, rows):
        return pa.Table.from_pylist(rows, schema=self.SCHEMA)  # also an empty log

    def read(self, since):
        end = len(self.log)  # once: a producer may append meanwhile
        new = self.log[since or 0 : end]
        return Batch(table=self._table(new), cursor=end) if new else None

    def reread(self, cursor):
        return self._table(self.log[:cursor])  # the audit reads what was pinned

    def restore(self, cursor):
        if cursor > len(self.log):
            return None  # truncated: read everything again
        return self._table(self.log[:cursor])


class Prices(Source):
    """A price list fetched whole: the source diffs each fetch."""

    def __init__(self, fetch):
        super().__init__("prices")
        self.fetch = fetch

    def read(self, since):
        return Batch(table=self.fetch(), kind="snapshot")


prices = Prices(lambda: pa.table({"sku": ["a", "b"], "price": [3, 4]}))
print(prices.latest(), prices.snapshot().table.num_rows)
# 1 2
```

What such sources can and cannot promise:

* They have no metadata, so preconditions on them are checked on the rows.
* They keep the table as of the latest read in memory (joins and keys need
  it).
* A sink records each source's version and cursor. A source that
  implements `restore(cursor)`, the whole table as of a recorded cursor,
  resumes there after a restart: the stored nodes resume from their sinks
  and the first refresh reads `read(cursor)`. `from_query` and `from_files`
  implement it. The cursor is recorded if it has a JSON form (datetimes,
  dates, decimals, bytes and tuples are tagged).
* A source without `restore` has its sinks record a digest of its contents.
  After a restart, a first read with the recorded digest resumes there and
  writes nothing. Otherwise, as for a `restore` that returns None
  (the cursor's rows are gone), it is read in full again: its versions
  continue above the ones the job's sinks recorded, so the stored nodes
  reading it are recomputed and written once, never skipped by mistake.
* Give `schema=` too: building a node needs the schema, and without it a
  restarted source reads the whole table once before it restores.
* A table format with statistics and a change feed implements the full
  `sverify.io.VersionedSource` protocol instead (`schema`, `latest`,
  `snapshot`, `changes`), building its results with `Snapshot` and
  `SourceBatch.unchanged`, `.from_changes` and `.from_snapshot`.
* An Arrow Flight server is a source already:
  `sverify.io.flight.FlightSource(location, "samples")` (the `flight` extra)
  reads the batches appended since the last refresh, assuming the server
  numbers them in order of arrival. `schema=` proves contracts without asking
  the server, and `credentials=` sends them (a bearer token, for one). Without
  `schema=`, building the node reads the stream once for its schema, and a server
  that holds no batch yet raises `ValueError`: give `schema=` to a restartable job.

## A sink: `write(change)`, and `contract()` for exactly once

`Sink.write` gets a `SinkChange`: `inserts` and `deletes` since the last
write (Arrow tables), or with `replace` the whole `table`, and the
`contract` to record. sverify skips a state whose `contract.epoch` the sink
has already committed, unless another plan committed it (`contract.plan`
differs) or it was computed from other tables (a source dropped and created
again: a lower version, or another id in `contract.table_ids`): then it
hands `write` the whole table with `replace`. `contract()` reads the last contract back from the
sink, so that holds across restarts too; without it, sverify remembers for
the life of the process. If two processes may refresh the same sink, make
`write` fail for the second one to commit: raise
`sverify.errors.ConcurrentWriteError` when the sink no longer holds what
`contract()` returned. If the sink then holds the state this refresh was
writing, the refresh reports it as already committed; otherwise it reads the
sink and the sources again and tries once more, and the error reaches the
caller if that fails too or the sink holds another plan's state.

```python
import json
from pathlib import Path

from sverify.io import Contract, Sink, StaticSource


class JsonLines(Sink):
    """Each state as a JSON lines file, with the contract beside it."""

    def __init__(self, path):
        super().__init__(Path(path).stem, location=str(path))
        self.path = Path(path)
        self.record = self.path.with_suffix(".contract.json")

    def contract(self, version=None):
        if not self.record.exists():
            return None
        return Contract.from_json(self.record.read_text())

    def write(self, change):
        rows = change.table.to_pylist()
        # The old contract goes first: after a crash between the two writes there is
        # none, and the next refresh writes the whole file.
        self.record.unlink(missing_ok=True)
        self.path.write_text("".join(json.dumps(r) + "\n" for r in rows))
        # The contract goes last and whole: a partial file would fail every `contract()`.
        tmp = self.record.with_suffix(".tmp")
        tmp.write_text(change.contract.to_json())
        tmp.replace(self.record)


orders = StaticSource(pa.table({"id": [1, 2], "ts": [1, 2], "amount": [30, 5]}), name="events")
stored = big(orders).write(JsonLines("big.jsonl"))
print(stored.refresh().writes[0])
# big from events@v0: overwrite, 1 row(s) written, 0 deleted
print(big(orders).write(JsonLines("big.jsonl")).refresh().writes[0])  # a restarted job
# big from events@v0: already committed
```

* `sink_from(fn, name=...)` hands the whole table to `fn` whenever it
  changes: `node.write(sink_from(lambda t: t.to_pandas().to_csv("out.csv"),
  name="out"))`.
* `change.schema` has the columns the node proves NOT NULL as not nullable.
  Store `change.contract.checks` as constraints where the target has them.
* Nodes reading a stored node read what this process wrote, with its exact
  changes; override `source()` to have them read the sink instead.
* A restarted job computes a custom sink's node again, and `contract()` only
  decides whether the write is skipped. To resume from the sink instead,
  implement `contract()` and `source()` and set `writes_atomically = True` on
  the class. That promises two things: each write commits its rows and its
  contract together, and nothing else writes the table. If either is false,
  the node's state is wrong and no error says so.
* `write` may return a `sverify.io.SinkWrite` to report its own mode and
  version; None reports `"overwrite"` or `"update"`.

## Credentials and storage

sverify stores no credentials: a pipeline names them, and sverify reads the
values when a table is opened. Reports, contract records, exports, logs and
errors show names only. Never write a secret's value into a pipeline.

* The default chain first (S3, GCS, Azure): with no options, delta-rs
  reads environment variables (`AWS_REGION`, `AWS_ACCESS_KEY_ID`, ...),
  `~/.aws` profiles, instance or pod roles, or a CI job's OIDC login.
* A secret by name: `sverify.io.Secret("env:NAME")`, `"file:/path"`,
  `"bao:kv/path#field"` (OpenBao; `vault:` for Vault), `"aws-sm:id"`,
  `"gcp-sm:projects/p/secrets/s"`, `"azure-kv:vault/name"`,
  `"keychain:service/account"`, or a bare name that
  `[tool.sverify.secrets.names]` in `pyproject.toml` maps (else the
  environment variable: `flight-token` reads `FLIGHT_TOKEN`).
* Delta: `storage_options=Storage(credentials="lake")` (the secret's
  fields are the options), a mapping whose values are `Secret`s, or a
  `Storage` holding a function that returns fresh options. `writes=` and
  `reads=` declare the prefixes the credential may touch; `sverify check`
  warns about a sink outside them.
* Flight: `FlightSource(..., credentials="flight-token")`.
* Iceberg (REST, Glue, ...): the pyiceberg catalog holds them:
  `load_catalog("lake", **Storage({"token": Secret("bao:kv/rest#token")}).options())`,
  `~/.pyiceberg.yaml` or `PYICEBERG_*` variables.
* Files (`from_files`): the filesystem `path`'s URI names, with its
  default chain, or `filesystem=` a `pyarrow.fs.FileSystem`.
* Your own source or sink: pass `credentials=` to `Source`, `Sink`,
  `from_query`, `from_frame`, `from_files` or `sink_from`, as secret names
  or a `Storage` with its `reads=` and `writes=` scope, and read a value
  inside your code with `Secret("name").value()`. `node.credentials()` lists
  what each table declares, by name, for reading or writing; sverify can't
  see what your code opens.

```python
from sverify.io import DeltaSink, DeltaSource, Storage


def s3_options():
    # Fetch short-lived credentials here, e.g. from boto3 or a vault.
    return {"AWS_REGION": "eu-central-1"}


s3 = Storage(s3_options)
orders_s3 = DeltaSource("s3://lake/orders", storage_options=s3)  # nothing opened yet
paid_s3 = DeltaSink("s3://lake/paid", storage_options=s3)
print(s3, Storage({"AWS_SECRET_ACCESS_KEY": "..."}))
# Storage(s3_options) Storage(AWS_SECRET_ACCESS_KEY)
```

```yaml
# ~/.pyiceberg.yaml: an Iceberg REST catalog with a token
catalog:
  lake:
    uri: https://catalog.example.com
    token: <from your secret store>
```
