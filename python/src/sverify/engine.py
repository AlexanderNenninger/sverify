"""Substrait producers, and DuckDB or Polars as consumer.

Internal: not part of sverify's public API (`docs/stability.md`); it may
change in any release.

`connect()` gives a `Connection`: named Arrow tables, the engine that runs
plans over them, and Ibis tables bound to them
(`con.table(name)`). `plan_json` compiles Ibis expressions with the vendored
producer (`sverify.ibis_substrait`, typed and engine-neutral) and SQL strings
(DuckDB's SQL) with sverify's lift (`sverify.sql_lift`). `run_plan` runs a plan in Lean's
written form (`substrait-check --write`, `--delta`) on the connection's engine
or the one a call names.
"""

from __future__ import annotations

import functools
import inspect
import json
import re
import threading
from collections.abc import (
    Callable,
    Collection,
    Iterable,
    Iterator,
    Mapping,
    MutableMapping,
    Sequence,
)
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal, cast

import ibis
import ibis.expr.datatypes as dt
import ibis.expr.operations as ops
import ibis.expr.types as ir
import pyarrow as pa
import pyarrow.compute as pc
import sqlglot as sg
import sqlglot.expressions as sge
from ibis.formats.pyarrow import PyArrowType

from sverify import _checker, _context, _engines, _plan_read, _plugins, _stages, _support
from sverify._checker import (  # noqa: F401  (re-exported: `sverify.engine.checker_path` and others)
    _CHECKER,
    _REBUILD,
    PROTOCOL,
    CheckerVersionError,
    _options,
    _run_checker,
    checker_build,
    checker_path,
    checker_refusal,
    run_checker,
)
from sverify._dialect import DialectDifference
from sverify._keys import canonical_key
from sverify._plan_read import objects
from sverify._plugins import SQL_DIALECT, Finite, Lifted, lift_sql, sql_front_end
from sverify._scan import Native, Scan
from sverify._to_schema import times_in_micros
from sverify._unsupported import SverifyError, UnsupportedError
from sverify._weighted import modelled
from sverify.ibis_substrait._base import plan_and_differences as ibis_plan
from sverify.sql_lift.surface import CONTEXT, keyed_table

Engine = str
"""An engine's name, as its plugin registers it (`sverify.engines`):
`"duckdb"`, `"polars"`, `"spark"`, and any installed one. A `Connection` runs
plans on the local ones (`ENGINES`); `sverify.engines.run` and
`Node.refresh` also run them on Spark."""
ENGINES: tuple[Engine, ...]
"""The engines a `Connection` runs plans on: every installed plugin whose
runner is local, such as `"duckdb"` and `"polars"` with their extras; the
default is the one whose plugin says it is. Loop over it to run a plan on
each, as the tests do.
`sverify.engines.run` also takes `"spark"` or a Spark session."""


def __getattr__(name: str) -> Any:
    # Read when it is used: importing this module loads no engine (#6018).
    if name == "ENGINES":
        return _engines.LOCAL
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


class _NoBackend:
    """The Ibis backend of a bound table on a connection whose engine does not
    hold its tables in Ibis: a table needs a source to be bound, and this one
    exists without one. A member Ibis asks of it is the backend of the default
    engine's store (`Store.ibis`), made on first need (`Connection._ibis`),
    as the pipelines' state tables and a user's own Ibis query over the
    connection's tables need. With none, each such member refuses, naming the
    engine to run on (`Report.run`)."""

    def __init__(self, con: Connection, engine: Engine):
        self._sverify_connection = con
        self._engine = engine

    @property
    def name(self) -> str:
        tables = self._sverify_connection._in_ibis()
        return self._engine if tables is None else tables.name

    def __getattr__(self, attr: str) -> Any:
        if attr.startswith("__") or attr in ("_sverify_connection", "_engine"):
            raise AttributeError(attr)
        if self._sverify_connection._in_ibis() is None:
            return _Refusal(self._engine)
        return getattr(self._sverify_connection._ibis, attr)


class _Refusal:
    """What a member of `_NoBackend` is where neither the connection's engine
    nor the default one gives an Ibis backend: calling it, or reading a member
    of it (`compiler.to_sqlglot`), raises the refusal."""

    def __init__(self, engine: Engine):
        self._engine = engine

    def __call__(self, *_args: Any, **_kwargs: Any) -> Any:
        raise NotImplementedError(
            f"an Ibis expression on a {self._engine} connection is not executed through Ibis "
            f"without DuckDB: run the plan with `Report.run(con, {self._engine!r})`, or "
            f"install sverify[duckdb], and set SVERIFY_ENGINE=duckdb where several engines "
            f"are installed"
        )

    def __getattr__(self, attr: str) -> Any:
        return self()


class _Arrow(MutableMapping[str, pa.Table]):
    """`Connection._arrow`: the connection's tables as Arrow tables. A table
    DuckDB reads where it is (`Native`) is read into Arrow
    when it is first looked up here, and is held as that Arrow table from
    then on."""

    def __init__(self, con: Connection):
        self._con = con

    def __getitem__(self, name: str) -> pa.Table:
        table = self._con._tables[name]
        if isinstance(table, Native):
            from sverify._store import running_on

            with running_on(self._con.engine):  # its files are read by the connection's engine
                self._con.put(name, table.to_arrow())
            table = self._con._tables[name]
        assert isinstance(table, pa.Table)
        return table

    def __setitem__(self, name: str, table: pa.Table) -> None:
        self._con.put(name, table)

    def __delitem__(self, name: str) -> None:
        if name not in self._con._tables:
            raise KeyError(name)
        self._con.drop(name)

    def __iter__(self) -> Iterator[str]:
        return iter(list(self._con._tables))

    def __len__(self) -> int:
        return len(self._con._tables)

    def __contains__(self, name: object) -> bool:
        return name in self._con._tables


class Connection:
    """Named Arrow tables, and the engine that runs plans over them.

    `sverify.connect()` makes one; the class is for type hints.

    * `create(name, schema, rows)` and `put(name, table)` add a table;
      `get(name)` is the table as given, the input of every engine, and
      `rows(name)` its rows. A table may instead be one DuckDB reads where
      it is: a table format's files (`Scan`), or a table DuckDB holds, such
      as a view's state.
    * `table(name)` is an Ibis table bound to it, through an Ibis DuckDB
      backend that views the Arrow tables. Contracts find a table's data
      and metadata through it, and Ibis's own `execute` works on it;
      `con.table(name).get_backend()` is the backend, for SQL of your own.
    * `engine` runs plans (`sverify.engines.run`) unless a call names
      another.

    Args:
        engine: As `sverify.connect` takes it. Default: the engine
            `SVERIFY_ENGINE` names, or else the only one installed.

    Attributes:
        engine: The engine that runs plans unless a call names another.

    Raises:
        ValueError: `engine` is unknown.
    """

    def __init__(self, engine: Engine | None = None):
        plugin = _plugins.find(engine if engine is not None else _engines.default())
        if plugin is None or plugin.runner is None or not plugin.runner.local:
            raise _engines.not_installed(plugin.engine if plugin else engine) or ValueError(
                _no_engine(engine, plugin)
            )
        self.engine: Engine = plugin.engine  # type: ignore[assignment] - an installed engine's name
        self._tables: dict[str, pa.Table | Native] = {}
        # What a table format's metadata says about each table read from one
        # (`contracts.register_facts`): the table's own, dropped with it, so
        # a replacement never inherits them (#4475).
        self._facts: dict[str, list[Any]] = {}
        self._arrow: MutableMapping[str, pa.Table] = _Arrow(self)
        # The tables in Ibis (`Store.ibis`), asked for on first need.
        self._ibis_tables: Any = _UNASKED
        # The backend a bound table reads through: the engine's own Ibis
        # backend where its store gives one (DuckDB's), and a stub that runs
        # nothing where the tables are in another engine's (Polars's are in
        # DuckDB's). Which engine is the default changes nothing (#5003).
        tables = self._in_ibis()
        own = tables is not None and tables.name == self.engine
        self._source: Any = self._ibis if own else _NoBackend(self, self.engine)
        # A bound table keeps its backend alive, and the backend its connection.
        self._source._sverify_connection = self
        # Held while a run binds its context row (`Report.run`, D80): the row
        # is one table of the connection, so two runs binding theirs at once
        # take turns (#4502, Z8).
        self._binding = threading.RLock()

    def table(self, name: str) -> ir.Table:
        """Table `name` as an Ibis table bound to the connection. Its schema is
        the Arrow table's, nullability included (DuckDB's view of it drops
        NOT NULL, which contracts read).

        Args:
            name: A table of the connection.

        Returns:
            The bound Ibis table.

        Raises:
            KeyError: The connection has no table `name`.
        """
        schema = ibis_schema(self.schema(name))
        return ops.DatabaseTable(name, schema=schema, source=self._source).to_expr()

    def _in_ibis(self) -> Any:
        """The connection's tables in Ibis (`Store.ibis`): its own engine's
        store's, else the default engine's, asked once; None where there is
        none."""
        if self._ibis_tables is _UNASKED:
            from sverify._store import _shared, optional

            tables = optional(lambda store: store.ibis(), _shared(self.engine))
            if tables is not None:
                for name, table in self._tables.items():
                    tables.put(name, table, _ranged_columns(name, table, rows_checked=True))
            self._ibis_tables = tables
        return self._ibis_tables

    @property
    def _ibis(self) -> Any:
        """The Ibis backend, made on first need with the tables the
        connection holds. A connection on the engine the backend is of
        (DuckDB) asks for it at once; the others only when something
        executes SQL over their tables through Ibis."""
        tables = self._in_ibis()
        if tables is None:
            return _Refusal(self.engine)()  # raises
        backend = tables.backend
        if not hasattr(backend, "_sverify_connection"):
            # The connection's own instance: what reads a table through Ibis compiles it here.
            compile_ = backend.compile

            def compile(expr: Any, *args: Any, **kwargs: Any) -> Any:
                refuse_hidden_tables(expr)
                return compile_(expr, *args, **kwargs)

            backend.compile = compile
            # `create_table` and `cache` write their SQL without `compile`, after these hooks.
            hooks = backend._run_pre_execute_hooks

            def run_hooks(expr: Any) -> None:
                refuse_hidden_tables(expr)
                hooks(expr)

            backend._run_pre_execute_hooks = run_hooks
        backend._sverify_connection = self
        return backend

    def create(
        self, name: str, schema: ibis.Schema | pa.Schema, rows: Iterable[tuple] = ()
    ) -> None:
        """Add table `name` with `schema` (Ibis or Arrow) and `rows` (tuples
        in schema order), replacing any table of that name.

        Args:
            name: The table's name.
            schema: Its schema, as an Ibis or Arrow schema. An Arrow schema
                can mark columns NOT NULL (`nullable=False`), which contracts
                use.
            rows: Tuples in the schema's column order. Default: no rows.
        """
        arrow_schema = schema if isinstance(schema, pa.Schema) else schema.to_pyarrow()
        self.put(name, to_arrow(rows, arrow_schema))

    def rows(self, name: str) -> list[tuple]:
        """The rows of table `name`, as tuples in schema order, in the
        table's order.

        Raises:
            KeyError: The connection has no table `name`.
        """
        return arrow_rows(self._arrow[name])

    def has(self, name: str) -> bool:
        """Whether the connection has a table `name`."""
        return name in self._tables

    def get(self, name: str) -> pa.Table | Native:
        """Table `name` as it is held: an Arrow table, or a table DuckDB
        reads where it is (`Native`)."""
        return self._tables[name]

    def schema(self, name: str) -> pa.Schema:
        """The Arrow schema of table `name`."""
        return self._tables[name].schema

    def put(self, name: str, table: pa.Table | Native) -> None:
        """Add or replace table `name`. An Arrow table is held without a copy,
        except that second and millisecond timestamp columns are cast to
        microseconds; the cast also drops the schema's own metadata (each
        field keeps its metadata). The engines read `-0.0` as `0.0` and every
        NaN as one, as the model has them. A DuckDB connection registers the
        table with its Ibis backend.

        Args:
            name: The table's name.
            table: Its contents, or a table DuckDB reads where it is (a
                `Scan` of files, a table it holds), which the Ibis backend
                views.

        A table the checks refuse leaves the one already under `name` as it was,
        and so does an interrupt: the connection holds one of the two at every
        moment (#6151).
        """
        if isinstance(table, Native):
            _refuse_coarse_timestamps(table.schema)
            if isinstance(table, Scan):
                table = replace(table, schema=plain_schema(table.schema))
        else:
            _check_times(table.schema)
            check_values(table)
            table = _widen_timestamps(table)
        tables = self._in_ibis()
        ranged = _ranged_columns(name, table, rows_checked=tables is not None)
        old = self._tables.get(name)
        try:
            self._replace(name, table, tables, ranged)
        except BaseException:
            if old is None:
                self.drop(name)
            else:
                self._tables[name] = old
                self._replace(name, old, tables, ())  # it passed the checks before
            raise

    def _replace(
        self, name: str, table: pa.Table | Native, tables: Any, ranged: Sequence[tuple[str, str]]
    ) -> None:
        """Hold `table` as `name`, here and in Ibis's `tables`, where the
        engine checks the rows of its `ranged` columns."""
        self._facts.pop(name, None)
        if tables is not None and name in self._tables:
            tables.drop(name)
        self._tables[name] = table
        if tables is not None:
            tables.put(name, table, ranged)

    def drop(self, name: str) -> None:
        """Remove table `name`; nothing happens if there is none."""
        self._facts.pop(name, None)
        if self._tables.pop(name, None) is None:
            return
        if self._ibis_tables not in (_UNASKED, None):
            self._ibis_tables.drop(name)


#: `Connection._ibis_tables` before the store is asked, and a plan not in `_REFUSALS`.
_UNASKED: Any = object()


def _no_engine(engine: Any, plugin: Any) -> str:
    """Why nothing runs plans on `engine`: no `plugin` is installed, it brings no runner,
    or a connection was asked for and its runner isn't local (#6855)."""
    if plugin is None:
        why = f"unknown engine {engine!r}"
    elif plugin.runner is None:
        why = f"the package of the engine {plugin.engine!r} brings no runner, so it runs no plan"
    else:
        why = (
            f"a connection can't run its plans on {plugin.engine!r} by default, since its runner "
            f"isn't local (`Runner.local`): name it in a run, `report.run(con, {plugin.engine!r})`"
        )
    return f"{why}; expected one of {_engines.LOCAL}"


def connect(engine: Engine | None = None) -> Connection:
    """A new, empty connection whose plans run on `engine`.

    Args:
        engine: `"duckdb"`, `"polars"`, or an installed engine from outside
            sverify whose runner is local (`sverify.engines.ENGINES` lists
            them). Default: the engine
            `SVERIFY_ENGINE` names, or else the only one installed.

    Returns:
        A connection with no tables. Add them with
        `Connection.create` or `Connection.put`.

    Raises:
        ValueError: `engine` is unknown.
    """
    return Connection(engine)


_NUMBERED = re.compile(r"t\d+", re.IGNORECASE)


def refuse_hidden_tables(expr: Any, later: bool = False) -> None:
    """Refuse `expr` where Ibis's SQL for it reads a CTE in place of a table (IB-35, #7005).

    Ibis names the CTE of a relation that is read twice `t0`, `t1` and so on, and that of
    `alias(name)` as the user does, and doesn't look whether the query reads a table of that
    name. With `later`, any table named `t<number>` beside such a CTE counts: a step added to
    `expr` gives the CTEs other numbers."""
    from sverify._unsupported import UnsupportedError

    op = expr.op()
    tables = {t.name.lower(): t.name for t in op.find(ops.PhysicalTable) if not _schema_of(t)}
    texts = op.find((ops.SQLQueryResult, ops.SQLStringView))
    for text in texts:
        own = getattr(text.parent, "name", None) if isinstance(text, ops.SQLStringView) else None
        named = sg.parse_one(text.query, read=ibis.get_backend(expr).dialect).find_all(sge.Table)
        tables.update((t.name.lower(), t.name) for t in named if not t.db and t.name != own)
    if not (any(map(_NUMBERED.fullmatch, tables)) or (tables and op.find(ops.AliasedRelation))):
        return  # no compilation, for nearly every query
    backend = ibis.get_backend(expr)
    compiler = getattr(backend, "compiler", None)
    if not hasattr(compiler, "to_sqlglot"):
        return  # a backend without SQL, such as Polars's
    ctes = {c.alias.lower() for c in compiler.to_sqlglot(expr).ctes}
    numbered = later and any(map(_NUMBERED.fullmatch, ctes))
    for key, name in tables.items():
        if key in ctes or (numbered and _NUMBERED.fullmatch(key)):
            own = hasattr(backend, "_sverify_connection")
            raise UnsupportedError(
                f"the table {name!r} has the name of a CTE that Ibis writes into the SQL of this "
                "query, or may write once a step is added, and would be read as that CTE: "
                + (
                    "put it under another name, or run the plan with Report.run"
                    if own
                    else f"read it with its schema, as con.table({name!r}, database=...), "
                    "or rename it"
                )
            )


def _schema_of(table: Any) -> str | None:
    """The schema a table is read from, where its name says one: no CTE hides that table."""
    return getattr(getattr(table, "namespace", None), "database", None)


def connection_of(table: ir.Table) -> Connection | None:
    """The connection a bound Ibis table reads from, if any."""
    try:
        backend = ibis.get_backend(table)
    except Exception:  # noqa: BLE001 - unbound
        return None
    return getattr(backend, "_sverify_connection", None)


def plan_json(con: Connection, query: ir.Table | str, semantics: str = "portable") -> str:
    """The Substrait plan of a query, as protobuf JSON: an Ibis expression
    through the vendored producer, SQL through sverify's lift
    (`substrait_json`) with `semantics`."""
    schemas = (
        {name: ibis_schema(con.schema(name)) for name in con._arrow}
        if isinstance(query, str)
        else {}
    )
    return plan_json_over(schemas, query, semantics)


def plan_json_over(
    schemas: Mapping[str, ibis.Schema], query: ir.Table | str, semantics: str = "portable"
) -> str:
    """`plan_json` for a query over the tables `schemas` names, with no
    connection: the verifier holds no table, only schemas."""
    return plan_and_differences(schemas, query, semantics)[0]


def plan_and_differences(
    schemas: Mapping[str, ibis.Schema], query: ir.Table | str, semantics: str = "portable"
) -> tuple[str, tuple[DialectDifference, ...]]:
    """`plan_json_over`, and where the portable semantics reads DuckDB's SQL differently from
    DuckDB (`Report.dialect_differences`): a query's, or the SQL inside an Ibis one."""
    with _stages.stage("lift"):
        if isinstance(query, str):
            lifted = lift_sql_plan(query, schemas, semantics)
            return json.dumps(lifted.plan), lifted.differences
        # `ibis.now()` and `ibis.today()` read the context, as `verify` reads them
        # (D80); an `ibis.param` stays refused: no report binds it here.
        query, _, _ = _context.of_ibis(query, semantics, first=None)
        plan, differences = ibis_plan(query, semantics)
        return json.dumps(plan), differences


def substrait_json(con: Connection, sql: str, semantics: str = "portable") -> str:
    """Compile DuckDB's SQL to a Substrait plan with sverify's lift
    (`sverify.sql_lift`, SQLGlot), as protobuf JSON.

    The plan reads the connection's tables by name, and states every choice
    DuckDB's SQL leaves implicit: casts, output types, function options and
    sort directions.

    Args:
        con: The connection whose tables the SQL reads.
        sql: A query in DuckDB's SQL dialect.
        semantics: `"portable"` (the default, as for `sv.verify` and
            `sv.sql`): what sverify's reference model computes; or
            `"duckdb"`: what DuckDB computes where the two differ. Before
            0.6 the default was `"duckdb"`.

    Returns:
        The Substrait plan as protobuf JSON.

    Raises:
        Unsupported: The query is outside what the lift reads (a
            `ValueError`), saying what.
    """

    schemas = {name: ibis_schema(con.schema(name)) for name in con._arrow}
    return json.dumps(lift_sql_plan(sql, schemas, semantics).plan)


def lift_sql_plan(
    query: str,
    schemas: Mapping[str, ibis.Schema],
    semantics: str = "portable",
) -> Lifted:
    """The lift of `query` (`sverify.engines.Lifted`) by DuckDB's installed
    front-end, over the tables of `schemas`
    whose name the query reads, in the argument order of every lift
    (`SQLFrontEnd.lift`). A string of `verify` is DuckDB's; `sverify.sql`
    reads other dialects through their front-ends (`EnginePlugin.sql`)."""
    return lift_sql(SQL_DIALECT, query, tables_read_of(query, schemas, SQL_DIALECT), semantics)


def tables_read_of[T](query: str, tables: Mapping[str, T], dialect: str) -> dict[str, T]:
    """The entries of `tables` whose name `query`, in `dialect`, may read: a
    key matches by its last part and in any case, as `shop.main.Orders` does
    in a query that reads `orders`."""
    _, front = sql_front_end(dialect)
    read = _names_read(query, front.read)
    return {n: t for n, t in tables.items() if _name(n, front.read) in read}


def _names_read(sql: str, dialect: str) -> set[str]:
    """The table names `sql` reads, lower-cased and without their schema or
    catalog; none where SQLGlot cannot parse it (the lift says why). The
    front-end resolves the rest: an input of such a name that the query does
    not read is left unread."""
    try:
        return {t.name.lower() for t in sg.parse_one(sql, read=dialect).find_all(sge.Table)}
    except sg.errors.ParseError:
        return set()


def _name(key: str, dialect: str) -> str:
    """The table name of an input's key (`shop.main.orders` gives `orders`), lower-cased."""
    if not any(q in key for q in "\"`'["):
        return key.rpartition(".")[2].lower()  # what SQLGlot gives, without a parse
    return keyed_table(key, dialect).name.lower()


def quote(name: str) -> str:
    """A quoted SQL identifier."""
    return '"' + name.replace('"', '""') + '"'


class SQLError(SverifyError, ValueError):
    """A SQL producer refused a query."""

    code = "sql_refused"


def canonical(table: pa.Table) -> pa.Table:
    """Doubles as the model has them: `-0.0` as `0.0` and every NaN as the
    positive one."""
    return pa.Table.from_arrays([canonical_key(c) for c in table.columns], schema=table.schema)


class NotIncrementalError(SverifyError):
    """The plan is outside the fragment with verified delta rules.

    Raised by `sverify.engines.plan.delta_plans` for a plan with an operator
    without a delta rule (a left, semi or anti join, an aggregate, a window,
    `DISTINCT`, `LIMIT` or `UNNEST`). A node over such a plan is maintained
    from a state per group or key where sverify keeps one (`sverify._linear`,
    `sverify._semi`), and recomputed otherwise, so refreshing it does not
    raise this. The message is the checker's reason.
    """

    code = "not_incremental"


def delta_plans(plan_json: str) -> list[str]:
    """Ask Lean for the weighted delta plan of a Substrait JSON plan; its
    output is the change to the view.

    The delta plan reads the view's input tables `t` at their old contents
    and their changes as tables `t$delta`, which have the columns of `t` and
    an extra `__weight` column (+1 for an inserted row, -1 for a deleted
    one). Its output has the view's columns and a weight column likewise: the last
    one, also where the view has a column of that name.

    Args:
        plan_json: A Substrait plan as protobuf JSON, as
            `sverify.engines.plan.substrait_json` or a node's `plan` write it.

    Returns:
        The delta plan, a Substrait JSON plan in Lean's written form, as a
        one-item list. A checker older than 0.8 printed several plans whose
        outputs add up to the change; callers concatenate the outputs.

    Raises:
        sverify.errors.NotIncrementalError: The plan has an operator without a
            verified delta rule.
        ValueError: The checker rejects the plan, or a table or a column of a
            table has a name that the changes use.
    """
    code, out, err = run_checker(("--delta",), plan_json)
    if code == 3:
        raise NotIncrementalError(err.strip())
    if code != 0:
        raise checker_failed("--delta", err)
    return out.splitlines()


def stale_checker(path: Path | None = None) -> str | None:
    """Why the checker at `path` is older than this sverify, where it is a
    build in a source checkout (`.lake/build/bin/substrait-check`, an
    editable install or `SVERIFY_CHECKER`) and a Lean source of that checkout
    is newer than it; None otherwise. A checker that speaks this sverify's
    protocol may still lack a feature the Python side asks for."""
    try:
        path = (path or checker_path()).resolve()
        root = path.parents[3]
        if path.parent.parts[-3:] != (".lake", "build", "bin"):
            return None
        sources = [
            root / "SubstraitLean.lean",
            *(root / "SubstraitLean").rglob("*.lean"),
            *(root / "core").rglob("*.lean"),
            *(root / "analysis").rglob("*.lean"),
            *(root / "frontend").rglob("*.lean"),
            *(root / "engines").rglob("*.lean"),
        ]
        built = path.stat().st_mtime
        newer = [f for f in sources if f.exists() and f.stat().st_mtime > built]
    except (OSError, IndexError):
        return None
    if not newer:
        return None
    return (
        f"the checker at {path} is older than this sverify: {len(newer)} Lean source(s) "
        f"changed since it was built (e.g. {newer[0].relative_to(root)}); {_REBUILD}, "
        "or unset SVERIFY_CHECKER"
    )


def checker_failed(mode: str, err: str) -> Exception:
    """The error for a checker request that failed: `CheckerVersionError`
    where the checker is a stale build (`stale_checker`), else an
    `UnsupportedError` (a `ValueError`) with the checker's message and its
    exit."""
    if (why := stale_checker()) is not None:
        return CheckerVersionError(f"{why}. The checker said: {err.strip()}")
    return checker_refusal(mode, err)


def read_tables(plan: dict) -> list[str]:
    """Named tables a Substrait plan reads, each once, in the plan's order."""
    found: dict[str, None] = {}
    for o in objects(plan, ordered=True):
        if "namedTable" in o:
            found[".".join(o["namedTable"]["names"])] = None
    return list(found)


#: The sort directions that state a key's NULL placement (`SortKey.stated`):
#: not `UNSPECIFIED` (or none, which protobuf's JSON leaves out), not `CLUSTERED`.
STATED_DIRECTIONS = frozenset(
    f"SORT_DIRECTION_{d}_NULLS_{n}" for d in ("ASC", "DESC") for n in ("FIRST", "LAST")
)


def sorts_stated(plan: object) -> bool:
    """Does every sort key of `plan` (protobuf JSON, parsed) state its NULL
    placement, and is none clustered (`Rel.sortsStatedB`)? A `SortRel`'s, a
    window function's and a measure's keys are each a `"sorts"` list."""
    return all(
        not isinstance(sorts := o.get("sorts"), list)
        or all(isinstance(k, dict) and k.get("direction") in STATED_DIRECTIONS for k in sorts)
        for o in objects(plan)
    )


def stated_plan(plan_json: str) -> str:
    """`plan_json` with every sort key's NULL placement stated (ruling 289
    O1, O2): as it is where every key states one (`sorts_stated`), with no
    checker call; otherwise as the checker writes it with `--write-sorts`
    (`Rel.writeSorts`: an open key's placement as the portable semantics reads it,
    `NULLS_LAST`, D8, and a clustered key sorted in its direction), which
    rewrites nothing else and has none of `--write`'s gates, so a plan a writer
    ran before is not refused. It reads `plan_json` in the written form
    (`written_plan`). The front ends state every placement, and the
    checker writes every plan it hands an engine stated, so only a plan built
    by hand takes the call. Each public path to a writer (`run_plan`,
    `run_guard_free`, `sverify.engines.plan.to_sql`, `Node.to_sql`, the
    shards) goes through this; the writers assert it (`unstated_sort`).

    Raises:
        UnsupportedError: The checker cannot read the plan.
    """
    if sorts_stated(json.loads(plan_json)):
        return plan_json
    code, out, err = run_checker(("--write-sorts",), plan_json)
    if code != 0:
        raise checker_failed("--write-sorts", err or out)
    return out


def options_table() -> dict:
    """The checker's choices tables (`--options`): the options, each profile's
    choices rows, the groups and the profiles
    (`sverify._checker._options`, which the writers read too)."""
    return _options()


@_checker.per_install(maxsize=64)
def _shims_open(engine: str) -> bool:
    """Does `engine`'s table leave the portable profile's choice at an option the
    aggregate shims decide, so that `Rel.aggShims` may write something into its
    plans? The options are those a profile's row proves by `Rel.AllowedI.aggShims`
    in the checker's choices tables (`--options`), so this reads the tables, not
    a list kept here. Without the tables, or for an engine they don't have, it
    answers yes and `engine_plan` asks the checker. So it does for an engine whose
    plans the checker rewrites itself (`sql.lowering.rewrites`)."""
    from sverify.sql import lowering

    if lowering.rewrites(engine):
        return True
    choices = options_table().get("choices") or {}
    if engine not in choices or "reference" not in choices:
        return True
    shimmed = {
        r.get("option")
        for rows in choices.values()
        for r in rows
        if r.get("theorem") == "Rel.AllowedI.aggShims"
    }

    def at(profile: str) -> dict:
        return {
            (r.get("group"), r.get("option")): r.get("choice")
            for r in choices[profile]
            if r.get("option") in shimmed
        }

    return at(engine) != at("reference")


#: The relations whose functions the aggregate shims rewrite.
_SHIMMED_KEYS = frozenset({"aggregate", "windowFunction"})


def _holds_key(plan_json: str, keys: frozenset[str]) -> bool:
    """Does the JSON text hold an object key of `keys`? Read from the text,
    unless a `\\u` escape could spell a key otherwise (#4492, Y4): then from
    the parsed JSON."""
    if any(f'"{k}"' in plan_json for k in keys):
        return True
    if "\\u" not in plan_json:
        return False

    def walk(x: object) -> bool:
        if isinstance(x, dict):
            return any(k in keys or walk(v) for k, v in x.items())
        return isinstance(x, list) and any(walk(v) for v in x)

    return walk(json.loads(plan_json))


def engine_plan(plan_json: str, engine: str) -> str:
    """The plan `engine`'s runner runs: `plan_json` with the aggregate shims
    of `engine`'s profile written into it and every sort key's NULL placement
    stated (`substrait-check --write-engine`: `Rel.aggShims`, proved by
    `Rel.AllowedI.aggShims`, then `Rel.writeSorts`). `plan_json` is in the checker's
    written form (`written_plan`), where arithmetic without a type is 64-bit (#5543).
    Where the engine's table
    allows an aggregate a behaviour the portable semantics does not, at an option the
    shims decide (`aggShimOptions`: a `SUM` or `AVG` of no values), the plan
    computes the portable profile's value itself, so the writer renders the native
    aggregate. A plan without an aggregate or a window function, or on an
    engine whose table opens none of those options (`_shims_open`), takes no
    checker call (`stated_plan`). Polars's translation reads every plan through
    here, and so does every SQL writer whose dialect sets `Dialect.engine_plan`
    (DuckDB's, Spark's; `writer_plan`, #2902).

    Raises:
        UnsupportedError: The checker cannot read the plan, or knows no
            engine `engine`.
    """
    return _engine_plan(plan_json, engine, checker_build())


@functools.lru_cache(maxsize=256)
def _engine_plan(plan_json: str, engine: str, build: Any) -> str:
    """`engine_plan`, once per plan, engine and checker build (#3640)."""
    if not _shims_open(engine) or not _holds_key(plan_json, _SHIMMED_KEYS):
        return stated_plan(plan_json)
    request = json.dumps({"engine": engine, "plan": json.loads(plan_json)})
    code, out, err = run_checker(("--write-engine",), request)
    if code != 0:
        raise checker_failed("--write-engine", err or out)
    return out


def writer_plan(plan_json: str, dialect: Any, *, stated: bool = False) -> str:
    """The plan a writer or runner for `dialect` (a `Dialect`, an engine's
    name, an engine's `EnginePlugin`, or None for no engine) takes, the one boundary every
    path to an engine crosses (ruling 482, F4): `run_plan`, `run_guard_free`,
    `run_sharded`, `sverify.engines.plan.to_sql`, `Node.to_sql` and
    `Report.to_sql`, the data checks through `run_plan`. It is the checker's
    engine plan (`engine_plan`) where the dialect sets `Dialect.engine_plan`
    (DuckDB's, Spark's), so the shims its proofs cover reach the SQL (#2902),
    else the plan as stated (`stated_plan`); then the dialect's own refusals
    (`Dialect.refuse_plan`) run on that plan, the one it writes (#4606). An
    engine without a `Dialect` is asked for the functions the checker states for it
    (`_support.check`), and refuses the rest as its runner translates the plan,
    which is what its route asked (`writer_refusal`).

    `stated`: the plan already states every sort key (the checker wrote it), so
    where no shim applies it is returned as it is, without a parse.

    Raises:
        UnsupportedError: The checker cannot read the plan, or the dialect
            refuses it.
        ValueError: `dialect` names no dialect.
    """
    from sverify.sql.core._base import WriterUnsupported

    runner = None
    if isinstance(dialect, _plugins.EnginePlugin):
        runner, dialect = dialect.engine, _plugins.writes(dialect)
    out, dialect = _engine_form(plan_json, dialect, stated=stated)
    if dialect is None and runner is not None and _ask_functions(runner, out):
        _support.check(json.loads(out), runner, UnsupportedError)  # raises it with its hint
    if dialect is not None and (reason := _ask_dialect(dialect, out)):
        raise WriterUnsupported(
            reason, hint="verify the plan for another engine, or rewrite the step it refuses"
        )
    return out


def _engine_form(plan_json: str, dialect: Any, *, stated: bool = False) -> tuple[str, Any]:
    """The plan a writer for `dialect` takes (`writer_plan`), before its
    refusals, and the `Dialect` a name stands for."""
    if isinstance(dialect, str):
        from sverify.sql import dialect_of

        dialect = dialect_of(dialect)
    if getattr(dialect, "engine_plan", False) and _shims_open(dialect.name):
        return engine_plan(plan_json, dialect.name), dialect
    return (plan_json if stated else stated_plan(plan_json)), dialect


def writer_refusal(
    plan_json: str, target: Any, inputs: Mapping[str, Any] | None = None
) -> str | None:
    """Why `target`, a `Dialect` or an engine's `EnginePlugin`, cannot run
    `plan_json`, or None: what a route asks before anything runs (#4359). A
    dialect is asked as `writer_plan` asks it, so the run that follows asks
    nothing more. An engine's runner is asked after its dialect (`Runner.refuse_plan`),
    over empty tables of the types the plan declares, or of the Ibis schemas `inputs`
    where the plan doesn't give a type. Where neither does, the run asks
    (`_refused_at_run`)."""
    runner, engine, dialect = None, "", target
    if isinstance(target, _plugins.EnginePlugin):
        runner, engine, dialect = target.runner, target.engine, _plugins.writes(target)
    if dialect is not None:
        plan_json, dialect = _engine_form(plan_json, dialect)
        if (reason := _ask_dialect(dialect, plan_json)) is not None:
            return reason
    if runner is None or runner.refuse_plan is None:
        return None

    def declared(table: str) -> pa.Schema | None:
        schema = (inputs or {}).get(table)
        try:
            return None if schema is None else schema.to_pyarrow()
        except (KeyError, TypeError, NotImplementedError):
            return None  # Ibis has no Arrow type for a column: the run knows it

    return _ask_runner(runner, engine, plan_json, declared)


def _ask_runner(
    runner: _plugins.Runner,
    engine: str,
    plan_json: str,
    actual: Callable[[str], pa.Schema | None],
) -> str | None:
    """`_ask` of `Runner.refuse_plan`, over empty tables (`empty_inputs`). Their types
    are in the key where the plan alone doesn't give them."""
    from sverify._run_schema import empty_inputs

    refuse, plan = runner.refuse_plan, json.loads(plan_json)
    tables = None if refuse is None else empty_inputs(plan, actual)
    if refuse is None or tables is None:
        return None
    types = tuple(sorted((t, str(rows.schema)) for t, rows in tables.items()))
    return _ask((refuse, types), engine, plan_json, lambda plan: refuse(plan, tables))


class RefusedAtRun(UnsupportedError):
    """`Runner.refuse_plan` refused the plan at its run, where the types were known first."""

    def __init__(self, why: str):
        hint = "verify the plan for another engine, or rewrite the step it refuses"
        super().__init__(f"{why}; {hint}", hint=hint, why=why)


def _refused_at_run(con: Connection, runner: _plugins.Runner, engine: str, plan_json: str) -> None:
    """Ask `Runner.refuse_plan` with the types of the run's own tables, before the engine
    runs anything, where the plan doesn't give them all: its route knew only the schema
    the plan was verified for (ruling 688, D-3)."""
    from sverify._run_schema import empty_inputs

    if runner.refuse_plan is None or empty_inputs(json.loads(plan_json)) is not None:
        return
    if reason := _ask_runner(runner, engine, plan_json, con.schema):
        raise RefusedAtRun(reason)


def _ask_dialect(dialect: Any, plan_json: str) -> str | None:
    """`_ask` of `Dialect.refuse_plan`. The dialect is in the key: two of one
    class and name may differ in a field that the hook reads (#6022)."""
    asked = (type(dialect).refuse_plan, dialect)
    return _ask(asked, dialect.name, plan_json, dialect.refuse_plan)


def _ask_functions(engine: str, plan_json: str) -> str | None:
    """`_ask` of the functions `engine` runs and its plugin refuses, for a runner
    without a dialect; a SQL writer asks for its own (#6021)."""
    return _ask(_support.check, engine, plan_json, lambda plan: _support.check(plan, engine))


#: Each engine's answer for a plan it was asked about, keyed by the engines
#: installed (`_checker.installed_at`), what was asked, its name and the plan's
#: bytes (ruling 482, F2): a run of the plan the route checked, or of the same
#: plan again, writes nothing more to ask. The reason, or None where it is written.
_REFUSALS: dict[tuple[Any, Any, str, str], str | None] = {}


def _ask(asked: Any, name: str, plan_json: str, refuse: Callable[[dict], None]) -> str | None:
    """The reason the engine refuses the plan it is to write or run (`refuse`,
    a `Dialect.refuse_plan` or a `Runner.refuse_plan`), or None: the one place
    sverify asks it, for the route choice and for every path that writes
    (#4359)."""
    key = (_checker.installed_at(), asked, name, plan_json)
    # Read in one step: another thread may clear the answers (`run_sharded`).
    known = _REFUSALS.get(key, _UNASKED)
    if known is not _UNASKED:
        return known
    try:
        refuse(json.loads(plan_json))
        reason = None
    except ValueError as e:
        reason = str(e) or f"{name} refuses the plan"
    if len(_REFUSALS) >= 256:
        _REFUSALS.clear()
    _REFUSALS[key] = reason
    return reason


def write_sql(plan_json: str, dialect: Any, *, stated: bool = False, **options: Any) -> str:
    """The SQL `dialect` writes for a plan, past the boundary (`writer_plan`):
    the one way from a plan to SQL text. `options` are the writer's
    (`sverify.sql.core.to_sql`)."""
    from sverify.sql import dialect_of
    from sverify.sql.core import to_sql

    d = dialect_of(dialect)
    return to_sql(writer_plan(plan_json, d, stated=stated), d, **options)


def written_plan(plan_json: str) -> str:
    """The plan as Lean parsed it, written back out from its `Rel`
    (`substrait-check --write`; the golden tests check this round trip), once
    the checker has found it well-formed.

    `plan_json` is a front end's plan. A plan the checker returned (a check of a
    report, this function's own result) is in the written form already: written
    again, its 64-bit arithmetic over narrow columns would be checked at their
    width (#5559).

    This is the form `sverify.engines.run` and `sverify.engines.plan.to_sql`
    take, and what a node's `plan` holds.

    Args:
        plan_json: A Substrait plan as protobuf JSON.

    Returns:
        The plan in Lean's written form, as protobuf JSON.

    Raises:
        UnsupportedError: The checker rejects the plan (an operator, function
            or type outside the Lean model, or an ill-formed plan).
    """

    def check(*flags: str) -> str:
        code, out, err = run_checker(flags, plan_json)
        if code != 0:
            raise checker_failed(" ".join(flags) or "--check", err or out)
        return out

    check()
    return check("--write")


def run_plan(
    con: Connection,
    plan: str,
    engine: Engine | Any = None,
    *,
    finite: Finite = True,
    tie_free: bool = False,
    credentials: Mapping[str, Any] | None = None,
) -> pa.Table:
    """Run a plan in Lean's written form on `engine` (default: the
    connection's), over the tables of `con`. Any other plan is read as if it were in
    that form, so narrow integer arithmetic without an output type isn't checked.
    A report's `internal_plan` is such a plan: use `Report.run`, or pass it through
    `written_plan` first. `"spark"` runs it
    on the local Spark session (`sverify_spark.engine.session`), and a Spark
    session as `engine` runs it there. Any other engine an installed package
    registers (`sverify.engines`, `Runner.run`) runs by its name,
    or on a session of it, through that package's runner.

    DuckDB runs the SQL `sverify.engines.plan.to_sql` writes for the plan, Polars
    a translation to a lazy frame, Spark the Spark SQL
    `sverify.engines.plan.to_sql` writes in Spark's dialect
    (`sverify_spark.dialect.SPARK`); each is written to give the result
    `Rel.eval` gives. The lowering of the plan's expressions is proved against
    a model of the engine's functions; the writers are tested against the
    engines (`docs/trusted-base.md`, "What a proved engine run covers").
    A plugin engine runs what its package's runner writes.
    This is `sverify.engines.run`.

    Args:
        con: The connection whose tables the plan reads.
        plan: A plan in Lean's written form (a node's `internal_plan`, or
            `sverify.engines.plan.written_plan`'s output).
        engine: `"duckdb"`, `"polars"`, `"spark"`, a Spark session, or
            the name or a session of an engine a plugin package registers.
            Default: the connection's engine.
        finite: On DuckDB, Polars and Spark, check that no operation on finite
            doubles gives `±∞` (`Issue.infinite`), the portable profile's
            precondition. Default: True; `Report.run` passes `"aggregates"` for
            a plan verified with `semantics="duckdb"`, which allows an
            operation's `±∞` but not an aggregate's (ruling 200 A4(2)); False
            writes no check.
        tie_free: On Spark, the plan's windows have no ties on data that
            meets its preconditions (a proved report's `deterministic`), so
            they run with the sort keys alone (`to_sql`'s `deterministic`).
            Default: False; `Report.run` and a stored node's refresh pass
            the report's fact.
        credentials: For an engine whose runner takes secrets
            (`Runner.credentials`): a secret's name or reference
            (`sverify.io.Secret`) by keyword, in place of the plugin's
            default name. The runner gets each as a `Secret`, never a
            value. Default: the plugin's names, which `Report.run` and a
            refresh always use.

    Returns:
        The result as an Arrow table, with the plan's output names.

    Raises:
        ValueError: `engine` is unknown, the checker rejects the plan, or
            `credentials` names a secret the engine's runner does not take.
        ImportError: The engine is an extra that is not installed.
        sverify.engines.UnsupportedError: The plan uses something the engine's
            SQL dialect cannot express (DuckDB, Spark). Polars refuses what
            its translation does not cover with a `ValueError` of its own.

    Examples:
        The plan of a transform, on every engine:

        ```python
        import ibis
        import pyarrow as pa
        import sverify as sv
        from sverify.engines import ENGINES, run
        from sverify.io import StaticSource

        orders = StaticSource(pa.table({"id": [1, 2], "amount": [30, 5]}), name="orders")


        @sv.transform()
        def big_orders(orders):
            return orders.filter(orders.amount > 10)


        plan = big_orders(orders).internal_plan  # the plan the checker proved

        con = sv.connect()
        con.create("orders", ibis.schema({"id": "int64", "amount": "int64"}), [(1, 30), (2, 5)])
        for engine in ENGINES:
            assert run(con, plan, engine).to_pylist() == [{"id": 1, "amount": 30}]
        ```
    """
    out = _run_plan(
        con,
        plan,
        engine,
        finite=finite,
        tie_free=tie_free,
        credentials=credentials,
    )
    return cast(pa.Table, out)  # a table the engine holds only with `keep`, the internal runner's


def _same_slots(written: str, plan_json: str) -> bool:
    """Whether the marks of `plan_json` are for the slots of `written` too (`same_slots`)."""
    from sverify.sql.core._base import Unsupported, read_plan, same_slots

    try:
        return same_slots(read_plan(json.loads(written)), read_plan(json.loads(plan_json)))
    except Unsupported:
        return False


def _refuse_unbound_context(con: Connection, plan_json: str) -> None:
    """Refuse a plan that reads the context source (D80) on a connection that
    binds none: the binding belongs to the run (ruling 386), and
    `Report.run` and a pipeline's refresh make it.

    Raises:
        ValueError: The plan reads `sverify_context` and `con` holds no table of
            that name.
    """
    if (
        CONTEXT in plan_json
        and not con.has(CONTEXT)
        and CONTEXT in read_tables(json.loads(plan_json))
    ):
        raise ValueError(
            f"the plan reads {CONTEXT}, the context source for CURRENT_TIMESTAMP and "
            "CURRENT_DATE (D80), and nothing binds it: run the verified report "
            "(Report.run), which binds it once per run, or put a one-row table "
            f"{CONTEXT} on the connection"
        )


def _run_plan(
    con: Connection,
    plan_json: str,
    engine: Engine | Any = None,
    *,
    keep: bool = False,
    finite: Finite = True,
    tie_free: bool = False,
    unchecked: dict | None = None,
    rows: Literal["sequence", "multiset"] | None = None,
    credentials: Mapping[str, Any] | None = None,
    issue_free: bool = False,
) -> pa.Table | Native:
    """`run_plan`, and with `unchecked` the plan's marks (`Rel.marks`):
    `Report.run` passes them on a checked run, to an engine the checker names
    a `"marks_theorem"` for (ruling 223). A runner that doesn't declare the
    keyword writes every check.
    `rows` is `to_sql`'s, given only to a runner whose rows are
    `"sequence"` (`Dialect.rows`; the others number no rows): `Report.run` passes
    `"multiset"` where the result needs no ordinal (`Report._run_rows`), and
    an incremental view where its lens doesn't read the order
    (`IncrementalView.lens_rows`)."""
    engine = con.engine if engine is None else engine
    plugin = _plugins.find(engine)
    runner = plugin.runner if plugin is not None else None
    if plugin is None or runner is None:
        raise _engines.not_installed(engine) or ValueError(_no_engine(engine, plugin))
    _refuse_unbound_context(con, plan_json)
    written = writer_plan(plan_json, plugin)
    _refused_at_run(con, runner, plugin.engine, written)
    # A session of the caller's (Spark's) runs the plan there; a name, on the
    # engine's own.
    session = None if isinstance(engine, str) else engine
    extra: dict[str, Any] = {}
    if (
        unchecked is not None
        and "unchecked" in inspect.signature(runner.run).parameters
        and (written == plan_json or _same_slots(written, plan_json))
    ):
        # The marks are the plan's (`Rel.marks`). Where the checker wrote the
        # engine's shims into it (`Rel.aggShims`), the plan the writer takes
        # has other nodes, so it runs with every check written instead. The
        # writer most often returns the plan as it is: then no parse.
        extra["unchecked"] = unchecked
    plan_json = written
    if rows is not None and _engines.rows(plugin) == "sequence":
        extra["rows"] = rows
    if issue_free and runner.issue_free:
        # The report's word that no check of the plan can fire (`Runner.issue_free`).
        extra["issue_free"] = True
    if runner.credentials or credentials:
        extra["credentials"] = _credentials(plugin.engine, runner.credentials, credentials or {})
    out = runner.run(con, plan_json, session, keep=keep, finite=finite, tie_free=tie_free, **extra)
    return modelled(out) if isinstance(out, pa.Table) else out


def _credentials(engine: str, takes: Mapping[str, str], given: Mapping[str, Any]) -> dict[str, Any]:
    """The secrets `engine`'s runner takes (`takes`, `Runner.credentials`),
    as `Secret` references: the caller's where given, else the default
    names."""
    from sverify import _hooks

    as_secret = _hooks.secrets().as_secret
    unknown = sorted(set(given) - set(takes))
    if unknown:
        names = ", ".join(repr(k) for k in sorted(takes)) or "none"
        raise ValueError(
            f"engine {engine!r} takes no secret {', '.join(map(repr, unknown))}; "
            f"its runner takes {names} (Runner.credentials)"
        )
    return {k: as_secret(given.get(k, name), f"{engine}'s {k}") for k, name in takes.items()}


def runs_guard_free(engine: str, theorem: str | None) -> bool:
    """Whether `theorem`, the one the checker names for `engine`
    (`"guard_free_theorem"`), is the one its record names for its writer without the
    per-row checks (`Profile.guard_free_theorem`). An engine whose manifest names a
    theorem keeps its checks where its record names none or its runner has no `run_tables`."""
    plugin = _plugins.find(engine)
    if not theorem or plugin is None or plugin.profile is None:
        return False
    if plugin.runner is None or plugin.runner.run_tables is None:
        return False
    return theorem == plugin.profile.guard_free_theorem


def run_guard_free(
    con: Connection,
    plan_json: str,
    engine: str,
    theorem: str | None,
    *,
    finite: Finite = True,
    rows: Literal["sequence", "multiset"] | None = None,
) -> pa.Table:
    """Run a plan whose contract report is `guard_free` on `engine` without
    its other per-row checks, on data that meets its preconditions. The
    assumed issues keep their checks. The engine's plugin names the theorem
    that covers the lowering without them
    (`Profile.guard_free_theorem`), and the checker names it per engine
    (`"guard_free_theorem"`, `SubstraitLean/Realize.lean`). That the writer
    computes the lowered plan is tested (`docs/trusted-base.md`, "What a
    proved engine run covers"). `rows`: as `_run_plan`'s.

    Raises:
        ValueError: No theorem covers the lowering on that engine without them, or
            `theorem` is not the one that does.
    """
    plugin = _plugins.need(engine)
    runner = plugin.runner if plugin is not None else None
    run = runner.run_tables if runner is not None else None
    if run is None or not runs_guard_free(engine, theorem):
        raise ValueError(
            f"no theorem covers {engine}'s writer without its guards"
            + (f" ({theorem} is not its writer's)" if theorem else "")
        )
    plan_json = writer_plan(plan_json, plugin)
    assert runner is not None
    _refused_at_run(con, runner, engine, plan_json)
    tables = _as_read(con, read_tables(json.loads(plan_json)), runner)
    extra = {"rows": rows} if rows is not None else {}
    return modelled(run(plan_json, tables, guard_free=True, finite=finite, **extra))


def _as_read(con: Connection, names: Iterable[str], runner: Any) -> dict[str, pa.Table | Native]:
    """Each table `names` names as the engine reads it (`Runner.read_route`):
    the connection's `Native` table where it reads that natively, an Arrow
    table otherwise. `con._arrow` alone would read a native one into Arrow,
    and hold it so from then on."""
    read = runner.read_route if runner is not None else None

    def native(t: str) -> bool:
        return read is not None and read(con, t, None)[0] == "native"

    return {t: con.get(t) if native(t) else con._arrow[t] for t in names}


def read_raw[T](backend: Any, sql: str, read: Callable[[Any], T]) -> T:
    """What `read` makes of the result of `sql`, run on an Ibis backend; it reads
    every row. Stopped before that, as by an interrupt, the result is given up:
    DuckDB refuses every `register` on a connection with one left open (#6151)."""
    try:
        return read(backend.raw_sql(sql))
    except BaseException:
        # Some of Ibis's backends have no `con`, and only DuckDB's has an `abort`.
        if (abort := getattr(getattr(backend, "con", None), "abort", None)) is not None:
            abort()
        raise


def raw_rows(backend: Any, sql: str) -> list[dict[str, Any]]:
    """The rows of `sql` on an Ibis backend (`read_raw`), by column name."""

    def read(cur: Any) -> list[dict[str, Any]]:
        names = [d[0] for d in cur.description]
        return [dict(zip(names, r, strict=True)) for r in cur.fetchall()]

    return read_raw(backend, sql, read)


def put_table(con: Connection, name: str, table: pa.Table | Native) -> None:
    """Register (or replace) an in-memory table, or one DuckDB reads where
    it is (`Native`)."""
    con.put(name, table)


_DAY_MIN, _DAY_MAX = _plan_read.DAY_MIN, _plan_read.DAY_MAX
_TS_MIN, _TS_MAX = _plan_read.TS_MIN, _plan_read.TS_MAX
_MOST = 10**38 - 1
_WHOLE = pa.decimal128(38, 0)
_PER_UNIT = {"s": 1_000_000, "ms": 1000, "us": 1}


def _calendar_range(t: pa.DataType) -> tuple[pa.DataType, int, int, str] | None:
    """For a DATE or TIMESTAMP column: its physical integer type and the
    portable profile's range in its unit (D32), and what its values are called.
    None for other types, and for nanosecond timestamps, which reach only
    1677 to 2262."""
    if pa.types.is_date32(t):
        return pa.int32(), _DAY_MIN, _DAY_MAX, "dates"
    if pa.types.is_date64(t):
        ms = 86_400_000
        return pa.int64(), _DAY_MIN * ms, (_DAY_MAX + 1) * ms - 1, "dates"
    if pa.types.is_timestamp(t) and t.unit in _PER_UNIT:
        k = _PER_UNIT[t.unit]
        return pa.int64(), -(-_TS_MIN // k), _TS_MAX // k, "timestamps"
    return None


def _calendar_error(column: str, what: str, count: int, example: str) -> Exception:
    from sverify.plan_json import Unsupported

    return Unsupported(
        f"{column} holds {what} outside 0001–9999 ({count}, e.g. {example}); the "
        "portable profile's calendar covers 0001–9999. Filter them, or read the column as text."
    )


def _refuse_coarse_timestamps(schema: pa.Schema) -> None:
    """Refuse a table DuckDB reads where it is with a second or millisecond
    timestamp column: only an Arrow table is widened to microseconds at the
    read (`_widen_timestamps`), and an engine that meets the two units in one
    comparison or join truncates the finer side (`polars-ts-units-compare-coarse`).
    The scan's projection will widen them (#323)."""
    from sverify.plan_json import Unsupported

    for f in schema:
        if pa.types.is_timestamp(f.type) and f.type.unit in ("s", "ms"):
            raise Unsupported(
                f"{f.name} is a timestamp in {'seconds' if f.type.unit == 's' else 'milliseconds'} "
                "in a table the engine reads where it is; sverify reads these as microseconds "
                "only from an Arrow table so far (#323): cast the column to microseconds"
            )


def _widen_timestamps(table: pa.Table) -> pa.Table:
    """Read the second and millisecond timestamp columns as microseconds (D61):
    exact, since `_check_calendar` holds every value in 0001–9999. No engine
    then sees two units in one operation."""
    fields = [
        pa.field(f.name, pa.timestamp("us", tz=f.type.tz), f.nullable, f.metadata)
        if pa.types.is_timestamp(f.type) and f.type.unit in ("s", "ms")
        else f
        for f in table.schema
    ]
    return table.cast(pa.schema(fields)) if fields != list(table.schema) else table


def check_values(table: pa.Table) -> None:
    """Refuse a value outside the range that the checker takes a column read to have by its
    type (`ContractCheck.typeEnv`), where an Arrow type holds more: a date or timestamp
    outside the calendar, a whole number of more than 38 digits."""
    _check_calendar(table)
    _check_digits(table)


def _check_calendar(table: pa.Table) -> None:
    """Refuse a DATE or TIMESTAMP column with a value outside the portable profile's
    0001-01-01 to 9999-12-31 (D32): the checker takes a column read to lie in
    it by its type (`ContractCheck.typeEnv`), so the read checks it, once per
    column, naming the column, the count and one value. A list's elements and
    a struct's fields are read so too (`typeEnv`'s nested types, #4475)."""
    for name, column in _leaves(table):
        r = _calendar_range(column.type)
        if r is None:
            continue
        phys, lo, hi, what = r
        x = column.cast(phys)
        mm = pc.call_function("min_max", [x]).as_py()
        if mm["min"] is None or (lo <= mm["min"] and mm["max"] <= hi):
            continue
        bad = pc.call_function(
            "or", [pc.call_function("less", [x, lo]), pc.call_function("greater", [x, hi])]
        )
        count = pc.call_function("sum", [bad]).as_py()
        example = column.filter(bad).cast(pa.string())[0].as_py()
        raise _calendar_error(name, what, count, example)


def _digits_error(column: str, count: int, example: object) -> Exception:
    from sverify.plan_json import Unsupported

    return Unsupported(
        f"{column} holds integers of more than 38 digits ({count}, e.g. {example}); sverify "
        "reads a HUGEINT as DECIMAL(38, 0). Filter them, or read the column as text or DOUBLE."
    )


def _check_digits(table: pa.Table) -> None:
    """Refuse a `DECIMAL(38, 0)` column with a value of more than 38 digits, as
    `_check_calendar` does a date: the checker takes a column read to have its type's
    digits. DuckDB's `HUGEINT` comes as this Arrow type and holds more (#6872); nothing in
    the Arrow schema tells the two apart, so a real decimal is looked at too."""
    for name, column in _leaves(table):
        if column.type != _WHOLE:
            continue
        mm = pc.call_function("min_max", [column]).as_py()
        if mm["min"] is None or (mm["min"] >= -_MOST and mm["max"] <= _MOST):
            continue
        lo, hi = (pa.scalar(Decimal(x), column.type) for x in (-_MOST, _MOST))
        bad = pc.call_function(
            "or",
            [pc.call_function("less", [column, lo]), pc.call_function("greater", [column, hi])],
        )
        count = pc.call_function("sum", [bad]).as_py()
        raise _digits_error(name, count, column.filter(bad)[0].as_py())


def check_values_there(
    table: ir.Table, columns: Collection[str], computed: Mapping[str, dt.DataType] | None = None
) -> None:
    """`check_values` for the `columns` of a table on an Ibis backend of the
    caller's, counted there: one query for the table, and one for each list
    in it, whose elements are read as rows of their own. A map is a leaf, and a
    time-zoned timestamp gets no range (`typeEnv`).

    With `computed`, each column's type in the proof, the `table` is a query, and Ibis's type
    needn't be the engine's. So each value has to be one of the proof's type: DuckDB computes
    the `SUM` of a `BIGINT` as a `HUGEINT`, an average of decimals as a double, and a date plus
    an interval as a timestamp.

    SQLite takes any value into a column of any type, so there a table's own columns are held
    to their types too. It has no decimals: a stored one is a double with the type's digits.

    Raises:
        UnsupportedError: A value lies outside, or the backend has no form
            for the check.
    """
    backend = ibis.get_backend(table)
    text = backend.name == "sqlite"
    schema = None if computed is None else _own_schema(backend, table)
    stored = text and computed is None
    told = _decimals_name(backend) if stored or (computed is not None and schema is None) else None
    typed = told is not None
    # Whether the engine's name for a type tells a whole number from one with a scale.
    named = typed and not re.fullmatch(r"(big)?(decimal|num\w+)", told or "", re.IGNORECASE)

    def kinds(t: dt.DataType) -> str:
        return "^(integer|real)$" if stored and t.is_decimal() else _kinds(t, text)

    own = {} if schema is None else dict(schema.items())
    # Each value with its type in the proof, and the engine's own where its schema tells that.
    todo: list[tuple[ir.Table, list[tuple[str, Any, dt.DataType, dt.DataType | None]]]] = [
        (
            table,
            [(c, table[c], (computed or {}).get(c, table[c].type()), own.get(c)) for c in columns],
        )
    ]
    while todo:
        rows, values = todo.pop(0)
        asked: list[tuple[str, str | None, Any]] = []
        measures: dict[str, Any] = {}
        while values:
            name, x, t, theirs = values.pop(0)
            if theirs is not None and not _same_kind(t, theirs, text):
                raise _kind_error(name, t, str(theirs), backend.name)
            if t.is_struct():
                values += [
                    (f"{name}.{f}", x[f], t[f], theirs and theirs[f])  # type: ignore[attr-defined]
                    for f in t.names  # type: ignore[attr-defined]
                ]
                continue
            if t.is_array():
                if computed is not None or _ranged_type(t):
                    items = rows.select(x=x.unnest())
                    of = t.value_type  # type: ignore[attr-defined]
                    theirs = theirs and theirs.value_type  # type: ignore[attr-defined]
                    todo.append((items, [(f"{name}[]", items.x, of, theirs)]))
                continue
            what = _ranged_type(t, computed is not None or stored)
            if stored and t.is_boolean():
                what = "numbers"  # SQLite's are integers, and it keeps a 7 too
            if computed is not None and not typed and theirs is None:
                raise UnsupportedError(
                    f"{name} is computed and has the type {t} in the proof, and {backend.name} "
                    f"can't state which type it computes. {_ELSEWHERE}"
                )
            if what is None and not (typed and kinds(t)):
                continue
            i = len(asked)
            if typed and kinds(t):
                kind = x.typeof()
                measures[f"k{i}"] = kind.min(where=x.notnull())
                measures[f"l{i}"] = kind.max(where=x.notnull())
            if what is not None:
                if stored and t.is_boolean():
                    shown = x.cast("int64")
                    bad = (shown != 0) & (shown != 1)
                elif what == "numbers" and stored and t.is_decimal():
                    bad, shown = _outside_digits(x, t)
                elif what == "numbers":
                    bad, shown = _outside_type(x, t, named=named)
                else:
                    bad, shown = _outside_there(x, what, text=text)
                measures[f"n{i}"] = rows.count(where=bad)
                measures[f"x{i}"] = shown.min(where=bad)
            asked.append((name, what, t))
        if not asked:
            continue
        try:
            found = rows.aggregate(**measures).to_pyarrow()
        except Exception as e:  # each backend raises its own driver's errors
            raise UnsupportedError(
                f"sverify could not check on {backend.name} that "
                f"{', '.join(f'{name} ({kind})' for name, _, kind in asked)} "
                "lies in the range its proof takes from the type: "
                "dates and timestamps in 0001–9999, whole numbers of at most 38 digits"
                f"{', a computed number within its type' if computed is not None else ''} "
                f"({e}). Leave the column out, or read the table into sverify.connect()"
            ) from e
        for i, (name, what, kind) in enumerate(asked):
            for k in (f"k{i}", f"l{i}"):
                called = found[k][0].as_py() if k in measures else None
                if called and not re.search(kinds(kind), called, re.IGNORECASE):
                    if stored:
                        raise _stored_error(name, kind, f"values that SQLite keeps as {called}")
                    raise _kind_error(name, kind, called, backend.name)
            if what is not None and (count := found[f"n{i}"][0].as_py()):
                example = found[f"x{i}"][0].as_py()
                if what == "numbers" and stored:
                    raise _stored_error(name, kind, f"{count} values outside it, e.g. {example}")
                if what == "numbers":
                    raise UnsupportedError(
                        f"{name} is computed and has the type {kind} in the proof, and "
                        f"{count} of its values are none of that type, e.g. {example}: "
                        f"{backend.name} computes in a wider one. If {name} is a "
                        "SUM, it probably passes its type: bound the values it adds up, or cast "
                        "them to a double"
                    )
                if what == "integers":
                    raise _digits_error(name, count, example)
                raise _calendar_error(name, what, count, example)


#: Texts of which none meets a comparison of `_same_text` or `_between` where texts are compared
#: by their code points, as in the proof. Each meets one under a collation that ignores case,
#: accents, spaces at the end or the form of Unicode, or that sorts as a language does.
_WORDS = ("A", "ä", "a ", "e\u0301", "b")


def _same_text(x: Any) -> Any:
    return (x == "a") | (x == "\u00e9")


def _between(x: Any) -> Any:
    return (x > "a") & (x < "B")


def _texts(name: str, x: Any) -> Iterator[tuple[str, Any]]:
    """Each text in the column `x`, called `name`, also in a list, a struct or a map, where it
    keeps its collation."""
    kind = x.type()
    if kind.is_string():
        yield name, x
    elif kind.is_array():
        yield from _texts(name, x[0])
    elif kind.is_map():
        yield from _texts(name, x.keys()[0])
        yield from _texts(name, x.values()[0])
    elif kind.is_struct():
        for field in kind.names:
            yield from _texts(f"{name}.{field}", x[field])


def check_collations(table: ir.Table, columns: Sequence[str]) -> None:
    """Refuse a column among `columns` with a text that the Ibis backend of `table` compares by
    a collation and not by its code points, as DuckDB does a `COLLATE NOCASE` one, or any text
    after `SET default_collation` (#6984). No catalogue shows that of a view or a query, so the
    backend compares `_WORDS`, each as a value of the column. One that a program registers on
    SQLite can pass, if it treats those as their code points do. It reads no row
    (duckdb-column-collation, spark-column-collation).

    Raises:
        UnsupportedError: A column has such a collation, or the backend can't run the query.
    """
    backend = ibis.get_backend(table)
    texts = [t for c in columns for t in _texts(c, table[c])]
    # A text of no column has the session's collation.
    names = {"c": "", **{f"c{i}": c for i, (c, _) in enumerate(texts)}}
    never: Any = ibis.literal(False)
    rows = table.filter(never).select(
        c=ibis.literal(""), **{f"c{i}": x for i, (_, x) in enumerate(texts)}
    )
    for word in _WORDS:
        one = ibis.literal(word).name("c").as_table()
        rows = rows.union(one.select(**{n: ibis.literal(word, rows[n].type()) for n in names}))
    tests = {"same": _same_text, "between": _between}
    asked = rows.aggregate(
        **{f"{k}_{n}": f(rows[n]).any() for k, f in tests.items() for n in names}
    )
    try:
        [found] = asked.to_pyarrow().to_pylist()
    except Exception as e:  # each backend raises its own driver's errors
        asked_of = ", ".join(dict.fromkeys(c for c, _ in texts)) or "text"
        raise UnsupportedError(
            f"sverify could not check on {backend.name} how it compares {asked_of} "
            f"({str(e).strip().partition(chr(10))[0]}). {_ELSEWHERE}"
        ) from e
    for key, shown in (
        ("same", "takes two different texts, such as 'a' and 'A' or 'a' and 'ä', as equal"),
        ("between", "sorts texts in another order, such as 'b' before 'B'"),
    ):
        wrong = list(dict.fromkeys(c for n, c in names.items() if found[f"{key}_{n}"]))
        if not wrong:
            continue
        # The first is no column's, and is of the session.
        session = not wrong[0]
        raise UnsupportedError(
            f"{backend.name} {shown}, "
            + ("in this session" if session else f"in {', '.join(wrong)}")
            + ". A proof compares text by its code points. Give the "
            + ("session" if session else "column")
            + " a collation that does so too, or read the table into sverify.connect()"
        )


_ELSEWHERE = "Leave the column out, or read the tables into sverify.connect()"


def _own_schema(backend: Any, query: ir.Table) -> ibis.Schema | None:
    """The types that the engine gives the columns of `query`, where Ibis compiles it to a
    frame that has them: Polars's `LazyFrame`, which runs nothing for them. `to_polars` won't
    do, since Ibis casts its result to its own types."""
    if _writes_sql(backend):
        return None
    return ibis.Schema.from_polars(backend.compile(query).collect_schema())


def _same_kind(t: dt.DataType, theirs: dt.DataType, text: bool) -> bool:
    """Whether the engine's type `theirs` is of the kind of the proof's `t` (`_kinds`)."""
    if t.is_array() or t.is_struct():
        same = t.is_array() == theirs.is_array() and t.is_struct() == theirs.is_struct()
        return same and (t.is_array() or t.names == theirs.names)  # type: ignore[attr-defined]
    return re.search(_kinds(t, text), str(theirs), re.IGNORECASE) is not None


def _kind_error(name: str, t: dt.DataType, theirs: str, engine: str) -> UnsupportedError:
    """A computed column that the `engine` gives another kind of type than the proof's `t`."""
    return UnsupportedError(
        f"{name} is computed and has the type {t} in the proof, and {engine} computes it as "
        f"{theirs}. {_cast(t, theirs)}{_ELSEWHERE}"
    )


def _stored_error(name: str, t: dt.DataType, held: str) -> UnsupportedError:
    """A column of a SQLite table that holds something else than its type `t`."""
    return UnsupportedError(
        f"{name} has the type {t} and holds {held}: SQLite doesn't hold a column to its type. "
        "Filter these rows out, or declare the column with a type that has them"
    )


def _writes_sql(backend: Any) -> bool:
    """Whether Ibis writes SQL for `backend`, and not a frame of its library."""
    from ibis.backends.sql import SQLBackend

    return isinstance(backend, SQLBackend)


def _decimals_name(backend: Any) -> str | None:
    """What `backend`'s `typeof` calls a `DECIMAL(4, 2)`: with its scale on DuckDB, `numeric`
    alone on Postgres, and `real` on SQLite, which has none. None where it doesn't run one."""
    try:
        return str(backend.execute(ibis.literal(Decimal("1.25"), "decimal(4, 2)").typeof()))
    except Exception:  # each backend raises its own driver's errors
        return None


def is_time(t: dt.DataType) -> bool:
    """Whether values of `t` hold a timestamp or a time of day."""
    if t.is_array():
        return is_time(t.value_type)  # type: ignore[attr-defined]
    if t.is_map():
        return is_time(t.key_type) or is_time(t.value_type)  # type: ignore[attr-defined]
    if t.is_struct():
        return any(map(is_time, t.types))  # type: ignore[attr-defined]
    return t.is_timestamp() or t.is_time()


_TIMES = {"timestamp", "timestampTz", "time"}
_TIMES |= {"precisionTimestamp", "precisionTimestampTz", "precisionTime"}


def names_time(request: Any, tables: Collection[str]) -> bool:
    """Whether a plan in the checker's `request` has a literal, a cast or an output type of
    `is_time`, or reads one from a table that isn't one of `tables`, such as the run's
    `CURRENT_TIMESTAMP`. The schema of one of `tables` has its unused columns too, so it
    doesn't count."""
    todo: list[Any] = [o for o in objects(request) if "relations" in o]
    while todo:
        node = todo.pop()
        if isinstance(node, dict):
            if not _TIMES.isdisjoint(node):
                return True
            own = any(n in tables for n in node.get("namedTable", {}).get("names", ())[-1:])
            todo += [v for k, v in node.items() if not (own and k == "baseSchema")]
        elif isinstance(node, list):
            todo += node
    return False


def step_names_time(query: str, dialect: str | None) -> bool:
    """Whether the SQL step `query` names a type that holds a timestamp or a time of day. Its
    plan can lack it: the lift reads `d < TIMESTAMP '2024-01-01 00:00:00'` as a comparison of
    dates, and SQLite still compares the two texts."""
    import sqlglot as sg
    from sqlglot import exp

    dates = {exp.DataType.Type.DATE, exp.DataType.Type.DATE32}
    times = exp.DataType.TEMPORAL_TYPES - dates
    named = sg.parse_one(query, read=dialect or SQL_DIALECT).find_all(exp.DataType)
    return any(t.this in times for t in named)


def keeps_times_as_text(backend: Any) -> bool:
    """Whether `backend` has no type of its own for a timestamp or a time of day, and keeps
    text, by what its `typeof` says of each. One that doesn't run `typeof` passes (#6905)."""
    day = "2024-01-01 00:00:00"
    for x in (ibis.timestamp(day), ibis.timestamp(f"{day}+00:00"), ibis.time("00:00:00")):
        try:
            kept = str(backend.execute(x.typeof()))
        except Exception:  # noqa: BLE001, S112 - each backend raises its own driver's errors
            continue
        if re.search(_kinds(dt.string, False), kept, re.IGNORECASE):
            return True
    return False


def _cast(t: dt.DataType, theirs: str) -> str:
    """How to get a value of the proof's type `t` where the engine computes `theirs`."""
    if t.is_date() and theirs.lower().startswith(("timestamp", "datetime")):
        return 'Write `.cast("timestamp").cast("date")` after it. '
    if t.is_decimal() and theirs.lower().startswith(("double", "float", "real")):
        return 'Compute it from doubles, with `.cast("float64")` on its inputs. '
    return ""


def _kinds(t: dt.DataType, text: bool) -> str:
    """The names, as a pattern, that an engine's `typeof` may give a computed value whose type
    in the proof is `t`; empty for a type without a check. With `text`, SQLite's, which keeps
    dates as text and booleans as integers."""
    # Numbers of any width: `_outside_type` decides by the values.
    if t.is_integer():
        whole = r"u?(tiny|small|medium|big|huge)?int(eger|\d+)?\b"
        return rf"^(nullable\()?({whole}|(big)?(decimal|num\w+)(\(\d+, ?0\)|$))"
    if t.is_decimal():
        return r"^(nullable\()?((big)?(decimal|num)|u?\w*int)"
    if t.is_float32():
        return r"^(nullable\()?(float(4|32)?\b|real)"
    if t.is_floating():
        return r"^(nullable\()?(float|double|real)"
    if t.is_boolean():
        return "^integer$" if text else r"^(nullable\()?bool"
    if t.is_string():
        return r"^(nullable\()?(text|string|(var)?char|character)"
    if t.is_date():
        return "^text$" if text else r"^(nullable\()?date(32)?\b"
    if isinstance(t, dt.Timestamp) and t.timezone is not None:
        return r"^(nullable\()?timestamp.*(with time zone|tz|\(')"
    if isinstance(t, dt.Timestamp):
        return r"^(nullable\()?(timestamp|datetime)(?!.*with time zone|tz|\(')"
    return ""


def _ranged_type(t: dt.DataType, computed: bool = False) -> str | None:
    """`_ranged` for an Ibis type; of a list or a struct, whether it holds such a type. Where
    the value is `computed`, "numbers" for every integer and decimal."""
    if t.is_array():
        return _ranged_type(t.value_type, computed)  # type: ignore[attr-defined]
    if t.is_struct():
        found = (_ranged_type(f, computed) for f in t.types)  # type: ignore[attr-defined]
        return next(filter(None, found), None)
    if computed and (t.is_integer() or t.is_decimal() and t.precision):  # type: ignore[attr-defined]
        return "numbers"
    if t.is_date():
        return "dates"
    if isinstance(t, dt.Timestamp):
        return "timestamps" if t.timezone is None else None
    return "integers" if t.is_decimal() and (t.precision, t.scale) == (38, 0) else None  # type: ignore[attr-defined]


@ibis.udf.scalar.builtin(name="date")
def _sqlite_date(text: str) -> str:  # type: ignore[empty-body]
    """SQLite's `date(text)`."""


def _outside_there(x: Any, what: str, *, text: bool = False) -> tuple[Any, Any]:
    """Whether the Ibis value `x` lies outside the range of `_ranged_type`'s `what`, and `x` as
    a value that Ibis can fetch. With `text`, the backend keeps dates as text and compares them
    as text, where `10000-01-01` comes before `9999-12-31`: their form decides, and whether
    SQLite gives the day back, which is NULL of a 13th month and March 2 of February 30."""
    if what == "integers":
        # DuckDB casts a HUGEINT to compare it with a DECIMAL, which fails on just the values
        # looked for. So a double decides, and the digits do where 38 and 39 of them round to
        # the same one. As text only there: DuckDB fails to write -2^127 of a DECIMAL.
        size, most = x.cast("float64").abs(), float(_MOST)
        digits = x.cast("string").replace("-", "").length()
        return (size > most) | ibis.ifelse(size == most, digits > 38, False), x.cast("float64")
    # As text, since Arrow has none for an infinite date.
    shown = x.cast("string")
    if text:
        # `\Z`, since `$` matches before a line break at the end too.
        form = r"^\d{4}-\d\d-\d\d\Z"
        day = shown.substr(0, 10)
        is_day = (_sqlite_date(day) == day).fill_null(False)
        ok = shown.re_search(form) & is_day & (shown >= "0001")
        return shown.notnull() & ~ok, shown
    if what == "dates":
        return (x < ibis.date("0001-01-01")) | (x > ibis.date("9999-12-31")), shown
    if not _writes_sql(ibis.get_backend(x)):
        # Ibis gives Polars a timestamp in nanoseconds, which don't reach the year 1.
        return (x.year() < 1) | (x.year() > 9999), shown
    first, last = "0001-01-01 00:00:00", "9999-12-31 23:59:59.999999"
    x = x.cast("timestamp(6)")
    return (x < ibis.timestamp(first)) | (x > ibis.timestamp(last)), shown


def _outside_type(x: Any, t: dt.DataType, *, named: bool) -> tuple[Any, Any]:
    """`_outside_there` for a computed number and its type `t` in the proof: an integer's
    bounds, or a decimal's digits before the point, and the digits after it. Where the engine's
    name for the type gives its scale (`named`), `_kinds` keeps an integer whole."""
    shown = x.cast("string")
    scale = 0 if t.is_integer() else t.scale or 0  # type: ignore[attr-defined]
    finer = shown.re_search(rf"\.\d{{{scale}}}\d*[1-9]")
    if t.is_integer():
        outside = (x < t.bounds.lower) | (x > t.bounds.upper)  # type: ignore[attr-defined]
        return (outside if named else outside | finer), shown
    whole = t.precision - scale  # type: ignore[attr-defined]
    # As in `_outside_there`: a double decides, and the digits where it is the limit itself.
    size, limit = x.cast("float64").abs(), float(10**whole)
    digits = shown.replace("-", "").re_replace(r"\..*$", "").length()
    outside = (size > limit) | ibis.ifelse(size == limit, digits > whole, False)
    return outside | finer, x.cast("float64").cast("string")


def _outside_digits(x: Any, t: dt.DataType) -> tuple[Any, Any]:
    """Whether the number `x` that SQLite keeps, an integer or a double, has more digits than
    the decimal type `t`, before the point or after it, and `x` as text."""
    d = x.cast("float64")
    limit = float(10 ** (t.precision - t.scale))  # type: ignore[attr-defined]
    # A double from 2^53 on is whole, and Ibis rounds through an INTEGER of 64 bits.
    finer = ibis.ifelse(d.abs() < 2.0**53, d.round(t.scale) != d, False)  # type: ignore[attr-defined]
    return (d.abs() >= limit) | finer, x.cast("string")


def _field(i: int) -> Any:
    """`struct_field`'s options for field `i`."""
    return pc.StructFieldOptions([i])  # type: ignore[attr-defined]


def _leaves(table: pa.Table) -> Iterator[tuple[str, pa.ChunkedArray]]:
    """Each column of `table`, and inside it each list's elements and each
    struct's fields, by their path (`tags[]`, `period.start`), as flat arrays
    whose NULLs stand for absent values. A map is a leaf: the checker assumes
    nothing of its values (`typeEnv`)."""
    todo = [(f.name, table.column(f.name)) for f in table.schema]
    while todo:
        name, x = todo.pop(0)  # in column order: an error names the first
        t = x.type
        if pa.types.is_map(t):
            yield name, x
        elif pa.types.is_list(t) or pa.types.is_large_list(t) or pa.types.is_fixed_size_list(t):
            todo.append((f"{name}[]", pc.call_function("list_flatten", [x])))
        elif pa.types.is_struct(t):
            todo += [
                (f"{name}.{t.field(i).name}", pc.call_function("struct_field", [x], _field(i)))
                for i in range(t.num_fields)
            ]
        else:
            yield name, x


def _parquet_in_range(
    files: tuple[str, ...], columns: list[str], nested: list[str] | None = None
) -> bool:
    """Whether the Parquet files' min/max statistics put every value of
    `columns`, and of the leaves of `_ranged`'s types inside each of the
    `nested` columns, in its range (`check_values`). Python's dates and
    datetimes span exactly 0001 to 9999, so a statistic that reads as one is
    in range; one that is missing, or does not read as one, sends the read to
    the rows."""
    import datetime as dt

    import pyarrow.parquet as pq

    def ranged(c: Any) -> bool:
        kind = c.logical_type.type
        return kind in ("DATE", "TIMESTAMP") or (
            kind == "DECIMAL" and (c.precision, c.scale) == (_WHOLE.precision, _WHOLE.scale)
        )

    def inside(v: object) -> bool:
        return -_MOST <= v <= _MOST if isinstance(v, Decimal) else isinstance(v, dt.date)

    try:
        for path in files:
            meta = pq.ParquetFile(path).metadata
            schema = meta.schema
            paths = [schema.column(i).path for i in range(meta.num_columns)]
            leaves = [[paths.index(c)] if c in paths else [] for c in columns] + [
                [
                    i
                    for i, p in enumerate(paths)
                    if p.startswith(f"{c}.") and ranged(schema.column(i))
                ]
                for c in nested or ()
            ]
            if not all(leaves):
                return False
            for g in range(meta.num_row_groups):
                group = meta.row_group(g)
                for i in (i for found in leaves for i in found):
                    stats = group.column(i).statistics
                    if stats is None or not stats.has_min_max:
                        return False
                    if not (inside(stats.min) and inside(stats.max)):
                        return False
    except Exception:  # noqa: BLE001 - statistics that do not read: check the rows
        return False
    return True


def _ranged(t: pa.DataType) -> str | None:
    """What the values of a column of type `t` are called, where `check_values` holds them to a
    range (`"dates"`, `"timestamps"`, `"integers"`); None for another type."""
    if t == _WHOLE:
        return "integers"
    r = _calendar_range(t)
    return r and r[3]


def _holds_ranged(t: pa.DataType) -> bool:
    """Whether a list's elements or a struct's fields in `t` are of a type of
    `_ranged`, at any depth: the values `typeEnv` takes to lie in its range (a
    map is a leaf, a time-zoned timestamp gets no range)."""

    def ranged(x: pa.DataType) -> bool:
        tz = pa.types.is_timestamp(x) and x.tz is not None  # type: ignore[attr-defined]
        return (_ranged(x) is not None and not tz) or _holds_ranged(x)

    if pa.types.is_list(t) or pa.types.is_large_list(t) or pa.types.is_fixed_size_list(t):
        return ranged(t.value_type)  # type: ignore[attr-defined]
    if pa.types.is_struct(t):
        return any(ranged(t.field(i).type) for i in range(t.num_fields))  # type: ignore[attr-defined]
    return False


def _ranged_columns(
    name: str, table: pa.Table | Native, *, rows_checked: bool
) -> list[tuple[str, str]]:
    """`check_values` for a table an engine reads where it is: its columns of
    `_ranged`'s types, with what their values are called, that the engine which
    holds the table is to check (`Store.ibis`). An Arrow table has none:
    `check_values` read its rows.

    Of a scan, the files' Parquet statistics decide first (Delta and Iceberg
    write them). Where they don't, a column inside a list or struct, or any
    column where no engine checks rows (`rows_checked` false), refuses the
    table. A table with no files of the user's, a view's state, is read to Arrow
    and checked here in those two cases (#6891)."""
    if not isinstance(table, Native):
        return []
    nested = [f.name for f in table.schema if _holds_ranged(f.type)]
    columns = [(f.name, what) for f in table.schema if (what := _ranged(f.type)) is not None]
    if not isinstance(table, Scan):
        here = nested + ([] if rows_checked else [c for c, _ in columns])
        if here:
            check_values(table._values(here))
        return columns if rows_checked else []
    if nested and not _parquet_in_range(table.files, [], nested):
        raise UnsupportedError(
            f"table {name!r} has dates, timestamps or DECIMAL(38, 0) values inside "
            f"{', '.join(nested)} that the files' statistics do not show to lie within "
            "0001-01-01 to 9999-12-31 (D32) or 38 digits (D46), and no "
            "engine checks nested values where it reads them: put the table as an Arrow "
            "table, whose rows sverify checks, or rewrite the files with Parquet statistics"
        )
    if not columns or _parquet_in_range(table.files, [c for c, _ in columns]):
        return []
    if not rows_checked:
        raise UnsupportedError(
            f"table {name!r} has date, timestamp or DECIMAL(38, 0) columns that the files' "
            "statistics do not show to lie within 0001-01-01 to 9999-12-31 (D32) or 38 digits "
            "(D46), and this connection's engine "
            "does not check the rows: put it on a connection whose engine checks them, or "
            "rewrite the files with Parquet statistics"
        )
    return columns


def _check_times(schema: pa.Schema) -> None:
    """Refuse a column of times in nanoseconds (`time64[ns]`, DuckDB's
    `TIME_NS`): the model's times are microseconds, and Ibis's time type has
    no unit, so the plan would read it as microseconds and the engine keep
    the nanoseconds (#627)."""
    from sverify.plan_json import Unsupported

    for f in schema:
        if times_in_micros(f.type) != f.type:
            raise Unsupported(
                f"column {f.name}: times in nanoseconds ({f.type}) are not supported; "
                "cast them to microseconds (time64[us])"
            )


def plain_schema(schema: pa.Schema) -> pa.Schema:
    """`schema` with large and view strings as plain `string`: the type the
    plans name (Substrait has one string type). Table formats such as Iceberg read
    strings as `large_string`."""
    plain = (pa.types.is_large_string, pa.types.is_string_view)
    fields = [f.with_type(pa.string()) if any(p(f.type) for p in plain) else f for f in schema]
    return pa.schema(fields, metadata=schema.metadata)


def ibis_schema(schema: pa.Schema) -> ibis.Schema:
    """`schema` in Ibis. An Arrow type Ibis has no name for is `unknown`, by its Arrow name,
    and `arrow.uuid` is `uuid`: no plan holds either, so a column of one is left out where
    no part of the query mentions it, and refused by name where one does (#6517)."""

    def read(f: pa.Field) -> dt.DataType:
        if isinstance(f.type, pa.UuidType):
            return dt.UUID(nullable=f.nullable)
        try:
            return PyArrowType.to_ibis(f.type, f.nullable)
        except (KeyError, ValueError):
            return dt.Unknown(raw_type=str(f.type), nullable=f.nullable)

    return ibis.schema([(f.name, read(f)) for f in schema])


def arrow_rows(table: pa.Table) -> list[tuple]:
    """The rows of an Arrow table, as tuples in schema order, read column by
    column: no dictionary per row."""
    if table.num_columns == 0:
        return [()] * table.num_rows
    return list(zip(*(c.to_pylist() for c in table.columns), strict=True))


def to_arrow(rows, schema: pa.Schema) -> pa.Table:
    """Rows (tuples in schema order) as an Arrow table, built column by
    column: no dictionary per row.

    Raises:
        ValueError: A row's length is not the schema's.
    """
    rows = rows if isinstance(rows, list | tuple) else list(rows)
    n = len(schema)
    if any(len(r) != n for r in rows):
        raise ValueError(f"every row needs {n} values, one per column of {schema.names}")
    columns = list(zip(*rows, strict=True)) if rows else [()] * n
    if n == 0:
        return pa.Table.from_pylist([{} for _ in rows], schema=schema)
    arrays = [pa.array(c, type=f.type) for c, f in zip(columns, schema, strict=True)]
    return pa.Table.from_arrays(arrays, schema=schema)
