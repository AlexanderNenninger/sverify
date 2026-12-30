"""The fresh-eyes review's findings (#655), one test each: unproved plans
refused, doubles into a sink within the plan's bound by default, and
reports and refusals in the user's terms."""

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _engines import PROFILED
from _pipelines import make_orders
from sverify import routes
from sverify.errors import PreconditionError, RouteError, UnverifiedRunWarning
from sverify.io import DeltaSink
from sverify.plan_json import Unsupported


@pytest.fixture
def con():
    c = sv.connect()
    c.put(
        "t",
        pa.table(
            {
                "k": ["a", "a", "b"],
                "x": [1.0, 2.0, 3.0],
                "qty": [1, 2, 0],
                "total": [10, 20, 30],
                "s": ["x1", "y2", "z3"],
            }
        ),
    )
    return c


# -- unproved runs ------------------------------------------------------------


def test_an_unproved_run_is_refused_in_user_terms(con) -> None:
    t = con.table("t")
    report = sv.verify(t.group_by("k").aggregate(s=t.x.sum()))
    assert report.verdict == sv.Verdict.UNPROVED
    with pytest.raises(
        RouteError,
        match=r"refused on duckdb: not verified: may fail: domain error: sum\(x\) "
        r"\(see report.errors\); run\(\.\.\., unverified=True\) runs it anyway",
    ):
        report.run(con)


@sv.transform(ensures=[_.big > 100], on_unproved="warn")
def sums(orders):
    return orders.select("id", big=orders.amount.clip(0, 10))


def test_on_unproved_warn_refreshes_unverified(tmp_path) -> None:
    """#690: `on_unproved="warn"` needs no second opt-in at refresh."""
    orders = make_orders(tmp_path / "orders", [(1, "ada", 5)])
    with pytest.warns(UserWarning):
        node = sums(orders)
    with pytest.warns(
        UnverifiedRunWarning,
        match=r"refreshing sums on duckdb unverified \(on_unproved='warn'\): not verified: "
        r"ensures big > 100 is not proved",
    ):
        out = node.refresh()
    assert out["sums"].route is not None and out["sums"].route.taken == "unverified"
    assert "route on duckdb: unverified: not verified" in str(out)


# -- doubles into a sink ------------------------------------------------------


#: Amounts up to `2^43` over 1000 rows: `N · M > 2^52`, so engines may differ
#: in the mean's last bits (below it, a mean of integers is exact, #1608).
BIG = 2**43


@sv.transform(requires={"orders": [_.amount >= 0, _.amount <= BIG, sv.max_rows(1000)]})
def mean(orders):
    return orders.group_by("customer").aggregate(m=orders.amount.cast("float64").mean())


@pytest.mark.polars_uninspectable
@pytest.mark.parametrize("engine", PROFILED)
def test_a_mean_into_a_sink_needs_no_settings(tmp_path, engine) -> None:
    orders = make_orders(tmp_path / "orders", [(1, "ada", 5), (2, "ada", 7)])
    node = mean(orders).write(DeltaSink(str(tmp_path / "m")))
    out = node.refresh(engine=engine)
    route = out["m"].route
    assert route is not None and route.taken == "translated"
    assert node.to_arrow().to_pylist() == [{"customer": "ada", "m": 6.0}]


def test_exact_doubles_into_a_sink_are_asked_for(tmp_path) -> None:
    orders = make_orders(tmp_path / "orders", [(1, "ada", 5)])
    node = mean(orders).write(DeltaSink(str(tmp_path / "m"), reproducible=sv.equivalent()))
    with pytest.raises(
        RouteError,
        match=r"mean \(stored as m\): a rerun must give the same result: .*"
        r"pass reproducible=sv.equivalent\(floats=sv.within\(rel=",
    ):
        node.refresh(engine="polars")


def test_a_postcondition_on_a_double_keeps_it_exact_unless_every_engine_meets_it() -> None:
    """`_.m >= 0` holds of every value within the mean's bound and of its sign,
    so it runs (#1045). `_.m <= BIG` is proved of the reference's mean, the
    exact mean rounded once (D25, #1160), but an engine's may exceed it by up
    to the bound (0.98), so the run asks for `sv.approx` or a stated
    tolerance. With room for the bound (`<= BIG + 2`) every engine meets it."""
    c = sv.connect()
    c.put("orders", pa.table({"id": [1], "customer": ["ada"], "amount": [5]}))
    o = c.table("orders")
    expr = o.group_by("customer").aggregate(m=o.amount.cast("float64").mean())
    req = {"orders": [_.amount >= 0, _.amount <= BIG, sv.max_rows(1000)]}
    sign = sv.verify(expr, requires=req, ensures=[_.m >= 0])
    assert sign.verdict == sv.Verdict.PROVED and sign.ensures[0].robust
    assert sign.run(c, "polars").num_rows == 1
    tight = sv.verify(expr, requires=req, ensures=[_.m <= BIG])
    assert tight.verdict == sv.Verdict.PROVED and not tight.ensures[0].robust
    with pytest.raises(RouteError, match=r"reads m.*sv.approx"):
        tight.run(c, "polars")
    room = sv.verify(expr, requires=req, ensures=[_.m <= BIG + 2])
    assert room.verdict == sv.Verdict.PROVED and room.ensures[0].robust


def test_the_plan_bound_level() -> None:
    plan = sv.equivalent(floats="plan")
    assert sv.equivalent().refines(plan)
    assert not plan.refines(sv.equivalent())
    assert not plan.refines(sv.equivalent(floats=sv.within(rel=1e-9)))
    # Each column's `ε` as the checker normalises it (`Realize.epsBounds`).
    bounds = {"abs": {"value": 1e-10, "proved": False}, "rel": {"value": 1e-13, "proved": False}}
    m = {"bounds": bounds, "unbounded": False, "why": None}
    k = {"bounds": {}, "unbounded": False, "why": None}
    assert routes.plan_bound({"m": m, "k": k}) == sv.within(abs=1e-10, rel=1e-13)
    unbounded = {"m": {"bounds": {}, "unbounded": True, "why": None}}
    assert routes.plan_bound(unbounded) is None


# -- inferred preconditions ---------------------------------------------------


def test_an_inferred_precondition_says_where_it_came_from(con) -> None:
    t = con.table("t")
    report = sv.verify(t.select(t.k, per=t.total // t.qty), on_inferred="ignore")
    assert (
        "requires t: _.qty.isnull() | (_.qty != 0) (inferred from total // qty)" in report.details()
    )
    with pytest.raises(
        PreconditionError,
        match=r"1 row\(s\) of t violate _.qty.isnull\(\) \| \(_.qty != 0\): "
        r"refused before the run\. The "
        r"precondition was inferred from `total // qty` \(division by zero otherwise\): "
        r"drop those rows before the transform, `t.filter\(_.qty.isnull\(\) \| \(_.qty != 0\)\)`",
    ):
        report.run(con)


# -- reports in the user's terms ----------------------------------------------


def test_issues_name_columns_and_operators(con) -> None:
    t = con.table("t")
    report = sv.verify(t.select(t.k, y=t.x / 0))
    text = report.details()
    assert "may fail: division by zero: x / 0" in text
    assert "it divides by the constant 0" in text
    # The error and the assumption about the same operation no longer both show.
    assert "assumes: x / 0" not in text
    sql = sv.verify("SELECT k, total * total AS y FROM t", tables={"t": t}, on_inferred="off")
    assert "overflow: total * total" in str(sql)


def test_the_and_or_hint_writes_out_the_guard(con) -> None:
    t = con.table("t")
    report = sv.verify(t.filter((t.qty != 0) & (t.total // t.qty > 1)))
    (hint,) = [h for h in report._hints if "AND or OR" in h]
    assert hint.startswith("`total // qty` is inside an AND or OR")
    assert "`ibis.cases((_.qty != 0, _.total // _.qty))`" in hint
    assert "D19" not in hint


def test_a_double_sum_names_its_cause(con) -> None:
    t = con.table("t")
    report = sv.verify(t.group_by("k").aggregate(s=t.x.sum()))
    assert (
        "may fail: domain error: sum(x) (NaN where x holds both +inf and -inf" in report.details()
    )


def test_null_and_key_hints(con) -> None:
    t = con.table("t")
    report = sv.verify(
        "SELECT k, qty FROM t WHERE qty IS NOT NULL",
        tables={"t": t},
        ensures=["qty > 3", sv.unique("k")],
    )
    text = report.details()
    assert "declare" not in text.split("ensures qty > 3")[1].split("\n")[0]
    assert "`k` comes from t.k: declare `sv.unique('k')` in the requires of 't'" in text
    # FALSE is possible too, so NOT NULL alone would not prove it (#655).
    nullable = sv.verify(t.select("k", "qty"), ensures=[_.qty > 3])
    assert "where qty is NULL" not in str(nullable)


# -- refusals that name functions ---------------------------------------------


def test_an_engine_refusal_names_the_users_function(con) -> None:
    t = con.table("t")
    report = sv.verify(t.select(m=t.s.hexdigest("md5")))
    # Polars has no digests (polars-string-functions-missing).
    with pytest.raises(
        RouteError,
        match=r"hexdigest\('md5'\) \(SQL md5\): Polars has no md5 .*run it with engine='duckdb' "
        r".*engines/polars/facts/polars-string-functions-missing\.json",
    ):
        report.run(con, "polars")


@pytest.mark.parametrize("engine", ["polars", "spark"])
def test_a_cast_of_a_string_column_is_refused_by_design(con, engine) -> None:
    """Ruling 373: DuckDB's parsing rules are a black box (#806), refused on the engines
    that parse by their own; the refusal names the cast and says it runs on DuckDB."""
    t = con.table("t")
    report = sv.verify(t.select(m=t.s.try_cast("int64")))
    with pytest.raises(
        RouteError,
        match=rf"a cast of a string column \(the black box try_varchar_bigint\) parses by "
        rf"DuckDB's rules \(#806\), which {engine.capitalize()} does not share; it runs on "
        rf"DuckDB: run it with engine='duckdb' \(ruling 373, .*issues/806\)",
    ):
        report.run(con, engine)
    # A constant string is folded by Lean and runs everywhere.
    assert sv.verify(t.select(m=ibis.literal("12").cast("int64"))).verdict == sv.Verdict.PROVED


def test_the_lift_quotes_the_sql(con) -> None:
    t = con.table("t")
    with pytest.raises(Unsupported, match=r"^TRANSLATE\(t.s, 'x', 'y'\) is not supported yet"):
        sv.verify("SELECT translate(s, 'x', 'y') AS m FROM t", tables={"t": t})


@pytest.mark.parametrize("call", ["random()", "uuid()", "current_timestamp(3)"])
def test_non_deterministic_sql_is_refused_as_such(con, call) -> None:
    """`now()` and `current_date` read the context (test_context.py)."""
    t = con.table("t")
    with pytest.raises(Unsupported, match="gives another value on every run"):
        sv.verify(f"SELECT {call} AS v FROM t", tables={"t": t})


@pytest.mark.parametrize(
    ("call", "clock"),
    [
        ("current_timestamp(3)", True),
        ("current_time", True),
        ("transaction_timestamp()", True),
        ("get_current_time()", True),
        ("random()", False),
        ("uuid()", False),
        ("gen_random_uuid()", False),
    ],
)
def test_a_refusal_says_whether_it_reads_the_clock(con, call: str, clock: bool) -> None:
    """A clock's value can come in as a constant, a random one cannot:
    `reads_clock` tells them apart, for a caller that has a constant to offer
    (sverify-dbt's `run_started_at`, #3681)."""
    t = con.table("t")
    with pytest.raises(Unsupported) as e:
        sv.verify(f"SELECT {call} AS v FROM t", tables={"t": t})
    assert e.value.reads_clock is clock, e.value.construct


def test_a_random_call_is_refused_before_an_unknown_one(con) -> None:
    """The lift refuses a run-dependent call wherever it stands, before an
    unknown call written ahead of it."""
    t = con.table("t")
    with pytest.raises(Unsupported, match="gives another value on every run"):
        sv.verify("SELECT no_such_fn(s) AS a, random() AS v FROM t", tables={"t": t})


# -- route classes and observations -------------------------------------------


@pytest.mark.polars_uninspectable
def test_a_route_names_its_class_and_observation(tmp_path) -> None:
    """Four classes (exact, observed, shim, refused); an observed route keeps
    the observation, the tolerance its plan's bound gives, and whether that
    bound is proved."""
    assert routes.CLASSES == ("exact", "observed", "shim", "refused")
    orders = make_orders(tmp_path / "orders", [(1, "ada", 5), (2, "ada", 7)])
    node = mean(orders)
    route = node.refresh(engine="polars")["mean"].route
    assert route is not None and route.cls == "observed"
    assert route.lenses is not None
    assert isinstance(route.lenses.floats, sv.observation.Within)
    assert route.bound_proved in (True, False)
    assert str(route).startswith("observed: doubles within abs=")


@pytest.mark.parametrize(
    ("e", "cause"),
    [
        ("d + e", "+inf minus +inf"),
        ("d - coalesce(e, 0)", "+inf minus +inf"),
        ("(10 // n) * d", "0 times ±inf"),
        ('"a - b" * d', "0 times ±inf"),
        ('"a - b" / d', "±inf divided by ±inf"),
        ("ln(d) / d", "±inf divided by ±inf"),
        ("d % 2.0", "the remainder of ±inf"),
        ("ln(d)", None),
    ],
)
def test_a_domain_error_of_arithmetic_names_the_infinity(e, cause) -> None:
    t = {"t": ibis.schema({"d": "float64", "e": "float64", "a - b": "float64", "n": "int64"})}
    issues = sv.verify(f"SELECT {e} AS q FROM t WHERE n > 0", tables=t).issues
    # `ln(d)` below the quotient has an error of its own, without a cause.
    causes = {sv.report._cause(i) for i in issues if i.kind == "domain error"} - {""}
    assert causes == ({f" (NaN from {cause}: bound the columns in requires)"} if cause else set())


def test_a_guarded_logarithm_over_its_column_names_the_infinity() -> None:
    # The guard admits an infinite `d` (#6691); a bound beside it rules it out.
    t = {"t": ibis.schema({"d": "float64"})}
    sql = "SELECT CASE WHEN {} THEN ln(d) / d ELSE 0.0 END AS q FROM t"
    text = sv.verify(sql.format("d > 0"), tables=t).details()
    assert "domain error" in text and "NaN from ±inf divided by ±inf" in text
    bounded = sv.verify(sql.format("d > 0 AND d < 1e300"), tables=t)
    assert "domain error" not in bounded.details()
