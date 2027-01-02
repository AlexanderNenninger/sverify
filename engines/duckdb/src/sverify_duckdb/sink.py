"""Sinks written by DuckDB (#173): DuckDB's sink writer (`Store.sink_writer`).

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

from sverify.engines import Scan
from sverify.engines.parts import WEIGHT, double_of, fresh, misfit
from sverify_duckdb import database
from sverify_duckdb.database import Resident
from sverify_duckdb.scan import (
    ROW_NUMBER,
    _exact,
    _q,
    attach_scan,
    duckdb_types,
    lit,
    parquet_schema,
    read_parquet,
)

if TYPE_CHECKING:
    import duckdb
else:
    from sverify_duckdb.database import lazy as duckdb


def _cursor() -> AbstractContextManager[duckdb.DuckDBPyConnection]:
    """The IO's cursor of the process's database, the unreferenced residents
    dropped first (`sverify_duckdb.database.shared_cursor`)."""
    return database.shared_cursor("sverify.io", sweep=True)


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
    with _cursor() as db:
        return _breaking(db, sql, conditions)


def _signed(condition: str) -> str:
    """`condition` with `len` for `CARDINALITY`, which is signed in the SQL a contract is
    written in and unsigned in DuckDB: `~CARDINALITY([1, 2])` is 18446744073709551613 there
    (`duckdb-length-types`, #6795)."""
    if "CARDINALITY(" not in condition:
        return condition
    import sqlglot as sg

    tokens = sg.tokenize(condition, read="duckdb")
    for name, after in reversed(list(zip(tokens, tokens[1:], strict=False))):
        if after.text == "(" and condition[name.start : name.end + 1] == "CARDINALITY":
            condition = f"{condition[: name.start]}len{condition[name.end + 1 :]}"
    return condition


def _breaking(
    db: duckdb.DuckDBPyConnection, sql: str, conditions: dict[str, str]
) -> dict[str, int] | None:
    if not conditions:
        return {}
    names = list(conditions)
    counts = ", ".join(
        f"count(*) FILTER (WHERE ({_signed(conditions[n])}) IS NOT TRUE)" for n in names
    )
    try:
        row = db.execute(f"SELECT {counts} FROM ({sql})").fetchall()[0]
    except duckdb.Error:  # a condition DuckDB cannot read
        return None
    return {n: int(c) for n, c in zip(names, row, strict=True) if c}


def breaking_rows(rows: pa.Table, conditions: dict[str, str]) -> dict[str, int] | None:
    """`breaking` over the rows of an Arrow table."""
    name = f"sverify_rows_{uuid.uuid4().hex}"
    with _cursor() as db:  # one: only the cursor that a table is registered on reads it
        db.register(name, rows)
        try:
            return _breaking(db, f"SELECT * FROM {_q(name)}", conditions)
        finally:
            db.unregister(name)


def _fits_float(f: pa.Field) -> str | None:
    """A condition that raises where the column of `f` holds a value that its FLOATs don't, at
    any depth, since a cast rounds it; None for a type without a FLOAT. It is for a WHERE:
    around the column itself, it would hide from DuckDB's statistics that the column holds no
    NULL."""
    if (double := double_of(f.type)) == f.type:
        return None
    c = _q(f.name)
    given, wide = (duckdb_types(pa.schema([f.with_type(t)]))[0] for t in (f.type, double))
    same = f"CAST(CAST({c} AS {given}) AS {wide}) IS NOT DISTINCT FROM CAST({c} AS {wide})"
    error = f"error({lit(misfit(f))})"
    return f"CASE WHEN {same} THEN TRUE ELSE {error} END"


def copy(sql: str, path: str, schema: pa.Schema, field_ids: dict[str, int] | None = None) -> int:
    """Write the rows of `sql` (with the columns of `schema`) to the Parquet
    file `path`, in `schema`'s types. Returns the number of rows.

    With `field_ids`, a NOT NULL column of `schema` that holds no NULL is `required` in
    the file, as Iceberg asks. DuckDB makes it so only where its statistics rule a NULL
    out, and a table that held one keeps the statistics (#6414): such a file is written
    a second time, with a filter that rules it out. A file with a NULL stays as it is,
    for the caller to refuse."""
    types = duckdb_types(schema)
    cast = ", ".join(
        f"CAST({_q(c)} AS {t}) AS {_q(c)}" for c, t in zip(schema.names, types, strict=True)
    )
    fits = [c for f in schema if (c := _fits_float(f))]
    query, options = f"SELECT {cast} FROM ({sql})", "FORMAT parquet"
    if field_ids is not None:
        ids = ", ".join(f"{_q(c)}: {i}" for c, i in field_ids.items())
        options += f", FIELD_IDS {{{ids}}}"
    with _cursor() as db:

        def write(*conditions: str) -> int:
            where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
            done = db.execute(f"COPY ({query}{where}) TO {lit(path)} ({options})").fetchall()
            return int(done[0][0]) if done else 0

        rows = write(*fits)
        if field_ids is not None and (loose := _optional(path, schema)):
            again = write(*fits, *(f"{_q(c)} IS NOT NULL" for c in loose))
            assert again == rows, f"{path}: {rows} rows, then {again}"
    return rows


def _optional(path: str, schema: pa.Schema) -> list[str]:
    """The NOT NULL columns of `schema` that are optional in the Parquet file `path`;
    none where its footer doesn't say that they hold no NULL."""
    import pyarrow.parquet as pq

    meta = pq.read_metadata(path)
    held = {f.name: i for i, f in enumerate(meta.schema.to_arrow_schema()) if f.nullable}
    loose = {f.name: held[f.name] for f in schema if not f.nullable and f.name in held}
    for g in range(meta.num_row_groups):
        for i in loose.values():
            stats = meta.row_group(g).column(i).statistics
            if stats is None or not stats.has_null_count or stats.null_count:
                return []
    return list(loose)


def rewrite(path: str, gone: pa.Table, new: str, field_ids: dict[str, int] | None = None) -> int:
    """Copy the Parquet file `path` to `new` without the rows at the
    positions `gone` (a table of `pos`), keeping its columns as they are.
    Returns the number of rows left."""
    with _cursor() as db:
        name = f"__sverify_gone_{uuid.uuid4().hex}"
        db.register(name, gone)
        try:
            file, options = lit(_exact(path)), []
            columns = db.execute(f"DESCRIBE SELECT * FROM {read_parquet(file)}").fetchall()
            if any(c[0].lower() == ROW_NUMBER for c in columns):
                # The file has a column of that name itself.
                own = {f"c{i}": (c[0], c[1]) for i, c in enumerate(columns)}
                options = [parquet_schema([(lit(c), as_, t) for as_, (c, t) in own.items()])]
                kept = ", ".join(f"{as_} AS {_q(c)}" for as_, (c, _) in own.items())
            else:
                kept = f"* EXCLUDE ({ROW_NUMBER})"
            source = read_parquet(file, *options, f"{ROW_NUMBER} = true")
            src = f"SELECT {kept} FROM {source} WHERE {ROW_NUMBER} NOT IN (SELECT pos FROM {name})"
            options = "FORMAT parquet"
            if field_ids is not None:
                ids = ", ".join(f"{_q(c)}: {i}" for c, i in field_ids.items())
                options += f", FIELD_IDS {{{ids}}}"
            row = db.execute(f"COPY ({src}) TO {lit(new)} ({options})").fetchall()[0]
        finally:
            db.unregister(name)
    return int(row[0]) if row else 0


def positions(scan: Scan, change: Resident) -> pa.Table | None:
    """Where the rows `change` deletes are in the files of `scan`: a table
    of `file` (the scan's local path) and `pos`, with as many positions per
    row as copies it deletes, the first ones in file order. Rows are equal as
    the model compares them (NULLs equal, one NaN, `-0.0` equal to `0.0`).
    None if the files do not hold them all."""
    names = [c for c in change.schema.names if c != WEIGHT]
    w = _q(WEIGHT)
    # The helper columns never share a name with a column of the scan or of `change`.
    taken = [*names, *scan.schema.names]
    file, pos, n, rid = (fresh(f"__sverify_{h}", taken) for h in ("file", "pos", "n", "rid"))
    at, n, rid = (file, pos), _q(n), _q(rid)
    s_file, s_pos = f"s.{_q(file)}", f"s.{_q(pos)}"
    same = " AND ".join(f"s.{_q(c)} IS NOT DISTINCT FROM d.{_q(c)}" for c in names)
    view = f"__sverify_scan_{uuid.uuid4().hex}"
    with _cursor() as db:
        drop = attach_scan(scan, db, view, positions=at)
        try:
            deletes = (
                f"SELECT {', '.join(_q(c) for c in names)}, -{w} AS {n}, "
                f"row_number() OVER () AS {rid} FROM {change.ref} WHERE {w} < 0"
            )
            found = (
                f"SELECT {s_file} AS file, {s_pos} AS pos, d.{n}, row_number() OVER "
                f"(PARTITION BY d.{rid} ORDER BY {s_file}, {s_pos}) AS k "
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
