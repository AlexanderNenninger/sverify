"""What the node, pipeline and table-format tests share: the orders schema
and its tables, the transforms most of them chain, and small readers of
nodes and reports.

Transforms that share a name across test files but not a contract stay in
their files; the two `paid`s here differ in what they drop and promise, and
say so in their names."""

import json
from collections.abc import Callable
from typing import Any

import ibis
import pyarrow as pa
from deltalake import DeltaTable, write_deltalake
from hypothesis import strategies as st
from ibis import _

import sverify as sv
from sverify.engines import run
from sverify.incremental import row_key
from sverify.io import Changes, DeltaSource
from sverify_dev.examples import create_tables, orders

#: Orders with a non-NULL key and a nullable amount.
ORDERS = pa.schema(
    [
        pa.field("id", pa.int64(), nullable=False),
        pa.field("customer", pa.string()),
        pa.field("amount", pa.int64()),
    ]
)


def arrow_table(schema: pa.Schema, rows: list[tuple]) -> pa.Table:
    """`rows` (tuples in `schema`'s order) as an Arrow table."""
    return pa.Table.from_pylist(
        [dict(zip(schema.names, r, strict=True)) for r in rows], schema=schema
    )


def orders_table(rows: list[tuple]) -> pa.Table:
    return arrow_table(ORDERS, rows)


def make_orders(path, rows, *, cdf=True, constraints=None) -> DeltaSource:
    """A Delta table of `rows` at version 1 (the create is version 0), with
    its Change Data Feed unless `cdf` is False."""
    DeltaTable.create(
        path, ORDERS, configuration={"delta.enableChangeDataFeed": "true"} if cdf else None
    )
    if constraints:
        DeltaTable(path).alter.add_constraint(constraints)
    write_deltalake(path, orders_table(rows), mode="append")
    return DeltaSource(str(path))


def connect_with(orders=(), customers=()):
    """A connection holding `sverify_dev.examples`' orders and customers."""
    con = sv.connect()
    create_tables(con, orders, customers)
    return con


def bound_orders(rows):
    """`sverify_dev.examples`' unbound `orders`, bound to `rows`."""
    con = sv.connect()
    con.create("orders", orders.schema(), rows)
    return con.table("orders")


# -- transforms -----------------------------------------------------------------


#: Keyed orders without a NULL amount.
@sv.transform(
    requires={"orders": [_.amount >= 0, _.amount < 1_000_000_000, _.id.notnull(), sv.unique("id")]},
    ensures=[_.amount >= 0, _.amount < 1_000_000_000, _.amount.notnull(), sv.unique("id")],
)
def paid(orders):
    return orders.filter(orders.amount.notnull())


def _paid_nonzero():
    @sv.transform(
        requires={"orders": [_.amount >= 0, _.amount < 1_000_000_000]},
        ensures=[_.amount > 0, _.amount < 1_000_000_000],
    )
    def paid(orders):
        return orders.filter(orders.amount > 0)

    return paid


#: Orders without a zero amount, keyed or not (`amount` is NOT NULL in the
#: schemas its tests use). Its nodes are named "paid" too, like `paid`'s:
#: a node is named after its transform's function.
paid_nonzero = _paid_nonzero()


@sv.transform(
    requires={"t": [_.amount >= 0, _.amount < 1_000_000_000, _.amount.notnull(), sv.unique("id")]},
    ensures=[_.doubled >= 0, _.doubled.notnull(), sv.unique("id")],
)
def doubled(t):
    return t.select(t.id, t.customer, doubled=t.amount * 2)


# -- reading nodes and reports ------------------------------------------------------


def _nulls_last(row: tuple) -> tuple:
    return tuple((v is None, v) for v in row)


def rows(node) -> list[tuple]:
    """A refreshed node's rows, sorted (NULLs last)."""
    return sorted((tuple(r.values()) for r in node.to_arrow().to_pylist()), key=_nulls_last)


def recomputed(node, *sources) -> list[tuple]:
    """`node`'s plan run from scratch on the current tables of `sources`
    (static or versioned): what its maintained state must equal."""
    con = sv.connect()
    for src in sources:
        con.put(src.name, src.snapshot().table)
    return sorted(
        (tuple(r.values()) for r in run(con, node.internal_plan).to_pylist()), key=_nulls_last
    )


def discharged(found) -> dict[tuple[str, str], str]:
    """How each precondition was established, by (table, condition)."""
    return {(p.table, p.condition): p.source for p in found}


def spy_on(monkeypatch, target: str, record: Callable[..., Any]) -> list[Any]:
    """Patch the function at `target` (a dotted path) to append
    `record(*args)` to the returned list before each call."""
    module, name = target.rsplit(".", 1)
    real = getattr(__import__(module, fromlist=[name]), name)
    seen: list[Any] = []

    def spy(*args, **kwargs):
        seen.append(record(*args, **kwargs))
        return real(*args, **kwargs)

    monkeypatch.setattr(target, spy)
    return seen


def batch(node, **refresh):
    """Refresh `node` (with `refresh`'s arguments) and return its own stage's
    batch report: the source versions it went from and to, the changes and
    the preconditions checked on them."""
    report = node.refresh(**refresh)[node.name].report
    assert report is not None, f"{node.name}: the refresh computed it in full"
    return report


def integer_powers(plan: dict) -> dict:
    """`plan` with each `power` of integers (the lift's `power(CAST(a AS
    DOUBLE), 2.0)`) as the model's integer `power(a, 2)`, which raises on
    overflow and on a negative exponent. DuckDB's SQL computes `power` in
    doubles; no producer writes the integer one any more."""
    names = {e["extensionFunction"]["functionAnchor"]: e["extensionFunction"]["name"]
             for e in plan["extensions"]}  # fmt: skip

    def integer(arg: dict) -> dict | None:
        value = arg["value"]
        if "cast" in value and "fp64" in value["cast"]["type"]:
            return {"value": value["cast"]["input"]}
        lit = value.get("literal", {})
        if isinstance(lit.get("fp64"), float | int) and float(lit["fp64"]).is_integer():
            return {"value": {"literal": {"i64": str(int(lit["fp64"]))}}}
        return None

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            f = node.get("scalarFunction")
            if f is not None and names.get(f["functionReference"]) == "power":
                args = [integer(a) for a in f["arguments"]]
                if all(a is not None for a in args):
                    f["arguments"] = args
                    f["outputType"] = {"i64": {"nullability": "NULLABILITY_NULLABLE"}}
                    f.pop("options", None)
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(plan)
    return plan


# -- random batches -----------------------------------------------------------


def canon(rows):
    """Rows as the reference compares them (`row_key`): one zero, one NaN."""
    return sorted(repr(row_key(r)) for r in rows)


def multiset_of(current, rows):
    """`rows`, each at most as often as `current` holds it, by the reference's equality."""
    held = canon(current)
    out = []
    for r in rows:
        key = repr(row_key(r))
        if key in held:
            held.remove(key)
            out.append(r)
    return out


def other_member(row):
    """The row with each zero and NaN replaced by the other member of its class."""
    return tuple(-x if isinstance(x, float) and (x == 0 or x != x) else x for x in row)


@st.composite
def random_batch(draw, con, t, row):
    """Random inserts plus deletes of rows that currently exist (duplicates included, and each
    zero and NaN of a double key named by the other member of its class at random)."""
    current = con.rows(t)
    deletes = draw(st.lists(st.sampled_from(current), max_size=3)) if current else []
    deletes = [other_member(r) if draw(st.booleans()) else r for r in multiset_of(current, deletes)]
    return Changes(inserts=draw(st.lists(row, max_size=3)), deletes=deletes)


def values_under(node: Any, key: str) -> list[Any]:
    """The values under `key` anywhere in a JSON document, the outer before the inner."""
    if isinstance(node, list):
        return [x for n in node for x in values_under(n, key)]
    if not isinstance(node, dict):
        return []
    found = [node[key]] if key in node else []
    return found + [x for n in node.values() for x in values_under(n, key)]


def match_counts(plan: str) -> str:
    """The plan of `t.select("i", o=t.s.re_search(p))` whose `o` is the number of entries the
    match has (`array_length(regexp_match(s, p))`, `UnFn.regexMatch`), which the producers only
    write inside a test of whether there is a match."""
    doc = json.loads(plan)
    names = {f.get("functionAnchor", 0): f["name"] for f in values_under(doc, "extensionFunction")}
    count = next(
        f
        for f in values_under(doc, "scalarFunction")
        if names[f.get("functionReference", 0)] == "array_length"
    )
    (project,) = values_under(doc, "project")
    project["expressions"][-1] = {"scalarFunction": count}
    return json.dumps(doc)


#: One step past the reference's timestamps and dates, in microseconds and days since 1970.
PAST_TS, PAST_DAYS = [-62135596800000001, 253402300800000000], [-719163, 2932897]
_HOUR, _DAY, _MONTH = ibis.interval(hours=1), ibis.interval(days=1), ibis.interval(months=1)
#: The checks an engine's writer holds beside a call (ruling 576, amendment C): the function, its
#: column's types, and values the reference raises at, each on its own. `INT + INT` is SQL,
#: since Ibis types it as a BIGINT.
CHECKS: dict[str, tuple[Callable[[Any], Any] | str, str, pa.DataType, list[Any]]] = {
    "date_part": (lambda x: x.year(), "timestamp", pa.timestamp("us"), PAST_TS),
    "date_trunc": (lambda x: x.truncate("M"), "timestamp", pa.timestamp("us"), PAST_TS),
    "strftime": (lambda x: x.strftime("%Y"), "timestamp", pa.timestamp("us"), PAST_TS),
    "time_of_day": (lambda x: x.time().hour(), "timestamp", pa.timestamp("us"), PAST_TS),
    "add_months": (lambda x: x + _MONTH, "timestamp", pa.timestamp("us"), [253402300799999999]),
    "day_part": (lambda x: x.year(), "date", pa.date32(), PAST_DAYS),
    "day_trunc": (lambda x: x.truncate("M"), "date", pa.date32(), PAST_DAYS),
    "date_time": (lambda x: x.cast("timestamp"), "date", pa.date32(), PAST_DAYS),
    "date_add": (lambda x: x + _DAY, "date", pa.date32(), [2932896]),
    "add_months of a date": (lambda x: x + _MONTH, "date", pa.date32(), [2932896]),
    "as_time": (lambda x: x.as_timestamp("us"), "int64", pa.int64(), PAST_TS),
    "narrow": (lambda x: x.cast("int32"), "int64", pa.int64(), [2**31, -(2**31) - 1]),
    "wrap": ("SELECT i, x + x AS o FROM r", "int32", pa.int32(), [2**30, -(2**30) - 1]),
    "ts_sum": (lambda x: x + _HOUR, "timestamp", pa.timestamp("us"), [2**63 - 10**9]),
    "ts_sum, minus": (lambda x: x - _HOUR, "timestamp", pa.timestamp("us"), [10**9 - 2**63]),
    "reverse": (lambda x: x.reverse(), "string", pa.string(), ["é"]),
    "ascii": (lambda x: x.ascii_str(), "string", pa.string(), ["é"]),
    "levenshtein": (lambda x: x.levenshtein("a"), "string", pa.string(), ["é"]),
    "ilike": (lambda x: x.ilike("a%"), "string", pa.string(), ["é"]),
    "a class in a pattern": (lambda x: x.re_replace(r"\w", "-"), "string", pa.string(), ["é"]),
    "upper": (lambda x: x.upper(), "string", pa.string(), ["ß"]),
    "lower": (lambda x: x.lower(), "string", pa.string(), ["İ"]),
}


def check_plan(name: str) -> tuple[str, pa.DataType, list[Any]]:
    """The plan of a case of `CHECKS` over `r(i, x)`, the type of `x` and its values."""
    from sverify.engine import connect, put_table, substrait_json
    from sverify.ibis_substrait import to_substrait_json

    build, ibis_type, arrow, values = CHECKS[name]
    if isinstance(build, str):
        con = connect()
        put_table(con, "r", pa.table({"i": pa.array([], pa.int64()), "x": pa.array([], arrow)}))
        return substrait_json(con, build, "portable"), arrow, values
    r = ibis.table({"i": "int64", "x": ibis_type}, name="r")
    return to_substrait_json(r.select("i", o=build(r.x))), arrow, values


def assert_reference_raises(plan: str, value: Any) -> None:
    """`Rel.eval` gives the plan no rows over `r` with the one value: it raises, or Lean has no
    evaluator for the text, which its issue says too."""
    import subprocess

    from sverify._lean_eval import LeanRaised, inline_tables, lean_values

    try:
        rows = lean_values(json.dumps(inline_tables(json.loads(plan), {"r": [(0, value)]})))
    except LeanRaised:
        return
    except subprocess.CalledProcessError as e:
        assert "is not evaluated in Lean" in e.stderr, e.stderr
        return
    raise AssertionError(f"the reference gives {rows} for {value!r}")
