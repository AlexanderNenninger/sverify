"""The vendored Ibis → Substrait producer (`sverify.ibis_substrait`).

* Every Ibis operation the coverage table verifies compiles to a plan the
  checker accepts and writes back unchanged.
* Lean's semantics of that plan agrees with DuckDB running Ibis's own SQL
  for the same expression, on random tables: the producer means what Ibis
  means.
* Upstream ibis-substrait's mistakes stay fixed.
"""

import datetime as dt
import decimal
import json
import math
from collections import Counter
from typing import cast

import ibis
import ibis.expr.datatypes as idt
import ibis.expr.operations as ops
import pytest
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st

from sverify._lean_eval import EPOCH, LeanRaised, inline_tables, lean_values
from sverify.contracts import decode_double, verify
from sverify.engine import connect, put_table
from sverify.ibis_substrait import Unsupported, to_substrait
from sverify.testing import canonical, duckdb_ibis
from sverify_dev.coverage import (
    APPROXIMATE,
    CASES,
    MEMTABLES,
    NO_DUCKDB_SQL,
    UNORDERED_LISTS,
    L,
    T,
    U,
)

VERIFIED = [c for c in CASES if c.expected == "verified"]
#: Regular expressions are black boxes in Lean's semantics: not evaluated.
OPAQUE = {"re_search"}
#: LIMIT without a total order keeps whichever rows come first.
UNORDERED = {"limit", "limit with offset", "order_by + limit"}
#: Functions that raise outside their domains (`Issue.domain`, Lean: NULL),
#: where DuckDB returns NaN, ±inf or a wrapped shift instead, which an
#: error allows: compared row by row, a row where Lean raises is skipped.
DOMAIN_ERRORS = {"sqrt", "ln", "log10, log2", "log(base)", "trigonometry", "atan2", "shifts"}

names = st.sampled_from(["ada", "bob", "cy", None])
#: Both zeros, ±∞, NaN and a large value besides ordinary doubles (#3728).
SPECIAL_DOUBLES = [0.0, -0.0, math.inf, -math.inf, math.nan, 1e300]
amounts = st.one_of(st.none(), st.sampled_from([0.5, -1.5, 2.25, 3.0, 10.0, *SPECIAL_DOUBLES]))
small = st.one_of(st.none(), st.integers(-3, 6))


@st.composite
def t_rows(draw: st.DrawFn) -> list[tuple]:
    n = draw(st.integers(0, 6))
    # Distinct timestamps: LAG and ROW_NUMBER over ties depend on the engine.
    stamps = draw(st.lists(st.integers(-(10**12), 10**12), min_size=n, max_size=n, unique=True))
    return [
        (
            draw(small),
            draw(names),
            draw(amounts),
            draw(small),
            EPOCH + dt.timedelta(microseconds=s),
            draw(st.one_of(st.none(), st.booleans())),
        )
        for s in stamps
    ]


u_rows = st.lists(st.tuples(names, st.sampled_from(["north", "south", None])), max_size=4)
l_rows = st.lists(st.tuples(small, st.one_of(st.none(), st.lists(small, max_size=3))), max_size=4)


def normalize(rows: list[tuple], schema: ibis.Schema, lean: bool) -> list[tuple]:
    """Values as Python values of the expression's Ibis types, doubles exact
    but for the one zero and the one NaN the reference makes at an output
    (`lean_values(exact=True)` gives Lean's doubles as codes). Lean writes
    doubles, timestamps and dates as integer codes; an engine may return
    other types than Ibis
    declares (an integer `POW`, a timestamp for `ts.date()`, decimals)."""

    def value(v: object, t: idt.DataType) -> object:
        if v is None:
            return None
        if isinstance(v, decimal.Decimal):
            v = int(v) if v == v.to_integral_value() else float(v)
        if t.is_integer() and isinstance(v, float) and v.is_integer():
            # An engine's `signum` of an integer may be a double.
            v = int(v)
        if t.is_floating():
            x = decode_double(v) if lean and isinstance(v, int) else float(cast(float, v))
            return "nan" if math.isnan(x) else x + 0.0
        if t.is_timestamp() and isinstance(v, int):
            return EPOCH + dt.timedelta(microseconds=v)
        if t.is_time() and isinstance(v, int):
            return (EPOCH + dt.timedelta(microseconds=v)).time()
        if t.is_date():
            if isinstance(v, int):
                return EPOCH.date() + dt.timedelta(days=v)
            if isinstance(v, dt.datetime):
                return v.date()
        if isinstance(v, dt.datetime):
            return v.replace(tzinfo=None)
        if isinstance(t, idt.Array) and isinstance(v, list):
            return [value(x, t.value_type) for x in v]
        return v

    types: list[idt.DataType] = [schema[name] for name in schema]
    return [tuple(value(v, t) for v, t in zip(r, types, strict=True)) for r in rows]


@pytest.mark.parametrize(
    "case",
    [c for c in VERIFIED if c.label not in OPAQUE and c.label not in NO_DUCKDB_SQL],
    ids=lambda c: c.label,
)
@settings(
    max_examples=25, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
# A zero divisor: `sum(qty) / sum(id)` with `id = 0` raises in the reference and in
# DuckDB, which is an agreement (seed 17 of #1728).
@example(t=[(0, "ada", None, 1, EPOCH, None)], u=[], lr=[])
@given(t=t_rows(), u=u_rows, lr=l_rows)
def test_plans_mean_what_ibis_means(case, t, u, lr):
    if case.label in DOMAIN_ERRORS:
        for row in t:
            try:
                got, expected = lean_and_duckdb(case.build(), [row], u, lr)
            except LeanRaised as lean:
                # Outside the function's domain; any other raise is a bug.
                assert str(lean).endswith(".domain"), (case.label, row, lean)
                continue
            for g, e in zip(got, expected, strict=True):
                assert all(map(same_or_domain_null, g, e)), (g, e)
        return
    if case.label in APPROXIMATE:
        # DuckDB's statistics of NaN and ±∞ are its own (duckdb-nonfinite-aggregates,
        # duckdb-var-pop-one-value), which test_engines_agree holds to its facts.
        t = [(*r[:2], r[2] if r[2] is None or math.isfinite(r[2]) else None, *r[3:]) for r in t]
    got, expected = lean_and_duckdb(case.build(), t, u, lr)
    if case.label in UNORDERED_LISTS:
        # The order inside each list is the engine's: compare them as bags.
        def bags(rs: list[tuple]) -> list[tuple]:
            return [tuple(sorted(v, key=repr) if isinstance(v, list) else v for v in r) for r in rs]

        got, expected = bags(got), bags(expected)
    if case.label in APPROXIMATE:
        # Each engine's own algorithm (#54): doubles agree within 1e-4
        # (rows matched by their other values).
        def key(r: tuple) -> str:
            rounded = (round(v) if isinstance(v, float) and math.isfinite(v) else v for v in r)
            return repr(tuple(rounded))

        assert len(got) == len(expected)
        for g, e in zip(sorted(got, key=key), sorted(expected, key=key), strict=True):
            for a, b in zip(g, e, strict=True):
                if isinstance(a, float) and isinstance(b, float) and math.isinf(b):
                    # DuckDB's algorithm overflows on a step where the exact
                    # value is finite: duckdb-double-overflow (agg.stat).
                    assert a == b or abs(a) > STEP_OVERFLOWS, (g, e)
                elif isinstance(a, float) and isinstance(b, float):
                    assert math.isclose(a, b, rel_tol=1e-4, abs_tol=1.5e-4), (g, e)
                else:
                    assert a == b, (g, e)
        return
    if case.label in UNORDERED:
        some_of_the_rows(case.build(), got, expected, t, u, lr)
    else:
        assert canonical(got) == canonical(expected)


def same_or_domain_null(lean: object, duck: object) -> bool:
    """Lean's value is DuckDB's, or NULL where DuckDB gives NULL, NaN or ±∞
    outside the function's domain (#3728)."""
    if lean is None:
        return duck is None or duck == "nan" or (isinstance(duck, float) and math.isinf(duck))
    return lean == duck


def some_of_the_rows(expr, got, expected, t, u, lr) -> None:
    """A `LIMIT` without a total order: as many rows on each side, each a row
    of the whole (Lean's and DuckDB's whole agreeing), and under an `ORDER BY`
    the same sort keys in the same order, rows that tie on them in any (#3728)."""
    whole = expr.op().parent.to_expr()
    whole_got, whole_expected = lean_and_duckdb(whole, t, u, lr)
    assert canonical(whole_got) == canonical(whole_expected)
    assert len(got) == len(expected)
    bag = Counter(canonical(whole_expected))
    assert Counter(canonical(got)) <= bag and Counter(canonical(expected)) <= bag
    if isinstance(whole.op(), ops.Sort):
        at = [whole.columns.index(k.arg.name) for k in whole.op().keys]

        def keys(rows: list[tuple]) -> list[str]:
            return [repr(tuple(r[i] for i in at)) for r in rows]

        assert keys(got) == keys(expected)


def test_isinf_is_true_on_the_infinities_only():
    # The coverage case `isinf` meets every special double (#3728).
    rows = [(1, "ada", x, 0, EPOCH, None) for x in [*SPECIAL_DOUBLES, None, 2.5]]
    got, expected = lean_and_duckdb(T.filter(T.amount.isinf()), rows, [], [])
    assert canonical(got) == canonical(expected)
    assert sorted(r[2] for r in got) == [-math.inf, math.inf]


def test_a_limit_takes_rows_of_the_whole_in_the_sort_order():
    # A planted wrong top three (#3728): the right count, the wrong rows.
    rows = [(1, "ada", None, q, EPOCH + dt.timedelta(microseconds=q), None) for q in range(6)]
    expr = T.order_by(ibis.desc("qty")).limit(3)
    got, expected = lean_and_duckdb(expr, rows, [], [])
    some_of_the_rows(expr, got, expected, rows, [], [])
    with pytest.raises(AssertionError):
        some_of_the_rows(expr, list(reversed(got)), expected, rows, [], [])
    with pytest.raises(AssertionError):
        some_of_the_rows(expr, [(*r[:3], 9, *r[4:]) for r in got], expected, rows, [], [])


#: Past this magnitude a statistical aggregate's exact value may come from a
#: sum of squares beyond the largest double, which DuckDB's algorithm keeps.
STEP_OVERFLOWS = 1e150

#: What DuckDB's message says where the reference raises the issue: both
#: raising it is an agreement.
RAISES = {
    "divByZero": "division by zero",
    "wraps": "overflow",
    "overflow": "overflow",
    "badCast": "out of range for the destination type",
}
RAISED = [("<raised>",)]


def same_raise(issue: str, duck: object) -> bool:
    """Whether DuckDB's error is the one the reference's `issue` stands for."""
    return issue in RAISES and RAISES[issue] in str(duck).lower()


def test_only_a_listed_issue_matches_duckdbs_error():
    assert same_raise("divByZero", ValueError("Division by zero"))
    assert not same_raise("divByZero", ValueError("Out of Range Error: Overflow"))
    # An issue with no entry matches no error, whatever DuckDB says.
    assert not same_raise("domain", ValueError("anything"))
    assert not same_raise("nonAscii", ValueError(""))


def lean_and_duckdb(expr, t, u, lr) -> tuple[list[tuple], list[tuple]]:
    """Lean's rows of the expression's plan, and DuckDB's of Ibis's SQL.

    Where the reference raises, the case agrees (each side is `RAISED`) if
    DuckDB raises the same error, or for a zero divisor gives ±inf or NaN, which
    an error allows (`duckdb-R15-math-domain`). Where only one side raises
    otherwise, its error propagates."""
    con = connect()
    con.create("t", T.schema(), t)
    con.create("u", U.schema(), u)
    con.create("l", L.schema(), lr)
    for name, table in MEMTABLES.items():
        put_table(con, name, table)
    schema = expr.schema()
    plan = inline_tables(to_substrait(expr), {"t": t, "u": u, "l": lr})
    try:
        out = duckdb_ibis(con, expr)
    except Exception as duck:  # noqa: BLE001 - compared with the reference's raise below
        try:
            lean_values(json.dumps(plan))
        except LeanRaised as lean:
            issue = str(lean).rsplit(".", 1)[-1]
            if same_raise(issue, duck):
                return RAISED, RAISED
        raise
    rows = list(zip(*(c.to_pylist() for c in out.columns), strict=True))
    expected = normalize(rows, schema, lean=False)
    try:
        got = normalize(lean_values(json.dumps(plan), exact=True), schema, lean=True)
    except LeanRaised as lean:
        non_finite = any(isinstance(v, float) and not math.isfinite(v) for r in rows for v in r)
        nan = any(isinstance(v, float) and math.isnan(v) for r in rows for v in r)
        # A NaN DuckDB makes from numbers (`mean` of -inf and +inf) is the
        # reference's domain error (`AggFn.makesNan`, D37), which an error allows.
        if (str(lean).endswith("divByZero") and non_finite) or (
            str(lean).endswith("domain") and nan
        ):
            return RAISED, RAISED
        raise
    return got, expected


# --------------------------------------------------------------------------
# Upstream ibis-substrait's mistakes stay fixed


def functions(plan: dict) -> dict[int, str]:
    return {
        e["extensionFunction"]["functionAnchor"]: e["extensionFunction"]["name"]
        for e in plan["extensions"]
    }


def root(expr: ibis.Table) -> dict:
    return to_substrait(expr)["relations"][0]["root"]["input"]


t = T


def test_integer_division_is_division_of_doubles():
    plan = to_substrait(t.select(x=t.qty / 2))
    (call,) = plan["relations"][0]["root"]["input"]["project"]["expressions"]
    assert functions(plan)[call["scalarFunction"]["functionReference"]] == "divide"
    for arg in call["scalarFunction"]["arguments"]:
        assert arg["value"]["cast"]["type"] == {"fp64": {"nullability": "NULLABILITY_NULLABLE"}}


def test_where_filters_the_measure():
    (m,) = root(t.group_by("name").aggregate(s=t.qty.sum(where=t.flag)))["aggregate"]["measures"]
    assert "filter" in m


def test_sort_keys_keep_their_null_placement():
    def direction(key: ibis.Deferred | str) -> str:
        return root(t.order_by(key))["sort"]["sorts"][0]["direction"]

    assert direction("qty") == "SORT_DIRECTION_ASC_NULLS_LAST"
    assert direction(ibis.desc("qty", nulls_first=True)) == "SORT_DIRECTION_DESC_NULLS_FIRST"


@settings(max_examples=25, deadline=None)
@given(t=t_rows())
def test_mixed_comparisons_promote_the_integer(t):
    """`qty > amount` compares as doubles (the DataFusion-produced plan of
    Ibis's SQL once compared an integer with a double's code: #16)."""
    expr = T.filter(T.qty > T.amount).select("id", "qty", "amount")
    cond = root(expr)["project"]["input"]["filter"]["condition"]
    left = cond["scalarFunction"]["arguments"][0]["value"]
    assert left["cast"]["type"] == {"fp64": {"nullability": "NULLABILITY_NULLABLE"}}
    con = connect()
    con.create("t", T.schema(), t)
    out = duckdb_ibis(con, expr)
    rows = list(zip(*(c.to_pylist() for c in out.columns), strict=True))
    plan = inline_tables(to_substrait(expr), {"t": t})
    got = lean_values(json.dumps(plan))
    schema = expr.schema()
    assert canonical(normalize(got, schema, lean=True)) == canonical(
        normalize(rows, schema, lean=False)
    )


@pytest.mark.parametrize("how", ["any", "all"])
@settings(
    max_examples=15, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(t=t_rows())
def test_drop_null_of_no_column(how, t):
    """#2155: `drop_null([])` tests no column: `any` keeps every row, `all` none (Ibis's
    `test_drop_null_table[empty-any]` and `[empty-all]`), as DuckDB does."""
    expr = T.select("id", "qty", "amount").drop_null([], how=how)
    con = connect()
    con.create("t", T.schema(), t)
    rows = list(zip(*(c.to_pylist() for c in duckdb_ibis(con, expr).columns), strict=True))
    assert len(rows) == (len(t) if how == "any" else 0)
    got = lean_values(json.dumps(inline_tables(to_substrait(expr), {"t": t})))
    schema = expr.schema()
    assert canonical(normalize(got, schema, lean=True)) == canonical(
        normalize(rows, schema, lean=False)
    )


def test_timestamp_literals_are_not_local_time():
    expr = t.filter(t.ts > ibis.timestamp("2024-01-01 00:00:00"))
    cond = root(expr)["filter"]["condition"]
    lit = cond["scalarFunction"]["arguments"][1]["value"]["literal"]
    assert lit["precisionTimestamp"]["value"] == str(1_704_067_200 * 10**6)


@pytest.mark.parametrize(
    ("build", "message"),
    [
        (lambda: t.select(x=t.qty.cast("uint8")), "unsigned"),
        (lambda: t.sample(0.5), "Sample"),
        # #1923, by design: a substring's length is a constant.
        (lambda: t.select(x=t.name.substr(0, t.qty)), "length that comes from a column"),
    ],
)
def test_what_lean_does_not_model_is_refused(build, message):
    with pytest.raises(Unsupported, match=message):
        to_substrait(build())


# A correlated scalar subquery of aggregates reads a left join with them
# grouped by the keys (#813), as the SQL lift's (#3119, ruling 388).
CORRELATED_T = [
    (1, "ada", 2.0, 3, EPOCH, None),
    (2, "ada", 4.0, None, EPOCH, None),
    (3, "bob", 1.0, 5, EPOCH, None),
    (4, "cy", 7.0, 1, EPOCH, None),
    (5, None, 9.0, 2, EPOCH, None),
]
CORRELATED_U = [("ada", "north"), ("ada", "south"), ("bob", None), (None, "north")]


def correlated_rows(expr: ibis.Table) -> list[tuple]:
    plan = inline_tables(to_substrait(expr), {"t": CORRELATED_T, "u": CORRELATED_U})
    return sorted(lean_values(json.dumps(plan)), key=repr)


def test_a_correlated_count_of_no_rows_is_zero():
    # cy and the NULL name match no row of u: COUNT(*) over no rows is 0, not
    # the NULL the left join gives them.
    n = U.filter(U.name == t.name).count()
    got = correlated_rows(t.select("id", n=n, more=n + 1))
    assert got == [(1, 2, 3), (2, 2, 3), (3, 1, 2), (4, 0, 1), (5, 0, 1)]


def test_a_correlated_mean_and_min_read_each_rows_key():
    p = t.view()
    above = t.filter(t.amount > p.filter(p.name == t.name).amount.mean().as_scalar())
    assert correlated_rows(above.select("id")) == [(2,)]
    # The subquery's own predicate filters before grouping: a key whose rows
    # it drops reads NULL.
    least = t.select("id", m=p.filter(p.name == t.name, p.id != 3).qty.min())
    assert correlated_rows(least) == [(1, 3), (2, 3), (3, None), (4, 1), (5, None)]


def test_a_correlated_integer_sum_verifies_with_its_hint():
    # The hint for an integer SUM verifies its argument alone; over a
    # correlated subquery's filter that read the outer table, and refused.
    p = t.view()
    g = p.filter(p.name == t.name)
    report = verify(t.filter(t.qty > g.qty.sum().as_scalar()))
    assert report.verdict == "proved_with_checks"
    assert "SUM of `qty`" in str(report)


@pytest.mark.parametrize(
    ("build", "message"),
    [
        (lambda p: t.filter(t.amount > p.filter(p.qty < t.qty).amount.mean()), "only an equality"),
        (lambda p: t.filter(t.qty > p.filter(p.amount == t.amount).qty.max()), "key of DOUBLE"),
        (
            lambda p: t.filter(t.qty > p.filter(p.name == t.name).name.first().length()),
            "count, sum, mean, min and max",
        ),
        (
            lambda p: t.select(
                "id", w=(t.qty + p.filter(p.name == t.name).qty.max().as_scalar()).cumsum()
            ),
            "inside an aggregate or a window",
        ),
        (
            lambda p: t.filter(
                (U.name == t.name).any(), t.qty > p.filter(p.name == t.name).qty.max()
            ),
            "beside a correlated EXISTS",
        ),
    ],
)
def test_a_correlated_scalar_subquery_of_another_shape_is_refused(build, message):
    with pytest.raises(Unsupported, match=message) as e:
        to_substrait(build(t.view()))
    assert "aggregate it per key and join it" in str(e.value)


def test_a_plan_that_reads_no_table_runs_on_duckdb_and_polars_refuses_it():
    # A relation without columns keeps its row (#1916): DuckDB's SQL writes a
    # column nothing reads; a Polars frame without columns has no rows.
    import sverify as sv

    report = sv.verify(ibis.literal([1, 2, 3]).length().name("n").as_table())  # pyrefly: ignore
    con = connect()
    assert report.run(con, engine="duckdb").to_pylist() == [{"n": 3}]
    with pytest.raises(Exception, match="relation without columns"):
        report.run(con, engine="polars")


def test_a_timestamp_of_integer_columns_is_duckdbs_make_timestamp():
    # #1928: hours 0 to 24, minutes 0 to 59, seconds 0 to 60, at most a day;
    # NULL for a NULL; an error otherwise, in both.
    cols = ["y", "m", "d", "h", "mi", "s"]
    good = [
        (2024, 2, 29, 23, 59, 59), (2024, 2, 29, 24, 0, 0), (2024, 2, 29, 23, 59, 60),
        (2024, 12, 31, 0, 0, 0), (1999, 1, 1, 12, 30, 15), (2024, 2, 29, None, 0, 0),
    ]  # fmt: skip
    bad = [
        (2024, 2, 29, 24, 0, 1), (2024, 2, 29, 0, 60, 0), (2024, 2, 29, 0, 0, 61),
        (2024, 2, 29, -1, 0, 0), (2024, 2, 29, 0, 0, -1), (2024, 2, 30, 0, 0, 0),
    ]  # fmt: skip
    tab = ibis.table({c: "int64" for c in cols}, name="ts_parts")
    expr = tab.select(x=ibis.timestamp(*(tab[c] for c in cols)))

    def run(rows):
        con = connect()
        con.create("ts_parts", tab.schema(), rows)
        plan = inline_tables(to_substrait(expr), {"ts_parts": rows})
        return con, plan

    con, plan = run(good)
    want = [
        r[0] for r in zip(*(c.to_pylist() for c in duckdb_ibis(con, expr).columns), strict=True)
    ]
    got = [r[0] for r in lean_values(json.dumps(plan))]
    schema = expr.schema()
    assert canonical(normalize([(g,) for g in got], schema, lean=True)) == canonical(
        normalize([(w,) for w in want], schema, lean=False)
    )
    for row in bad:
        con, plan = run([row])
        with pytest.raises(LeanRaised):
            lean_values(json.dumps(plan))
        with pytest.raises(Exception, match="out of range"):
            duckdb_ibis(con, expr)


def test_a_column_of_months_or_years_moves_a_date_as_duckdb_does():
    # #1925: the day is cut to the month's length, a timestamp keeps its time.
    import datetime as D

    tab = ibis.table({"d": "date", "ts": "timestamp", "n": "int64"}, name="tm")
    rows = [
        (D.date(2024, 1, 31), D.datetime(2024, 1, 31, 13, 5, 6, 7), 1),
        (D.date(2024, 3, 31), D.datetime(2024, 3, 31, 1), -1),
        (D.date(2023, 12, 31), D.datetime(2023, 12, 31, 23), 2),
        (D.date(2024, 2, 29), D.datetime(2024, 2, 29), 12),
        (D.date(2024, 2, 29), D.datetime(2024, 2, 29), -12),
        (D.date(2000, 5, 15), D.datetime(2000, 5, 15), -30),
        (D.date(2000, 5, 15), None, None),
    ]  # fmt: skip
    con = connect()
    con.create("tm", tab.schema(), rows)
    cases = {
        "d + n months": tab.d + tab.n.as_interval("M"),
        "d + n years": tab.d + tab.n.as_interval("Y"),
        "d - n months": tab.d - tab.n.as_interval("M"),
        "ts + n months": tab.ts + tab.n.as_interval("M"),
        "ts - n years": tab.ts - tab.n.as_interval("Y"),
    }
    for name, value in cases.items():
        expr = tab.select(x=value)
        plan = inline_tables(to_substrait(expr), {"tm": rows})
        got = [r[0] for r in lean_values(json.dumps(plan))]
        want = duckdb_ibis(con, expr).columns[0].to_pylist()

        unit = 86_400_000_000 if name.startswith("d ") else 1
        codes = [
            None
            if v is None
            else (v - D.datetime(1970, 1, 1)) // D.timedelta(microseconds=1) // unit
            for v in want
        ]
        assert codes == got, name


def test_a_date_part_of_a_constant_computed_from_literals():
    # #1927: `iso_year` of a literal date is the date part of a constant sum,
    # whose kind is its operation's (the checker took it for no date).
    import datetime as D

    lit = ibis.literal(D.date(2024, 12, 30))
    report = __import__("sverify").verify(lit.iso_year().name("x").as_table())  # pyrefly: ignore
    assert report.run(connect(), engine="duckdb").to_pylist() == [{"x": 2025}]


def test_find_in_set_of_null_is_null_as_on_ibis_duckdb():
    """`find_in_set` is Ibis's DuckDB SQL: the first equal value's index, -1 if
    absent, NULL for a NULL needle, which a NULL value does not find (#2688)."""
    import duckdb
    import pyarrow as pa

    from sverify._lean_eval import inline_tables, lean_values
    from sverify.ibis_substrait import to_substrait_json

    t = ibis.table({"s": "string"}, name="t")
    e = t.select(a=t.s.find_in_set(["ABC", None, "hello"]))
    rows = [("hello",), (None,), ("zz",), ("ABC",)]
    dc = duckdb.connect()
    dc.register("t", pa.table({"s": [r[0] for r in rows]}))
    want = [r["a"] for r in ibis.duckdb.from_connection(dc).to_pyarrow(e).to_pylist()]
    got = [
        r[0]
        for r in lean_values(
            json.dumps(inline_tables(json.loads(to_substrait_json(e)), {"t": rows}))
        )
    ]
    assert got == want == [2, None, -1, 0]
