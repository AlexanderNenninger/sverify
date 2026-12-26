"""SQL generation: every golden fixture and every delta plan runs on DuckDB
(through `sverify.sql.to_sql`) with Lean's result (`Rel.eval`, doubles to the
six decimals Lean prints); the semantic traps between engines are pinned
down; and the generated SQL of a few fixtures is kept as snapshots.

Results compare as bags, except where FETCH or a window makes order part of
the meaning: there DuckDB must give Lean's rows in Lean's order.
"""

import copy
import datetime as dt
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path

import duckdb
import ibis
import pyarrow as pa
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import sverify as sv
from _pipelines import integer_powers
from _snowflake import SNOWFLAKE, needs_snowflake, snowflake_param
from sverify._lean_eval import EPOCH, allows_rows, inline_tables, lean_values, parse_rows
from sverify.engine import (
    connect,
    plan_json,
    put_table,
    run_checker,
    run_plan,
    substrait_json,
)
from sverify.engines.plan import written_plan
from sverify.errors import PostconditionError, PreconditionError
from sverify.ibis_substrait import to_substrait_json
from sverify.incremental import IncrementalView, arrow_rows, delta_plans, read_tables
from sverify.io import Changes
from sverify.sql import Unsupported, parse_plan, to_sql
from sverify.sql.core import arity, kinds, open_choices, order_matters
from sverify.sql.core._base import inputs
from sverify.testing import canonical, duckdb_rows
from sverify_dev import examples
from sverify_dev.examples import PIPELINES
from sverify_duckdb.dialect import DUCKDB, DuckDBDialect

pytestmark = pytest.mark.backend("duckdb")

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
SNAPSHOTS = Path(__file__).parent / "sql_snapshots"

#: Fixtures the checker accepts (the others are refused by `to_sql` too).
ACCEPTED = sorted(
    f.stem
    for f in FIXTURES.glob("*.json")
    if f.with_suffix(".expected").read_text().rstrip().endswith("[exit 0]")
)
REFUSED = sorted(f.stem for f in FIXTURES.glob("*.json") if f.stem not in ACCEPTED)


#: The Wheels workflow runs these tests against the installed wheel, with only
#: `python/tests` copied out: there the fixture-driven tests have nothing to read.
needs_fixtures = pytest.mark.skipif(
    not FIXTURES.is_dir(), reason="the repository's tests/fixtures is not here"
)


def fixture(name: str) -> dict:
    """A fixture's plan."""
    return json.loads((FIXTURES / f"{name}.json").read_text())


def golden(name: str) -> str:
    return (FIXTURES / f"{name}.expected").read_text()


def schemas(plan: dict) -> dict[str, dict]:
    """Named tables of a plan with their `baseSchema`s."""
    found: dict[str, dict] = {}

    def walk(node: object) -> None:
        if isinstance(node, dict):
            if "namedTable" in node:
                found[".".join(node["namedTable"]["names"])] = node["baseSchema"]
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(plan)
    return found


T0 = dt.datetime(2024, 5, 1, 7, 0)
NEG_NAN = math.copysign(math.nan, -1.0)
DOUBLES = [None, 0.0, -0.0, 0.5, 1.5, -9999.0, math.nan, NEG_NAN, math.inf, -math.inf]
ARROW = {
    "i64": pa.int64(),
    "string": pa.string(),
    "fp64": pa.float64(),
    "precisionTimestamp": pa.timestamp("us"),
    "date": pa.date32(),
    "bool": pa.bool_(),
}


def values_of(ty: str) -> st.SearchStrategy:
    return {
        "i64": st.one_of(st.none(), st.integers(-3, 3)),
        "string": st.sampled_from(["ada", "bob", "", None]),
        "fp64": st.sampled_from(DOUBLES),
        "precisionTimestamp": st.sampled_from(
            [None] + [T0 + dt.timedelta(minutes=k) for k in range(4)]
        ),
        "date": st.sampled_from(
            [None] + [dt.date(2023, 12, 31) + dt.timedelta(days=k) for k in range(4)]
        ),
        "bool": st.sampled_from([True, False, None]),
    }[ty]


def type_names(schema: dict) -> list[str]:
    return [next(iter(t)) for t in schema["struct"]["types"]]


@st.composite
def table_for(draw, schema: dict, weight: bool = False) -> pa.Table:
    """Random rows for a `baseSchema`. Timestamps are distinct within a table
    (all window sorts in the fixtures are on them), so no two rows tie."""
    types = type_names(schema)
    rows = draw(
        st.lists(
            st.tuples(*(values_of(t) for t in types)),
            max_size=6,
            unique_by=tuple(
                (lambda r, i=i: r[i]) for i, t in enumerate(types) if t == "precisionTimestamp"
            )
            or None,
        )
    )
    names = list(schema["names"])
    fields = [pa.field(n, ARROW[t]) for n, t in zip(names, types, strict=True)]
    if weight:
        # A change table: the base columns and a weight (`__weight` is part of
        # the delta plan's schema already).
        rows = [(*r[:-1], draw(st.sampled_from([1, -1]))) for r in rows]
    return pa.Table.from_pylist(
        [dict(zip(names, r, strict=True)) for r in rows], schema=pa.schema(fields)
    )


def written(plan_json: str) -> str:
    """The plan as `substrait-check --write` writes it back out."""
    code, out, err = run_checker(("--write",), plan_json)
    assert code == 0, err
    return out


def test_arity_is_the_length_of_the_kinds():
    """`arity` counts a relation's columns without deriving expression kinds:
    it gives `len(kinds(r))` at every relation of every accepted fixture, of
    the example pipelines and of the delta plans the suite maintains."""
    plans = [json.dumps(fixture(n)) for n in ACCEPTED]
    con = connect()
    examples.create_tables(con)
    plans += [to_substrait_json(expr) for expr in PIPELINES.values()]
    plans += [d for p in list(plans) for d in delta_plans(p)]
    seen = 0
    for plan in plans:
        try:
            todo = [parse_plan(json.loads(plan)).root]
        except Unsupported:  # a plan the writer refuses has no kinds to compare
            continue
        while todo:
            r = todo.pop()
            assert arity(r) == len(kinds(r)), type(r).__name__
            todo += inputs(r)
            seen += 1
    assert seen > 100


def from_lean(plan: dict, rows: list[tuple]) -> list[tuple]:
    """Lean's integers as the values they stand for (timestamps, dates)."""
    ks = kinds(parse_plan(plan).root)
    us = dt.timedelta(microseconds=1)

    def value(v: object, k: object) -> object:
        if v is None or not isinstance(v, int):
            return v
        if k == "time":
            return EPOCH + v * us
        if k == "date":
            return EPOCH.date() + dt.timedelta(days=v)
        return v

    return [tuple(value(v, k) for v, k in zip(r, ks, strict=True)) for r in rows]


def lean_on(plan: dict, tables: dict[str, pa.Table]) -> list[tuple]:
    rows = {name: arrow_rows(t) for name, t in tables.items()}
    inlined = inline_tables(copy.deepcopy(plan), rows)
    return from_lean(plan, lean_values(json.dumps(inlined)))


def near(x: object, y: object) -> bool:
    """Equal, doubles to the six decimals Lean prints, with the model's one
    zero and one NaN."""
    if isinstance(x, float) and isinstance(y, float):
        return (x != x and y != y) or math.isclose(x, y, rel_tol=1e-6, abs_tol=1e-6)
    return x == y


def agree(plan: dict, duck: list[tuple], lean: list[tuple]) -> None:
    """DuckDB gives Lean's rows (`near`): in Lean's order where order
    matters, else as bags."""
    if order_matters(parse_plan(plan).root):
        assert len(duck) == len(lean), (duck, lean)
        for d, e in zip(duck, lean, strict=True):
            assert len(d) == len(e) and all(map(near, d, e)), (duck, lean)
    else:
        assert allows_rows(duck, [[("v", v) for v in r] for r in lean], near), (duck, lean)


def lean_and_duckdb(plan: dict, tables: dict[str, pa.Table]) -> tuple[list[tuple], list[tuple]]:
    """DuckDB's and Lean's rows of the plan."""
    return duckdb_rows(json.dumps(plan), tables), lean_on(plan, tables)


# --------------------------------------------------------------------------
# Golden fixtures


@needs_fixtures
def test_fixture_lists_are_complete():
    assert {"filter_project", "virtual_left_join", "union_fetch", "df_window"} <= set(ACCEPTED)
    assert set(REFUSED) == {"bad_field_ref"}


@pytest.mark.parametrize("name", REFUSED)
def test_refused_fixtures_are_refused(name):
    with pytest.raises(Unsupported):
        to_sql(fixture(name), DUCKDB)


@pytest.mark.parametrize("name", [n for n in ACCEPTED if not schemas(fixture(n))])
def test_virtual_fixtures_match_the_golden_rows(name):
    plan = fixture(name)
    agree(plan, duckdb_rows(json.dumps(plan)), parse_rows(golden(name)))


#: Accepted fixtures the SQL writer doesn't read: a window function nested in a
#: projection's expression (its snapshot pins the refusal).
#: `test_lean_written_fixtures_give_the_same_sql_results` runs them through the
#: plan `substrait-check --write` makes.
UNREAD = {"option_overflow_saturate"}


@pytest.mark.parametrize("name", [n for n in ACCEPTED if schemas(fixture(n)) and n not in UNREAD])
@settings(max_examples=30, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(data=st.data())
def test_fixtures_agree_on_random_tables(name, data):
    plan = fixture(name)
    tables = {t: data.draw(table_for(s)) for t, s in schemas(plan).items()}
    agree(plan, *lean_and_duckdb(plan, tables))


@pytest.mark.parametrize("name", ACCEPTED)
def test_lean_written_fixtures_give_the_same_sql_results(name):
    """The plan `substrait-check --write` makes of a fixture means the same."""
    plan = fixture(name)
    tables = {
        t: pa.Table.from_pylist(
            [],
            schema=pa.schema(
                [pa.field(n, ARROW[ty]) for n, ty in zip(s["names"], type_names(s), strict=True)]
            ),
        )
        for t, s in schemas(plan).items()
    }
    assert duckdb_rows(written(json.dumps(plan)), tables) == duckdb_rows(json.dumps(plan), tables)


# --------------------------------------------------------------------------
# Delta plans


def incremental_plans() -> dict[str, str]:
    """Every plan the suite maintains incrementally: the incremental fixtures
    and the example pipelines."""
    plans = {n: json.dumps(fixture(n)) for n in ACCEPTED if "incremental: yes" in golden(n)}
    con = connect()
    examples.create_tables(con)
    for name, expr in PIPELINES.items():
        plans[f"pipeline_{name}"] = to_substrait_json(expr)
    return plans


INCREMENTAL = incremental_plans()


@pytest.mark.parametrize("name", sorted(INCREMENTAL))
@settings(max_examples=20, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(data=st.data())
def test_delta_plans_agree(name, data):
    plan_json = INCREMENTAL[name]
    deltas = delta_plans(plan_json)
    assert deltas
    base = schemas(json.loads(plan_json))
    tables = {t: data.draw(table_for(s)) for t, s in base.items()}
    for d in deltas:
        for t, s in schemas(json.loads(d)).items():
            if t.endswith("$delta") and t not in tables:
                tables[t] = data.draw(table_for(s, weight=True))
    for d in deltas:
        plan = json.loads(d)
        needed = {t: tables[t] for t in read_tables(plan)}
        agree(plan, *lean_and_duckdb(plan, needed))


# --------------------------------------------------------------------------
# Semantic traps


def plan_of(sql: str, tables: dict[str, pa.Table], semantics: str = "duckdb") -> str:
    """The lifted plan of `sql`, with `power` of integers the model's integer
    power (`integer_powers`), which these tests are about."""
    con = connect()
    for name, t in tables.items():
        put_table(con, name, t)
    return json.dumps(integer_powers(json.loads(substrait_json(con, sql, semantics))))


def ints(**cols: list) -> pa.Table:
    return pa.table({k: pa.array(v, pa.int64()) for k, v in cols.items()})


def check_three_ways(
    sql: str, tables: dict[str, pa.Table], semantics: str = "duckdb"
) -> list[tuple]:
    """DuckDB and Lean agree on `sql`; returns DuckDB's rows."""
    plan_json = plan_of(sql, tables, semantics)
    plan = json.loads(plan_json)
    duck = duckdb_rows(plan_json, tables)
    agree(plan, duck, lean_on(plan, tables))
    return duck


def test_null_join_keys_never_match():
    a = ints(k=[1, None, 2], x=[10, 20, 30])
    b = ints(k=[None, 1, None], y=[100, 200, 300])
    tables = {"a": a, "b": b}
    inner = check_three_ways("SELECT a.x, b.y FROM a JOIN b ON a.k = b.k", tables)
    assert inner == [(10, 200)]
    left = check_three_ways("SELECT a.x, b.y FROM a LEFT JOIN b ON a.k = b.k", tables)
    assert canonical(left) == canonical([(10, 200), (20, None), (30, None)])
    sql = to_sql(json.loads(plan_of("SELECT a.x FROM a JOIN b ON a.k = b.k", tables)), DUCKDB)
    assert "IS NOT DISTINCT FROM" not in sql


def test_three_valued_logic():
    vals = [True, False, None]
    r = pa.table(
        {
            "a": pa.array([a for a in vals for _ in vals], pa.bool_()),
            "b": pa.array([b for _ in vals for b in vals], pa.bool_()),
        }
    )
    rows = check_three_ways("SELECT a, b, a AND b AS x, a OR b AS y, NOT a AS z FROM r", {"r": r})
    for a, b, x, y, z in rows:
        assert x == (False if False in (a, b) else None if None in (a, b) else True)
        assert y == (True if True in (a, b) else None if None in (a, b) else False)
        assert z == (None if a is None else not a)
    # A filter keeps only TRUE rows, not NULL ones.
    kept = check_three_ways("SELECT a, b FROM r WHERE a OR b", {"r": r})
    assert all(True in row for row in kept) and len(kept) == 5


@pytest.mark.parametrize(
    "order",
    [
        "t ASC NULLS FIRST",
        "t ASC NULLS LAST",
        "t DESC NULLS FIRST",
        "t DESC NULLS LAST",
        "t",
        "t DESC",
    ],
)
def test_null_ordering_in_windows(order):
    r = ints(s=[1, 1, 1, 2, 2], t=[3, None, 1, None, 5])
    w = f"OVER (PARTITION BY s ORDER BY {order})"
    sql = f"SELECT s, t, ROW_NUMBER() {w} AS n, LAG(t) {w} AS p FROM r"
    check_three_ways(sql, {"r": r})
    text = to_sql(json.loads(plan_of(sql, {"r": r})), DUCKDB)
    # Every sort key says where NULLs go.
    assert not re.search(r"\b(ASC|DESC)\b(?! NULLS (FIRST|LAST))", text)


def test_sum_of_both_infinities_is_nan_under_the_duckdb_lens():
    """`SUM` of +inf and -inf: NaN in DuckDB and in the lifted plan, so under
    `semantics="duckdb"` the written plan gives NaN and the report lists no
    domain issue; the reference lists it (#341, ruling 234)."""
    inf, nan = float("inf"), float("nan")
    con = sv.connect()
    con.put("floats", pa.table({"f": [inf, inf, -inf, nan, nan, -inf]}))
    query = "SELECT sum(f) AS s FROM floats"
    lens = sv.verify(query, tables={"floats": con.table("floats")}, semantics="duckdb")
    assert "domain error" not in lens.details()
    assert [math.isnan(r["s"]) for r in lens.run(con).to_pylist()] == [True]
    ref = sv.verify(query, tables={"floats": con.table("floats")}, semantics="portable")
    assert "may fail: domain error: sum(f)" in ref.details()


def test_integer_division_truncates():
    """DuckDB's `//` on integers truncates, as Substrait's integer `divide`
    does, and so does every engine running the plan."""
    # (Lean prints -2^63 as a double code, so the extremes stop one short.)
    r = ints(a=[7, -7, 7, -7, 0, 2**63 - 1, -(2**63) + 1], b=[2, 2, -2, -2, 5, -1, 2])
    rows = check_three_ways("SELECT a, b, a // b AS q, a % b AS m FROM r", {"r": r})
    assert [(q, m) for _, _, q, m in rows[:4]] == [(3, 1), (-3, -1), (-3, 1), (3, -1)]


@pytest.mark.parametrize(
    ("sql", "a", "b"),
    [
        ("SELECT a // b AS q FROM r", 7, 0),
        ("SELECT a % b AS q FROM r", 7, 0),
        ("SELECT a // b AS q FROM r", -(2**63), -1),
        ("SELECT power(a, 3) AS q FROM r", 2**22, 0),
        ("SELECT power(a, -1) AS q FROM r", 2, 0),
        ("SELECT CAST(floor(f) AS BIGINT) AS q FROM r", None, None),
    ],
)
def test_runtime_errors_raise(sql, a, b):
    """Where the reference raises, Lean's value is NULL (and `Safety.lean`
    reports the plan); the SQL fails too instead of answering."""
    r = pa.table({"a": pa.array([a], pa.int64()), "b": pa.array([b], pa.int64()), "f": [math.nan]})
    plan_json = plan_of(sql, {"r": r}, "portable")
    with pytest.raises(duckdb.Error):
        duckdb_rows(plan_json, {"r": r})


@pytest.mark.parametrize("width", [pa.int64(), pa.int32(), pa.int16()], ids=str)
def test_remainder_by_minus_one_is_zero(width):
    """`MIN % -1` is 0 in the reference; DuckDB's `%` raises there, so it is
    written out. Under DuckDB's semantics the plan raises as DuckDB does, at
    each width's own MIN (#2058)."""
    low = -(2 ** (width.bit_width - 1))
    r = pa.table({"a": pa.array([low, 5, None], width), "b": pa.array([-1, -1, -1], width)})
    sql = "SELECT a % b AS m FROM r"
    assert check_three_ways(sql, {"r": r}, "portable") == [(0,), (0,), (None,)]
    with pytest.raises(duckdb.Error, match="MIN % -1"):
        duckdb_rows(plan_of(sql, {"r": r}), {"r": r})
    # Without the MIN row the lens runs and agrees with Lean.
    rest = r.slice(1)
    assert check_three_ways(sql, {"r": rest}) == [(0,), (None,)]


@pytest.mark.parametrize(
    ("alias", "name"),
    [
        ("len(s)", "length(s)"),
        ("substr(s, 2, 3)", "substring(s, 2, 3)"),
        ("substr(s, -2)", "substring(s, -2)"),
        ("main.lower(s)", "lower(s)"),
        ("main.len(s)", "length(s)"),
        ("system.main.length(s)", "length(s)"),
        ("if(length(s) > 2, s, 'short')", "CASE WHEN length(s) > 2 THEN s ELSE 'short' END"),
        (
            "main.if(s IS NULL, 'none', upper(s))",
            "CASE WHEN s IS NULL THEN 'none' ELSE upper(s) END",
        ),
    ],
)
def test_an_alias_is_the_function_it_names(alias, name):
    """#328: `len`, `substr` and a call qualified by its built-in schema lift
    to the plan of the function they name, and DuckDB and Lean agree on it."""
    r = pa.table({"s": pa.array(["héllo", "", "ab", None], pa.string())})
    tables, sql = {"r": r}, f"SELECT {alias} AS u FROM r"
    assert plan_of(sql, tables) == plan_of(f"SELECT {name} AS u FROM r", tables)
    native = duckdb.connect()
    native.register("r", r)
    assert check_three_ways(sql, tables) == native.execute(sql).fetchall()


def test_arbitrary_is_the_value_of_a_group():
    """#328: `arbitrary(x)` lifts as `first(x)`; a group with one value is exact."""
    r = pa.table({"k": pa.array([1, 1, 2], pa.int64()), "v": pa.array([7, 7, 9], pa.int64())})
    sql = "SELECT k, arbitrary(v) AS a FROM r GROUP BY k ORDER BY k"
    assert check_three_ways(sql, {"r": r}) == [(1, 7), (2, 9)]


def test_a_lens_power_with_a_zero_exponent_is_strict():
    """D71: `power(x, 0)` is 1 for a value and NULL for a NULL `x`, as DuckDB
    gives it; the lift folds nothing under `semantics="duckdb"`."""
    r = pa.table({"x": pa.array([2.5, float("nan"), float("inf"), None], pa.float64())})
    rows = check_three_ways("SELECT power(x, 0) AS z, x ** 0.0 AS w FROM r", {"r": r})
    assert rows == [(1.0, 1.0)] * 3 + [(None, None)]


def test_integer_powers_are_exact():
    r = ints(a=[-3, 2, 0, 1, -1, None, 3037000499])
    rows = check_three_ways("SELECT power(a, 2) AS s FROM r", {"r": r})
    assert rows[-1][0] == 3037000499**2
    # `power` is strict (D71): a NULL base gives NULL for a zero exponent too.
    zero = check_three_ways("SELECT power(a, 0) AS z FROM r", {"r": r})
    assert zero == [(1,)] * 5 + [(None,)] + [(1,)]
    check_three_ways("SELECT power(a, 3) AS c FROM r", {"r": ints(a=[-3, 2, 0, 1, -1, None])})
    # Beyond 64, only -1, 0 and 1 have powers that fit.
    units = ints(a=[0, 1, -1, None])
    check_three_ways("SELECT power(a, 65) AS h, power(a, 66) AS e FROM r", {"r": units})


def test_integer_powers_with_an_exponent_column():
    r = ints(a=[2, -2, 3, 0, 1, -1, -1, 0, None, 5], b=[62, 61, 0, 0, 100, 101, 64, 7, 2, None])
    check_three_ways("SELECT a, b, power(a, b) AS p FROM r", {"r": r})
    for a, b in [(2, 63), (2, -1), (3, 100)]:
        bad = ints(a=[a], b=[b])
        with pytest.raises(duckdb.Error):
            duckdb_rows(plan_of("SELECT power(a, b) AS p FROM r", {"r": bad}), {"r": bad})


ROUNDING = [0.0, -0.0, 0.5, -0.5, 1.5, -1.5, 2.5, -2.5, -0.4, 2.7, -2.7, 1e15 + 0.5]
ROUNDING += [math.nan, NEG_NAN, math.inf, -math.inf, 9.2e18, -9.2e18, 1.005, None]


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT f, floor(f) AS x, ceil(f) AS y, round(f) AS z FROM r",
        "SELECT f, power(f, 2) AS p FROM r",
        "SELECT f, CAST(floor(f) AS BIGINT) AS i FROM r WHERE f > -1e18 AND f < 1e18",
        "SELECT CAST(i AS VARCHAR) AS s FROM r",
    ],
)
def test_rounding_and_casts_match_lean(sql):
    """On halves, NaN, ±inf and the edges of 64 bits (the model has one zero
    and one NaN)."""
    r = pa.table(
        {
            "f": pa.array(ROUNDING, pa.float64()),
            "i": pa.array(
                [None if v is None else len(ROUNDING) - 2 * k for k, v in enumerate(ROUNDING)],
                pa.int64(),
            ),
        }
    )
    check_three_ways(sql, {"r": r}, "portable")


def test_round_to_digits_is_duckdbs():
    """`round(x, d)` is DuckDB's (#335): the written plan on DuckDB is DuckDB's own."""
    r = pa.table({"f": pa.array(ROUNDING, pa.float64())})
    sql = "SELECT f, round(f, 2) AS x, round(f, -1) AS y, round(f, -400) AS z FROM r"
    plan = plan_of(sql, {"r": r}, "portable")
    native = duckdb.connect()
    native.register("r", r)
    # DuckDB's own result keeps -0.0, which `canonical` reads as 0.0.
    own = native.execute(sql).fetchall()
    assert canonical(duckdb_rows(plan, {"r": r})) == canonical(own)


def test_double_division_by_zero_raises_under_ieee_too():
    """`on_division_by_zero` ERROR (the reference's, #204) raises, and so does a
    plan asking for IEEE (DuckDB's `/`, D39): its `±inf` by a zero would tell the
    two zeros apart (D76). By a nonzero divisor the two agree."""
    r = ints(a=[7, -7, 0, 1], b=[2, 0, 0, 3])
    sql = "SELECT CAST(a AS DOUBLE) / CAST(b AS DOUBLE) AS q FROM r"
    plan_json = plan_of(sql, {"r": r}, "portable")
    with pytest.raises(duckdb.Error, match="division by zero"):
        duckdb_rows(plan_json, {"r": r})
    plan = json.loads(plan_json)
    for f in _walk(plan):
        if "scalarFunction" in f:
            f["scalarFunction"]["options"] = [
                {"name": "on_division_by_zero", "preference": ["IEEE"]}
            ]
    with pytest.raises(duckdb.Error, match="division by zero"):
        duckdb_rows(json.dumps(plan), {"r": r})
    finite = ints(a=[7, -7, 1], b=[2, 4, 3])
    duck, lean = lean_and_duckdb(plan, {"r": finite})
    agree(plan, duck, lean)
    assert [repr(q) for (q,) in duck] == ["3.5", "-1.75", repr(1 / 3)]
    assert "CAST(" in to_sql(json.loads(plan_json), DUCKDB)


def _walk(node):
    """Every dict in a JSON value."""
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


@pytest.mark.parametrize(
    ("sql", "rows"),
    [
        ("SELECT a + b AS x FROM r", ([2**63 - 1], [1])),
        ("SELECT a - b AS x FROM r", ([-(2**63)], [1])),
        ("SELECT a * b AS x FROM r", ([2**62], [2])),
        ("SELECT -a AS x FROM r", ([-(2**63)], [0])),
    ],
)
def test_integer_overflow_raises(sql, rows):
    """Lean's integers are unbounded, so a wrapped result would be wrong.
    DuckDB's SQL raises instead."""
    r = ints(a=rows[0], b=rows[1])
    plan_json = plan_of(sql, {"r": r})
    with pytest.raises((duckdb.OutOfRangeException, duckdb.ConversionException)):
        duckdb_rows(plan_json, {"r": r})


def test_narrow_integers_are_widened_before_arithmetic():
    """An `INTEGER` column sums past 2^31 like Lean's integers do."""
    r = pa.table({"a": pa.array([2**31 - 1], pa.int32())})
    plan_json = plan_of("SELECT CAST(a AS BIGINT) + 1 AS x FROM r", {"r": r})
    assert duckdb_rows(plan_json, {"r": r}) == [(2**31,)]


def doubles_table() -> pa.Table:
    pairs = [(v, w) for v in DOUBLES for w in DOUBLES]
    return pa.table(
        {
            "v": pa.array([v for v, _ in pairs], pa.float64()),
            "w": pa.array([w for _, w in pairs], pa.float64()),
        }
    )


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT v, w, v = w AS eq, v < w AS lt, v <= w AS le, v <> w AS ne FROM f",
        "SELECT v, w FROM f WHERE v > w",
        "SELECT v FROM f WHERE v > 0",
        "SELECT v, isnan(v) AS n, -v AS m, ABS(v) AS a FROM f",
        "SELECT v, w, GREATEST(v, w) AS g, LEAST(v, w) AS l FROM f",
        "SELECT v, w FROM f WHERE v IN (0.0, 1.5, w)",
    ],
)
def test_doubles_compare_by_the_total_order(sql):
    """-NaN < -inf < … < -0.0 < +0.0 < … < inf < NaN, NaN = NaN: DuckDB's own
    `=` says -0.0 = +0.0, so the SQL must not use it unguarded."""
    check_three_ways(sql, {"f": doubles_table()})


def test_double_window_order_and_partitions():
    values = [v for v in DOUBLES if v is not None] + [None]
    f = pa.table({"v": pa.array(values, pa.float64()), "w": pa.array(values[::-1], pa.float64())})
    for sql in [
        "SELECT v, ROW_NUMBER() OVER (ORDER BY v ASC NULLS FIRST) AS n FROM f",
        "SELECT v, ROW_NUMBER() OVER (ORDER BY v DESC NULLS LAST) AS n FROM f",
        "SELECT v, w, LAG(w) OVER (ORDER BY v DESC NULLS FIRST) AS n FROM f",
    ]:
        check_three_ways(sql, {"f": f})


def test_zeros_and_nans_partition_together():
    """One zero and one NaN: -0.0 and 0.0 share a partition, as do both NaNs."""
    f = pa.table(
        {
            "v": pa.array([0.0, -0.0, 0.0, NEG_NAN, math.nan], pa.float64()),
            "t": pa.array([1, 2, 3, 4, 5], pa.int64()),
        }
    )
    sql = "SELECT v, t, ROW_NUMBER() OVER (PARTITION BY v ORDER BY t) AS n FROM f"
    duck = check_three_ways(sql, {"f": f})
    assert sorted((t, n) for _, t, n in duck) == [(1, 1), (2, 2), (3, 3), (4, 1), (5, 2)]
    assert sorted(repr(v + 0.0) for v, _, _ in duck) == ["0.0"] * 3 + ["nan"] * 2


def test_fetch_takes_lean_rows_after_a_union_and_join():
    a = ints(x=[3, 1, 2])
    b = ints(y=[20, 10])
    ta = ibis.table({"x": "int64"}, name="a")
    tb = ibis.table({"y": "int64"}, name="b")
    both = ta.select("x").union(ta.select(x=ta.x + 10))
    plan_json = to_substrait_json(both.cross_join(tb).limit(4, offset=1))
    plan = json.loads(plan_json)
    lean = lean_on(plan, {"a": a, "b": b})
    assert duckdb_rows(plan_json, {"a": a, "b": b}) == lean
    assert len(lean) == 4


@dataclass(frozen=True)
class NoScanOrder(DuckDBDialect):
    """DuckDB without `rowid`, like an engine with no stable scan order."""

    def row_ordinal(self) -> str:
        raise Unsupported("no scan order")


def test_tie_free_windows_need_no_scan_order():
    r = ints(s=[1, 1, 2, None], t=[3, 1, 2, 4], v=[10, 20, 30, 40])
    sql = "SELECT s, t, LAG(v) OVER (PARTITION BY s ORDER BY t DESC NULLS LAST) AS p FROM r"
    plan = json.loads(plan_of(sql, {"r": r}))
    with pytest.raises(Unsupported, match="no scan order"):
        to_sql(plan, NoScanOrder("no-scan-order"))
    text = to_sql(plan, NoScanOrder("no-scan-order"), deterministic=True)
    db = duckdb.connect()
    db.register("r", r)
    got = [tuple(x) for x in db.sql(text).fetchall()]
    assert got == duckdb_rows(json.dumps(plan), {"r": r}) == lean_on(plan, {"r": r})
    # FETCH still needs the scan order.
    fetch = json.loads(plan_of("SELECT s FROM r LIMIT 2", {"r": r}))
    with pytest.raises(Unsupported, match="no scan order"):
        to_sql(fetch, NoScanOrder("no-scan-order"), deterministic=True)


def renamed(plan_json: str, old: str, new: str) -> dict:
    """A plan with the function `old` called `new`: what another producer
    (DataFusion's) wrote, which the lift does not."""
    plan = json.loads(plan_json)
    for e in plan["extensions"]:
        if e["extensionFunction"]["name"] == old:
            e["extensionFunction"]["name"] = new
    return plan


def test_unsupported_constructs_raise():
    r = ints(a=[1], b=[2])
    stddev = renamed(plan_of("SELECT a, max(b) AS s FROM r GROUP BY a", {"r": r}), "max", "stddev")
    is_true = renamed(plan_of("SELECT a FROM r WHERE NOT (a < 1)", {"r": r}), "not", "is_true")
    for plan, match in [
        # A name neither the model nor Substrait has runs only on an engine that
        # lists it (ruling 409 R1-4, #3653): none does, so the support check
        # refuses it before the writer reads it.
        (stddev, "stddev: no installed engine runs it"),
        (is_true, "unsupported function is_true"),
    ]:
        with pytest.raises(Unsupported, match=match):
            to_sql(plan, DUCKDB)


# --------------------------------------------------------------------------
# Engines behind the incremental-view and contract interfaces


def test_incremental_view_on_duckdb():
    con = sv.connect()
    examples.create_tables(con, [(1, "ada", 30), (2, "bob", 5)], [("ada", "Paris")])
    view = IncrementalView(con, PIPELINES["inner_join"], "v", engine="duckdb")
    assert view.rows() == view.recompute() == [(1, "Paris")]
    view.apply({"orders": Changes(inserts=[(3, "ada", 1)], deletes=[(1, "ada", 30)])})
    assert view.rows() == view.recompute() == [(3, "Paris")]
    # The base table changed in `con` too.
    assert sorted(con.rows("orders")) == [(2, "bob", 5), (3, "ada", 1)]


def test_contract_checks_on_duckdb():
    from ibis import _

    @sv.transform(
        requires={"orders": [_.amount >= 0]},
        ensures=[_.amount < 100],
        on_unproved="check",
        check_engine="duckdb",
    )
    def passthrough(orders):
        return orders.select(orders.amount)

    con = sv.connect()
    examples.create_tables(con, [(1, "ada", 30)])
    passthrough(con.table("orders"))
    examples.create_tables(con, [(1, "ada", 300)])
    with pytest.raises(PostconditionError):
        passthrough(con.table("orders"))
    examples.create_tables(con, [(1, "ada", -1)])
    with pytest.raises(PreconditionError):
        passthrough(con.table("orders"))


# --------------------------------------------------------------------------
# Snapshots of the generated SQL

#: Three plans and every fixture the checker accepts (`[exit 0]`).
SNAPSHOT_FIXTURES = sorted(
    {"filter_project", "virtual_left_join", "union_fetch"}
    | {
        p.stem
        for p in (FIXTURES.glob("*.json") if FIXTURES.is_dir() else [])
        if p.with_suffix(".expected").read_text().rstrip().endswith("[exit 0]")
    }
)


@needs_fixtures
@pytest.mark.parametrize("name", SNAPSHOT_FIXTURES)
def test_sql_snapshot(name, snapshot):
    """DuckDB's SQL, in Lean's row order (`rows="sequence"`, its default): the
    multiset writer's shortcuts leave it as it was (#2186, ruling 217 S2)."""
    try:
        sql = to_sql(fixture(name), DUCKDB) + "\n"
    except Unsupported as e:
        sql = f"-- Unsupported: {e}\n"
    snapshot(SNAPSHOTS / f"{name}.duckdb.sql", sql)


EVENTS = pa.table(
    {
        "u": pa.array([1, 1, 1, 2, 2], pa.int64()),
        "ts": pa.array(
            [T0, T0 + dt.timedelta(minutes=10), T0 + dt.timedelta(hours=2), T0, None],
            pa.timestamp("us"),
        ),
    }
)


def interval_queries(events: ibis.Table) -> dict[str, ibis.Table]:
    """Timestamp differences and timestamp constants compared with intervals
    (#65): Lean writes the literals as intervals and timestamps, not as the
    integers the model has them as."""
    w = ibis.window(group_by="u", order_by="ts")
    gap = events.mutate(prev=events.ts.lag().over(w))
    return {
        "lag_gap": gap.filter(
            gap.prev.isnull() | (gap.ts - gap.prev > ibis.interval(seconds=30 * 60))
        ),
        "before_constant": events.filter(
            events.ts < ibis.timestamp("2024-05-01 09:00:00") - ibis.interval(minutes=15)  # pyrefly: ignore
        ),
    }


@needs_snowflake
@pytest.mark.parametrize("name", ["lag_gap", "before_constant"])
def test_timestamp_differences_compare_with_intervals(name):
    con = connect()
    put_table(con, "events", EVENTS)
    plan = written_plan(plan_json(con, interval_queries(con.table("events"))[name]))
    lean = lean_on(json.loads(plan), {"events": EVENTS})
    assert canonical(duckdb_rows(plan, {"events": EVENTS})) == canonical(lean)
    assert lean, "the query should keep some rows"
    snowflake = to_sql(json.loads(plan), SNOWFLAKE, deterministic=True)
    assert "MICROSECOND" in snowflake


# #94: lists in DuckDB's SQL. Elements and lengths, unnest in list order (so
# an order-dependent FETCH above it sees Lean's rows), and ordered collect.
LIST_T = ibis.table({"k": "int64", "xs": "array<int64>"}, name="l")
list_rows = st.lists(
    st.tuples(
        st.none() | st.integers(0, 2),
        st.none() | st.lists(st.none() | st.integers(-3, 3), max_size=4),
    ),
    max_size=6,
)


@pytest.mark.parametrize(
    "build",
    [
        lambda t: t.select("k", f=t.xs[0], z=t.xs[-1], o=t.xs[5], n=t.xs.length()),
        lambda t: t.unnest("xs").limit(5),
        lambda t: t.unnest("xs").group_by("k").aggregate(c=ibis._.xs.collect(order_by=ibis._.xs)),
        lambda t: t.select("k", ys=ibis.literal([[1, 2], [3]])),
    ],
    ids=["elements", "unnest then limit", "collect ordered", "nested literal"],
)
@settings(max_examples=30, deadline=None, suppress_health_check=list(HealthCheck))
@given(rows=list_rows)
def test_lists_run_on_duckdb_as_lean_says(build, rows):
    from sverify._lean_eval import lean_values

    expr = build(LIST_T)
    plan = to_substrait_json(expr)
    lean = lean_values(json.dumps(inline_tables(json.loads(plan), {"l": rows})))
    con = connect()
    con.create("l", LIST_T.schema(), rows)
    for engine in ("duckdb", "polars"):
        got = [tuple(r.values()) for r in run_plan(con, written_plan(plan), engine).to_pylist()]
        if order_matters_of(plan):
            assert repr(got) == repr(lean), engine
        else:
            assert sorted(map(repr, got)) == sorted(map(repr, lean)), engine


def order_matters_of(plan: str) -> bool:
    return order_matters(parse_plan(json.loads(plan)).root)


def test_open_ties_write_no_row_ordinal():
    """Under `rows="multiset"` a sort, a LIMIT and the root carry no `rowid`
    ordinal (#1608); a LIMIT below no sort is a plain LIMIT, and a sorted
    result is still ordered. `rows="sequence"` keeps the ordinal."""
    t = ibis.table({"id": "int64", "v": "int64"}, name="t")
    for expr, order in [
        (t.limit(3), False),
        (t.order_by([t.v, t.id]).limit(3), True),
        (t.filter(t.v > 1).order_by(t.v), True),
        (t.mutate(w=t.v + 1), False),
    ]:
        plan = json.loads(to_substrait_json(expr))
        open_ = to_sql(plan, DUCKDB, rows="multiset")
        assert "rowid" not in open_
        assert ("ORDER BY" in open_) == order
        if not order:
            assert "ROW_NUMBER" not in open_
    assert "rowid" in to_sql(json.loads(to_substrait_json(t.limit(3))), DUCKDB)


def test_count_distinct_is_written_natively():
    """`COUNT(DISTINCT x)` of a non-double is the engine's own, not a
    `ROW_NUMBER` over (group, value) with a CASE (#1608); NULLs are not counted."""
    t = ibis.table({"k": "int64", "s": "string"}, name="t")
    expr = t.group_by("k").aggregate(n=t.s.nunique())
    rows = [(1, "a"), (1, "a"), (1, "b"), (1, None), (2, None), (3, "x"), (3, "x")]
    sql = to_sql(json.loads(to_substrait_json(expr)), DUCKDB)
    assert "COUNT(DISTINCT" in sql and "ROW_NUMBER" not in sql
    con = duckdb.connect()
    con.execute("CREATE TABLE t(k BIGINT, s VARCHAR)")
    con.executemany("INSERT INTO t VALUES (?, ?)", rows)
    assert sorted(con.execute(sql).fetchall()) == [(1, 2), (2, 0), (3, 1)]


@pytest.mark.parametrize(
    "limit",
    [
        lambda t: t.order_by([t.v.desc(), t.id]).limit(3),
        lambda t: t.order_by([t.v, t.id]).limit(2, offset=1),
        lambda t: t.order_by([t.v.desc(), t.id]).limit(4).order_by(t.id.desc()).limit(2),
    ],
    ids=["desc then id", "offset", "sort of a limit"],
)
def test_order_by_limit_is_a_top_n(limit):
    """`ORDER BY .. LIMIT n` is one sorted SELECT with a LIMIT, which DuckDB
    runs as a top-N, and no `ROW_NUMBER` numbers the table before the limit
    (#1608). The rows and their order are the reference's."""
    t = ibis.table({"id": "int64", "v": "int64"}, name="t")
    expr = limit(t)
    rows = [(i, (i * 7) % 5) for i in range(1, 12)]
    sql = to_sql(json.loads(to_substrait_json(expr)), DUCKDB)
    con = duckdb.connect()
    con.execute("CREATE TABLE t(id BIGINT, v BIGINT)")
    con.executemany("INSERT INTO t VALUES (?, ?)", rows)
    assert "Top N" in con.execute("EXPLAIN " + sql).fetchall()[0][1]
    want = ibis.duckdb.from_connection(con).execute(expr)
    assert [tuple(r) for r in con.execute(sql).fetchall()] == [
        tuple(r) for r in want.itertuples(index=False)
    ]


TIED = [(1, "a", 2), (2, "a", 2), (3, "a", 1), (4, "b", 5), (5, "b", 5), (6, "b", 5)]


def _tied(expr):
    con = duckdb.connect()
    con.execute("CREATE TABLE t(id BIGINT, g VARCHAR, v BIGINT)")
    con.executemany("INSERT INTO t VALUES (?, ?, ?)", TIED)
    plan = json.loads(to_substrait_json(expr))
    return con.execute(to_sql(plan, DUCKDB, rows="multiset")).fetchall()


def test_tied_window_is_numbered_in_key_order():
    """On tied data the written window keeps what `Rel.Allowed` states (#1608):
    `ROW_NUMBER` numbers each partition in key order, `LAG` follows that one
    arrangement (the previous row's id is the id of rank - 1, so one inner
    number fixes the ties for both), and which of the tied rows comes first is
    open."""
    t = ibis.table({"id": "int64", "g": "string", "v": "int64"}, name="t")
    w = ibis.window(group_by=t.g, order_by=t.v)
    expr = t.mutate(rn=ibis.row_number().over(w), prev=t.id.lag().over(w))
    assert '"w"' in to_sql(json.loads(to_substrait_json(expr)), DUCKDB, rows="multiset")
    rows = _tied(expr)
    assert sorted(r[0] for r in rows) == [r[0] for r in TIED]
    for g in "ab":
        part = sorted((r for r in rows if r[1] == g), key=lambda r: r[3])
        assert [r[3] for r in part] == list(range(len(part)))
        assert [r[2] for r in part] == sorted(r[2] for r in part)
        assert part[0][4] is None
        assert [r[4] for r in part[1:]] == [r[0] for r in part[:-1]]


def test_tied_limit_takes_a_prefix_of_the_keys():
    """`ORDER BY v LIMIT n` over ties returns n rows whose keys bound the rest,
    and a LIMIT with no sort below it returns any n rows (#1608)."""
    t = ibis.table({"id": "int64", "g": "string", "v": "int64"}, name="t")
    got = _tied(t.order_by(t.v).limit(4))
    assert len(got) == 4
    assert [r[2] for r in got] == sorted(r[2] for r in TIED)[:4]
    assert {r[0] for r in got} <= {r[0] for r in TIED}
    kept = {r[0] for r in got}
    assert max(r[2] for r in got) <= min(r[2] for r in TIED if r[0] not in kept)
    assert len(_tied(t.limit(2))) == 2
    # a filter between the sort and the LIMIT keeps the sort's order
    f = _tied(t.order_by(t.v).filter(t.id != 3).limit(3))
    assert [r[2] for r in f] == sorted(r[2] for r in TIED if r[0] != 3)[:3]


def test_open_choices_names_the_limits_and_windows_of_a_plan():
    """A margin check re-evaluates the plan below its sum, and is refused where the
    runner leaves open the rows of a LIMIT or of a window that reads the order
    of ties (#1608)."""
    t = ibis.table({"id": "int64", "g": "string", "v": "int64"}, name="t")
    w = ibis.window(group_by=t.g, order_by=t.v)
    for expr, want in [
        (t.filter(t.v > 1).group_by("g").aggregate(s=t.v.sum()), []),
        (t.order_by(t.v).limit(3).group_by("g").aggregate(s=t.v.sum()), ["a LIMIT"]),
        (t.mutate(rn=ibis.row_number().over(w)).filter(t.v > 0), ["a window"]),
        # Ranks and whole-partition sums have one result whatever the ties.
        (t.mutate(r=ibis.rank().over(w)), []),
        (t.mutate(s=t.v.sum().over(group_by=t.g)), []),
    ]:
        root = parse_plan(json.loads(to_substrait_json(expr))).root
        assert open_choices(root) == want


FOLD_ROWS = pa.table(
    {
        "x": [1.5, -7.25, 0.0, 1e308, -1e308, math.inf, -math.inf, math.nan, None],
        "n": [7, -7, 0, 2**62, -(2**62), 1, -1, 10, None],
    }
)


@pytest.mark.parametrize(
    "make",
    [
        lambda t: t.select(r=t.x / 2.0),
        lambda t: t.select(r=t.x * 0.5),
        lambda t: t.select(r=t.n // 10),
        lambda t: t.select(r=t.n // -3),
        lambda t: t.select(r=t.n % 7),
    ],
    ids=["double by 2", "double times 1/2", "int // 10", "int // -3", "int % 7"],
)
def test_guards_a_constant_decides_are_left_out(make):
    """A literal divisor decides the zero, infinity and overflow checks and
    the sign tests of a floor division, so the SQL leaves them out (#1608) and
    gives Lean's rows on the edge values."""
    t = ibis.table({"x": "float64", "n": "int64"}, name="t")
    plan = json.loads(to_substrait_json(make(t)))
    sql = to_sql(plan, DUCKDB)
    assert "error(" not in sql
    duck, lean = lean_and_duckdb(plan, {"t": FOLD_ROWS})
    agree(plan, duck, lean)


def test_a_constant_that_can_overflow_keeps_its_check():
    """`x / 0.5` doubles the magnitude, so the overflow check stays."""
    t = ibis.table({"x": "float64"}, name="t")
    sql = to_sql(json.loads(to_substrait_json(t.select(r=t.x / 0.5))), DUCKDB)
    assert "overflow to infinity" in sql and "division by zero" not in sql


BIND_X = [1.5, -7.25, 0.0, 1e10, 3.0]
BIND_Y = [2.0, 4.0, 0.5, 1e-3, 0.0]


def test_a_repeated_guarded_operation_is_computed_once():
    """The guards of `(x * x + x) / y` repeat each operation; one layer below
    the projection computes it once (#1608). Rows are Lean's, and a division
    in a branch no row takes is not hoisted out of it."""
    t = ibis.table({"x": "float64", "y": "float64"}, name="t")
    expr = t.select(r=(t.x * t.x + t.x) / t.y)
    plan = json.loads(to_substrait_json(expr))
    sql = to_sql(plan, DUCKDB)
    assert '"b0"' in sql and len(sql) < 6000
    nonzero = pa.table({"x": BIND_X[:4], "y": BIND_Y[:4]})
    agree(plan, *lean_and_duckdb(plan, {"t": nonzero}))
    branch = t.select(r=ibis.cases((t.y != 0.0, t.x / t.y), else_=None))
    plan = json.loads(to_substrait_json(branch))
    assert '"b0"' not in to_sql(plan, DUCKDB)
    both = pa.table({"x": BIND_X, "y": BIND_Y})
    assert len(duckdb_rows(json.dumps(plan), {"t": both})) == 5


def test_a_repeated_date_operation_is_computed_once():
    """`day + INTERVAL 7 DAY` is a timestamp in DuckDB's SQL and repeats the
    date's range guards; the date arithmetic is computed once, in a layer below
    (#1608), and the rows are Lean's on the edges of the reference's dates."""
    days = pa.table(
        {
            "d": pa.array(
                [dt.date(2024, 2, 22), dt.date(1, 1, 1), dt.date(9999, 12, 20), None],
                pa.date32(),
            )
        }
    )
    report = sv.verify(
        "SELECT d + INTERVAL 7 DAY AS r FROM t", tables={"t": days.schema}, on_inferred="warn"
    )
    assert report.internal_plan is not None
    plan = json.loads(report.internal_plan)
    sql = to_sql(plan, DUCKDB)
    assert len(sql) < 2000 and '"b0"' in sql, len(sql)
    agree(plan, *lean_and_duckdb(plan, {"t": days}))


# D52: `sverify_approx(a, k)` is a source mark for the checker. An engine computes the
# plan's value, so every writer erases it and the written SQL is the unmarked plan's.
def marked(plan: dict, k: int = 16) -> dict:
    """`plan` with each projected expression wrapped in `sverify_approx(e, k)`."""
    plan = copy.deepcopy(plan)
    plan["extensions"].append(
        {"extensionFunction": {"functionAnchor": 126, "name": "sverify_approx"}}
    )

    def walk(node):
        if isinstance(node, dict):
            if "project" in node:
                node["project"]["expressions"] = [
                    {
                        "scalarFunction": {
                            "functionReference": 126,
                            "outputType": {"fp64": {"nullability": "NULLABILITY_NULLABLE"}},
                            "arguments": [
                                {"value": e},
                                {"value": {"literal": {"i64": str(k)}}},
                            ],
                        }
                    }
                    for e in node["project"]["expressions"]
                ]
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(plan["relations"])
    return plan


@pytest.mark.parametrize("dialect", [DUCKDB, snowflake_param()])
def test_the_approx_mark_is_erased_from_the_written_sql(dialect):
    tables = {"r": pa.table({"x": pa.array([1.5, None, -2.0], pa.float64())})}
    plan = json.loads(plan_of("SELECT x AS y, x + 1.0 AS z FROM r", tables))
    assert to_sql(marked(plan), dialect) == to_sql(plan, dialect)
    assert "approx" not in to_sql(marked(plan), dialect).lower()


@pytest.mark.parametrize("engine", ["duckdb", "polars", "spark"])
def test_an_engine_runs_the_approx_marked_plan_as_the_unmarked_one(engine):
    pytest.importorskip({"duckdb": "duckdb", "polars": "polars", "spark": "pyspark"}[engine])
    tables = {"r": pa.table({"x": pa.array([1.5, None, -2.0], pa.float64())})}
    plan = json.loads(plan_of("SELECT x AS y, x + 1.0 AS z FROM r", tables))
    con = connect()
    for name, t in tables.items():
        put_table(con, name, t)
    got = run_plan(con, json.dumps(marked(plan)), engine)
    assert got.to_pylist() == run_plan(con, json.dumps(plan), engine).to_pylist()


def test_a_duckdb_raise_is_null_where_its_dep_is():
    """`Dialect.raise_` is NULL where `dep` is NULL, on DuckDB as on Spark
    (#4511): `concat` read a NULL as '' and `error` raised."""
    con = duckdb.connect()
    for kind in ("int", "str", "float", "time"):
        fail = DUCKDB.raise_("boom", "x", kind, "domain")
        assert con.execute(f"SELECT {fail} FROM (SELECT NULL::BIGINT AS x)").fetchall() == [(None,)]
        with pytest.raises(duckdb.Error, match="sverify: boom: 1"):
            con.execute(f"SELECT {fail} FROM (SELECT 1::BIGINT AS x)").fetchall()


def test_a_duckdb_lean_raise_raises_on_null():
    """Lean's `UnFn.raise` raises on every input, NULL included
    (`Lowering.ref_raise`): `raise_always`, which the lowered templates and the
    plan's `raise` render, raises where `raise_` is NULL (#4511)."""
    con = duckdb.connect()
    for kind in ("int", "str"):
        fail = DUCKDB.raise_always("boom", "x", kind, "domain")
        with pytest.raises(duckdb.Error, match="sverify: boom: NULL"):
            con.execute(f"SELECT {fail} FROM (SELECT NULL::BIGINT AS x)").fetchall()
        with pytest.raises(duckdb.Error, match="sverify: boom: 1"):
            con.execute(f"SELECT {fail} FROM (SELECT 1::BIGINT AS x)").fetchall()


def test_a_top_n_root_reads_only_the_columns_it_keeps():
    """Under `rows="multiset"` a sorted top-N at the root selects only the
    columns its pruned input has, and the keys it sorts by (#4492, Y22)."""
    t = ibis.table({"a": "int64", "b": "int64", "c": "int64"}, name="t")
    plan = json.loads(to_substrait_json(t.order_by("b").limit(1).select("a")))
    con = duckdb.connect()
    con.execute("CREATE TABLE t AS SELECT * FROM (VALUES (1, 2, 3), (4, 1, 6)) v(a, b, c)")
    assert con.execute(to_sql(plan, DUCKDB, rows="multiset")).fetchall() == [(4,)]


#: Tied keys within a group, NULL keys and NULL values (ruling 476).
RANGE_TIES = [
    (0, 1, 2, 20), (1, 1, None, 10), (2, 1, 2, None), (3, 1, 1, 30), (4, 1, None, 40),
    (5, 2, 3, None), (6, 2, 3, 50), (7, 2, 1, 60),
]  # fmt: skip


def range_first(desc: bool):
    t = ibis.table({"id": "int64", "g": "int64", "k": "int64", "v": "int64"}, name="t")
    key = t.k.desc() if desc else t.k
    w = ibis.range_window(preceding=None, following=0, group_by=t.g, order_by=key)
    rn = ibis.row_number().over(ibis.window(group_by=t.g, order_by=key))
    return t.select("id", rn=rn, fv=t.v.first().over(w))


@pytest.mark.parametrize("desc", [False, True], ids=["asc", "desc"])
def test_a_running_first_value_over_tied_keys_is_the_reference(desc):
    """Under `rows="sequence"` FIRST_VALUE over RANGE UNBOUNDED PRECEDING to
    CURRENT ROW is written over ROWS, ordered with the ordinal as ROW_NUMBER
    beside it is (#4492 Y19, ruling 476): Lean's rows, and the row numbered
    first holds the value FIRST_VALUE returns."""
    plan = json.loads(to_substrait_json(range_first(desc)))
    sql = to_sql(plan, DUCKDB, rows="sequence")
    assert "ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW" in sql
    con = duckdb.connect()
    con.execute("CREATE TABLE t(id BIGINT, g BIGINT, k BIGINT, v BIGINT)")
    con.executemany("INSERT INTO t VALUES (?, ?, ?, ?)", RANGE_TIES)
    got = sorted(con.execute(sql).fetchall())
    table = pa.table(list(zip(*RANGE_TIES, strict=True)), names=["id", "g", "k", "v"])
    assert got == sorted(lean_on(plan, {"t": table}))
    value = {r[0]: r[3] for r in RANGE_TIES}
    assert all(value[i] == fv for i, rn, fv in got if rn == 0)


def test_a_range_pick_that_ties_is_refused_under_sequence():
    """LAST_VALUE and NTH_VALUE over a RANGE frame would pick among tied rows
    by the engine's order (ruling 476 Q1); `rows="multiset"`, a tie-free
    promise and a ROWS frame write them."""
    t = ibis.table({"g": "int64", "k": "int64", "v": "int64"}, name="t")
    w = ibis.range_window(preceding=None, following=0, group_by=t.g, order_by=t.k)
    for name, pick in [("last_value", t.v.last()), ("nth_value", t.v.nth(1))]:
        refused = json.loads(to_substrait_json(t.select(x=pick.over(w))))
        with pytest.raises(Unsupported, match=f"{name} over a RANGE frame .* use a ROWS frame"):
            to_sql(refused, DUCKDB, rows="sequence")
    plan = json.loads(to_substrait_json(t.select(lv=t.v.last().over(w))))
    to_sql(plan, DUCKDB, rows="multiset")
    to_sql(plan, DUCKDB, rows="sequence", deterministic=True)
    rows_frame = ibis.window(preceding=None, following=0, group_by=t.g, order_by=t.k)
    by_rows = json.loads(to_substrait_json(t.select(lv=t.v.last().over(rows_frame))))
    to_sql(by_rows, DUCKDB, rows="sequence")


def test_a_range_pick_follows_the_inner_number_under_multiset():
    """Under `rows="multiset"`, beside ROW_NUMBER and LAG the node's ties are
    arranged by an inner number, which FIRST_VALUE's running frame follows too
    and LAST_VALUE's RANGE frame could not, so it is refused (ruling 476)."""
    t = ibis.table({"g": "int64", "k": "int64", "v": "int64"}, name="t")
    by_k = ibis.window(group_by=t.g, order_by=t.k)
    w = ibis.range_window(preceding=None, following=0, group_by=t.g, order_by=t.k)
    rn, lag = ibis.row_number().over(by_k), t.v.lag().over(by_k)
    first = json.loads(to_substrait_json(t.select(rn=rn, lg=lag, fv=t.v.first().over(w))))
    sql = to_sql(first, DUCKDB, rows="multiset")
    assert re.search(r'FIRST_VALUE\(.*?ORDER BY s\d+\."w" ASC NULLS LAST ROWS BETWEEN', sql), sql
    last = json.loads(to_substrait_json(t.select(rn=rn, lg=lag, lv=t.v.last().over(w))))
    with pytest.raises(Unsupported, match="last_value over a RANGE frame"):
        to_sql(last, DUCKDB, rows="multiset")
