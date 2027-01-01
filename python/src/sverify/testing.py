"""Test sverify transforms and their contracts with pytest.

    import sverify as sv
    from sverify.testing import assert_contract, assert_engines_agree, cases, source

    def test_paid():
        orders = source([(1, 30), (2, 5)], {"id": "int64", "amount": "int64"}, name="orders")
        node = orders.pipe(paid)
        assert_contract(node)                                   # proved
        assert_contract(node, data={"orders": [(1, 30), (3, 50)]}, expected=[(1, 30), (3, 50)])
        assert_engines_agree(node, {"orders": [(1, 30), (2, 5)]})

* `assert_contract` asserts that a node's contract is proved, and with
  `data=` checks it on those rows: the preconditions hold on them, the
  output meets the postconditions, and with `expected=` it is those rows
  (with a diff when it is not).
* `assert_engines_agree` runs a node on every installed engine
  (`installed_engines`) and asserts that they give the same rows.
* `assert_refresh` asserts that refreshes on a plugin's engine give the rows of
  a full recompute, for the tests of an engine's package.
* `assert_store` asserts that a plugin's store groups, matches and reads rows
  as sverify's model does, for the tests of an engine's package.
* `cases` is a Hypothesis strategy of input tables meeting a node's
  preconditions, for property tests of the code around it
  (`pip install 'sverify[testing]'`).
* `source` makes an in-memory source (`sverify.io.StaticSource`) from rows.

Installing sverify registers a pytest plugin (`sverify.pytest_plugin`) with
the fixtures `sv_engine`, which runs a test once per installed engine, and
`sv_source`, which is `source`.

`LeanRaised` is what sverify's own Lean oracle raises where the portable semantics
raises. The other functions here (`duckdb_rows`, `duckdb_sql`, `canonical`,
…) are internal, for sverify's own differential tests against DuckDB, and may
change in any release: `duckdb_rows` runs a plan as SQL on DuckDB. The Lean
oracle itself (`inline_tables`, `lean_rows`, `lean_values`) is in
`sverify._lean_eval`.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import math
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, overload

import ibis
import ibis.expr.operations as ops
import ibis.expr.types as ir
import pyarrow as pa

from sverify import _engines, _store, counterexample, observation, routes
from sverify._keys import value_key
from sverify._scan import quote
from sverify._unsupported import EngineMissingError
from sverify.conditions import References, TableCondition, label, resolve
from sverify.contracts import Provenance, _lookup, leaf_tables
from sverify.engine import (
    Connection,
    connect,
    ibis_schema,
    plain_schema,
    plan_json_over,
    raw_rows,
    run_plan,
)
from sverify.ibis_substrait import to_substrait_json
from sverify.ibis_substrait.numbers import exact_decimals
from sverify.incremental import StaticSource, arrow_rows
from sverify.nodes import Node, _Derived
from sverify.report import Condition, Report, condition_query

if TYPE_CHECKING:
    from hypothesis.strategies import SearchStrategy

    from sverify._lean_eval import LeanRaised
    from sverify.engines import Store

__all__ = [
    "LeanRaised",
    "assert_contract",
    "assert_engines_agree",
    "assert_refresh",
    "assert_store",
    "cases",
    "installed_engines",
    "source",
]


def __getattr__(name: str) -> Any:
    # `LeanRaised` loads on first use, with the Lean evaluator it comes from.
    if name == "LeanRaised":
        from sverify._lean_eval import LeanRaised

        return LeanRaised
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def duckdb_sql(con: Connection, sql: str) -> pa.Table:
    """DuckDB running `sql` (DuckDB's SQL) over the connection's tables, the
    oracle for a plan sverify's lift writes for it; doubles in the result as
    `sverify.engine.canonical` makes them."""
    import duckdb

    from sverify.engine import canonical as canonical_doubles

    db = duckdb.connect()
    for name, table in con._arrow.items():
        db.register(name, table)
    rel = db.sql(sql)
    # DuckDB sums integers as HUGEINTs; the lifted plan sums into BIGINT
    # (raising past 64 bits).
    if any(str(t) == "HUGEINT" for t in rel.types):
        cols = [
            f'CAST("{c}" AS BIGINT) AS "{c}"' if str(t) == "HUGEINT" else f'"{c}"'
            for c, t in zip(rel.columns, rel.types, strict=True)
        ]
        rel = rel.project(", ".join(cols))
    return canonical_doubles(rel.to_arrow_table())


def duckdb_ibis(con: Connection, expr: ibis.Table) -> pa.Table:
    """DuckDB running Ibis's own DuckDB SQL for `expr` over the connection's
    tables: the native oracle for an Ibis expression, as `duckdb_sql` is for
    SQL."""
    return duckdb_sql(con, ibis.to_sql(expr, dialect="duckdb"))


def duckdb_rows(plan_json: str, tables: Mapping[str, pa.Table] | None = None) -> list[tuple]:
    """Rows of the plan's SQL on a fresh DuckDB database holding `tables`, the
    plan as DuckDB's writer takes it (`sverify.engine.writer_plan`)."""
    from sverify import _plugins
    from sverify.engine import writer_plan

    plugin = _plugins.find("duckdb")
    run = plugin.runner.run_tables if plugin is not None and plugin.runner else None
    if plugin is None or run is None:
        raise _plugins.not_installed("duckdb") or EngineMissingError(
            "engine 'duckdb' is not installed: pip install 'sverify[duckdb]'"
        )
    return arrow_rows(run(writer_plan(plan_json, plugin), tables or {}))


def _one_zero(v: Any) -> Any:
    if isinstance(v, float):
        return v + 0.0
    if isinstance(v, tuple | list):
        return type(v)(map(_one_zero, v))
    return v


def canonical(rows: Iterable[tuple]) -> list[str]:
    """A bag of rows in a canonical order, as text: NULLs and NaN compare as
    they print, and `-0.0` as `0.0`. Values are raw (D31), and the sign of a
    zero is open where an engine picks one of several equal zeros (a `MIN`,
    `MAX`, group key or `DISTINCT` row), so two bags that differ only in it are
    equal here. Compare signs yourself (`math.copysign`) where they matter."""
    return sorted(repr(_one_zero(r)) for r in rows)


# -- for users' tests ----------------------------------------------------------

type Rows = pa.Table | Sequence[Mapping[str, Any]] | Sequence[tuple]
"""A table's rows: an Arrow table, dicts by column name, or tuples in the
schema's column order."""


def installed_engines() -> tuple[str, ...]:
    """The engines of `sverify.engines.ENGINES` that can run here: the
    installed plugins' local engines whose modules import, such as DuckDB
    with the `duckdb` extra and Polars with `polars`.

    Returns:
        Engine names, in the order of `ENGINES`.
    """
    return tuple(
        e for e in _engines.LOCAL if all(importlib.util.find_spec(m) for m in _engines.MODULES[e])
    )


def _arrow_schema(schema: Any) -> pa.Schema:
    if isinstance(schema, pa.Schema):
        return schema
    if isinstance(schema, ibis.Schema):
        return schema.to_pyarrow()
    return ibis.schema(schema).to_pyarrow()


def _arrow(rows: Rows, schema: pa.Schema) -> pa.Table:
    if isinstance(rows, pa.Table):
        return rows.select(schema.names).cast(schema)
    dicts = [
        dict(r) if isinstance(r, Mapping) else dict(zip(schema.names, r, strict=True)) for r in rows
    ]
    return pa.Table.from_pylist(dicts, schema=schema)


def source(rows: Rows, schema: Any = None, *, name: str, version: int = 0) -> StaticSource:
    """An in-memory source (`sverify.io.StaticSource`) holding `rows`.

    The `sv_source` fixture of sverify's pytest plugin is this function.

    Args:
        rows: The rows: an Arrow table, dicts by column name, or tuples in
            the schema's column order.
        schema: The columns, as anything `ibis.schema` accepts (such as
            `{"id": "!int64", "amount": "int64"}`, where `!` is NOT NULL),
            an Ibis schema or an Arrow schema. Optional for an Arrow table.
        name: The table's name in the plans that read it. Required.
        version: The source's version. Default: 0.

    Returns:
        A `StaticSource`.

    Raises:
        TypeError: No schema is given for rows that are not an Arrow table.
    """
    if schema is None:
        if not isinstance(rows, pa.Table):
            raise TypeError("source() needs a schema unless the rows are an Arrow table")
        table = rows
    else:
        table = _arrow(rows, _arrow_schema(schema))
    return StaticSource(table, name=name, version=version)


def _node(node: Any) -> Node:
    if not isinstance(node, Node):
        raise TypeError(
            f"expected a sverify.Node (a source piped into a transform), got {type(node).__name__}"
        )
    return node


@dataclass
class _Target:
    """What the helpers test, from a node or from an Ibis expression a
    contracted transform built: its name, the tables it reads with what it
    assumes about them, its plan, its postconditions, and the proofs it
    rests on."""

    name: str
    tables: dict[str, pa.Schema]
    requires: dict[str, list[Condition]]
    plan: str
    ensures: list[Condition]
    proofs: list[tuple[str, Provenance]]
    """The contracted transforms it is built from, by the name a failure
    gives each."""
    lenses: observation.Lenses | None = None
    """The observation its contract states (`sv.equivalent` in `ensures`),
    with the plan's bound where its doubles are the plan's (`Report.lenses`);
    None where the contract states none (#4939)."""
    sequence_determined: bool = False
    """The plan fixes the order of its rows (`Report._sequence_determined`)."""
    report: Report | None = None
    """The contract's report, where it states an observation."""

    def lenses_on(self, engine: str) -> observation.Lenses | None:
        """`lenses` for a run on `engine`: where the doubles are the plan's,
        with that engine's own bound on them (`routes.epsilon_on`). The report's
        is for sverify's own engines (ruling 547)."""
        if self.lenses is None or self.report is None or self.lenses.floats != "plan":
            return self.lenses
        eps = routes.epsilon_on(self.report, engine)
        bound = routes.plan_bound(eps)
        if bound is None and eps and not any(e["unbounded"] for e in eps.values()):
            # `plan_bound` gives None for an exact engine as for an unbounded one,
            # and a loaded engine beside an exact one still has its bound.
            bound = observation.Within(abs=0.0)
        return replace(self.lenses, bound=bound)


def _stated(prov: Provenance | None) -> tuple[observation.Lenses | None, bool, Report | None]:
    """The observation a contracted transform states, with the plan's bound,
    whether its plan fixes the order of its rows, and its report."""
    if prov is None or observation.split(prov.transform.ensures)[0] is None:
        return None, False, None
    return prov.report.lenses, prov.report._sequence_determined, prov.report


def _target(subject: Any) -> _Target:
    from sverify.engine import written_plan  # the plan layer stays out of this namespace

    if isinstance(subject, ir.Table):
        prov = _lookup(subject.op())
        if prov is None:
            raise TypeError(
                "expected a sverify.Node, or an Ibis table a contracted transform returned "
                "(`paid(orders)` for `@sv.transform def paid`); this Ibis table has no contract"
            )
        tables = {t: plain_schema(sch.to_pyarrow()) for t, sch in leaf_tables(subject).items()}
        return _Target(
            prov.transform.name,
            tables,
            {t: list(prov.external.get(t, [])) for t in tables},
            written_plan(to_substrait_json(subject)),
            _frozen(prov),
            # The transforms it is built from, each once, its own among them.
            [
                (p.transform.name, p)
                for op in dict.fromkeys(subject.op().find(ops.Relation))
                if (p := _lookup(op)) is not None
            ],
            *_stated(prov),
        )
    node = _node(subject)
    provs: list[tuple[str, Provenance]] = []
    seen: set[int] = set()

    def walk(n: Node) -> None:
        if id(n) in seen:
            return
        seen.add(id(n))
        for i in n._inputs:
            walk(i)
        if isinstance(n, _Derived) and (prov := _lookup(n._expr.op())) is not None:
            provs.append((n.name, prov))

    walk(node)
    leaves = node._leaves()
    query = node._query()
    return _Target(
        node.name,
        {leaf.name: plain_schema(leaf.schema.to_pyarrow()) for leaf in leaves},
        _requirements(node, leaves),
        node.internal_plan,
        _frozen(_lookup(query._expr.op())) if isinstance(query, _Derived) else [],
        provs,
        *_stated(_lookup(query._expr.op()) if isinstance(query, _Derived) else None),
    )


def _frozen(prov: Provenance | None) -> list[Condition]:
    """The postconditions of the call as its proof froze them, and those it
    checks on the data. A callable in `ensures` that reads a variable would
    mean something else by now (#5978)."""
    if prov is None:
        return []
    out: dict[str, Condition] = {}
    for c in [*prov.guarantees, *prov.checked]:
        out.setdefault(label(c), c)
    return list(out.values())


def _requirements(node: Node, leaves: Sequence[Node]) -> dict[str, list[Condition]]:
    """What the node's stage assumes about each table it reads: the
    preconditions on its sources, and what a stored node guarantees."""
    out: dict[str, list[Condition]] = {leaf.name: [] for leaf in leaves}
    prov = _lookup(node._query()._expr.op())
    extra = [(t, cs) for t, cs in (prov.external if prov else {}).items() if t in out]
    for leaf in leaves:
        if (p := _lookup(leaf._expr.op())) is not None:
            extra.append((leaf.name, p.guarantees))
    for t, cs in extra:
        for c in cs:
            if label(c) not in {label(o) for o in out[t]}:
                out[t].append(c)
    return out


def _violations(
    con: Connection, name: str, conds: Sequence[Condition], rows_of: str | None = None
) -> list[str]:
    """For each condition of `conds` table `name` breaks, a line naming it
    and the rows where it is not TRUE (for `unique`, every row whose key
    repeats), as `rows_of` names them (default: "row(s) of <name>"). The
    Ibis conditions are evaluated in one query."""
    rows_of = rows_of or f"row(s) of {name}"
    rows = con._arrow[name].to_pylist()
    t = con.table(name)
    flags = {
        f"__sverify_{i}": ~exact_decimals(resolve(c, t)).fill_null(ibis.literal(False))
        for i, c in enumerate(conds)
        if not isinstance(c, TableCondition | str)
    }
    flagged: list[dict] = []
    if flags:
        q: Any = t.mutate(**flags)
        flagged = q.filter(ibis.or_(*(q[f] for f in flags))).to_pyarrow().to_pylist()
    out = []
    for i, c in enumerate(conds):
        if isinstance(c, TableCondition):
            bad = c._violating(rows, value_key, lambda t: con._arrow[t].to_pylist())
        elif isinstance(c, str):
            sql = f'SELECT * FROM {quote(name)} AS "t" WHERE NOT coalesce(({c}), FALSE)'
            bad = raw_rows(con._ibis, sql)
        else:
            bad = [
                {k: v for k, v in r.items() if k not in flags}
                for r in flagged
                if r[f"__sverify_{i}"]
            ]
        if bad:
            out += [f"  {len(bad)} {rows_of} violate {label(c)}:", *_listed(bad)]
    return out


def _listed(rows: Sequence[object], limit: int = 10) -> list[str]:
    lines = [f"    {r}" for r in rows[:limit]]
    if len(rows) > limit:
        lines.append(f"    … and {len(rows) - limit} more")
    return lines


def _connection(target: _Target, data: Mapping[str, Rows], engine: str) -> Connection:
    """A connection holding `data` as the tables the target reads, after
    checking that they meet what it assumes: on `engine`, or where that runs no
    plans here (Spark) on the engine its tables are held in."""
    names = list(target.tables)
    missing = [n for n in names if n not in data]
    unknown = [n for n in data if n not in names]
    if missing or unknown:
        raise ValueError(
            f"data for {target.name} needs the tables {names}"
            + (f"; missing {missing}" if missing else "")
            + (f"; not read: {unknown}" if unknown else "")
        )
    con = connect(_store.holds_tables(engine))
    for name, schema in target.tables.items():
        con.put(name, _arrow(data[name], schema))
    problems = [line for t, conds in target.requires.items() for line in _violations(con, t, conds)]
    if problems:
        raise AssertionError(
            f"the test data does not meet what {target.name} requires:\n" + "\n".join(problems)
        )
    return con


def _output(con: Connection, target: _Target, engine: str) -> tuple[pa.Table, list[str]]:
    """The target's output on `engine`, and the postconditions it violates."""
    out = run_plan(con, target.plan, engine)
    if not target.ensures:
        return out, []
    name = "__sverify_output"
    con.put(name, out)
    problems = _violations(con, name, target.ensures, "output row(s)")
    con.drop(name)
    return out, problems


def _between_runs(one: observation.Lenses, other: observation.Lenses) -> observation.Lenses:
    """The observation between two engines' results, from each engine's own
    (`_Target.lenses_on`): where the doubles are the plan's, each run is within
    its engine's bound of the reference, so two are within the sum of the
    absolute parts (F281); a stated tolerance stays itself. Without a bound on
    one engine there is none between them."""
    a, b = one.bound, other.bound
    if one.floats != "plan" or a is None or b is None:
        return replace(one, bound=None) if one.floats == "plan" else one
    both = {
        k: (x + y if k == "abs" else max(x, y))
        for k in ("abs", "rel", "ulps")
        if (x := getattr(a, k)) is not None and (y := getattr(b, k)) is not None
    }
    return replace(one, bound=observation.Within(**both) if both else None)


def _floating(f: pa.Field) -> bool:
    return pa.types.is_floating(f.type)


def _wide(t: pa.DataType) -> pa.DataType:
    """`t` with its doubles 64 bits wide, as Python's are, so an expected
    double keeps its value for the lens to compare."""
    if pa.types.is_dictionary(t):
        return _wide(t.value_type)
    if pa.types.is_floating(t):
        return pa.float64()
    if pa.types.is_list(t) or pa.types.is_large_list(t):
        return pa.list_(_wide(t.value_type))
    if pa.types.is_struct(t):
        return pa.struct([(t.field(i).name, _wide(t.field(i).type)) for i in range(t.num_fields)])
    return t


def _held(v: Any, back: Any) -> bool:
    """Whether `back`, a value read back from Arrow, is the value `v`."""
    if v is None or back is None or isinstance(v, bool) or isinstance(back, bool):
        return v is back
    if isinstance(v, float) and math.isnan(v):
        return isinstance(back, float) and math.isnan(back)
    if isinstance(v, Mapping) and isinstance(back, dict):
        return v.keys() == back.keys() and all(_held(v[k], back[k]) for k in back)
    if isinstance(back, list):
        items = list(v.items() if isinstance(v, Mapping) else v)
        return len(items) == len(back) and all(map(_held, items, back))
    if isinstance(back, tuple):  # a map's entry
        return len(v) == len(back) and all(map(_held, v, back))
    return bool(v == back)


def _typed(rows: Sequence[Mapping[str, Any]], schema: pa.Schema) -> pa.Table | str:
    """Expected Python rows as a table to compare with an output of `schema`,
    or the first value the output's type does not hold: Arrow would round or
    cut it to one it does (`1.5` to `1`), and hide the difference."""
    columns = []
    for f in schema:
        t, values = _wide(f.type), [r[f.name] for r in rows]
        for i, v in enumerate(values):
            try:
                held = _held(v, pa.array([v], type=t)[0].as_py())
            except (pa.ArrowException, TypeError, ValueError, OverflowError):
                held = False
            if not held:
                return (
                    f"expected row {i} of column {f.name} is {v!r}, "
                    f"which the output's type {f.type} does not hold"
                )
        columns.append(pa.array(values, type=t))
    return pa.table(columns, schema=pa.schema([(f.name, _wide(f.type)) for f in schema]))


def _diff(got: pa.Table, expected: Rows, lenses: observation.Lenses | None = None) -> list[str]:
    """Where `got` and `expected` differ: under the contract's observation
    `lenses` where it states one (#4939), otherwise as bags with doubles to
    12 significant digits; or the columns, when the expected rows have other
    ones."""
    names = got.column_names
    if isinstance(expected, pa.Table) and expected.column_names != names:
        return [f"  columns {names}, expected {expected.column_names}"]
    want = (
        expected.to_pylist()
        if isinstance(expected, pa.Table)
        else [
            dict(r) if isinstance(r, Mapping) else dict(zip(names, r, strict=True))
            for r in expected
        ]
    )
    for r in want:
        if set(r) != set(names):
            extra, lacks = sorted(set(r) - set(names)), sorted(set(names) - set(r))
            what = [f"extra {', '.join(map(repr, extra))}"] if extra else []
            what += [f"no {', '.join(map(repr, lacks))}"] if lacks else []
            return [f"  columns {names}; the expected row {r} has {' and '.join(what)}"]
    if lenses is not None:
        table = expected if isinstance(expected, pa.Table) else _typed(want, got.schema)
        found = table if isinstance(table, str) else lenses.difference(got, table)
        if found is None:
            return []
        lines = [f"  under {lenses}: {found}"]
        if lenses.floats == "plan" and lenses.bound is None and any(map(_floating, got.schema)):
            lines.append(
                "  the report has no bound on the plan's doubles, so they are compared exactly"
            )
        return [*lines, "  got:", *_listed(got.to_pylist())]
    have = got.to_pylist()

    def key(r: Mapping[str, Any]) -> object:
        return value_key(tuple(r[n] for n in names), approx=True)

    want_keys, have_keys = [key(r) for r in want], [key(r) for r in have]

    def minus(rows: list[dict], keys: list[object], other: list[object]) -> list[dict]:
        left = Counter(other)
        out = []
        for r, k in zip(rows, keys, strict=True):
            if left[k] > 0:
                left[k] -= 1
            else:
                out.append(r)
        return out

    missing = minus(want, want_keys, have_keys)
    unexpected = minus(have, have_keys, want_keys)
    lines = []
    if missing:
        lines += [f"  missing ({len(missing)} expected row(s) not produced):", *_listed(missing)]
    if unexpected:
        lines += [f"  unexpected ({len(unexpected)} row(s) not expected):", *_listed(unexpected)]
    return lines


def _ordered(target: _Target) -> None:
    """Refuse a contract that observes the rows as a sequence where the plan
    does not fix their order, as `Report.run`'s route does: its rows are
    never compared as a bag (#4939)."""
    lenses = target.lenses
    if lenses is not None and lenses.rows == "sequence" and not target.sequence_determined:
        raise AssertionError(
            f"the contract of {target.name} observes the rows as a sequence, and the "
            "plan does not fix their order: sort the result with order_by on a key, "
            'or state sv.equivalent(rows="multiset")'
        )


@overload
def assert_contract(
    node: Node | ir.Table, data: None = None, *, expected: None = None, engine: str | None = None
) -> None: ...


@overload
def assert_contract(
    node: Node | ir.Table,
    data: Mapping[str, Rows],
    *,
    expected: Rows | None = None,
    engine: str | None = None,
) -> pa.Table: ...


def assert_contract(
    node: Node | ir.Table,
    data: Mapping[str, Rows] | None = None,
    *,
    expected: Rows | None = None,
    engine: str | None = None,
) -> pa.Table | None:
    """Assert that a node's contract is proved, and that it holds on `data`.

    Every contracted transform the node is built from must have its
    postconditions proved and every precondition on another node's result
    proved from that node's guarantees. A transform with
    `on_unproved="error"` (the default) already raises when the node is
    built; this catches `"warn"` and `"check"`, which let an unproved
    contract through.

    With `data`, the node runs on those rows: they must meet the
    preconditions (a violation is a mistake in the test data, and is
    reported with the offending rows), and the output must meet the
    postconditions on `engine`. With `expected`, the output must also be
    those rows. Where the contract states an observation
    (`sv.equivalent(...)` in `ensures`), they are compared under it, with
    doubles within the plan's bound where the observation's doubles are the
    plan's (`Report.lenses`), and in order where it observes a sequence.
    The bound is the contract's own plan's: an error its inputs have from
    earlier transforms is not in it. Where the report has none, as for a
    double `SUM` of any number of rows, doubles are compared exactly. An
    expected value the output's type does not hold is a difference, and an
    Arrow table is compared with its types.
    Where it states none, the fallback compares them as bags, doubles to 12
    significant digits, and lists the missing and unexpected rows.

    Args:
        node: A node: a source or node piped into contracted transforms
            (`source(...).pipe(paid)`); or the Ibis table a contracted
            transform returned on Ibis tables (`paid(orders)`), whose
            `data` is the rows of the tables it reads.
        data: The rows of each table the node reads, by name: its sources,
            and the stored nodes it reads (`Node.write`). Each is an Arrow
            table, dicts by column name or tuples in column order. Default:
            none, which only checks the proof.
        expected: The rows the node should give on `data`: dicts by column
            name, tuples in column order, or an Arrow table.
        engine: Where to run the node: `"duckdb"`, `"polars"` or
            `"spark"`. Default: the default engine (`sv.connect()`'s).

    Returns:
        The node's output on `data`, or None without `data`.

    Raises:
        AssertionError: The contract is not proved, the data violates a
            precondition, or the output violates a postcondition or differs
            from `expected`; or the contract observes the rows as a sequence
            and the plan does not fix their order.
        ValueError: `data` misses a table the node reads, or has one it
            does not read.
        TypeError: `node` is neither a node nor an Ibis table a contracted
            transform returned, or `expected` is given without `data`.

    Examples:
        ```python
        import sverify as sv
        from ibis import _
        from sverify.testing import assert_contract, source

        @sv.transform(
            requires={"orders": [_.amount >= 0]},
            ensures=[_.doubled >= 0],
        )
        def doubled(orders):
            return orders.select(orders.id, doubled=orders.amount * 2)

        orders = source([], {"id": "int64", "amount": "int64"}, name="orders")
        assert_contract(orders.pipe(doubled))
        assert_contract(
            orders.pipe(doubled),
            data={"orders": [(1, 30), (2, 0)]},
            expected=[(1, 60), (2, 0)],
        )
        ```
    """
    __tracebackhide__ = True
    target = _target(node)
    problems = []
    for name, prov in target.proofs:
        if not prov.report._proved:
            report = "\n".join(f"    {line}" for line in str(prov.report).splitlines())
            problems.append(f"  {name}:\n{report}")
        problems.extend(f"  not proved: {link}" for link in prov.unproved_links)
    if problems:
        raise AssertionError(
            f"the contract of {target.name} is not proved:\n" + "\n".join(problems)
        )
    if data is None:
        if expected is not None:
            raise TypeError("assert_contract(expected=...) needs data=")
        return None
    engine = _engines.default() if engine is None else engine
    _ordered(target)
    out, problems = _output(_connection(target, data, engine), target, engine)
    if problems:
        raise AssertionError(
            f"the output of {target.name} on {engine} violates its proved postconditions "
            "(please report this as a sverify bug):\n" + "\n".join(problems)
        )
    if expected is not None and (diff := _diff(out, expected, target.lenses_on(engine))):
        raise AssertionError(
            f"{target.name} on {engine} does not give the expected rows:\n" + "\n".join(diff)
        )
    return out


def assert_engines_agree(
    node: Node | ir.Table, data: Mapping[str, Rows], *, engines: Sequence[str] | None = None
) -> pa.Table:
    """Assert that every engine gives the same rows for a node on `data`.

    The outputs must have the same columns. Their rows are compared under
    the observation the contract states, where it states one: doubles the
    plan's are within the sum of the two engines' bounds of each other, since
    each run is within its engine's bound of the portable value (F281), and a
    stated tolerance is itself. Without such a bound, doubles are compared
    exactly.
    Where the contract states no observation, the fallback compares the rows
    as bags, doubles to 12 significant digits. The data must meet the node's
    preconditions: outside them the engines may rightly disagree. Each output
    is also checked against the node's postconditions that are proved or
    checked at run time.

    Args:
        node: A node, or an Ibis table a contracted transform returned (see
            `assert_contract`).
        data: The rows of each table the node reads, by name (see
            `assert_contract`).
        engines: The engines to compare. Default: `installed_engines()`.

    Returns:
        The first engine's output.

    Raises:
        AssertionError: The data violates a precondition, an engine fails or
            violates a postcondition, two engines give different rows (the
            message says where they differ from the first engine's), or the
            contract observes the rows as a sequence and the plan does not
            fix their order.
        ValueError: Fewer than two engines, a repeated engine, or `data`
            does not match the tables the node reads.

    Examples:
        With `doubled` and `orders` from `assert_contract`'s example:

        ```python
        from sverify.testing import assert_engines_agree

        assert_engines_agree(orders.pipe(doubled), {"orders": [(1, 30), (2, 7)]})
        ```
    """
    __tracebackhide__ = True
    target = _target(node)
    engines = list(engines if engines is not None else installed_engines())
    if len(set(engines)) < 2 or len(set(engines)) < len(engines):
        raise ValueError(f"comparing engines needs at least two distinct ones, got {engines}")
    _ordered(target)
    # The data is checked on the first engine named that holds a connection's tables.
    con = _connection(target, data, next((e for e in engines if e in _engines.LOCAL), engines[0]))
    outputs: dict[str, pa.Table] = {}
    problems = []
    for engine in engines:
        try:
            outputs[engine], violated = _output(con, target, engine)
        except Exception as e:  # noqa: BLE001 - reported with the other engines' results
            problems.append(f"  {engine} failed: {type(e).__name__}: {e}")
            continue
        if violated:
            problems += [f"  {engine} violates a proved postcondition:", *violated]
    if outputs:
        first, *others = outputs
        own = target.lenses_on(first)
        for engine in others:
            its = target.lenses_on(engine)
            between = None if own is None or its is None else _between_runs(own, its)
            if diff := _diff(outputs[engine], outputs[first], between):
                problems += [f"  {engine} differs from {first}:", *diff]
    if problems:
        raise AssertionError(
            f"the engines disagree on {target.name} ({', '.join(engines)}):\n" + "\n".join(problems)
        )
    return outputs[engines[0]]


def assert_store(store: type[Store[Any]]) -> None:
    """Assert that a plugin's store groups, matches and reads rows as sverify's
    model does.

    An incremental pipeline trusts its engine's store to compare rows as the
    model does: NaN equals NaN, -0.0 equals 0.0, NULLs are equal, and lists and
    structs compare by element. This runs the store's operations on small tables
    of such rows: the nine a store must implement beside `merge`, `with_keys`,
    `without_keys`, and `read` where the store has one, on Parquet files with
    deleted rows, renamed columns and partition values. `content_digest` and
    `filter_rows` are checked where they give an answer. It doesn't run `merge`:
    `assert_refresh` does.

    Args:
        store: The class a plugin names (`sverify.engines.EnginePlugin.store`).

    Raises:
        AssertionError: An operation fails or gives other rows. The message
            lists every such operation, with the rows it gave.

    Examples:
        ```python
        from sverify_duckdb import PLUGIN
        from sverify.testing import assert_store

        assert_store(PLUGIN.store)
        ```
    """
    __tracebackhide__ = True
    from sverify import _store_checks

    if problems := _store_checks.problems(store()):
        raise AssertionError(
            f"{store.__name__} differs from sverify's model:\n" + "\n".join(problems)
        )


def assert_refresh(engine: Any) -> None:
    """Assert that refreshes on a plugin's engine give the rows of a full recompute.

    An incremental pipeline trusts its engine's store to add each change to the
    state it keeps (`sverify.engines.Store.merge`). This refreshes small
    pipelines on the engine, among them joins, totals per group and a `DISTINCT`,
    through one change after another: rows added and deleted, one of two equal
    rows deleted, an old row updated, and a table emptied and filled again, with
    NULL, NaN and -0.0 among the values. Once, it opens the pipeline again on its
    stored rows, as a restarted job does. After each change it compares the
    pipeline's rows with its plan run from scratch on the same engine.

    It tests the store alone, without a proof or a route, so the plugin needs no
    manifest. Both sides run on one engine: a pass says nothing about the runner,
    which `assert_engines_agree` tests.

    Args:
        engine: The engine, as `Node.refresh` takes it: its name, or a session
            of it, such as a `SparkSession`. Its plugin is installed, or registered
            for a block with `sverify.engines.installed`.

    Raises:
        AssertionError: A refresh fails or gives other rows. The message names
            each such pipeline, the first change that went wrong, and the rows
            that the refresh lacks or has too many.
        sverify.errors.EngineMissingError: No installed package registers the engine.
        ValueError: The engine's plugin has no store.

    Examples:
        ```python
        from sverify.testing import assert_refresh

        assert_refresh("duckdb")
        ```
    """
    __tracebackhide__ = True
    from sverify import _refresh_checks

    if problems := _refresh_checks.problems(engine):
        raise AssertionError(
            f"refreshes on {engine} differ from a full recompute:\n" + "\n".join(problems)
        )


def _values(dtype: Any, dom: list[object]) -> Any:
    from hypothesis import strategies as st

    simple = st.sampled_from(dom)
    if dtype.is_integer():
        lo, hi = dtype.bounds
        return st.one_of(simple, st.integers(max(lo, -1000), min(hi, 1000)))
    if dtype.is_string():
        return st.one_of(simple, st.text("abcxyz", max_size=4))
    if dtype.is_timestamp():
        # Minutes around 2024-01-01, so keyed rows can follow one another.
        start = dt.datetime(2024, 1, 1, tzinfo=dt.UTC if dtype.timezone else None)
        minutes = st.integers(-1000, 1000).map(lambda m: start + dt.timedelta(minutes=m))
        return st.one_of(simple, minutes)
    return simple


def cases(node: Node, *, max_rows: int = 5) -> SearchStrategy[dict[str, pa.Table]]:
    """A Hypothesis strategy of input tables that meet a node's preconditions.

    Each example maps the name of each table the node reads (as in
    `assert_contract`'s `data`) to an Arrow table of at most `max_rows` rows.
    Values are drawn from small ranges, the boundaries of the constants in
    the node's plans (`sverify.counterexample`) and NULL for nullable
    columns, and timestamps also from minutes around 2024-01-01; then the
    rows that violate a precondition (evaluated by Lean, `Rel.eval`) are
    dropped, a row goes when it breaks a table condition beside the rows
    kept before it (a repeated key, an overlapping range, a row past
    `max_rows`), and a foreign key that matches nothing takes a value of the
    referenced column (or its row goes). So every example meets the
    preconditions, and the node's guarantees hold on its output.

    Needs Hypothesis (`pip install 'sverify[testing]'`). Integers, doubles,
    strings, booleans, dates and timestamps without a time zone are
    supported.

    Args:
        node: A node: a source or node piped into contracted transforms.
        max_rows: The most rows per table. Default: 5.

    Returns:
        A strategy of `{table name: pyarrow.Table}`.

    Raises:
        TypeError: A column has a type `cases` cannot generate, or a table
            condition is one it cannot meet.
        ImportError: Hypothesis is not installed.

    Examples:
        With `doubled` and `orders` from `assert_contract`'s example:

        ```python
        from hypothesis import given, settings
        from sverify.testing import cases

        node = orders.pipe(doubled)

        @settings(max_examples=10, deadline=None)
        @given(cases(node))
        def test_doubled(data):
            out = assert_contract(node, data=data)
            assert out.num_rows == data["orders"].num_rows

        test_doubled()
        ```
    """
    try:
        from hypothesis import strategies as st
    except ImportError as e:
        raise ImportError("cases() needs Hypothesis: pip install 'sverify[testing]'") from e
    node = _node(node)
    leaves = node._leaves()
    schemas = {leaf.name: plain_schema(leaf.schema.to_pyarrow()) for leaf in leaves}
    requirements = _requirements(node, leaves)
    unbound = {t: ibis.table(ibis_schema(s), name=t) for t, s in schemas.items()}
    row_plans = {
        t: [
            json.loads(plan_json_over({}, condition_query(unbound[t], c)))
            for c in cs
            if not isinstance(c, TableCondition)
        ]
        for t, cs in requirements.items()
    }
    # The table conditions met row by row: a row is kept when the rows kept
    # before it and it break none (foreign keys are repaired below).
    whole = {
        t: [c for c in cs if isinstance(c, TableCondition) and not isinstance(c, References)]
        for t, cs in requirements.items()
    }
    for t, cs in whole.items():
        for c in cs:
            if type(c)._violating is TableCondition._violating:
                raise TypeError(f"cases() cannot meet {label(c)} on {t}")
    foreign: list[tuple[str, list[int], str, list[int]]] = [
        (t, *c._plan_entry(t, lambda n: schemas[n].names))
        for t, cs in requirements.items()
        for c in cs
        if isinstance(c, References)
    ]

    def parts(r: tuple, cols: list[int]) -> tuple | None:
        """The parts of a row's foreign key; None when one is NULL (exempt)."""
        p = tuple(r[i] for i in cols)
        return None if any(v is None for v in p) else p

    literals = counterexample._plan_literals(
        [json.loads(node.internal_plan), *(p for ps in row_plans.values() for p in ps)]
    )
    tables = {}
    for name, leaf in zip(schemas, leaves, strict=True):
        cols = []
        for col, dtype in leaf.schema.items():
            dom = counterexample.domain(dtype, literals)
            if dom is None:
                raise TypeError(f"cases() cannot generate values of {name}.{col} ({dtype})")
            cols.append(_values(dtype, dom))
        tables[name] = st.lists(st.tuples(*cols), max_size=max_rows)

    def repair(t: str, rows: list[tuple]) -> list[tuple]:
        """`rows` without those that break a row condition, and then each
        row that breaks a table condition beside the rows kept before it (a
        repeated key, an overlapping range, a row past `max_rows`)."""
        for plan in row_plans[t]:
            if rows:
                held = counterexample.evaluate(plan, {t: rows})
                rows = [r for r, (v,) in zip(rows, held, strict=True) if v is True]
        names = schemas[t].names
        kept: list[dict] = []
        for r in rows:
            row = dict(zip(names, r, strict=True))
            if not any(c._violating([*kept, row], value_key, lambda _: []) for c in whole[t]):
                kept.append(row)
        return [tuple(r.values()) for r in kept]

    @st.composite
    def admissible(draw: st.DrawFn) -> dict[str, pa.Table]:
        raw = {t: draw(rows) for t, rows in tables.items()}
        drawn = {t: repair(t, rows) for t, rows in raw.items()}
        # A foreign key that matches nothing takes all its parts from one
        # referenced row, before the row conditions drop what breaks them, so
        # a row whose key broke a condition can still be kept; then the table
        # is repaired again, and what still matches nothing is dropped.
        for t, cols, other, other_cols in foreign:
            present = [tuple(r[i] for i in other_cols) for r in drawn[other]]
            known = {value_key(p) for p in present}
            fixed = []
            for r in raw[t]:
                p = parts(r, cols)
                if p is not None and value_key(p) not in known and present:
                    row = list(r)
                    for i, v in zip(cols, draw(st.sampled_from(present)), strict=True):
                        row[i] = v
                    r = tuple(row)
                fixed.append(r)
            raw[t] = fixed
            drawn[t] = repair(t, fixed)
        changed = True
        while changed:
            changed = False
            for t, cols, other, other_cols in foreign:
                known = {value_key(tuple(r[i] for i in other_cols)) for r in drawn[other]}
                kept = [
                    r for r in drawn[t] if (p := parts(r, cols)) is None or value_key(p) in known
                ]
                changed |= len(kept) < len(drawn[t])
                drawn[t] = kept
        return {
            t: pa.Table.from_pylist(
                [dict(zip(schemas[t].names, r, strict=True)) for r in rows], schema=schemas[t]
            )
            for t, rows in drawn.items()
        }

    return admissible()
