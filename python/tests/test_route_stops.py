"""A run may stop at a limit of its engine although every declared condition holds, and then the
route to the engine lists the check (#6141, ruling 578). `sverify._stops` has each such check once:
these tests walk it."""

import importlib
import json

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from sverify import routes
from sverify._lean_eval import inline_tables, lean_values
from sverify._stops import INFINITE, NAN, POSITION, STOPS, WIDE_PRODUCT, route_line
from sverify.contracts import decode_double
from sverify.engine import substrait_json
from sverify.io import DeltaSink, StaticSource

ENGINES = ["duckdb", "polars", "spark"]
BIG = 1.7e308
WIDE = ["d BETWEEN -1.7e308 AND 1.7e308"]
UNIT = ["d BETWEEN 0 AND 1", "e BETWEEN 0 AND 1"]
TINY = {"d": [1e-170, 2e-170, 4e-170], "e": [1e-170, 3e-170, 4e-170]}
NINES = "9" * 38
#: The variance of 40 of them is 9e306, and the sum of their squared deviations 3.6e308.
SPREAD = ["d BETWEEN -3e153 AND 3e153", "e BETWEEN -3e153 AND 3e153"]
APART = {"d": [-3e153, 3e153] * 20, "e": [-3e153, 3e153] * 20}

LISTS = pa.list_(pa.int64())
SCHEMA = pa.schema(
    [
        ("d", pa.float64()),
        ("e", pa.float64()),
        ("m", pa.decimal128(38, 0)),
        ("n", pa.decimal128(19, 0)),
        ("w", pa.decimal128(34, 0)),
        ("l", LISTS),
        ("k", LISTS),
    ]
)


def decimal_mean(schema: pa.Schema = SCHEMA) -> ibis.Table:
    """DuckDB's own `avg` of a decimal is a double, and Ibis's is a decimal."""
    t = ibis.table(ibis.Schema.from_pyarrow(schema), name="t")
    return t.aggregate(x=t.w.mean())


#: The checks that one engine alone writes, by kind.
ONLY = {
    NAN: ["polars"],
    "subnormal divisor": [],  # an engine from outside that divides by the reciprocal (#6687)
    "quantile count beyond 10^14": ["duckdb"],
    WIDE_PRODUCT: ["polars"],
    POSITION: ["duckdb"],
}


def mean(tail: str) -> str:
    return f"SELECT {tail} AS x FROM (SELECT avg(d) AS a FROM t)"


#: For each check a query whose route lists it, the conditions on its columns, and data that meets
#: them on which the run stops; None for the engine's own result of an operation, which passes the
#: largest double only by a rounding of an uncapped mean (`test_partial_functions`).
CASES: dict[tuple[str, str], tuple[str | ibis.Table, list[str], dict | None]] = {
    (INFINITE, "avg"): ("SELECT avg(d) AS x FROM t", WIDE, {"d": [BIG, BIG]}),
    # Finite for the 2^63 rows of the model, which no theorem on the order of a sum reaches.
    (INFINITE, "sum"): ("SELECT sum(d) AS x FROM t", ["d BETWEEN 0 AND 10"], None),
    (INFINITE, "variance"): ("SELECT var_pop(d) AS x FROM t", SPREAD, APART),
    (INFINITE, "covariance"): ("SELECT covar_pop(d, e) AS x FROM t", SPREAD, APART),
    # No data found on which Polars's own sums end in a NaN and not in an infinity.
    (NAN, "variance"): ("SELECT var_pop(d) AS x FROM t", SPREAD, None),
    (NAN, "covariance"): ("SELECT covar_pop(d, e) AS x FROM t", SPREAD, None),
    (INFINITE, "corr"): ("SELECT corr(d, e) AS x FROM t", UNIT, TINY),
    (INFINITE, "add"): (mean("a + 1.6e308"), ["d BETWEEN 0 AND 1e307"], None),
    (INFINITE, "subtract"): (mean("a - 1.6e308"), ["d BETWEEN -1e307 AND 0"], None),
    (INFINITE, "multiply"): (mean("a * 1e18"), ["d BETWEEN 0 AND 1e290"], None),
    (INFINITE, "divide"): (mean("1.0 / a"), ["d BETWEEN 1 AND 1e300"], None),
    # No range shows a power finite, so the report names each one, and no route does.
    (INFINITE, "power"): (mean("power(a, 2.0)"), ["d BETWEEN 0 AND 10"], None),
    (INFINITE, "exp"): (mean("exp(a)"), ["d BETWEEN 0 AND 400"], None),
    ("subnormal divisor", "divide"): (
        "SELECT d / e AS x FROM t",
        ["d BETWEEN 0 AND 1000000", "e > 0", "e <= 1000000"],
        {"d": [0.0, 2.0], "e": [5e-324, 1.0]},
    ),
    ("quantile count beyond 10^14", "quantile_cont"): (
        "SELECT quantile_cont(d, 0.3) AS x FROM t",
        ["d BETWEEN 0 AND 10"],
        {"d": [1.0, 2.0, 3.0]},
    ),
    (POSITION, "list_position"): (
        "SELECT list_position(l, 3) AS x FROM t",
        [],
        {"l": [[1, 2, 3]]},
    ),
    (POSITION, "list order"): (
        "SELECT l < k AS x FROM t",
        [],
        {"l": [[1, 2, 3]], "k": [[1, 2, 4]]},
    ),
    ("SUM overflow", "decimal sum"): (
        "SELECT sum(m) AS x FROM t",
        [],
        # Polars sums per thread: among a few rows, no partial sum may leave 128 bits.
        {"m": [NINES] * 500 + [f"-{NINES}"] * 500},
    ),
    (WIDE_PRODUCT, "avg"): (decimal_mean(), [], {"w": [f"{9 * 10**33}"]}),
    # 9.5e18 squared is 9.025e37, of 38 digits and past 2^126.
    (WIDE_PRODUCT, "multiply"): (
        "SELECT n * n AS x FROM t",
        [],
        {"n": [f"{95 * 10**17}"]},
    ),
}


def table(data: dict) -> pa.Table:
    """The test's table, NULL in a column that `data` leaves out."""
    n = len(next(iter(data.values())))
    text = {c: data.get(c, [None] * n) for c in SCHEMA.names}
    read = {f.name: pa.string() if pa.types.is_decimal(f.type) else f.type for f in SCHEMA}
    return pa.table({c: pa.array(text[c], read[c]) for c in SCHEMA.names}).cast(SCHEMA)


def verified(sql: str | ibis.Table, requires: list, **options) -> sv.Report:
    return sv.verify(
        sql, tables={"t": SCHEMA}, requires={"t": requires}, counterexamples=0, **options
    )


def listed(
    sql: str | ibis.Table, requires: list, engine: str = "duckdb", **options
) -> tuple[str, ...]:
    route = routes.choose(verified(sql, requires, **options), engine)
    assert not route.refused, route.why
    return route.kept_checks


def test_every_check_of_the_table_has_a_case():
    assert set(CASES) == set(STOPS)


def test_every_check_of_polars_alone_has_an_entry():
    """The issues that Polars's runs name and the portable semantics doesn't have. A sum's or a
    statistic's in SQL names its entry where it is written (`agg_finite`)."""
    pytest.importorskip("sverify_polars")
    from sverify._lean_tables import export
    from sverify_polars.expr import ALL_GUARDS, InfiniteAggregate

    own = ALL_GUARDS - {i["name"] for i in export("issues")}
    kinds = {INFINITE if name == InfiniteAggregate.issue else name for name in own}
    assert kinds <= {kind for kind, _ in STOPS}


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("stop", STOPS, ids=" ".join)
def test_a_route_lists_the_check_and_a_run_stops_on_it(stop, engine, monkeypatch):
    pytest.importorskip(f"sverify_{engine}")
    sql, requires, data = CASES[stop]
    report = verified(sql, requires)
    assert report.verdict is not sv.Verdict.UNPROVED
    route = routes.choose(report, engine)
    if stop[0] == POSITION and engine != "duckdb":
        assert route.refused
        return
    if stop[1] == "power":  # Spark's route refuses it
        assert [i.kind for i in report.assumed] == [INFINITE]
        assert route_line(*stop) not in route.kept_checks
        return
    if stop == (WIDE_PRODUCT, "avg") and engine == "spark":  # rounds a step past 32 integer digits
        assert "decimal division" in route.why
        assert route.refused
        return
    assert not route.refused, route.why
    applies = engine in ONLY.get(stop[0], ENGINES)
    assert (route_line(*stop) in route.kept_checks) == applies
    if not applies or data is None:
        return
    assert route_line(*stop) in str(route)
    if stop[1] == "quantile_cont":
        # No test holds 10^14 rows.
        monkeypatch.setattr(importlib.import_module("sverify_duckdb.dialect"), "QUANTILE_ROWS", 2)
    if stop[0] == POSITION:
        # Nor a list that long.
        monkeypatch.setattr(importlib.import_module("sverify_duckdb.dialect"), "POSITIONS", 2)
    con = sv.connect("duckdb")
    con.put("t", table(data))
    with pytest.raises(Exception) as raised:
        report.run(con, engine)
    if stop[0] == "SUM overflow":  # the engine's own error
        assert "overflow" in str(raised.value).lower()
    else:
        assert STOPS[stop] in str(raised.value)


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize(
    ("sql", "requires"),
    [
        ("SELECT avg(d) AS x FROM t", ["d BETWEEN 0 AND 10", sv.max_rows(1000)]),
        ("SELECT d / 2.0 AS x FROM t", ["d BETWEEN 0 AND 10"]),
        ("SELECT d / e AS x FROM t", ["d BETWEEN 0 AND 10", "e BETWEEN 1 AND 10"]),
        ("SELECT CASE WHEN e > 1 THEN d / e END AS x FROM t", ["d BETWEEN 0 AND 10"]),
        ("SELECT sum(CAST(d AS DECIMAL(18, 2))) AS x FROM t", ["d BETWEEN 0 AND 10"]),
        ("SELECT quantile_cont(d, 0.5) AS x FROM t", ["d BETWEEN 0 AND 10"]),
        ("SELECT quantile_cont(d, 0.3) AS x FROM t", ["d BETWEEN 0 AND 10", sv.max_rows(1000)]),
        ("SELECT n * n AS x FROM t", ["n BETWEEN 0 AND 9000000000000000000"]),
        ("SELECT m * CAST(0.5 AS DECIMAL(2, 1)) AS x FROM t", ["m BETWEEN 0 AND 1000"]),
        ("SELECT w > 0.0005 AS x FROM t", []),  # brought to one scale by the checker alone
    ],
    ids=[
        "capped mean",
        "constant",
        "range",
        "case",
        "narrow decimal",
        "median",
        "capped quantile",
        "bounded square",
        "bounded product",
        "compared at one scale",
    ],
)
def test_a_check_that_cannot_fire_is_not_listed(sql, requires, engine):
    pytest.importorskip(f"sverify_{engine}")
    assert listed(sql, requires, engine) == ()


@pytest.mark.parametrize("digits", [33, 34])
def test_a_decimal_average_stops_past_126_bits_on_polars(digits):
    """#5482: the checker's quotient is proved up to `(2^126 - 1) // 10^4`, and a type of 33 digits
    ends below that."""
    pytest.importorskip("sverify_polars")
    schema = pa.schema([("w", pa.decimal128(digits, 0))])
    report = sv.verify(decimal_mean(schema), counterexamples=0)
    wide = route_line(WIDE_PRODUCT, "avg")
    last = (2**126 - 1) // 10**4
    assert last == 8507059173023461586584365185794205

    def run(value: int, engine: str) -> list:
        con = sv.connect("duckdb")
        con.put("t", pa.table({"w": pa.array([f"{value}"], pa.string())}).cast(schema))
        return pa.table(report.run(con, engine)).column("x").to_pylist()

    assert (wide in routes.choose(report, "polars").kept_checks) == (digits == 34)
    if digits == 33:
        assert run(10**33 - 1, "polars") == [10**33 - 1]
        return
    assert run(last, "polars") == [last]
    assert run(last + 1, "duckdb") == [last + 1]
    with pytest.raises(Exception, match="the average is at most") as raised:
        run(last + 1, "polars")
    assert type(raised.value).__name__ == "WideProduct"


@pytest.mark.parametrize(
    ("sql", "requires"),
    [
        ("SELECT list_position(l, 3) AS x FROM t", ["len(l) < 100"]),
        ("SELECT list_position([1, 2, 3], 3) AS x FROM t", []),
        ("SELECT CASE WHEN len(l) < 100 THEN list_position(l, 3) END AS x FROM t", []),
        # The shorter list bounds the position of the first difference.
        ("SELECT l < k AS x FROM t", ["len(k) < 100"]),
        ("SELECT d < e AS x FROM t", []),
        ("SELECT list_contains(l, 3) AS x FROM t", []),
    ],
    ids=["length", "literal", "case", "one short list", "numbers", "contains"],
)
def test_a_position_that_fits_is_not_listed(sql, requires):
    assert listed(sql, requires) == ()


@pytest.mark.parametrize("fn", ["greatest", "least"])
def test_the_greater_of_two_lists_lists_their_order(fn):
    line = route_line(POSITION, "list order")
    assert listed(f"SELECT {fn}(l, k) AS x FROM t", []) == (line,)


@pytest.mark.parametrize("engine", ENGINES)
def test_a_check_the_marks_leave_written_is_listed(engine):
    """#5425: the marks don't read the row cap, so the product's check is written."""
    pytest.importorskip(f"sverify_{engine}")
    sql = "SELECT s * 1e18 AS x FROM (SELECT sum(d) AS s FROM t)"
    report = verified(sql, ["d BETWEEN 0 AND 1e280", sv.max_rows(1000)])
    assert report.verdict is sv.Verdict.PROVED
    if engine != "polars":
        assert INFINITE in report.to_sql(engine)
    assert routes.choose(report, engine).kept_checks == (route_line(INFINITE, "multiply"),)


@pytest.mark.parametrize("engine", ENGINES)
def test_a_sum_that_fits_may_stop_on_a_partial_sum(engine):
    """The report assumes that the exact sum stays finite, which the data meets, and the run needs
    more: the route says so."""
    pytest.importorskip(f"sverify_{engine}")
    report = verified("SELECT sum(d) AS x FROM t", WIDE)
    assert [i.kind for i in report.assumed] == [INFINITE]
    assert routes.choose(report, engine).kept_checks == (route_line(INFINITE, "sum"),)
    con = sv.connect("duckdb")
    con.put("t", table({"d": [BIG, BIG, -BIG]}))
    # The check of the assumption before the run adds the values as the run does.
    with pytest.raises(Exception, match=rf"{INFINITE}|sum\(d\) stays finite"):
        report.run(con, engine)


@pytest.mark.parametrize("window", ["", " OVER ()"], ids=["group", "window"])
def test_under_an_engines_own_rules_the_route_has_the_check(window):
    """The run writes the same check, and no issue of the report names it: the average has a
    value under DuckDB's rules as sverify states them, which the running sum can't reach."""
    sql = f"SELECT avg(d){window} AS x FROM t"
    report = verified(sql, WIDE, semantics="duckdb")
    assert report.verdict is sv.Verdict.PROVED
    assert not report.assumed
    route = routes.choose(report, "duckdb")
    assert route.taken == "native"
    assert route.kept_checks == (route_line(INFINITE, "avg"),)
    con = sv.connect("duckdb")
    con.put("t", table({"d": [BIG, BIG]}))
    plan = json.loads(substrait_json(con, sql, "duckdb"))
    rows = [(BIG, *[None] * (len(SCHEMA) - 1))] * 2
    codes = lean_values(json.dumps(inline_tables(plan, {"t": rows})), codes=True)
    assert {decode_double(v) for (v,) in codes} == {BIG}
    with pytest.raises(Exception, match=STOPS[INFINITE, "avg"]):
        report.run(con, "duckdb")


def test_under_an_engines_own_rules_no_operation_is_listed():
    """DuckDB lets the infinity of a product through, so the run doesn't check it."""
    sql, requires, _ = CASES[INFINITE, "multiply"]
    assert route_line(INFINITE, "multiply") in listed(sql, requires)
    report = verified(sql, requires, semantics="duckdb")
    assert routes.choose(report, "duckdb").kept_checks == (route_line(INFINITE, "avg"),)
    assert report.to_sql("duckdb").count("overflow to infinity") == 1


@pytest.mark.parametrize("window", ["", " OVER ()"], ids=["group", "window"])
@pytest.mark.parametrize("fn", ["var_samp", "stddev_pop", "stddev_samp"])
@pytest.mark.parametrize("engine", ENGINES)
def test_every_variance_lists_its_sums(fn, window, engine):
    pytest.importorskip(f"sverify_{engine}")
    report = verified(f"SELECT {fn}(d){window} AS x FROM t", SPREAD)
    assert route_line(INFINITE, "variance") in routes.choose(report, engine).kept_checks
    con = sv.connect("duckdb")
    con.put("t", table(APART))
    with pytest.raises(Exception, match=STOPS[INFINITE, "variance"]):
        report.run(con, engine)


def test_a_variance_says_what_its_run_needs():
    report = verified("SELECT var_pop(d) AS x FROM t", SPREAD)
    assert STOPS[INFINITE, "variance"] in str(report)


@pytest.mark.parametrize("value", ["(d + 1) * 2", "(d + 1) * 2 + 3"])
def test_a_variance_of_an_expression_is_on_the_route(value):
    """The report's issue names the expression alone."""
    sql = f"SELECT var_pop({value}) AS x FROM t"
    assert route_line(INFINITE, "variance") in listed(sql, SPREAD)


def test_a_correlation_says_what_its_run_needs():
    """#5221: the report's sentence has the route's words."""
    report = verified("SELECT corr(d, e) AS x FROM t", UNIT)
    assert STOPS[INFINITE, "corr"] in str(report)


@pytest.mark.parametrize("semantics", ["portable", "polars"])
def test_a_subnormal_divisor_is_no_stop_on_polars(semantics):
    """Ruling 673, amendment A: the run has no guard for one, so no route names it, also under
    Polars's own semantics, which keeps the reciprocal's bound."""
    pytest.importorskip("sverify_polars")
    con = sv.connect("duckdb")
    con.put("t", pa.table({"d": [1e-300, 0.0, 5e-324]}))
    query = con.table("t").select(q=_.d / 1e-310)
    report = sv.verify(query, requires={"t": [_.d.between(0.0, 1e-5)]}, semantics=semantics)
    route = report.route("polars")
    assert not route.refused and route.kept_checks == (), route
    got = report.run(con, "polars").column("q").to_pylist()
    assert sorted(got) == [0.0, 5e-324 / 1e-310, 1e-300 / 1e-310]


def test_a_stored_node_lists_the_check_of_its_query(tmp_path):
    source = StaticSource(pa.table({"d": [1.0, 3.0]}), name="t")
    means = sv.transform(requires={"t": [_.d.between(-BIG, BIG)]})(means_of)
    done = means(source).write(DeltaSink(tmp_path / "means")).refresh(engine="duckdb")
    route = done.nodes[-1].route
    assert route is not None
    assert route.kept_checks == (route_line(INFINITE, "avg"),)


def means_of(t):
    return t.aggregate(x=t.d.mean())


@pytest.mark.parametrize("beside", [False, True], ids=["alone", "beside a product"])
def test_a_route_lists_a_check_inside_a_lambda(beside):
    """#6655: a check inside a lambda was listed only where another column kept one too. A
    division stops where the portable semantics does, since it is exact (#6687)."""
    pytest.importorskip("sverify_polars")
    t = ibis.table({"l": "array<float64>", "d": "float64"}, name="t")
    exp = t.l.map(lambda e: ibis.least(e, 709.782712893384).exp() * 1.0)  # pyrefly: ignore
    inverse = t.l.map(lambda e: ibis.ifelse(e > 0, 1.0 / e, 0.0))  # pyrefly: ignore
    more = {"p": t.d * 2.0} if beside else {}
    for x, stops in ((exp, (route_line(INFINITE, "multiply"),)), (inverse, ())):
        report = sv.verify(t.select(x=x, **more), counterexamples=0)
        route = routes.choose(report, "polars")
        assert not route.refused, route.why
        assert tuple(s for s in route.kept_checks if "infinity" in s) == stops
    con = sv.connect("duckdb")
    con.put("t", pa.table({"l": pa.array([[1e-310, 1.0]], pa.list_(pa.float64())), "d": [1.0]}))
    with pytest.raises(sv.errors.PreconditionError, match="stays finite"):
        report.run(con, "polars")
