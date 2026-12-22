"""An as-of join on Spark (#3933, ruling 440): Spark runs it as a union of both
sides and one window (spark-asof-union-window), since its own `ASOF JOIN`
scans a key group once per left row at 4.3 (spark-asof-join-scan). The rows
are the reference's on every kind of `on` column, with ties, NULLs, doubles
and unsorted sides; every carried column comes back at its type; a join with
a tolerance runs as that form and a condition on the matched pair for a plan
without runtime errors, and is refused otherwise (#3833)."""

import datetime as dt
import decimal
import json
import random
import warnings

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from sverify._lean_eval import inline_tables, lean_rows, lean_values
from sverify._unsupported import Unsupported
from sverify.conditions import PreconditionError
from sverify.engine import connect, written_plan
from sverify.errors import RouteError, UnsupportedError
from sverify.ibis_substrait import to_substrait_json
from sverify.sql import to_sql
from sverify.testing import canonical
from test_asof import BOUNDED, NATIVE_KINDS, TOLERANCES, UNSORTED, _check_allowed, _same
from test_opaque_columns import maps

# The grid of spark-asof-join, without its tie on the right: NULL keys and
# NULL times on both sides, repeated left times, a key without right rows.
LEFT = [(1, 5, 1), (1, 10, 2), (1, 10, 3), (1, 4, 4), (2, 7, 5), (None, 7, 6), (3, None, 7),
        (4, 9, 8), (1, None, 9)]  # fmt: skip
RIGHT = [(1, 5, 100), (1, 8, 101), (2, 7, 103), (2, 9, 104), (None, 7, 105), (3, None, 106),
         (3, 1, 107), (1, None, 108)]  # fmt: skip
L_SCHEMA = ibis.schema({"k": "int64", "t": "int64", "id": "int64"})
R_SCHEMA = ibis.schema({"k": "int64", "t": "int64", "v": "int64"})


def _tables(con, left=LEFT, right=RIGHT):
    con.create("l", L_SCHEMA, left)
    con.create("r", R_SCHEMA, right)
    return con.table("l"), con.table("r")


def _rows(report, con):
    return [tuple(r.values()) for r in report.run(con, "spark").to_pylist()]


def _lean(expr, tables):
    return lean_rows(json.dumps(inline_tables(json.loads(to_substrait_json(expr)), tables)))


@pytest.fixture
def sent(spark, monkeypatch):
    """The SQL texts the session is asked to run, as they come."""
    seen: list[str] = []
    real = type(spark).sql

    def sql(self, text, *args, **kwargs):
        seen.append(text)
        return real(self, text, *args, **kwargs)

    monkeypatch.setattr(type(spark), "sql", sql)
    return seen


@pytest.mark.parametrize("how", ["left", "inner"])
@pytest.mark.parametrize("by", ["k", ()], ids=["by", "no by"])
def test_spark_runs_an_as_of_join_as_one_sort(spark, sent, how, by):
    """The rows are `Rel.eval`'s of the plan's range join. The SQL, as
    `to_sql` writes it and as the run sends it, is the union and the window:
    no join at all, and no `ASOF JOIN`, which Spark 4.3 runs in time
    quadratic in a key group (spark-asof-join-scan)."""
    # Without `by` two right rows of one time would tie: keep one of each.
    right = RIGHT if by else list({r[1]: r for r in RIGHT}.values())
    con = connect()
    lt, rt = _tables(con, LEFT, right)
    expr = sv.asof_join(lt, rt, on="t", by=by, how=how)
    report = sv.verify(expr)
    assert report.internal_plan is not None
    sql = to_sql(json.loads(written_plan(report.internal_plan)), "spark")
    assert "last_value(" in sql and "UNION ALL" in sql
    assert "ASOF" not in sql and "MATCH_CONDITION" not in sql and " JOIN " not in sql
    rows = _rows(report, con)
    assert canonical(rows) == canonical(_lean(expr, {"l": LEFT, "r": right}))
    ran = [q for q in sent if "last_value(" in q]
    assert ran and all(" JOIN " not in q for q in ran), sent


@pytest.mark.parametrize("kind", NATIVE_KINDS)
@pytest.mark.parametrize("how", ["left", "inner"])
def test_spark_gives_a_row_the_plan_allows(spark, kind, how):
    """On every kind of `on` column, with both sides unsorted, tied right
    rows, NULL keys and NULL times: each left row comes back once, equal ones
    included, with one of the latest right rows of its key whole, or none
    (ruling 440, W1, W5 and W6). The doubles hold NaN, the two zeros, which
    are one time, and `+inf` (W4)."""
    _check_allowed("spark", kind, how, *UNSORTED)


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_the_rows_do_not_depend_on_the_order_of_the_sides(spark, seed):
    """The grid with both sides shuffled gives the grid's rows."""
    rng = random.Random(seed)
    left, right = rng.sample(LEFT, len(LEFT)), rng.sample(RIGHT, len(RIGHT))
    con = connect()
    lt, rt = _tables(con, left, right)
    expr = sv.asof_join(lt, rt, on="t", by="k")
    rows = _rows(sv.verify(expr), con)
    assert canonical(rows) == canonical(_lean(expr, {"l": LEFT, "r": RIGHT}))


ZEROS = [(-0.0, 0.0), (0.0, -0.0)]
NAN = float("nan")


@pytest.mark.parametrize(("mine", "other"), ZEROS, ids=["left -0.0", "left 0.0"])
@pytest.mark.parametrize("where", ["on", "key"])
def test_the_two_zeros_are_one_value_in_the_key_and_in_on(spark, mine, other, where):
    """A left zero whose only candidate is the other zero takes it, in the
    key and in `on`: the window's partition and its order read the zeros as
    the reference's `=` and `<` do (D31; ruling 440, W4)."""
    left = [(mine, 5.0, 1)] if where == "key" else [(1.0, mine, 1)]
    right = [(other, 4.0, 100)] if where == "key" else [(1.0, other, 100)]
    schema = {"k": "float64", "t": "float64"}
    con = connect()
    con.create("l", ibis.schema({**schema, "id": "int64"}), left)
    con.create("r", ibis.schema({**schema, "v": "int64"}), right)
    expr = sv.asof_join(con.table("l"), con.table("r"), on="t", by="k", how="inner")
    rows = _rows(sv.verify(expr), con)
    plan = inline_tables(json.loads(to_substrait_json(expr)), {"l": left, "r": right})
    assert len(rows) == 1 and (rows[0][2], rows[0][-1]) == (1, 100)
    assert [_same(r) for r in rows] == [_same(r) for r in lean_values(json.dumps(plan))]


def test_nan_is_one_key_and_the_latest_time(spark):
    """A NaN key matches a NaN key, and a NaN `on` is at or after every right
    time, a NaN one included (D31; spark-nan-order, spark-nan-equality)."""
    left = [(NAN, NAN, 1), (NAN, 1.0, 2), (1.0, NAN, 3)]
    right = [(NAN, NAN, 100), (NAN, 0.5, 101), (1.0, float("inf"), 102)]
    schema = {"k": "float64", "t": "float64"}
    con = connect()
    con.create("l", ibis.schema({**schema, "id": "int64"}), left)
    con.create("r", ibis.schema({**schema, "v": "int64"}), right)
    expr = sv.asof_join(con.table("l"), con.table("r"), on="t", by="k")
    rows = _rows(sv.verify(expr), con)
    plan = inline_tables(json.loads(to_substrait_json(expr)), {"l": left, "r": right})
    assert sorted((r[2], r[-1]) for r in rows) == [(1, 100), (2, 101), (3, 102)]
    assert canonical(_same(r) for r in rows) == canonical(
        _same(r) for r in lean_values(json.dumps(plan))
    )


def test_a_matched_right_row_of_nulls_is_a_match(spark):
    """A right row whose other columns are all NULL is still the match: an
    inner join keeps its left row, which a NULL test on a right column would
    drop."""
    left, right = [(1, 5, 1), (2, 5, 2)], [(1, 4, None)]
    con = connect()
    lt, rt = _tables(con, left, right)
    expr = sv.asof_join(lt, rt, on="t", by="k", how="inner")
    rows = _rows(sv.verify(expr), con)
    assert canonical(rows) == canonical(_lean(expr, {"l": left, "r": right}))
    assert [r[2] for r in rows] == [1]


def test_columns_named_as_the_forms_own_are_the_users(spark):
    """The form's helper columns are the writer's own names, apart from the
    user's: tables whose columns are named like them join as any other."""
    names = ["_asof_side", "_asof_on", "_asof_l"]
    con = connect()
    con.create("l", ibis.schema(dict.fromkeys(names, "int64")), LEFT)
    con.create("r", ibis.schema(dict.fromkeys([*names[:2], "_asof_m"], "int64")), RIGHT)
    expr = sv.asof_join(con.table("l"), con.table("r"), on="_asof_on", by="_asof_side")
    rows = _rows(sv.verify(expr), con)
    assert canonical(rows) == canonical(_lean(expr, {"l": LEFT, "r": RIGHT}))


def test_a_chain_of_as_of_joins(spark):
    """One as-of join's output is the left side of the next."""
    third = [(1, 3, 1000), (1, 9, 1001), (2, 7, 1002)]
    con = connect()
    lt, rt = _tables(con)
    con.create("s", ibis.schema({"k": "int64", "t": "int64", "w": "int64"}), third)
    first = sv.asof_join(lt, rt, on="t", by="k")
    expr = sv.asof_join(first.select("k", "t", "id", "v"), con.table("s"), on="t", by="k")
    rows = _rows(sv.verify(expr), con)
    assert canonical(rows) == canonical(_lean(expr, {"l": LEFT, "r": RIGHT, "s": third}))


def test_sides_of_two_integer_widths_join_by_value(spark):
    """An INT side against a BIGINT side: the key and `on` are cast on both
    sides to BIGINT, the type of the kind they are compared at, so the union
    widens neither on its own, and each side's columns come back at their own
    type (ruling 440, W2). A right time of 2^32 + 5 is after every left time;
    read as an INT it would be 5, the latest at or before the first left row."""
    left = pa.table(
        {
            "k": pa.array([1, 2], pa.int32()),
            "t": pa.array([5, 2**31 - 1], pa.int32()),
            "id": pa.array([1, 2], pa.int64()),
        }
    )
    right = pa.table(
        {
            "k": pa.array([1, 1, 2, 2], pa.int64()),
            "t": pa.array([4, 2**32 + 5, 2**31, 2**31 - 1], pa.int64()),
            "v": pa.array([100, 103, 101, 102], pa.int64()),
        }
    )
    con = connect()
    con.put("l", left)
    con.put("r", right)
    report = sv.verify(sv.asof_join(con.table("l"), con.table("r"), on="t", by="k"))
    assert report.internal_plan is not None
    sql = to_sql(json.loads(written_plan(report.internal_plan)), "spark")
    assert "last_value(" in sql
    for helper in ("`_asof_k0`", "`_asof_on`"):
        assert sql.count(f"AS BIGINT) AS {helper}") == 2, sql
    out = report.run(con, "spark").sort_by("id")
    assert out.column("v").to_pylist() == [100, 102]
    assert out.schema.field("t").type == pa.int32() and out.schema.field("k").type == pa.int32()
    assert out.schema.field("t_right").type == pa.int64()


@pytest.mark.parametrize(
    ("left", "right"),
    [("timestamp", "timestamp('UTC')"), ("decimal(10, 2)", "decimal(12, 4)")],
    ids=["timestamp against instant", "two decimal scales"],
)
def test_sides_compared_at_two_kinds_are_refused_or_cast_by_the_plan(spark, left, right):
    """Where the plan compares the two `on` columns at different kinds, the
    writer does not put them into one column: the join is refused by name, or
    the plan itself casts one side and is no builder's site."""
    lt = ibis.table({"k": "int64", "t": left, "id": "int64"}, name="l")
    rt = ibis.table({"k": "int64", "t": right, "v": "int64"}, name="r")
    try:
        report = sv.verify(sv.asof_join(lt, rt, on="t", by="k"))
        assert report.internal_plan is not None
        sql = to_sql(json.loads(written_plan(report.internal_plan)), "spark")
    except (Unsupported, UnsupportedError, ibis.common.exceptions.IbisError) as e:
        assert str(e)
        return
    assert "last_value(" not in sql


WIDE = {
    "i8": (pa.int8(), [1, -128]),
    "i16": (pa.int16(), [2, 32767]),
    "i32": (pa.int32(), [3, -(2**31)]),
    "i64": (pa.int64(), [4, 2**63 - 1]),
    "f32": (pa.float32(), [0.5, -0.0]),
    "f64": (pa.float64(), [0.1, 1e308]),
    "d5": (pa.decimal128(5, 2), [decimal.Decimal("1.25"), decimal.Decimal("-999.99")]),
    "d38": (pa.decimal128(38, 10), [decimal.Decimal("1.5"), decimal.Decimal(10**27)]),
    "s": (pa.string(), ["a", ""]),
    "d": (pa.date32(), [dt.date(2024, 1, 2), dt.date(1, 1, 1)]),
    "ts": (pa.timestamp("us"), [dt.datetime(2024, 1, 2, 3, 4, 5, 678901), dt.datetime(1970, 1, 1)]),
    "b": (pa.bool_(), [True, False]),
    "xs": (pa.list_(pa.int64()), [[1, None], []]),
    "bin": (pa.binary(), [b"\x00", b""]),
    "m": (pa.map_(pa.string(), pa.int64()), [[("a", 1)], []]),
}
"""A column of each type, with two values and, as its third, a NULL: the
integer and float widths, two decimals, a string, a date, a timestamp, a
boolean, a list, and the opaque ones (D67), a binary and a map."""


def _same_type(got: pa.DataType, want: pa.DataType) -> bool:
    """The type, where Arrow's large variant of a string, a binary or a list
    is the same type, and a map is a map of its keys and values."""
    if got == want:
        return True
    if pa.types.is_map(want):
        return pa.types.is_map(got) and (got.key_type, got.item_type) == (
            want.key_type,
            want.item_type,
        )
    if pa.types.is_list(want):
        return (pa.types.is_list(got) or pa.types.is_large_list(got)) and _same_type(
            got.value_type, want.value_type
        )
    return (pa.types.is_string(want) and pa.types.is_large_string(got)) or (
        pa.types.is_binary(want) and pa.types.is_large_binary(got)
    )


@pytest.mark.parametrize("name", WIDE)
def test_a_carried_column_comes_back_at_its_type_and_value(spark, name):
    """A column the join only carries, on the left side and on the right,
    comes back as it went in: the union and the struct coerce nothing (ruling
    440, W2), and an opaque column passes the window, the struct, `last_value`
    and the field read unchanged (W3; spark-opaque-carry)."""
    ty, vals = WIDE[name]
    column = pa.array([*vals, None], ty)
    keys = {"k": pa.array([1, 1, 2], pa.int64()), "t": pa.array([5, 9, 7], pa.int64())}
    left = pa.table({**keys, "id": pa.array([0, 1, 2], pa.int64()), "a": column})
    right = pa.table({**keys, "b": column})
    con = connect()
    con.put("l", left)
    con.put("r", right)
    report = sv.verify(sv.asof_join(con.table("l"), con.table("r"), on="t", by="k"))
    out = report.run(con, "spark").sort_by("id")

    plain = maps if pa.types.is_map(ty) else (lambda col: col.to_pylist())
    want = plain(pa.chunked_array([column]))
    # Each left row meets the right row of its own key and time.
    assert plain(out.column("a")) == want and plain(out.column("b")) == want
    for col in ("a", "b"):
        assert _same_type(out.schema.field(col).type, ty), (col, out.schema.field(col).type)


@pytest.mark.parametrize("tolerance", ["two", "zero", "negative"])
@pytest.mark.parametrize("how", ["left", "inner"])
def test_spark_checks_a_tolerance_on_the_pair_it_matched(spark, sent, tolerance, how):
    """For a plan in which the checker finds no runtime error (the left times
    are in a stated range), Spark runs a tolerance as the union and the
    window, then the tolerance's condition on each matched pair: the latest
    earlier row is within the tolerance or none is, so the rows are
    `Rel.eval`'s (ruling 424, amendments D to G; ruling 440, W10). The sides
    are unsorted, with ties, NULL keys and NULL right times. The run sends
    that form and no join."""
    left = [(k, t) for k, t in UNSORTED[0] if t is not None]
    _check_allowed("spark", "int", how, left, UNSORTED[1], TOLERANCES[tolerance], BOUNDED)
    ran = [q for q in sent if "last_value(" in q]
    assert ran and all(" JOIN " not in q for q in ran), sent


@pytest.mark.parametrize("how", ["left", "inner"])
def test_spark_refuses_a_null_tolerance(spark, how):
    """A NULL tolerance's bound `on - NULL` has no numeric kind in the model, so
    `Rel.tolerateSites_refines` doesn't cover it (`AsofSite.toleranceKinded`),
    and Spark refuses it as Polars does rather than write an unproved form
    (#3833). It matches nothing, and DuckDB runs it as the plan's range join."""
    left = [(k, t) for k, t in UNSORTED[0] if t is not None]
    with pytest.raises(RouteError, match=r"tolerance is written natively only"):
        _check_allowed("spark", "int", how, left, UNSORTED[1], TOLERANCES["null"], BOUNDED)


@pytest.mark.parametrize(
    ("left", "right"),
    [
        ([(1, 5, 1), (1, 0, 2)], []),
        ([(1, 5, 1), (1, 0, 2)], [(2, 1, 100), (1, 9, 101)]),
        ([(1, 5, 1), (1, 100, 2)], [(1, 4, 100), (1, 50, 101)]),
    ],
    ids=["an empty right side", "no candidate", "a candidate out of the tolerance"],
)
def test_a_left_row_without_a_match_within_the_tolerance_keeps_null_columns(spark, left, right):
    """A left join with a tolerance: the right columns are NULL where the
    right side is empty, where no right row is at or before the left time,
    and where the latest one is out of the tolerance. The bound is read on
    matched rows only (ruling 424, amendment D)."""
    con = connect()
    lt, rt = _tables(con, left, right)
    expr = sv.asof_join(lt, rt, on="t", by="k", tolerance=3)
    report = sv.verify(expr, requires=BOUNDED)
    assert not report.issues
    rows = _rows(report, con)
    assert canonical(rows) == canonical(_lean(expr, {"l": left, "r": right}))


def _bounded(con):
    """The grid without its NULL left times, which a stated range excludes."""
    left = [r for r in LEFT if r[1] is not None]
    lt, rt = _tables(con, left, RIGHT)
    return left, lt, rt


def test_a_tolerance_in_a_plan_with_a_check_left_is_refused_with_its_exits_named(spark):
    """Where the run keeps a runtime check (the overflow of `on - tolerance`:
    an unverified run of a plan with no range stated, so not proved), Spark
    refuses a tolerance: its condition is read on the matched pair, where
    nothing may raise, and the plan's range join would compare every pair.
    The refusal leads with the `requires` line and names #3833.
    `on_inferred="ignore"` is no such run: it checks the inferred bound on the
    data, and the join runs."""
    con = connect()
    left, lt, rt = _bounded(con)
    joined = sv.asof_join(lt, rt, on="t", by="k", tolerance=2)
    assert sv.verify(joined, on_inferred="ignore").run(con, "spark").num_rows == len(left)
    report = sv.verify(joined)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pytest.raises(UnsupportedError, match=r"tolerance.*requires.*engine='duckdb'.*#3833"):
            report.run(con, "spark", unverified=True)


def _keyed(con):
    """The bounded grid with one row per `(k, t)` on each side, so both
    sides can declare `unique("k", "t")`."""
    left = [r for r in LEFT if r[1] is not None and r[2] != 3]
    lt, rt = _tables(con, left, RIGHT)
    return left, lt, rt


_KEYS = sv.unique("k", "t")


@pytest.mark.parametrize("left_key", [[_KEYS], []], ids=["both keys", "right key"])
def test_a_tolerance_beside_an_assumed_sum_is_refused(spark, left_key):
    """A `SUM` that the report assumes to fit keeps a check that is live on
    the run. Spark's writer is told one thing for the whole plan, so it takes
    the tolerance form only where nothing is assumed either (ruling 424,
    amendment G): this plan is refused, its tolerance's range stated or not.
    The right side declares `(k, t)` unique, so the match is determined with
    or without the left key (ruling 488), and the tolerance is what refuses
    it."""
    con = connect()
    _left, lt, rt = _keyed(con)
    joined = sv.asof_join(lt, rt, on="t", by="k", tolerance=2)
    expr = joined.group_by("k").aggregate(total=joined.v.sum())
    report = sv.verify(expr, requires={"l": [_.t >= 0, _.t <= 100, *left_key], "r": [_KEYS]})
    assert not report.issues and report.assumed and report.deterministic
    with pytest.raises(UnsupportedError, match=r"tolerance.*requires.*#3833"):
        report.run(con, "spark")


def test_an_as_of_match_below_an_assumed_sum_runs_with_both_keys(spark):
    """The way out the refusal names first: with `(k, t)` unique on both
    sides, the match is determined, the assumed `SUM` is checked, and Spark
    runs the plan as the model does."""
    con = connect()
    left, lt, rt = _keyed(con)
    joined = sv.asof_join(lt, rt, on="t", by="k")
    expr = joined.group_by("k").aggregate(total=joined.v.sum())
    report = sv.verify(expr, requires={"l": [_.t >= 0, _.t <= 100, _KEYS], "r": [_KEYS]})
    assert report.assumed and report.deterministic
    rows = _rows(report, con)
    assert canonical(rows) == canonical(_lean(expr, {"l": left, "r": RIGHT}))


def test_an_as_of_match_below_an_assumed_sum_runs_with_the_right_key(spark):
    """With `(k, t)` unique on the right side alone, each left row matches one
    right row however the left rows are numbered, so the match is determined
    (#4675, ruling 488). The left side repeats `(1, 10)`. The assumed `SUM`
    is checked, so the verdict is proved with checks. Spark's profile
    allows nothing more than the reference on the options the plan reads, so
    the meaning under it is proved with no basis, and Spark runs the plan as
    the model does."""
    con = connect()
    left, lt, rt = _bounded(con)
    joined = sv.asof_join(lt, rt, on="t", by="k")
    expr = joined.group_by("k").aggregate(total=joined.v.sum())
    report = sv.verify(
        expr, requires={"l": [_.t >= 0, _.t <= 100], "r": [_KEYS]}, semantics="spark"
    )
    assert report.assumed and report.deterministic, str(report)
    assert report.verdict == sv.Verdict.PROVED_WITH_CHECKS, str(report)
    m = report.meaning
    assert m is not None and m.semantics == "spark" and not m.open, m
    assert m.verdict != sv.Verdict.UNPROVED, m
    rows = _rows(report, con)
    assert canonical(rows) == canonical(_lean(expr, {"l": left, "r": RIGHT}))


@pytest.mark.parametrize("left_key", [[_KEYS], []], ids=["left key", "no key"])
def test_an_as_of_match_below_an_assumed_sum_is_refused_without_the_right_key(spark, left_key):
    """An as-of join's match is a window that chooses rows (ruling 480): without
    a key on the right side, the right rows a left row may match tie on their
    time, and a key on the left side does not close that. A `SUM` the report
    assumes to fit above it is checked in a statement of its own, which may
    pick other rows than the run, so Spark refuses the run. The refusal names
    the right key and offers no order key (ruling 480, amendment E; ruling
    488)."""
    con = connect()
    _left, lt, rt = _keyed(con)
    joined = sv.asof_join(lt, rt, on="t", by="k")
    expr = joined.group_by("k").aggregate(total=joined.v.sum())
    report = sv.verify(expr, requires={"l": [_.t >= 0, _.t <= 100, *left_key]})
    assert not report.issues and report.assumed and not report.deterministic
    with pytest.raises(PreconditionError, match="window that chooses rows") as e:
        report.run(con, "spark")
    assert "order key" not in str(e.value)
    assert "declare `(by, on)` unique on the right side" in str(e.value)


def test_a_callers_session_needs_no_setting(spark):
    """The form is Spark's union, sort and window: a session with
    `spark.sql.join.asofJoin.enabled` off, Spark 4.3's default, runs the
    plan."""
    from sverify_spark.dialect import SPARK_CONF

    setting = "spark.sql.join.asofJoin.enabled"
    assert setting not in SPARK_CONF
    con = connect()
    lt, rt = _tables(con)
    expr = sv.asof_join(lt, rt, on="t", by="k")
    old = spark.conf.get(setting)
    spark.conf.set(setting, "false")
    try:
        rows = _rows(sv.verify(expr), con)
    finally:
        spark.conf.set(setting, old)
    assert canonical(rows) == canonical(_lean(expr, {"l": LEFT, "r": RIGHT}))
