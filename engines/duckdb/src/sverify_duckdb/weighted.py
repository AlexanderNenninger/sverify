"""DuckDB's weighted-table operations: the store operations that group
rows or match whole rows (ruling 403, amendment C, C-2), for DuckDB's store
and for the stores that take them from it (C-3: Polars's and Spark's).

Rows are equal as the model compares them (`row_key`): DuckDB groups them
that way, in process and without copying the Arrow data, for tables with
canonical doubles (NULLs equal, one NaN, one zero; lists and structs by
their elements). The grouping only finds which rows are equal and adds up
their weights: each group keeps its first row's values, taken from the Arrow
table itself, so no value round-trips through DuckDB's types.
"""

from __future__ import annotations

import functools
import hashlib
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any

import pyarrow as pa
import pyarrow.compute as pc

from sverify.engines import Native
from sverify.engines.parts import WEIGHT, fresh, to_schema
from sverify_duckdb import database
from sverify_duckdb.scan import _q, attach
from sverify_duckdb.where import where_refusal

if TYPE_CHECKING:
    import duckdb

    from sverify.errors import MemoryLimitError
else:
    from sverify_duckdb.database import lazy as duckdb

_ONE = "__sverify_one"
_ROW = "__sverify_row"


def _call(name: str, *args: object) -> Any:
    # `pyarrow.compute`'s functions are generated at import; `call_function` is typed.
    return pc.call_function(name, list(args))


def _is_in(values: Any, value_set: Any) -> Any:
    return pc.call_function("is_in", [values], pc.SetLookupOptions(value_set=value_set))


def _indices(n: int) -> pa.Array:
    """0, 1, …, n - 1."""
    return pa.array(range(n), pa.int64())


def concat(parts: Sequence[pa.Table]) -> pa.Table:
    """The tables one after the other, in the first one's schema."""
    schema = parts[0].schema
    return pa.concat_tables([to_schema(p, schema) if p.schema != schema else p for p in parts])


def negative(z: pa.Table) -> pa.Table:
    """The rows of negative weight."""
    return z.filter(_call("less", z.column(WEIGHT), 0))


def rows_of(z: pa.Table) -> pa.Table:
    """The rows of a weighted table, without the weights."""
    return z.drop_columns([WEIGHT])


def _sql(sql: str, **tables: pa.Table | Native) -> pa.Table:
    """Run `sql` over `tables` (Arrow tables, or tables DuckDB reads where
    they are) on the process's DuckDB database (`sverify_duckdb.database`)."""
    with database.shared_cursor("sverify_duckdb.weighted") as db:
        drops: list[Callable[[], None]] = []
        try:
            for name, table in tables.items():
                if isinstance(table, Native):
                    drops.append(attach(table, db, name))
                else:
                    db.register(name, table)
                    drops.append(functools.partial(_unregister, db, name))
            return db.sql(sql).to_arrow_table()
        finally:
            for drop in drops:
                drop()


def _unregister(db: duckdb.DuckDBPyConnection, name: str) -> None:
    db.unregister(name)


def _same_rows(keys: Sequence[str], a: str, b: str) -> str:
    """SQL: rows `a` and `b` are equal as the model compares them, for
    tables with canonical doubles (NULLs equal, one NaN, one zero; lists and
    structs by their elements)."""
    return " AND ".join(f"{a}.{_q(c)} IS NOT DISTINCT FROM {b}.{_q(c)}" for c in keys) or "TRUE"


def matched(rows: str, keys: str, cols: Sequence[str], names: Sequence[str], no: str = "") -> str:
    """What follows `FROM` (or `DELETE FROM`): the rows of `rows` that equal a row
    of `keys` on `cols`, NULLs equal; with `no="NOT "` the others. `names` are all
    columns of `keys`: inside the `EXISTS` DuckDB takes a struct or map column of
    `keys` before a table alias from outside it (duckdb-alias-hidden-by-column),
    so the alias of `rows` is a name no column of `keys` has (#6604)."""
    row = fresh("__sverify_r", names)
    same = _same_rows(cols, row, "k")
    return f"{rows} {row} WHERE {no}EXISTS (SELECT 1 FROM {keys} k WHERE {same})"


def grouped(z: pa.Table, sums: Sequence[str] = (WEIGHT,), *, nonzero: str = WEIGHT) -> pa.Table:
    """The rows of `z`, one per group of equal rows (all columns but `sums`),
    with each of the `sums` columns added up over the group; groups whose
    `nonzero` sum is 0 are left out. Each group keeps its first row's values,
    and the groups are in the order of their first rows."""
    if z.num_rows == 0:
        return z
    keys = [c for c in z.column_names if c not in sums]
    row_ = fresh(_ROW, z.column_names)
    indexed = pa.Table.from_arrays(
        [*(z.column(c) for c in keys), _indices(z.num_rows), *(z.column(c) for c in sums)],
        names=[*keys, row_, *sums],
    )
    totals = ", ".join(f"CAST(sum({_q(c)}) AS BIGINT) AS {_q(c)}" for c in sums)
    group = f"GROUP BY {', '.join(map(_q, keys))}" if keys else ""
    out = _sql(
        f"SELECT min({_q(row_)}) AS {_q(row_)}, {totals} FROM z {group} "
        f"HAVING sum({_q(nonzero)}) <> 0 ORDER BY 1",
        z=indexed,
    )
    first = out.column(row_)
    columns = [z.column(c).take(first) for c in keys]
    columns += [out.column(c).cast(z.schema.field(c).type) for c in sums]
    schema = pa.schema([z.schema.field(c) for c in [*keys, *sums]])
    return pa.Table.from_arrays(columns, schema=schema)


def consolidated(*parts: pa.Table) -> pa.Table:
    """The weighted tables added up: the weights of equal rows summed, rows
    of weight 0 left out."""
    return grouped(concat(parts))


def row_count(table: pa.Table | Native) -> int:
    """How many rows `table` has."""
    if isinstance(table, pa.Table):
        return table.num_rows
    return int(_sql("SELECT count(*) AS n FROM t", t=table).column(0)[0].as_py())


def duplicate_keys(
    table: pa.Table | Native, cols: Sequence[str], among: pa.Table | None = None
) -> int:
    """How many copies beyond the first the keys `cols` of `table` have:
    over all keys, or only over the keys of `among` (a table with the
    columns `cols`). Keys are equal as rows are (NULLs equal)."""
    key = ", ".join(map(_q, cols))
    groups = f"FROM t GROUP BY {key} HAVING count(*) > 1"
    t = table if isinstance(table, Native) else table.select(cols)
    if among is None:
        out = _sql(f"SELECT coalesce(sum(m - 1), 0) AS d FROM (SELECT count(*) AS m {groups})", t=t)
    else:
        out = _sql(
            f"SELECT count(*) AS d FROM {matched(f'(SELECT {key} {groups})', 'a', cols, cols)}",
            t=t,
            a=among.select(cols),
        )
    return out.column("d")[0].as_py()


def duplicate_key_rows(
    table: pa.Table | Native, cols: Sequence[str], among: pa.Table | None, limit: int
) -> pa.Table:
    """Up to `limit` rows whose key `cols` occurs more than once in
    `table`: rows of `table`, or with `among`, rows of `among` (inserted
    rows). Keys are equal as rows are (NULLs equal)."""
    key = ", ".join(map(_q, cols))
    dup = f"SELECT {key} FROM t GROUP BY {key} HAVING count(*) > 1"
    rows = "t" if among is None else "a"
    query = f"SELECT * FROM {matched(rows, f'({dup})', cols, cols)} LIMIT {limit}"
    if among is None:
        return _sql(query, t=table)
    return _sql(query, t=table, a=among)


def missing(table: pa.Table | Native, change: pa.Table) -> pa.Table:
    """The rows the weighted table `change` deletes more copies of than
    `table` holds, each with the number of copies it lacks as its weight.
    DuckDB counts the copies, so a `Scan` is read from its files."""
    deletes = grouped(negative(change))
    if deletes.num_rows == 0:
        return deletes
    keys = rows_of(deletes).column_names
    row_ = fresh(_ROW, deletes.column_names)
    one_ = fresh(_ONE, deletes.column_names)
    indexed = deletes.append_column(row_, _indices(deletes.num_rows))
    same = _same_rows(keys, "t", "d")
    w, row, one = _q(WEIGHT), _q(row_), _q(one_)
    out = _sql(
        f"SELECT d.{row} AS {row}, -d.{w} - count(t.{one}) AS {w} FROM d "
        f"LEFT JOIN (SELECT 1 AS {one}, * FROM t) t ON {same} "
        f"GROUP BY d.{row}, d.{w} HAVING count(t.{one}) < -d.{w} ORDER BY 1",
        d=indexed,
        t=table,
    )
    rows = rows_of(deletes).take(out.column(row_))
    return rows.append_column(WEIGHT, out.column(WEIGHT).cast(pa.int64()))


def matching(z: pa.Table | Native, rows: pa.Table) -> pa.Table:
    """The rows of the weighted table `z` equal to some row of `rows` (a
    table with `z`'s row columns, and maybe a weight), with their weights."""
    keys = [c for c in z.schema.names if c != WEIGHT]
    out = _sql(f"SELECT * FROM {matched('z', 'r', keys, rows.column_names)}", z=z, r=rows)
    return to_schema(out, z.schema)


def split_matching(table: pa.Table, rows: pa.Table) -> tuple[pa.Table, pa.Table]:
    """The rows of `table` (a plain table) equal to some row of `rows` (a
    table with its columns, and maybe a weight), and the other rows."""
    keys = table.column_names
    n = table.num_rows
    row_ = fresh(_ROW, keys)
    if not n or not rows.num_rows:
        return table.slice(0, 0), table
    indexed = table.append_column(row_, _indices(n))
    hit = _sql(
        f"SELECT {_q(row_)} FROM {matched('t', 'r', keys, rows.column_names)}", t=indexed, r=rows
    )
    rows_hit = hit.column(row_)
    mask = _is_in(_indices(n), rows_hit)
    return table.take(rows_hit), table.filter(_call("invert", mask))


def weights_in(z: pa.Table | Native, rows: pa.Table) -> pa.Array:
    """The weight in the weighted table `z` of each row of `rows` (a table
    with `z`'s row columns, and maybe a weight), 0 where `z` lacks it."""
    if rows.num_rows == 0:
        return pa.array([], pa.int64())
    keys = [c for c in z.schema.names if c != WEIGHT]
    row_ = fresh(_ROW, keys)
    indexed = pa.Table.from_arrays(
        [*(rows.column(c) for c in keys), _indices(rows.num_rows)], names=[*keys, row_]
    )
    same = _same_rows(keys, "z", "r")
    out = _sql(
        f"SELECT r.{_q(row_)}, coalesce(sum(z.{_q(WEIGHT)}), 0) AS w FROM r "
        f"LEFT JOIN z ON {same} GROUP BY r.{_q(row_)} ORDER BY 1",
        z=z,
        r=indexed,
    )
    return out.column("w").combine_chunks().cast(pa.int64())


def key_counts(z: pa.Table, cols: Sequence[str]) -> list[int]:
    """For each row of the weighted table `z`, the copies over all rows with
    its key `cols` (NULLs equal, as `duplicate_keys` counts)."""
    if not z.num_rows:
        return []
    row_ = fresh(_ROW, z.column_names)
    indexed = z.append_column(row_, _indices(z.num_rows))
    part = ", ".join(map(_q, cols))
    out = _sql(
        f"SELECT CAST(sum({_q(WEIGHT)}) OVER (PARTITION BY {part}) AS BIGINT) AS n, {_q(row_)} "
        f"FROM z ORDER BY {_q(row_)}",
        z=indexed,
    )
    return out.column("n").to_pylist()


def key_indices(z: pa.Table, cols: Sequence[str], keys: pa.Table) -> pa.Array:
    """The positions of the rows of `z` whose `cols` equal a row of `keys`
    (a table with those columns), NULLs equal, in `z`'s order."""
    row_ = fresh(_ROW, cols)
    out = _sql(
        f"SELECT {_q(row_)} FROM {matched('z', 'held', cols, cols)} ORDER BY 1",
        z=z.select(list(cols)).append_column(row_, _indices(z.num_rows)),
        held=keys.select(list(cols)),
    )
    return out.column(row_).combine_chunks()


_NESTED = frozenset({"list", "array", "struct", "map", "union"})
"""DuckDB's ids of the types whose values hold other values."""


def content_digest(table: pa.Table) -> str | None:
    """`Store.content_digest`: the sum of DuckDB's hashes of the rows, and their
    count. Each row is hashed as the row of every column, named, so no column's
    name changes what is hashed (#3753). DuckDB's hash of a nested value
    covers the values in it, not where a list ends or what is NULL: a NULL list
    hashes like an empty one, [[1], [2]] like [[1, 2]]. So a nested column's
    text is hashed too, which tells them apart (#6086). Another DuckDB version may hash
    otherwise. None for a type DuckDB doesn't hash."""
    # The process's database, not a connection of its own: a connection's
    # setup cost more than hashing a small table.
    with database.shared_cursor("sverify_duckdb.content_digest") as con:
        try:
            con.register("__sverify_digest", table)
            given = con.table("__sverify_digest")
            names = [_q(c) for c in given.columns]
            texts = [
                f"{c}::VARCHAR" for c, t in zip(names, given.types, strict=True) if t.id in _NESTED
            ]
            row = f"hash(ROW({', '.join([*names, *texts])}))" if names else "0"
            ((total, count),) = con.execute(
                f"SELECT sum({row}::HUGEINT), count(*) FROM __sverify_digest"
            ).fetchall()
        except duckdb.Error:
            return None
        finally:
            con.unregister("__sverify_digest")
    return hashlib.sha256(repr(("rows", str(table.schema), total, count)).encode()).hexdigest()


def filter_rows(table: pa.Table, where: str) -> pa.Table:
    """`Store.filter_rows`. On a connection of its own, with the time zone UTC as on
    every path that reads a source's `where` (ruling 581, #5677): a `where` that
    compares a zoned column with a time without an offset keeps the same rows on any
    host. The subquery has no name, as in DuckDB's own scan of the source: `t.id` is the
    field of a column `t` (duckdb-table-before-struct-field, #6612)."""
    con = duckdb.connect()
    con.execute("SET TimeZone = 'UTC'")
    con.register("t", table)
    rows = con.sql(f"SELECT * FROM (SELECT * FROM t) WHERE {where}")
    return to_schema(rows.fetch_arrow_table(), table.schema)


class WeightedSQL:
    """The nine operations of a `sverify.engines.Store` that group rows or
    match whole rows, over Arrow tables, in DuckDB's SQL in this process,
    `row_count` for a table DuckDB holds or reads itself, and what a store of
    DuckDB says of its memory, a table's digest and a `where`. DuckDB's store takes
    them, and Polars's and Spark's until they implement them natively (C-3). A
    store of another engine takes them too, and then needs
    `sverify-duckdb[run]`: name it before the base class,
    `class MyStore(WeightedSQL, Store[MyHandle])`."""

    def consolidated(self, *parts: pa.Table) -> pa.Table:
        return consolidated(*parts)

    def matching(self, z: pa.Table | Native, rows: pa.Table) -> pa.Table:
        return matching(z, rows)

    def split_matching(self, table: pa.Table, rows: pa.Table) -> tuple[pa.Table, pa.Table]:
        return split_matching(table, rows)

    def missing(self, table: pa.Table | Native, change: pa.Table) -> pa.Table:
        return missing(table, change)

    def weights_in(self, z: pa.Table | Native, rows: pa.Table) -> pa.Array:
        return weights_in(z, rows)

    def duplicate_keys(
        self, table: pa.Table | Native, cols: Sequence[str], among: pa.Table | None = None
    ) -> int:
        return duplicate_keys(table, cols, among)

    def duplicate_key_rows(
        self, table: pa.Table | Native, cols: Sequence[str], among: pa.Table | None, limit: int
    ) -> pa.Table:
        return duplicate_key_rows(table, cols, among, limit)

    def key_counts(self, z: pa.Table, cols: Sequence[str]) -> list[int]:
        return key_counts(z, cols)

    def key_indices(self, z: pa.Table, cols: Sequence[str], keys: pa.Table) -> pa.Array:
        return key_indices(z, cols, keys)

    def row_count(self, table: pa.Table | Native) -> int:
        return row_count(table)

    def memory_limit_error(self, error: BaseException, stage: str) -> MemoryLimitError | None:
        return database.memory_limit_error(error, stage)

    def content_digest(self, table: pa.Table) -> str | None:
        return content_digest(table)

    def filter_rows(self, table: pa.Table, where: str) -> pa.Table | None:
        return filter_rows(table, where)

    def where_refusal(self, where: str) -> str | None:
        return where_refusal(where)
