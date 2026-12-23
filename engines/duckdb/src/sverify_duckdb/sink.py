"""Sinks written by DuckDB (#173): DuckDB's sink writer (`Runtime.sink_writer`).

Internal: not part of sverify's public API.

When a view keeps its state in DuckDB (`sverify_duckdb.DuckDBStore`), its
Delta and Iceberg sinks have DuckDB write the Parquet files, and sverify
commits them with the contract and the epoch, as it commits the files the
Arrow path writes. The rows never pass through Python:

* `copy` writes rows to a Parquet file, cast to the sink's schema (with
  Iceberg's field ids where asked);
* `positions` finds where in the table's files the rows a change deletes
  are: one copy per deleted copy, by the model's row equality, skipping rows
  already deleted.

A replace of the sink's rows is `DuckDBStore.write_files`, as on every engine
(#3746, ruling 449); this writer is the change's path (#4113).

The change is the sum of the view's changes since the state the sink wrote
(`IncrementalView.changes_since`), which `SinkChange._native` hands to DuckDB.
"""

from __future__ import annotations

import uuid
from contextlib import AbstractContextManager
from typing import TYPE_CHECKING

import pyarrow as pa

from sverify import _duckdb  # slice 5 moves it here (ruling 403, H-D)
from sverify._scan import Resident  # slice 5 moves it here (ruling 403, H-D)
from sverify.engines import Scan
from sverify.engines.parts import WEIGHT
from sverify_duckdb.scan import FILE, POS, _q, attach_scan, duckdb_types, lit

if TYPE_CHECKING:
    import duckdb
else:
    from sverify._duckdb import lazy as duckdb


def _cursor() -> AbstractContextManager[duckdb.DuckDBPyConnection]:
    """The IO's cursor of the process's database, the unreferenced residents
    dropped first (`sverify._duckdb.shared_cursor`)."""
    return _duckdb.shared_cursor("sverify.io", sweep=True)


def _columns(schema: pa.Schema, prefix: str = "") -> str:
    return ", ".join(f"{prefix}{_q(c)}" for c in schema.names)


def inserts_sql(change: Resident, schema: pa.Schema) -> str:
    """The rows a weighted change inserts, each as many times as its weight,
    with the columns of `schema`."""
    return f"SELECT {_columns(schema, 's.')} FROM {change.ref} s, range(s.{_q(WEIGHT)}) " + (
        f"WHERE s.{_q(WEIGHT)} > 0"
    )


def rows_sql(rows: Resident, schema: pa.Schema) -> str:
    return f"SELECT {_columns(schema)} FROM {rows.ref}"


def counts(change: Resident) -> tuple[int, int]:
    """How many rows a weighted change inserts, and how many it deletes."""
    w = _q(WEIGHT)
    with _cursor() as db:
        row = db.execute(
            f"SELECT coalesce(sum({w}) FILTER ({w} > 0), 0), "
            f"coalesce(-sum({w}) FILTER ({w} < 0), 0) FROM {change.ref}"
        ).fetchall()[0]
    assert row is not None
    return int(row[0]), int(row[1])


def breaking(sql: str, conditions: dict[str, str]) -> dict[str, int] | None:
    """How many rows of `sql` break each of `conditions` (SQL expressions
    over its columns, by name), in one scan: a row breaks one where it is
    not TRUE, as Delta's CHECK constraints read it. Only the conditions with
    such rows are in the result; None if DuckDB cannot evaluate one of them."""
    if not conditions:
        return {}
    names = list(conditions)
    counts = ", ".join(f"count(*) FILTER (WHERE ({conditions[n]}) IS NOT TRUE)" for n in names)
    with _cursor() as db:
        try:
            row = db.execute(f"SELECT {counts} FROM ({sql})").fetchall()[0]
        except duckdb.Error:  # a condition DuckDB cannot read
            return None
    return {n: int(c) for n, c in zip(names, row, strict=True) if c}


def breaking_rows(rows: pa.Table, conditions: dict[str, str]) -> dict[str, int] | None:
    """`breaking` over the rows of an Arrow table."""
    if not conditions:
        return {}
    name = f"sverify_rows_{uuid.uuid4().hex}"
    with _cursor() as db:
        db.register(name, rows)
    try:
        return breaking(f"SELECT * FROM {_q(name)}", conditions)
    finally:
        with _cursor() as db:
            db.unregister(name)


def copy(sql: str, path: str, schema: pa.Schema, field_ids: dict[str, int] | None = None) -> int:
    """Write the rows of `sql` (with the columns of `schema`) to the Parquet
    file `path`, in `schema`'s types. Returns the number of rows."""
    with _cursor() as db:
        types = duckdb_types(db, schema)
        cast = ", ".join(
            f"CAST({_q(c)} AS {t}) AS {_q(c)}" for c, t in zip(schema.names, types, strict=True)
        )
        options = "FORMAT parquet"
        if field_ids is not None:
            ids = ", ".join(f"{_q(c)}: {i}" for c, i in field_ids.items())
            options += f", FIELD_IDS {{{ids}}}"
        row = db.execute(
            f"COPY (SELECT {cast} FROM ({sql})) TO {lit(path)} ({options})"
        ).fetchall()[0]
    return int(row[0]) if row else 0


def rewrite(path: str, gone: pa.Table, new: str, field_ids: dict[str, int] | None = None) -> int:
    """Copy the Parquet file `path` to `new` without the rows at the
    positions `gone` (a table of `pos`), keeping its columns as they are.
    Returns the number of rows left."""
    with _cursor() as db:
        name = f"__sverify_gone_{uuid.uuid4().hex}"
        db.register(name, gone)
        try:
            src = (
                f"SELECT * EXCLUDE (file_row_number) FROM "
                f"read_parquet({lit(path)}, file_row_number = true) "
                f"WHERE file_row_number NOT IN (SELECT pos FROM {name})"
            )
            options = "FORMAT parquet"
            if field_ids is not None:
                ids = ", ".join(f"{_q(c)}: {i}" for c, i in field_ids.items())
                options += f", FIELD_IDS {{{ids}}}"
            row = db.execute(f"COPY ({src}) TO {lit(new)} ({options})").fetchall()[0]
        finally:
            db.unregister(name)
    return int(row[0]) if row else 0


def _fresh(names: list[str], stem: str) -> str:
    """A column name `__sverify_<stem>` that is none of `names`, which DuckDB
    compares without case."""
    taken = {n.lower() for n in names}
    name = f"__sverify_{stem}"
    while name.lower() in taken:
        name = f"_{name}"
    return name


def positions(scan: Scan, change: Resident) -> pa.Table | None:
    """Where the rows `change` deletes are in the files of `scan`: a table
    of `file` (the scan's local path) and `pos`, with as many positions per
    row as copies it deletes, the first ones in file order. Rows are equal as
    the model compares them (NULLs equal, one NaN, `-0.0` equal to `0.0`).
    None if the files do not hold them all."""
    names = [c for c in change.schema.names if c != WEIGHT]
    w = _q(WEIGHT)
    # The helper columns never share a name with a column of `change`.
    n, rid = (_q(_fresh(names, h)) for h in ("n", "rid"))
    same = " AND ".join(f"s.{_q(c)} IS NOT DISTINCT FROM d.{_q(c)}" for c in names)
    view = f"__sverify_scan_{uuid.uuid4().hex}"
    with _cursor() as db:
        drop = attach_scan(scan, db, view, positions=True)
        try:
            deletes = (
                f"SELECT {', '.join(_q(c) for c in names)}, -{w} AS {n}, "
                f"row_number() OVER () AS {rid} FROM {change.ref} WHERE {w} < 0"
            )
            found = (
                f"SELECT s.{FILE} AS file, s.{POS} AS pos, d.{n}, row_number() OVER "
                f"(PARTITION BY d.{rid} ORDER BY s.{FILE}, s.{POS}) AS k "
                f"FROM {_q(view)} s JOIN ({deletes}) d ON {same}"
            )
            out = db.sql(
                f"SELECT file, pos FROM ({found}) WHERE k <= {n} ORDER BY file, pos"
            ).to_arrow_table()
            want = db.execute(f"SELECT coalesce(-sum({w}), 0) FROM {change.ref} WHERE {w} < 0")
            row = want.fetchall()[0]
        finally:
            drop()
    need = int(row[0]) if row else 0
    if out.num_rows != need:
        return None
    return out.cast(pa.schema([("file", pa.string()), ("pos", pa.int64())]))


def deletes_by_file(scan: Scan | None, change: Resident) -> dict[str, list[int]] | None:
    """The positions of the rows `change` deletes (`positions`) in each
    file of `scan` (by local path, in file order), for a native writer to
    rewrite those files (Delta) or write their position deletes (Iceberg).
    None if there is no scan or its files do not hold them all."""
    gone = None if scan is None else positions(scan, change)
    if gone is None:
        return None
    out: dict[str, list[int]] = {}
    for f, pos in zip(gone.column("file").to_pylist(), gone.column("pos").to_pylist(), strict=True):
        out.setdefault(f, []).append(pos)
    return out
