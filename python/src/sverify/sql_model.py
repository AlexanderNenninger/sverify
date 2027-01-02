"""SQL models: a transform's body written in SQL, `sv.sql(query, tables=tables)`,
and SQL as a step of `Node.pipe`, `sv.sql(query)`.

Internal: not part of sverify's public API (`docs/stability.md`); it may
change in any release. The
public name (`sql`) is re-exported by `sverify`.

    @sv.transform(requires={"orders": ["amount_cents >= 0"]}, ensures=["revenue_cents >= 0"])
    def revenue(orders):
        return sv.sql("SELECT region, sum(amount_cents) AS revenue_cents "
                      "FROM orders GROUP BY region", tables={"orders": orders})

The query is DuckDB's SQL, and reads each input by its mapping key. It
becomes one relation of the Ibis expression (`ibis_substrait.SQLModel`),
whose plan is sverify's lift of the query (`sverify.sql_lift`) with each
input's plan spliced in where the query reads it. So a SQL model composes
with Ibis transforms on either side, fuses with them, and is checked like
any other plan; it needs no backend, so it works on the placeholder tables
nodes are built from.

Without tables, `sv.sql(query)` is a step (`SQLStep`): a transform whose
inputs are the tables the query reads, so that SQL chains like any other
transform.

    regional = paid_orders.pipe(
        sv.sql("SELECT o.*, c.region FROM orders o JOIN customers c ON c.cid = o.cid"),
        customers=customers,
    )
"""

from __future__ import annotations

import importlib.abc
import importlib.util
import inspect
import sys
from collections.abc import Mapping
from typing import Any, overload

import ibis.expr.operations as ops
import ibis.expr.types as ir
import sqlglot as sg

from sverify._meta import fresh
from sverify._plugins import SQL_DIALECT
from sverify.contracts import ContractedTransform, _sql_over, _sql_semantics
from sverify.engine import checker_failed, plan_json_over, run_checker
from sverify.ibis_substrait import Unsupported as ProducerRefused
from sverify.report import Semantics


@overload
def sql(
    query: str,
    /,
    *,
    tables: None = None,
    name: str | None = None,
    dialect: str = SQL_DIALECT,
    semantics: Semantics = "portable",
) -> SQLStep: ...
@overload
def sql(
    query: str,
    /,
    *,
    dialect: str = SQL_DIALECT,
    semantics: Semantics = "portable",
    tables: Mapping[str, ir.Table],
) -> ir.Table: ...
def sql(
    query: str,
    /,
    *,
    name: str | None = None,
    dialect: str = SQL_DIALECT,
    semantics: Semantics = "portable",
    tables: Mapping[str, ir.Table] | None = None,
) -> ir.Table | SQLStep:
    """SQL as a step of `Node.pipe`, or as the body of a transform.

    Without tables, `sql(query)` is a step: a transform whose inputs are the
    tables the query reads (CTE names don't count, and a table read twice is
    one input). In `node.pipe(sql(query), **inputs)`, the keyword inputs
    bind their own table names, and the chained node binds to the one table
    left over, wherever the query reads it. `name` names that table, which
    documents it in a long query; it is checked, and doesn't change the
    binding.

    With tables, `sql(query, tables={"orders": orders})` is `query` over those Ibis
    tables, as an Ibis table: the body of a transform written in SQL, which
    reads each table by its mapping key.

    Either way, every table the query reads must be an input, so the plan
    is closed and checked. The query is DuckDB's SQL, and sverify's own lift
    (SQLGlot, #239) plans it,
    with every choice DuckDB's SQL leaves implicit written into the plan:
    `semantics="portable"` (the default) means what sverify's reference
    model computes, and `semantics="duckdb"` means what DuckDB computes,
    where the two differ: `sqrt(-1)` of a double raises in the portable
    semantics and gives NaN on DuckDB, and `ln(0)` raises in the portable
    semantics and gives `-inf` on DuckDB. Before #411 the default was
    `"duckdb"`. The lift reads a subset of DuckDB's SQL so far (SELECT,
    WHERE, joins, GROUP BY with `count`/`sum`/`avg`/`min`/`max`, ORDER BY,
    LIMIT, CASE, CAST and arithmetic), and refuses the rest, saying what.

    Args:
        query: The SQL query.
        name: For a step: the table the chained node is, checked against
            the one table the keyword inputs of `pipe` leave over, as a
            source's `name` is the table it is. Default None.
        dialect: The query's SQL dialect, one an installed engine's
            plugin reads: `"duckdb"` (the default), `"spark"` with
            sverify-spark, or `"snowflake"` with sverify-snowflake.
        semantics: `"portable"` (the default), or the dialect's engine's own
            (`"duckdb"` for `dialect="duckdb"`, `"spark"` for `"spark"`).
        tables: For the body of a transform: the Ibis tables the query
            reads, by name.

    Returns:
        A `SQLStep` without tables, else the query as an Ibis table.

    Raises:
        sverify.engines.UnsupportedError: The producer cannot plan the query, or
            Lean refuses the plan, saying why (when the query is applied to
            its inputs); or the query cannot be parsed.
        TypeError: A table is a node or a source (pipe a step instead), or
            `name` is given with tables or is not a table the query reads.
            In `pipe`: a table of the query has no input, the chained node
            is left unused, a keyword is not a table the query reads, or
            `name` is not the table left over.
        ValueError: `dialect` or `semantics` is not one sverify knows.

    Examples:
        With `orders`, `paid` and `customers` from the `Node.pipe` example:

        ```python
        regional = orders.pipe(paid).pipe(
            sv.sql(
                "SELECT o.id, c.region FROM customers c JOIN orders o ON o.customer = c.customer",
                name="orders",
            ),
            customers=customers,
        )
        ```
    """
    from sverify.nodes import Node, is_source
    from sverify.sql import Unsupported

    semantics = _sql_semantics(dialect, semantics)
    if tables is None:
        return SQLStep(query, name, dialect, semantics)
    if name is not None:
        raise TypeError(
            "sverify.sql: name names the chained node of a step, sql(query, name=...), "
            "which takes no tables"
        )
    for table_name, t in tables.items():
        if isinstance(t, Node) or is_source(t):
            raise TypeError(
                f"sverify.sql reads Ibis tables; {table_name}={t!r} is a node or source: pipe "
                f"the step instead, node.pipe(sv.sql(query), {table_name}=...), or call sql "
                "inside a transform (@sv.transform), which gets its inputs as tables"
            )
        if not isinstance(t, ir.Table):
            raise TypeError(f"sverify.sql: {table_name} is not a table: {t!r}")
    try:
        expr = _sql_over(query, tables, dialect, semantics)
    except ProducerRefused as e:
        # `sverify.sql`'s refusal, with every field of the lift's.
        raise Unsupported(
            str(e), construct=e.construct, sql=e.sql, issue=e.issue, hint=e.hint, why=e.why
        ) from e
    _check(expr, semantics)
    return expr


def query_tables(query: str, dialect: str = SQL_DIALECT) -> list[str]:
    """The tables `query` reads, in the order it first names them: not its
    CTEs, and each once. Unquoted names are lower-cased, as DuckDB reads
    them."""
    from sverify._plugins import sql_front_end
    from sverify.sql import Unsupported
    from sverify.sql_lift.parse import tables_read
    from sverify.sql_lift.surface import _normalized_in

    read = sql_front_end(dialect)[1].read
    try:
        tree = sg.parse_one(query, read=read)
    except sg.errors.ParseError as e:
        raise Unsupported(
            f"cannot parse the SQL: {str(e).splitlines()[0]}; check that {dialect} runs it"
        ) from e
    out: list[str] = []
    # A CTE hides a table of its name only where it is in scope, and in the
    # dialect's case (#4351, L49, L51): `WITH t AS (… FROM t)` reads `t`.
    for t in tables_read(tree, lambda n: _normalized_in(n, read)):
        name = t.this.name if t.this.quoted else t.this.name.lower()
        if name not in out:
            out.append(name)
    return out


class NoInputTable(TypeError):
    """A SQL pipeline step must read at least one input table."""


class SQLStep(ContractedTransform):
    """`sv.sql(query)`: SQL as a step of `Node.pipe`, a transform with no
    contract whose inputs are the tables the query reads (`tables`).

    In `node.pipe(step, **inputs)`, the keyword inputs bind their own table
    names and the chained node binds to the one table left over; `name=`
    (stored as `as_`), if given, must be that table. Called directly, it takes every table by
    keyword: `step(orders=orders, customers=customers)`.

    Attributes:
        query: The SQL query.
        tables: The tables the query reads, in the order it names them.
        as_: The `name=` of `sql`, the table the chained node must be, or None.
        dialect: The query's dialect (`"duckdb"`), as `sql`'s.
        semantics: `"duckdb"` or `"portable"`, as `sql`'s.
    """

    def __init__(
        self,
        query: str,
        as_: str | None = None,
        dialect: str = SQL_DIALECT,
        semantics: str = "portable",
    ):
        self.query, self.as_ = query, as_
        self.dialect = dialect
        checked = _sql_semantics(dialect, semantics)
        self.tables = query_tables(query, dialect)
        if not self.tables:
            raise NoInputTable("sverify.sql: the query reads no table, so a step has no input")
        if as_ is not None and as_ not in self.tables:
            raise TypeError(
                f"sverify.sql: name={as_!r} is not a table the query reads "
                f"({', '.join(self.tables)})"
            )

        def body(**inputs: ir.Table) -> ir.Table:
            return sql(query, dialect=dialect, semantics=checked, tables=inputs)

        body.__name__ = body.__qualname__ = "sql"
        try:
            params = [inspect.Parameter(n, inspect.Parameter.KEYWORD_ONLY) for n in self.tables]
        except ValueError:  # a name that can't be a parameter, such as "from"
            params = [inspect.Parameter("tables", inspect.Parameter.VAR_KEYWORD)]
        body.__signature__ = inspect.Signature(params)  # type: ignore[attr-defined]
        super().__init__(body, semantics=checked)

    def __repr__(self) -> str:
        return f"<sverify.sql step reading {', '.join(self.tables)}>"

    def _pipe_args(self, chained: Any, inputs: Mapping[str, Any]) -> tuple[tuple, dict[str, Any]]:
        """The keyword inputs by their table names, and the chained node as
        the one table left over."""
        reads = ", ".join(self.tables)
        unknown = [n for n in inputs if n not in self.tables]
        if unknown:
            raise TypeError(
                f"sverify.sql: the query reads no table {', '.join(map(repr, unknown))}; "
                f"it reads {reads}"
            )
        left = [n for n in self.tables if n not in inputs]
        if not left:
            raise TypeError(
                f"sverify.sql: every table the query reads ({reads}) has an input by "
                "keyword, so the chained node is unused"
            )
        if len(left) > 1:
            raise TypeError(
                f"sverify.sql: the tables {', '.join(left)} have no input: give all but "
                "one by keyword, and the chained node is the one left over"
            )
        if self.as_ is not None and self.as_ != left[0]:
            raise TypeError(
                f"sverify.sql: name={self.as_!r}, but the table left over for the "
                f"chained node is {left[0]!r}"
            )
        return (), {left[0]: chained, **inputs}


def _check(expr: ir.Table, semantics: str) -> None:
    """Refuse a SQL model Lean cannot read, saying what it refuses. Its
    inputs' `ibis.now()` read the context, as `verify` reads them under
    `semantics`, and stay refused where it has no fact (#3254)."""
    code, out, err = run_checker((), plan_json_over({}, expr, semantics))
    if code != 0:
        raise checker_failed("--check", err or out)


def _input_read(table: tuple[str, ...], given: Mapping[tuple[str, ...], str]) -> str | None:
    """What the input that a query reads as `table` is called in `given`, both by catalog,
    schema and name; None for a table that is no input. The lift has read the query, so a part
    that one side leaves out is the default, as in `main.orders` for the input `orders`."""
    if table in given:
        return given[table]
    found = [
        new
        for key, new in given.items()
        if all(a == b or not (a and b) for a, b in zip(key, table, strict=True))
    ]
    if len(found) > 1:
        from sverify.sql import Unsupported

        raise Unsupported(
            f"{'.'.join(filter(None, table))} may be either of two inputs in the SQL that Ibis "
            "runs: write its schema in the query as in the input's name"
        )
    return found[0] if found else None


def _visit_sql_model(self, op, *, query, inputs, names, schema, dialect, semantics):  # noqa: ANN001, ANN202, ARG001
    """The query with each input as a CTE: what Ibis runs on a backend of the caller's.

    Each CTE, an input's and the query's own, gets a name that nothing else has, and is read as
    `sverify_cte AS orders`. Under an input's own name, a CTE of the query or of another input
    read the database's table of that name instead (#6987), and SQLite lets a CTE read the later
    ones too, so a name that a nested `WITH` used again was read there (#7006)."""
    from sverify.sql_lift.parse import names_read
    from sverify.sql_lift.scopes import every_source, selects_around
    from sverify.sql_lift.surface import _normalized_in, keyed_table

    read = dialect or SQL_DIALECT
    out: Any = sg.parse_one(query, read=read)

    def folded(name: str) -> str:
        return _normalized_in(name, read)

    selects = []
    for rel in inputs:
        if isinstance(rel, sg.exp.Subquery):
            rel = rel.this  # noqa: PLW2901
        elif isinstance(rel, sg.exp.Table):
            rel = sg.select("*").from_(rel)  # noqa: PLW2901
        selects.append(rel)
    taken = {i.name.lower() for e in (out, *selects) for i in e.find_all(sg.exp.Identifier)}
    # Ibis moves a relation that is read twice into a CTE beside these, out of `selects`. SQLite
    # lets it read them, so the names of its tables count too.
    taken |= {t.name.lower() for t in op.find(ops.PhysicalTable)}

    def unique() -> str:
        taken.add(name := fresh("sverify_cte", taken))
        return name

    def path(table: sg.exp.Table) -> tuple[str, ...]:
        return tuple(p and folded(p) for p in (table.catalog, table.db, table.name))

    for col in [c for c in out.find_all(sg.exp.Column) if c.db]:
        # `main.orders.k`, whose table is read by its name alone below. The lift has checked
        # that the nearest `orders` is the one meant (`resolve_schema_names`).
        names_here = {folded(n.alias_or_name) for s in selects_around(col) for n in every_source(s)}
        if folded(col.table) in names_here:
            col.set("db", None)
            col.set("catalog", None)
    given = {path(keyed_table(name, read)): unique() for name in names}
    own = {id(cte): unique() for cte in out.find_all(sg.exp.CTE)}
    for table, cte in list(names_read(out, folded)):
        new = own[id(cte)] if cte is not None else _input_read(path(table), given)
        if new is None:
            continue
        if not table.alias:
            table.set("alias", sg.exp.TableAlias(this=table.this.copy()))
        table.set("this", sg.to_identifier(new))
        table.set("db", None)
        table.set("catalog", None)
    for cte in list(out.find_all(sg.exp.CTE)):
        cte.args["alias"].set("this", sg.to_identifier(own[id(cte)]))
    if out.ctes:
        # Below the inputs' CTEs, which its own read.
        out = sg.select("*").from_(out.subquery("sverify_query"))
    for new, rel in zip(given.values(), selects, strict=True):
        out = out.with_(new, as_=rel)
    return out.subquery(copy=False)


_COMPILER = "ibis.backends.sql.compilers.base"


def _register_visitor(module: Any) -> None:
    module.SQLGlotCompiler.visit_SQLModel = _visit_sql_model


class _AfterCompilerImport(importlib.abc.MetaPathFinder):
    """Registers `visit_SQLModel` on Ibis's SQL compiler when Ibis imports
    it. Importing the compiler here would import every SQL dialect Ibis has
    (about 100 ms of `import sverify`); a `SQLModel` is only compiled to SQL
    after Ibis has imported it anyway."""

    def find_spec(self, name: str, path: Any, target: Any = None) -> Any:
        if name != _COMPILER:
            return None
        sys.meta_path.remove(self)
        spec = importlib.util.find_spec(name)
        if spec is not None and spec.loader is not None:
            run = spec.loader.exec_module

            def exec_module(module: Any) -> None:
                run(module)
                _register_visitor(module)

            spec.loader.exec_module = exec_module  # type: ignore[method-assign]
        return spec


if _COMPILER in sys.modules:
    _register_visitor(sys.modules[_COMPILER])
else:
    sys.meta_path.insert(0, _AfterCompilerImport())
