"""Arrow Flight: `FlightSource` reads a table of a numbered batch log, and
`FlightLog` is a small server that keeps one.

The protocol, which any Flight server can implement:

* `do_put` to the descriptor path `[table]` appends record batches to the
  table. The server numbers each batch it receives, with one counter across
  tables, keeps them in that order, and answers each with
  `{"seq": n}` as app metadata.
* `do_get` with the ticket `{"table": t, "after": n, "until": m}` (JSON;
  `after` and `until` may be null or left out) streams the batches of `t`
  numbered in `(n, m]`, in order, each with `{"seq": s}` as app metadata.
  The stream's schema metadata has `floor`, the lowest number the server
  still holds for `t` (the next number to come if it holds none), and may
  have `log`, the identity the server chose when it started (a server that
  numbers its batches from 1 again after a restart must choose a new one).
  A table nothing was sent to yet streams no batches.
* The server drops only whole batches, and only below its floor: the
  batches past its retention.

`FlightSource`'s cursor is `{"seq": n, "floor": f}`, and `"log": id` when the
server names one: the number of the last batch read, the floor it was read at
and the log it was read from. A source whose cursor names another log than
the server's, or none where the server names one, raises: the numbers mean
another log's batches. A refresh asks for the batches after
`n` and appends them; the batches it holds that are now below the floor come
back as deletes, so the source holds the server's window of rows. The
batches are registered with the engine as they arrived, without a copy.

Needs `pyarrow` built with Flight, as the PyPI wheels are:
`pip install 'sverify[flight]'`.
"""

from __future__ import annotations

import json
import threading
import uuid
from collections.abc import Iterator
from typing import Any

import pyarrow as pa

try:
    import pyarrow.flight as fl
except ImportError as e:  # pragma: no cover - pyarrow built without Flight
    raise ImportError(
        "sverify.io.flight needs pyarrow with Flight: pip install 'sverify[flight]'"
    ) from e

from sverify.io._common import public_uri
from sverify.io._secrets import Secret, refuse_cleartext
from sverify.io._source import Batch, Source

ASSUMES = (
    "the Flight server numbers batches in order of arrival, never changes one, "
    "drops only whole batches below its floor, and names a new log (`log`) "
    "when it numbers batches from 1 again"
)


def _meta(seq: int) -> pa.Buffer:
    return pa.py_buffer(json.dumps({"seq": seq}).encode())


class FlightSource(Source):
    """A table of a numbered batch log on an Arrow Flight server, such as
    `FlightLog` (the module's docstring has the protocol).

    The cursor is `{"seq": n, "floor": f}`, the number of the last batch
    read, the server's floor at that read and, where the server names its
    log, the log's identity. Each refresh streams the
    batches after `n` (`do_get`) and appends them; the batches below the
    server's floor, dropped past its retention, come back as deletes. A
    restarted job resumes at a cursor its sink recorded (`restore`) unless
    the server dropped batches since: their rows can't be read as deletes
    any more, so the job reads the whole log again. The refresh report
    states what this rests on: the server numbers batches in order of
    arrival, never changes one, drops only whole batches below its
    floor, and names a new log when it numbers batches from 1 again.
    `refresh(audit=True)` reads the batches up to the cursor again and
    compares.

    Args:
        location: The server, such as `"grpc://pi3:8815"`.
        table: The table's name on the server.
        name: The table's name in the plans that read it. Default: `table`.
        schema: The table's schema. With it, contracts are proved without
            asking the server, and a log that starts empty works. Default:
            the first batch's.
        credentials: The bearer token, by name or reference
            (`sverify.io.Secret`, such as `"env:FLIGHT_TOKEN"`), read at each
            connection and sent as the `authorization` header, and named in
            the refresh's `credentials` as every source's are. A token goes
            over `grpc+tls://`, or over `grpc://` to this machine only: plain
            `grpc://` to another host is refused, unless
            `SVERIFY_ALLOW_CLEARTEXT=1` says the network is private.
            Default: None.
        timeout: Seconds a call may take. Default: 30.

    Examples:
        ```python
        import pyarrow as pa
        import pyarrow.flight as fl
        import sverify as sv
        from sverify.io.flight import FlightLog, FlightSource

        server = FlightLog()
        client = fl.connect(f"grpc://127.0.0.1:{server.port}")
        writer, _ = client.do_put(
            fl.FlightDescriptor.for_path("samples"),
            pa.schema([("host", pa.string()), ("cpu", pa.float64())]),
        )
        writer.write_table(pa.table({"host": ["a"], "cpu": [0.5]}))
        writer.close()


        @sv.transform()
        def busy(samples):
            return samples.filter(samples.cpu > 0.25)


        node = busy(FlightSource(f"grpc://127.0.0.1:{server.port}", "samples"))
        node.refresh()
        ```
    """

    _forgets = False  # what the server drops comes back as deletes

    def __init__(
        self,
        location: str,
        table: str,
        *,
        name: str | None = None,
        schema: pa.Schema | None = None,
        credentials: str | Secret | None = None,
        timeout: float = 30.0,
    ):
        if credentials is not None:
            refuse_cleartext(location, "the token", name or table)
        super().__init__(name or table, schema=schema, assumes=ASSUMES, credentials=credentials)
        self.location, self.table = location, table
        self.timeout = timeout
        self._client: fl.FlightClient | None = None
        self._held: dict[int, pa.RecordBatch] = {}
        """The batches read and not dropped yet, by number, in order."""
        self._undo: tuple[dict[int, pa.RecordBatch], list[int]] | None = None
        """What the last `read` changed in `_held`, until the source takes its
        batch: the batches it popped, and the numbers it added."""

    def __getstate__(self) -> dict[str, Any]:
        state = self.__dict__.copy()
        state["_client"] = None
        return state

    def __repr__(self) -> str:
        return f"FlightSource({public_uri(self.location)!r}, {self.table!r})"

    def _fingerprint(self) -> str:
        return f"flight:{public_uri(self.location)}/{self.table}"

    def _get(
        self, after: int | None, until: int | None = None
    ) -> tuple[list[tuple[int, pa.RecordBatch]], int, str | None]:
        """The batches numbered in `(after, until]`, the server's floor and
        the identity of its log (None where it names none)."""
        if self._client is None:
            self._client = fl.connect(self.location)
        secret = next((c for c in self.credentials if isinstance(c, Secret)), None)
        token = secret.value() if secret is not None else None
        headers = [(b"authorization", f"Bearer {token}".encode())] if token else []
        options = fl.FlightCallOptions(headers=headers, timeout=self.timeout)
        ticket = {"table": self.table, "after": after, "until": until}
        try:
            reader = self._client.do_get(fl.Ticket(json.dumps(ticket).encode()), options)
            meta = reader.schema.metadata or {}
            if b"floor" not in meta:
                raise ValueError(
                    f"{self.name}: the Flight stream names no floor in its schema metadata"
                )
            floor = int(meta[b"floor"])
            log = meta[b"log"].decode() if b"log" in meta else None
            got = []
            for chunk in reader:
                seq = json.loads(chunk.app_metadata.to_pybytes())["seq"]
                got.append((seq, chunk.data.replace_schema_metadata(None)))
        except fl.FlightUnavailableError:
            self._client = None  # connect again on the next read
            raise
        return got, floor, log

    def _same_log(self, cursor: dict[str, Any], log: str | None) -> None:
        """Raise unless `cursor` was read from the server's log: a server that
        names its log answers to the cursor that names the same one."""
        if log is None or cursor.get("log") == log:
            return
        was = cursor.get("log")
        raise ValueError(
            f"{self.name}: the cursor was read from "
            f"{'a log that was not named' if was is None else f'the Flight log {was!r}'}, "
            f"and the server at {public_uri(self.location)} now serves the log {log!r}. A server "
            "that restarted numbers its batches from 1 again, so the cursor's batch "
            f"numbers ({cursor['seq']}) mean other batches. Reading the log again "
            "from the start is your choice: start the node on a new sink."
        )

    def _window(self) -> pa.Table:
        """The batches held, as one table without a copy."""
        if not self._held:
            return self._st().table.schema.empty_table()
        return self._fit(pa.Table.from_batches(list(self._held.values())))

    _vouches: str | None = "its deletes the batches it held and the log dropped"

    def _changed(self, table: pa.Table, inserts: pa.Table, deletes: pa.Table) -> pa.Table:
        """The batches held. Nothing needs matching: `read`'s deletes are
        batches the source held and popped when the log dropped them, so
        each is a row of `table` (`_vouches`)."""
        return self._window()

    def read(self, since: Any) -> Batch | None:
        """The batches the server numbered after `since`'s as inserts, and
        those it dropped since as deletes; None when there are neither."""
        if since is None:
            self._held.clear()
        after = None if since is None else since["seq"]
        got, floor, log = self._get(after)
        if since is not None:
            self._same_log(since, log)
        gone = {s: b for s, b in self._held.items() if s < floor}
        deletes = [self._held.pop(s) for s in gone]
        self._held.update(got)
        # Until the source takes the batch, it can be undone: a batch the
        # source refuses leaves the batches held as they were, so the next
        # read deletes the dropped ones again (#4354, T1).
        self._undo = (gone, [s for s, _ in got])
        if not got and not deletes:
            return None
        table = pa.Table.from_batches([b for _, b in got]) if got else None
        cursor = {"seq": got[-1][0] if got else after, "floor": floor}
        if log is not None:
            cursor["log"] = log
        if not deletes:
            return Batch(table=table, cursor=cursor)
        empty = pa.Table.from_batches([], schema=deletes[0].schema)
        return Batch(
            table=empty if table is None else table,
            cursor=cursor,
            kind="changes",
            deletes=pa.Table.from_batches(deletes),
        )

    def _take(self, batch: Batch | None) -> None:
        undo, self._undo = self._undo, None
        try:
            super()._take(batch)
        except BaseException:
            if undo is not None:
                gone, added = undo
                for s in added:
                    self._held.pop(s, None)
                # In number order again: the window reads the batches in it.
                self._held = dict(sorted({**self._held, **gone}.items()))
            raise

    def reread(self, cursor: Any) -> Any:
        """The server's batches up to `cursor`, for `refresh(audit=True)`."""
        if cursor is None:
            return self._st().table.schema.empty_table()
        got, _, log = self._get(None, until=cursor["seq"])
        self._same_log(cursor, log)
        schema = self._st().table.schema
        return pa.Table.from_batches([b for _, b in got]) if got else schema.empty_table()

    def restore(self, cursor: Any) -> Any:
        """The table as of `cursor`, a cursor a sink recorded in an earlier
        process: the batches up to it, or None if the server dropped
        batches since (their rows would never come back as deletes)."""
        if not isinstance(cursor, dict) or not {"seq", "floor"} <= cursor.keys():
            return None
        got, floor, log = self._get(None, until=cursor["seq"])
        self._same_log(cursor, log)
        if cursor["floor"] <= cursor["seq"] and floor > cursor["floor"]:
            return None  # the lowest batch held at the cursor is gone
        self._held = dict(got)
        if not got:
            return None if self._declared is None else self._declared.empty_table()
        return pa.Table.from_batches([b for _, b in got])


class FlightLog(fl.FlightServerBase):
    """A Flight server that keeps tables as numbered batch logs in memory,
    the server `FlightSource` reads (the module's docstring has the
    protocol). It starts serving when created.

    Args:
        location: Where to listen. Default: `"grpc://127.0.0.1:0"`, a free
            port (`port` says which).
        keep: The batches each table keeps; older ones are dropped after a
            `do_put`. Default: None, all of them.
        **kwargs: Passed to `pyarrow.flight.FlightServerBase`, such as
            `middleware` for authentication.

    Attributes:
        port: The port it listens on.
        id: The identity of this log, chosen when it starts: a server that
            numbers its batches from 1 again is another log. None for a log
            that names none, as a server of another make.
        keep: The batches each table keeps, or None for all of them.
        seq: The number of the last batch stored, over every table.
        tables: Each table's schema and its numbered batches, oldest first.
    """

    def __init__(self, location: str = "grpc://127.0.0.1:0", *, keep: int | None = None, **kwargs):
        super().__init__(location, **kwargs)
        self.keep = keep
        self.id: str | None = uuid.uuid4().hex
        self.seq = 0
        self.tables: dict[str, tuple[pa.Schema, list[tuple[int, pa.RecordBatch]]]] = {}
        self._lock = threading.Lock()

    def drop(self, table: str, below: int) -> None:
        """Drop the batches of `table` numbered below `below`, as a
        retention does."""
        with self._lock:
            if table in self.tables:
                schema, batches = self.tables[table]
                self.tables[table] = (schema, [(s, b) for s, b in batches if s >= below])

    def _floor(self, batches: list[tuple[int, pa.RecordBatch]]) -> int:
        return batches[0][0] if batches else self.seq + 1

    def do_put(self, context, descriptor, reader, writer):
        """Append each batch a client puts to the table its descriptor
        names, numbered in `seq`, and answer each with its number."""
        if descriptor.descriptor_type != fl.DescriptorType.PATH or len(descriptor.path) != 1:
            raise fl.FlightServerError("the descriptor is a path of one table name")
        name = descriptor.path[0].decode()
        schema = reader.schema.remove_metadata()
        with self._lock:
            known = self.tables.setdefault(name, (schema, []))[0]
        if not known.equals(schema):
            raise fl.FlightServerError(f"{name}: the batches' schema is not the table's: {known}")
        for chunk in reader:
            with self._lock:
                if chunk.data is not None and chunk.data.num_rows:
                    self.seq += 1
                    batches = self.tables[name][1]
                    batches.append((self.seq, chunk.data.replace_schema_metadata(None)))
                    if self.keep is not None and len(batches) > self.keep:
                        del batches[: len(batches) - self.keep]
                seq = self.seq
            writer.write(_meta(seq))

    def do_get(self, context, ticket):
        """Stream the batches a ticket asks for: those of its `table`
        numbered above `after` and up to `until`."""
        try:
            req = json.loads(ticket.ticket)
            name, after, until = req["table"], req.get("after"), req.get("until")
            if not isinstance(name, str) or not all(
                v is None or (isinstance(v, int) and not isinstance(v, bool))
                for v in (after, until)
            ):
                raise TypeError("table is a string, after and until integers or null")
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            raise fl.FlightServerError(f'the ticket is {{"table": ..., "after": ...}}: {e}') from e
        with self._lock:
            schema, batches = self.tables.get(name, (pa.schema([]), []))
            picked = [
                (s, b)
                for s, b in batches
                if (after is None or s > after) and (until is None or s <= until)
            ]
            floor = self._floor(batches)

        def stream() -> Iterator[tuple[pa.RecordBatch, pa.Buffer]]:
            for s, b in picked:
                yield b, _meta(s)

        meta = {"floor": str(floor)}
        if self.id is not None:
            meta["log"] = self.id
        return fl.GeneratorStream(schema.with_metadata(meta), stream())
