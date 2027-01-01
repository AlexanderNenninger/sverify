"""DuckDB as an engine, through SQL generated from the plan.

Internal: not part of sverify's public API (`docs/stability.md`); it may
change in any release.

`run` writes the plan as SQL with `sverify.sql.to_sql` (whose semantics are
Lean's `Rel.eval`, see `sverify.sql.core`) and runs it on an in-process
DuckDB database holding the given tables. DuckDB's Substrait extension is not
used.
"""

from __future__ import annotations

import contextlib
import functools
import json
import string
import uuid
import weakref
from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any, Literal, overload

import pyarrow as pa

from sverify.engines import Finite, Native
from sverify.engines.plan import objects, widen_tables
from sverify.errors import UnsupportedError
from sverify.sql.core import to_sql
from sverify_duckdb import database
from sverify_duckdb.database import Resident
from sverify_duckdb.dialect import DUCKDB
from sverify_duckdb.scan import _q, attach, duckdb_types

if TYPE_CHECKING:
    import duckdb
else:
    from sverify_duckdb.database import lazy as duckdb


def setting(name: str) -> object:
    """The value of DuckDB setting `name` on the engine's cursor, which
    every `run` uses: a session's `SET GLOBAL` shows here, a `SET` on
    another cursor does not."""
    with database.shared_cursor("sverify_duckdb.engine") as db:
        rows = db.execute("SELECT current_setting(?)", [name]).fetchall()
    return rows[0][0] if rows else None


def settings(names: Sequence[str]) -> dict[str, object]:
    """The values of DuckDB settings `names` on the engine's cursor, as
    `setting` reads each, in one query."""
    if not names:
        return {}
    with database.shared_cursor("sverify_duckdb.engine") as db:
        sql = "SELECT " + ", ".join(["current_setting(?)"] * len(names))
        (row,) = db.execute(sql, list(names)).fetchall()
    return dict(zip(names, row, strict=True))


@overload
def run(
    plan: str | dict,
    tables: Mapping[str, pa.Table | Native],
    *,
    guards: bool = True,
    keep: Literal[False] = False,
    finite: Finite = True,
    unchecked: dict | None = None,
    rows: Literal["sequence", "multiset"] = "sequence",
    deterministic: bool = False,
) -> pa.Table: ...


@overload
def run(
    plan: str | dict,
    tables: Mapping[str, pa.Table | Native],
    *,
    guards: bool = True,
    keep: Literal[True],
    finite: Finite = True,
    unchecked: dict | None = None,
    rows: Literal["sequence", "multiset"] = "sequence",
    deterministic: bool = False,
) -> Resident: ...


@overload
def run(
    plan: str | dict,
    tables: Mapping[str, pa.Table | Native],
    *,
    guards: bool = True,
    keep: bool,
    finite: Finite = True,
    unchecked: dict | None = None,
    rows: Literal["sequence", "multiset"] = "sequence",
    deterministic: bool = False,
) -> pa.Table | Resident: ...


def run(
    plan: str | dict,
    tables: Mapping[str, pa.Table | Native],
    *,
    guards: bool = True,
    keep: bool = False,
    finite: Finite = True,
    unchecked: dict | None = None,
    rows: Literal["sequence", "multiset"] = "sequence",
    deterministic: bool = False,
) -> pa.Table | Resident:
    """Run a Substrait JSON plan on DuckDB over `tables`: Arrow tables, or
    tables DuckDB reads where they are (`sverify._scan.Native`: Parquet
    files, or tables it holds). With `keep`, the result stays in DuckDB, as
    a `Resident` table.

    The process's database serves every call (`sverify_duckdb.database`; opening
    one costs ~10 ms), through a cursor of the engine's own; the tables are
    created for the call, as temporary tables, and dropped after it.
    `guards=False`, `finite=False`, `unchecked`, `rows` and
    `deterministic`: see `sverify.sql.to_sql`; without the ordinal of
    `rows="sequence"`, an input needs no copy to number its rows."""
    # `to_sql` keeps what it wrote: an incremental view's delta plans, and a
    # plan the route's dry run wrote, are written once.
    sql = to_sql(
        plan,
        DUCKDB,
        deterministic=deterministic,
        guards=guards,
        finite=finite,
        unchecked=unchecked,
        rows=rows,
    )
    _check_names(plan, tables)
    plan = json.loads(plan) if isinstance(plan, str) else plan
    tables = widen_tables(plan, tables)
    # A table DuckDB reads itself has no rows here: an empty one gives the widths.
    empty = {n: t.schema.empty_table() for n, t in tables.items() if isinstance(t, Native)}
    widths = widen_tables(plan, empty) if empty else {}
    # `to_sql` numbers a table's rows with `rowid` where the plan needs their order.
    # The ordinal is selected as `rowid AS "o"` at one site of the writer
    # (`Read`); a column named `rowid` is quoted. The check reads the table's
    # physical columns, which the writer does not know: a column the plan does
    # not declare shadows `rowid` as well.
    # The alias `o` is the writer's `ORD` (`sverify.sql.core._base`), private.
    ordered = f"{DUCKDB.row_ordinal()} AS {DUCKDB.quote('o')}" in sql
    if ordered:
        for name, table in tables.items():
            # A column named `rowid` shadows the pseudo-column, so the rows
            # would be numbered by that column's values, not by their order.
            if any(c.lower() == DUCKDB.row_ordinal() for c in table.schema.names):
                raise UnsupportedError(
                    f"table {name} has a column named rowid, which DuckDB numbers its rows "
                    "by, so the plan cannot follow its row order: rename the column"
                )
    with database.shared_cursor("sverify_duckdb.engine", sweep=True) as db:
        if ordered and not _keeps_insertion_order(db):
            # The copies below number their rows with `rowid` in the order
            # they are inserted, which DuckDB keeps only with the setting on:
            # off, a parallel insert numbers them in any order (#4359, U64).
            raise UnsupportedError(
                "this plan follows its input's row order, which DuckDB keeps only with "
                "preserve_insertion_order on: SET preserve_insertion_order = true"
            )
        drops: list[Callable[[], None]] = []
        try:
            for name, table in tables.items():
                if isinstance(table, Native):
                    # A view reads the table where it is; a table holds its
                    # rows in order when the plan needs `rowid`.
                    schema = widths[name].schema
                    drops.append(_attach_widened(table, db, name, schema, table=ordered))
                    continue
                if not ordered:
                    # A view of the Arrow data, without copying it.
                    db.register(name, table)
                    drops.append(functools.partial(_unregister, db, name))
                    continue
                # A real table (not a view on the Arrow data): `rowid` numbers its
                # rows in insertion order, which `to_sql` uses as the scan order.
                db.register("__sverify_input", table)
                db.execute(
                    f"CREATE TEMP TABLE {DUCKDB.quote(name)} AS SELECT * FROM __sverify_input"
                )
                db.unregister("__sverify_input")
                drops.append(functools.partial(_drop, db, name))
            if not keep:
                return db.sql(sql).to_arrow_table()
            name = Resident.new_name()
            db.execute(f"CREATE TABLE main.{DUCKDB.quote(name)} AS {sql}")
            schema = db.sql(f"SELECT * FROM main.{DUCKDB.quote(name)} LIMIT 0").to_arrow_table()
            return Resident(name, schema.schema)
        finally:
            for drop in drops:
                drop()


def _attach_widened(
    native: Native,
    db: duckdb.DuckDBPyConnection,
    name: str,
    schema: pa.Schema,
    *,
    table: bool,
) -> Callable[[], None]:
    """`attach`, with each column cast to its type in `schema`, the plan's
    widths (`widen_tables`): a FLOAT column of a file is read as DOUBLE where the
    plan was verified for one (#4877)."""
    if schema == native.schema:
        return attach(native, db, name, table=table)
    casts = ", ".join(
        f"CAST({_q(f.name)} AS {t}) AS {_q(f.name)}"
        for f, was, t in zip(schema, native.schema, duckdb_types(schema), strict=True)
        if f.type != was.type
    )
    source, kind = f"__sverify_narrow_{uuid.uuid4().hex}", "TABLE" if table else "VIEW"
    drop_source = attach(native, db, source)
    try:
        db.execute(
            f"CREATE OR REPLACE TEMP {kind} {_q(name)} AS "
            f"SELECT * REPLACE ({casts}) FROM {_q(source)}"
        )
    except BaseException:
        drop_source()
        raise

    def drop() -> None:
        db.execute(f"DROP {kind} IF EXISTS {_q(name)}")
        drop_source()

    return drop


def _keeps_insertion_order(db: Any) -> bool:
    """Is `preserve_insertion_order` on in `db`'s session?"""
    rows = db.execute("SELECT current_setting('preserve_insertion_order')").fetchall()
    return bool(rows and rows[0][0])


#: DuckDB folds the case of ASCII letters only, in column names too.
_ASCII_LOWER = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)


def _check_names(plan: str | dict, tables: Mapping[str, pa.Table | Native]) -> None:
    """Refuse what DuckDB would read as another name than the plan's.

    A table is held under its whole name (`tables` is keyed by the parts joined
    with dots), where the SQL names a qualified read by its parts, which DuckDB
    looks up as a schema and a table. And DuckDB names are case-insensitive:
    an Arrow view renames the second of two fields that differ only in case
    (`A` becomes `A_1`), and the SQL's `"A"` reads the first (duckdb-F4)."""
    from sverify.errors import UnsupportedError

    if any("." in name for name in tables):
        parsed = json.loads(plan) if isinstance(plan, str) else plan
        for o in objects(parsed):
            names = o.get("namedTable", {}).get("names", ())
            if len(names) > 1 and ".".join(names) in tables:
                raise UnsupportedError(
                    f"table {'.'.join(names)!r} is read by a qualified name: DuckDB's engine "
                    "holds each input under one name, so read it as a single name"
                )
    for name, table in tables.items():
        if isinstance(table, pa.Table):
            seen: dict[str, str] = {}
            for field in table.schema.names:
                key = field.translate(_ASCII_LOWER)
                if key in seen:
                    raise UnsupportedError(
                        f"table {name!r} has fields {seen[key]!r} and {field!r}, which DuckDB "
                        "reads as one name: rename one"
                    )
                seen[key] = field


def _unregister(db: duckdb.DuckDBPyConnection, name: str) -> None:
    db.unregister(name)


def _drop(db: duckdb.DuckDBPyConnection, name: str) -> None:
    db.execute(f"DROP TABLE IF EXISTS {DUCKDB.quote(name)}")


def _check_values(db: Any, name: str, columns: Sequence[tuple[str, str]]) -> None:
    """Refuse a view whose `columns` hold a date or timestamp outside the
    portable profile's calendar, 0001-01-01 to 9999-12-31 (D32), where DuckDB
    computes and the portable profile raises (duckdb-calendar-range), or an
    integer of more than 38 digits (D46): one range predicate per column."""

    for column, what in columns:
        if what == "dates":
            lo, hi = "DATE '0001-01-01'", "DATE '9999-12-31'"
        elif what == "integers":
            lo, hi = f"-{'9' * 38}", "9" * 38
        else:
            lo, hi = "TIMESTAMP '0001-01-01 00:00:00'", "TIMESTAMP '9999-12-31 23:59:59.999999'"
        q = _q(column)
        bad = f"{q} < {lo} OR {q} > {hi}"
        # As a DECIMAL, DuckDB fails to write -2^127 as text.
        shown = f"CAST({q} AS HUGEINT)" if what == "integers" else q
        ((count, example),) = database.fetched(
            db,
            f"SELECT count(*), CAST(min({shown}) FILTER (WHERE {bad}) AS VARCHAR) "
            f"FROM {_q(name)} WHERE {bad}",
        )
        if count and what == "integers":
            raise UnsupportedError(
                f"{column} holds integers of more than 38 digits ({count}, e.g. {example}); "
                "sverify reads a HUGEINT as DECIMAL(38, 0). Filter them, or read the column as "
                "text or DOUBLE."
            )
        if count:
            raise UnsupportedError(
                f"{column} holds {what} outside 0001–9999 ({count}, e.g. {example}); the "
                "portable profile's calendar covers 0001–9999. Filter them, or read the column "
                "as text."
            )


class IbisTables:
    """A connection's tables in an Ibis DuckDB backend (`Store.ibis`): the
    backend its own Ibis queries and the pipelines' state tables run on, on a
    cursor of its own to the process's database (`sverify_duckdb.database`), where
    the tables DuckDB holds live too. The backend is made on first need, with
    the tables put so far; a table DuckDB reads where it is (`Native`) makes
    it at once, since its rows are checked over a view."""

    name = "duckdb"

    def __init__(self) -> None:
        self._backend: Any = None
        self._tables: dict[str, pa.Table | Native] = {}
        self._ranged: dict[str, Sequence[tuple[str, str]]] = {}
        self._views: dict[str, Callable[[], None]] = {}
        # A connection that goes away without a `drop` still drops its views, which
        # release their secrets (#6238). The finalizer holds the dict, not `self`.
        weakref.finalize(self, _drop_views, self._views)

    @property
    def backend(self) -> Any:
        """The Ibis DuckDB backend, made with the tables put so far. It is
        held once all of them are attached: stopped before, the next use makes
        another."""
        if self._backend is None:
            import ibis

            backend: Any = ibis.duckdb.from_connection(database.cursor())
            self._views.clear()
            for name, table in self._tables.items():
                self._attach(backend.con, name, table)
            self._backend = backend
        return self._backend

    def put(
        self, name: str, table: pa.Table | Native, ranged: Sequence[tuple[str, str]] = ()
    ) -> None:
        """Add table `name` (no table of that name is held): registered if it
        is Arrow, viewed where it is if it is a `Native`. The `ranged`
        columns' rows (`"dates"`, `"timestamps"` or `"integers"`, which the
        files' statistics leave open) are checked over the view for values
        outside the range of their type (`_check_values`)."""
        self._tables[name] = table
        self._ranged[name] = ranged
        if self._backend is not None:
            self._attach(self._backend.con, name, table)
        elif isinstance(table, Native):
            self.backend  # noqa: B018 - made with this table, its rows checked over the view

    def drop(self, name: str) -> None:
        """Remove table `name`; nothing happens if there is none. It is
        forgotten last, so that a drop an interrupt stopped can run again."""
        if (drop := self._views.get(name)) is not None:
            drop()
        elif isinstance(self._tables.get(name), pa.Table) and self._backend is not None:
            self._backend.con.unregister(name)
        for held in (self._views, self._ranged, self._tables):
            held.pop(name, None)

    def _attach(self, db: Any, name: str, table: pa.Table | Native) -> None:
        if isinstance(table, Native):
            # A scan whose files were removed is held, but cannot be read.
            if table.readable():
                # Noted before the view is there: left behind, it would refuse
                # an Arrow table of this name (#6151).
                self._views[name] = lambda: db.execute(f"DROP VIEW IF EXISTS {_q(name)}")
                self._views[name] = attach(table, db, name)
                _check_values(db, name, self._ranged.get(name, ()))
        else:
            db.register(name, table)


def _drop_views(views: dict[str, Callable[[], None]]) -> None:
    """Drop each view of a connection that is gone, as far as the database lets it."""
    for drop in list(views.values()):
        with contextlib.suppress(Exception):
            drop()
    views.clear()


def ibis_tables() -> IbisTables | None:
    """A connection's tables in Ibis's DuckDB backend (`Store.ibis`), or
    None where DuckDB is not installed: the connection then holds its tables
    alone, and its Ibis queries refuse to run."""
    try:
        import duckdb  # noqa: F401
    except ImportError:
        return None
    return IbisTables()
