"""Inferred bounds against overflow (#244): Lean's backward range analysis
(`analysis/Sverify/Analysis/Infer.lean`) proposes them, the unchanged contract proof
checks them, and they behave like `requires` on data and metadata."""

import functools
from datetime import datetime

import ibis
import pyarrow as pa
import pytest
from deltalake import write_deltalake
from ibis import _

import sverify as sv
import sverify.proposers as proposers
from _pipelines import discharged, make_orders, orders_table, paid
from sverify.conditions import ON_DATA, Inferred, label
from sverify.errors import PreconditionError, VerificationError
from sverify.io import StaticSource

#: These tests are about inferred preconditions: assume them, as before
#: `on_inferred` (#655); `test_on_inferred.py` tests the default.
verify = functools.partial(sv.verify, on_inferred="ignore")
transform = functools.partial(sv.transform, on_inferred="ignore")


T = ibis.table(
    {"id": "int64", "amount": "int64", "b": "int64", "ts": "timestamp", "d": "date", "q": "int32"},
    name="orders",
)


def inferred(report) -> list[str]:
    return [label(c) for cs in report._inferred.values() for c in cs]


# -- the analysis, on the issue's examples ---------------------------------------


def test_a_narrow_integer_widened_by_ibis_needs_no_precondition():
    """Ibis's cast makes `q * 2` 64-bit arithmetic within the type's bounds,
    which the type gives (D46, #1541)."""
    report = verify(T.select(x=T.q * 2), requires={"orders": []}, ensures=[])
    assert report.verdict == sv.Verdict.PROVED and inferred(report) == [], report


@pytest.mark.parametrize(
    ("expr", "requires", "bounds"),
    [
        # `amount * 2` on BIGINT fits when amount < 2⁶²; `amount >= 0` is given.
        (T.select(x=T.amount * 2), [_.amount >= 0], ["_.amount.isnull() | (_.amount < 2**62)"]),
        (
            T.select(x=T.amount * 2),
            [],
            ["_.amount.isnull() | (_.amount >= -2**62)", "_.amount.isnull() | (_.amount < 2**62)"],
        ),
        # Chains: rounded inward to a round number.
        (
            T.select(x=T.amount * 3 + 1),
            [_.amount >= 0],
            ["_.amount.isnull() | (_.amount < 3 * 10**18)"],
        ),
        (
            T.select(x=(T.amount - 5) * -4),
            [_.amount >= 0],
            ["_.amount.isnull() | (_.amount < 2**61)"],
        ),
        # A sum with a value the preconditions already bound.
        (
            T.select(x=T.amount + T.b),
            [_.amount >= 0, _.b >= 0, _.b <= 1000],
            ["_.amount.isnull() | (_.amount < 9 * 10**18)"],
        ),
        # A product with a bounded column.
        (
            T.select(x=T.amount * T.b),
            [_.b >= -10, _.b <= 10],
            [
                "_.amount.isnull() | (_.amount >= -9 * 10**17)",
                "_.amount.isnull() | (_.amount < 9 * 10**17)",
            ],
        ),
        # Negation and ABS fail on the smallest BIGINT only.
        (T.select(x=-T.amount), [], ["_.amount.isnull() | (_.amount >= -9 * 10**18)"]),
        (T.select(x=T.amount.abs()), [], ["_.amount.isnull() | (_.amount >= -9 * 10**18)"]),
        # Truncation of a computed timestamp or date (#379), to whole years. A
        # column read lies in 0001 to 9999 by its type and needs none (D32).
        (
            T.select(x=(T.ts + ibis.interval(days=1)).truncate("M")),
            [],
            ["_.ts.isnull() | (_.ts < datetime(9999, 1, 1))"],
        ),
        (
            T.select(x=(T.d + ibis.interval(days=1)).truncate("Y")),
            [],
            ["_.d.isnull() | (_.d < date(9999, 1, 1))"],
        ),
        # Through a filter and a projection, to the base column.
        (
            T.filter(T.amount > 10).select(y=_.amount + 1).select(z=_.y * 2),
            [_.amount >= 0],
            ["_.amount.isnull() | (_.amount < 4 * 10**18)"],
        ),
        # MIN and MAX are values of their argument.
        (
            T.group_by("id").aggregate(m=T.amount.max()).select(x=_.m * 2),
            [_.amount >= 0],
            ["_.amount.isnull() | (_.amount < 2**62)"],
        ),
    ],
)
def test_inferred_bounds_prove_the_contract(expr, requires, bounds):
    report = verify(expr, requires={"orders": requires}, ensures=[])
    assert report.verdict == sv.Verdict.PROVED, report
    assert inferred(report) == bounds
    # They are assumed like the rest of `requires`, and shown as inferred.
    assert all(b in report.requires["orders"] for b in bounds)
    assert f"requires orders: {bounds[0]} (inferred" in report.details()
    assert "assumed (inferred)" in report._repr_markdown_()


@pytest.mark.parametrize(
    ("dtype", "bounds"),
    [
        ("TINYINT", ["_.v.isnull() | (_.v >= -127)"]),
        ("int16", ["_.v.isnull() | (_.v >= -32_767)"]),
        ("int32", ["_.v.isnull() | (_.v >= -2 * 10**9)"]),
        ("int64", ["_.v.isnull() | (_.v >= -9 * 10**18)"]),
    ],
)
def test_abs_of_a_narrow_integer_is_bounded_within_its_type(dtype, bounds):
    """`ABS` fails on the smallest value of the column's type, not only of
    BIGINT's, and no bound reaches 2**63, which the lift reads as a HUGEINT
    (#616). The type's upper bound is no precondition (D46)."""
    report = verify("SELECT abs(v) AS a FROM t", tables={"t": {"v": dtype}})
    assert report.verdict == sv.Verdict.PROVED, report
    assert inferred(report) == bounds


def test_abs_of_the_smallest_tinyint_may_fail():
    report = verify("SELECT abs(v) AS a FROM t", tables={"t": {"v": "TINYINT"}}, on_inferred="off")
    assert report.verdict == sv.Verdict.UNPROVED
    assert any("WRAP8" in str(i) for i in report.errors), report


def test_without_inference_the_hint_names_the_bound():
    report = verify(
        T.select(x=T.amount * 2), requires={"orders": [_.amount >= 0]}, on_inferred="off"
    )
    assert report.verdict == sv.Verdict.UNPROVED
    assert report._inferred == {}
    [issue] = report.errors
    assert (
        issue.hint == "state `_.amount.isnull() | (_.amount < 2**62)` in the requires of 'orders'"
    )
    assert "hint: state `_.amount.isnull() | (_.amount < 2**62)`" in report.details()


@pytest.mark.parametrize(
    ("expr", "hint"),
    [
        # Two unbounded columns have no unique weakest bound: suggested, not assumed.
        (
            T.select(x=T.amount * T.b),
            "no single bound rules it out; for example, "
            "state `_.amount.isnull() | (_.amount < 3 * 10**9)`, "
            "`_.b.isnull() | (_.b >= -3 * 10**9)`, `_.b.isnull() | (_.b < 3 * 10**9)` "
            "in the requires of 'orders'",
        ),
        (
            T.select(x=T.amount + T.b),
            "no single bound rules it out; for example, "
            "state `_.amount.isnull() | (_.amount < 2**62)`, "
            "`_.b.isnull() | (_.b >= -2**62)`, `_.b.isnull() | (_.b < 2**62)` "
            "in the requires of 'orders'",
        ),
        # A sum's size depends on the group's.
        (
            T.group_by("id").aggregate(s=T.amount.sum()).select(x=_.s * 2),
            "sverify found no bound on an input column that rules it out: it reads the value "
            "of an aggregate other than MIN or MAX",
        ),
    ],
)
def test_limits_are_suggested_not_assumed(expr, hint):
    report = verify(expr, requires={"orders": [_.amount >= 0]})
    assert report.verdict == sv.Verdict.UNPROVED
    assert report._inferred == {}
    assert any(i.hint == hint for i in report.errors), report.errors


def test_a_wrong_inference_fails_the_proof(monkeypatch):
    """The inference is a proposer, so untrusted: a bound too weak to rule out
    the overflow is assumed, and the proof with it still fails."""

    def too_weak(needs, schemas):
        return {"orders": [Inferred('"amount" < 9000000000000000000', "(_.amount < 9 * 10**18)")]}

    monkeypatch.setattr(proposers.Infer, "conditions", staticmethod(too_weak))
    report = verify(T.select(x=T.amount * 2), requires={"orders": [_.amount >= 0]})
    assert inferred(report) == ["(_.amount < 9 * 10**18)"]
    assert report.verdict == sv.Verdict.UNPROVED
    assert [i.kind for i in report.errors] == ["overflow"]


def test_values_from_upstream_are_suggested_for_its_ensures():
    @transform(requires={"t": [_.amount >= 0]}, ensures=[_.twice >= 0])
    def twice(t):
        return t.select(t.id, twice=t.amount * 2)

    src = StaticSource(pa.table({"id": [1], "customer": ["a"], "amount": [5]}), name="orders")
    with pytest.raises(VerificationError) as e:
        paid_without_bound(src).pipe(twice)
    [issue] = e.value.report.errors
    assert issue.hint == "state `(_.amount < 2**62)` in the ensures of 'paid_without_bound'"


@transform(requires={"orders": [_.amount >= 0]}, ensures=[_.amount >= 0, _.amount.notnull()])
def paid_without_bound(orders):
    return orders.filter(orders.amount.notnull())


# -- like `requires`: checked on data, proved from metadata, composed ----------


@transform(
    requires={"orders": [_.amount >= 0, _.id.notnull()]},
    ensures=[_.doubled >= 0, _.doubled.notnull()],
)
def doubled(orders):
    return orders.filter(orders.amount.notnull()).select(orders.id, doubled=orders.amount * 2)


def test_bound_inputs_are_checked_at_call():
    db = sv.connect()
    schema = ibis.schema({"id": "int64", "amount": "int64"})
    db.create("ok", schema, [(1, 7)])
    doubled(db.table("ok"))
    assert doubled.report is not None
    assert [str(p) for p in doubled.report.preconditions][-1] == (
        "orders: _.amount.isnull() | (_.amount < 2**62) (inferred, checked on data)"
    )
    db.create("big", schema, [(1, 2**62)])
    with pytest.raises(
        PreconditionError,
        match=r"1 row\(s\) of orders violate _.amount.isnull\(\) \| \(_.amount < 2\*\*62\)",
    ):
        doubled(db.table("big"))


def test_an_eager_table_gets_the_inferred_bound():
    """#430: a memtable is not a named base table, yet its bound is inferred,
    checked on its data, and named as a `requires` in hints. Its rows show that `amount` is
    never NULL (#5415), so the bound asks nothing of a NULL."""

    def double(orders):
        return orders.mutate(doubled=_.amount * 2)

    contract = {"requires": {"orders": [_.amount >= 0]}, "ensures": [_.doubled >= 0]}
    mutated = transform(**contract)(double)

    orders = ibis.memtable(pa.table({"id": [1, 2], "amount": pa.array([10, 20], pa.int64())}))
    out = mutated(orders)
    report = mutated.report
    assert report is not None and report.verdict == sv.Verdict.PROVED
    assert inferred(report) == ["(_.amount < 2**62)"]
    assert discharged(report.preconditions)[("orders", "(_.amount < 2**62)")] == ON_DATA
    assert sorted(out.to_pyarrow().column("doubled").to_pylist()) == [20, 40]
    big = ibis.memtable(pa.table({"id": [1], "amount": pa.array([2**62 + 5], pa.int64())}))
    with pytest.raises(
        PreconditionError,
        match=r"1 row\(s\) of orders violate \(_.amount < 2\*\*62\)",
    ):
        mutated(big)
    explicit = sv.transform(**contract, on_inferred="off")(double)
    with pytest.raises(VerificationError, match=r"in the requires of 'orders'"):
        explicit(orders)


def test_refresh_checks_the_inferred_bound_on_data():
    src = StaticSource(pa.table({"id": [1, 2], "amount": [30, 5]}), name="orders")
    node = src.pipe(doubled)
    first = node.refresh()["doubled"]
    assert (
        discharged(first.preconditions)[("orders", "_.amount.isnull() | (_.amount < 2**62)")]
        == ON_DATA
    )
    assert (
        "requires orders: _.amount.isnull() | (_.amount < 2**62) (inferred, checked on data)"
        in str(first)
    )
    assert sorted(node.to_arrow().to_pylist(), key=lambda r: r["id"]) == [
        {"id": 1, "doubled": 60},
        {"id": 2, "doubled": 10},
    ]
    big = StaticSource(pa.table({"id": [1], "amount": [2**62 + 5]}), name="huge")
    with pytest.raises(
        PreconditionError,
        match=r"1 row\(s\) of huge violate _.amount.isnull\(\) \| \(_.amount < 2\*\*62\)",
    ):
        big.pipe(doubled).refresh()


def test_metadata_proves_the_inferred_bound(tmp_path):
    """Delta file statistics (max(amount) = 1200) prove the bound, on the
    first refresh and on each batch."""
    src = make_orders(tmp_path / "orders", [(1, "ada", 5), (2, "bob", 1200)])
    node = src.pipe(doubled)
    found = discharged(node.refresh()["doubled"].preconditions)
    assert found[("orders", "_.amount.isnull() | (_.amount < 2**62)")] == "file stats @v1"
    write_deltalake(src.uri, orders_table([(3, "cy", 50)]), mode="append")
    report = node.refresh()["doubled"].report
    assert report is not None
    found = discharged(report.preconditions)
    assert (
        found[("orders", "_.amount.isnull() | (_.amount < 2**62)")] == "file stats @v2 (new files)"
    )


def test_inferred_bounds_compose_through_nodes():
    """A bound inferred on a source holds for every node after it, which
    checks it at refresh; a bound an upstream contract guarantees needs no
    inference."""

    @transform(requires={"t": [_.doubled >= 0]}, ensures=[_.id.notnull()])
    def ids(t):
        return t.filter(t.id.notnull()).select(t.id)

    src = StaticSource(pa.table({"id": [1], "amount": [3]}), name="orders")
    node = src.pipe(doubled).pipe(ids)
    found = discharged(node.refresh()["ids"].preconditions)
    assert found[("orders", "_.amount.isnull() | (_.amount < 2**62)")] == ON_DATA
    assert node.to_arrow().to_pylist() == [{"id": 1}]

    @transform(requires={"t": [_.amount >= 0]}, ensures=[_.twice >= 0])
    def twice(t):
        return t.select(t.id, twice=t.amount * 2)

    shop = StaticSource(pa.table({"id": [1], "customer": ["a"], "amount": [5]}), name="orders")
    paid(shop).pipe(twice)  # `paid` guarantees `amount < 1_000_000_000`
    assert twice.report is not None
    assert twice.report.verdict == sv.Verdict.PROVED and twice.report._inferred == {}


def test_strict_requires_explicit_bounds():
    @transform(requires={"orders": [_.amount >= 0]}, on_inferred="off")
    def strictly(orders):
        return orders.select(x=orders.amount * 2)

    src = StaticSource(pa.table({"id": [1], "amount": [3]}), name="orders")
    with pytest.raises(VerificationError, match=r"overflow: amount \* 2") as e:
        src.pipe(strictly)
    assert e.value.report._inferred == {}
    [issue] = e.value.report.errors
    assert (
        issue.hint == "state `_.amount.isnull() | (_.amount < 2**62)` in the requires of 'orders'"
    )

    @transform(requires={"orders": [_.amount >= 0, _.amount < 2**62]}, on_inferred="off")
    def stated(orders):
        return orders.select(x=orders.amount * 2)

    src.pipe(stated)
    assert stated.report is not None and stated.report.verdict == sv.Verdict.PROVED


def test_a_timestamp_column_needs_no_bound():
    @transform(ensures=[_.m.notnull()], requires={"ev": [_.ts.notnull()]})
    def per_month(ev):
        return ev.select(m=ev.ts.truncate("M"))

    ok = StaticSource(pa.table({"ts": [datetime(2024, 5, 3)]}), name="ev")
    node = ok.pipe(per_month)
    # A column read is in 0001 to 9999 by its type (D32): nothing to infer.
    assert inferred(per_month.report) == []
    node.refresh()
    assert node.to_arrow().to_pylist() == [{"m": datetime(2024, 5, 1)}]
    # 2300 was outside DataFusion's nanoseconds; it is a timestamp of the
    # reference's (D32), and 9999-12-31 still holds.
    late = StaticSource(
        pa.table({"ts": [datetime(2300, 1, 1), datetime(9999, 12, 31, 23)]}), name="late"
    )
    late.pipe(per_month).refresh()


def test_null_passes_an_inferred_bound():
    """Only a value can overflow, so NULL meets an inferred bound."""

    @transform()
    def twice(t):
        return t.select(x=t.amount * 2)

    db = sv.connect()
    db.create("nulls", ibis.schema({"amount": "int64"}), [(None,), (3,)])
    twice(db.table("nulls"))
    assert twice.report is not None
    assert [p.condition for p in twice.report.preconditions] == [
        "_.amount.isnull() | (_.amount >= -2**62)",
        "_.amount.isnull() | (_.amount < 2**62)",
    ]


def test_a_widening_cast_has_its_targets_width():
    """`CAST(i AS BIGINT) * 4` of an `INTEGER` is 64-bit arithmetic: the bound
    it needs is the column's own type, not the `|i| < 2**29` of `WRAP32`
    (#1541), and the type itself gives it (D46)."""
    report = verify("SELECT CAST(i AS BIGINT) * 4 AS y FROM t", tables={"t": {"i": "int32"}})
    assert report.verdict == sv.Verdict.PROVED and not report.errors, report
    assert inferred(report) == []


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT CAST(i AS BIGINT) + 1099511627776 AS y FROM t",
        "SELECT CAST(i AS BIGINT) + CAST(i AS BIGINT) AS y FROM t",
    ],
)
def test_a_widened_sum_is_not_a_32_bit_wrap(sql):
    report = verify(sql, tables={"t": {"i": "int32"}}, on_inferred="off")
    assert "WRAP32" not in report.details(), report


def test_arithmetic_without_the_cast_still_wraps_at_the_columns_width():
    report = verify("SELECT i * 4 AS y FROM t", tables={"t": {"i": "int32"}}, on_inferred="off")
    assert report.verdict == sv.Verdict.UNPROVED and any(
        "WRAP32" in str(i) for i in report.errors
    ), report


def test_a_tinyint_cast_to_smallint_multiplies_at_16_bits():
    tables = {"t": {"v": "TINYINT"}}
    ok = verify("SELECT CAST(v AS SMALLINT) * 4 AS y FROM t", tables=tables)
    assert ok.verdict == sv.Verdict.PROVED and inferred(ok) == [], ok
    big = verify("SELECT CAST(v AS SMALLINT) * CAST(1000 AS SMALLINT) AS y FROM t", tables=tables)
    assert big.verdict == sv.Verdict.UNPROVED and any("WRAP16" in str(i) for i in big.errors), big


# -- read without a SQL reader (#3396) -------------------------------------------


def _expression(plan: str, uncast: bool = False) -> object:
    """The plan's one expression, with functions by name and no output types; a
    decimal constant by its value. `uncast` drops a cast to a timestamp, and the
    `sverify_or` that keeps such a cast from raising beside a NULL is `or`."""
    import base64
    import json
    from decimal import Decimal

    p = json.loads(plan)
    names = {
        e["extensionFunction"].get("functionAnchor", 0): e["extensionFunction"]["name"]
        for e in p["extensions"]
    }

    if uncast:
        names = {k: "or" if v == "sverify_or" else v for k, v in names.items()}

    def go(x: object) -> object:
        if isinstance(x, list):
            return [go(y) for y in x]
        if not isinstance(x, dict):
            return x
        if x.keys() == {"decimal"} and "value" in x["decimal"]:
            raw = int.from_bytes(base64.b64decode(x["decimal"]["value"]), "little", signed=True)
            return Decimal(raw).scaleb(-x["decimal"].get("scale", 0)).normalize()
        if uncast and "precisionTimestamp" in x.get("cast", {}).get("type", {}):
            return go(x["cast"]["input"])
        if x.keys() in ({"i32"}, {"i64"}) and not isinstance(v := next(iter(x.values())), dict):
            return Decimal(v).normalize()
        return {
            k: names[v] if k == "functionReference" else go(v)
            for k, v in x.items()
            if k != "outputType"
        }

    return go(p["relations"][0]["root"]["input"]["project"]["expressions"])


@pytest.mark.parametrize("semantics", ["portable", "duckdb"])
@pytest.mark.parametrize("null", ["", "!"])
@pytest.mark.parametrize(
    "dtype",
    ["int8", "int16", "int32", "int64", "float64", "float32"]
    + ["decimal(18, 2)", "decimal(38, 0)", "decimal(38, 10)", "date"]
    + ["timestamp", "timestamp(0)", "timestamp(3)", "timestamp(6)", "timestamp(9)"],
)
def test_an_inferred_bound_is_one_plan_as_sql_and_as_ibis(dtype, null, semantics):
    """`verify` reads its own bounds as Ibis, so that it needs no engine's SQL
    reader; a check on the data may read their SQL. Both are one plan, but for
    the differences `Inferred.over` names."""
    from sverify._checker import MAX_MAG
    from sverify.contracts import plan_and_differences
    from sverify.report import condition_query

    schema = ibis.schema({"a b": null + dtype})
    column = schema["a b"]
    table = ibis.table(schema, name="t")
    codes = [-(2**62) - 5, -1000, 0, 1, 7, 10**9 + 3, 2**61 + 9, 2**63 - 2]
    if column.is_floating():
        codes = [-MAX_MAG, -5, 0, 1, 2, MAX_MAG // 2, MAX_MAG, 2 * MAX_MAG - 3]
    conds = [proposers._not_null_condition("a b")]
    for k in codes:
        conds += proposers._bound_conditions("a b", column, k, None)
        conds += proposers._bound_conditions("a b", column, None, k)
    if (ne := proposers._ne_condition("a b", column, 0)) is not None:
        conds.append(ne)
    assert len(conds) > 4
    for cond in conds:
        cond.column = "a b"
        assert cond.over(table) is not None, cond
        asked = (condition_query(table, c, semantics) for c in (cond, str(cond)))
        ibis_form, sql_form = (
            _expression(plan_and_differences({"t": schema}, q, semantics)[0], column.is_timestamp())
            for q in asked
        )
        assert ibis_form == sql_form, cond


@pytest.mark.parametrize(
    ("ty", "to", "shown"),
    [
        ("BIGINT[]", "DECIMAL(10)", "CAST(element AS DECIMAL(10, 0))"),
        ("DECIMAL(10,2)[]", "DECIMAL(5)", "DECIMAL_5_0(DROUND_2(element))"),
        ("BIGINT[]", "INTEGER", "INT32(element)"),
    ],
)
@pytest.mark.parametrize("first", ["i", "y"])
def test_a_cast_inside_a_list_asks_for_no_bound_on_a_column(ty, to, shown, first):
    """#5664: under a lambda, the checker's first column is the list's element,
    not the table's first column."""
    types = {"i": "BIGINT", "y": ty}
    tables = {"t": types if first == "i" else dict(reversed(types.items()))}
    report = sv.verify(f"SELECT i, CAST(y AS {to}[]) AS r FROM t", tables=tables)
    assert report.verdict == "unproved" and not report.needs
    (issue,) = report.errors
    assert shown in str(report)
    why = "not the elements of a list" if to == "INTEGER" else "it reads an element of a list"
    assert why in str(issue.hint)


def test_a_column_beside_a_list_keeps_its_bound():
    """The same cast outside the list still infers its column's bound."""
    sql = "SELECT CAST(i AS DECIMAL(10)) AS c, CAST(y AS DECIMAL(5)[]) AS r FROM t"
    report = sv.verify(sql, tables={"t": {"i": "BIGINT", "y": "BIGINT[]"}})
    assert report.needs and all("i" in str(n) for n in report.needs)
    assert "CAST(element AS DECIMAL(5, 0))" in str(report)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT CAST(i AS DECIMAL(10)) AS c, CAST(y AS DECIMAL(10)[]) AS r FROM t",
        "SELECT CAST(y AS DECIMAL(10)[]) AS r, CAST(i AS DECIMAL(10)) AS c FROM t",
        "SELECT CASE WHEN CAST(i AS DECIMAL(10)) > 5 THEN CAST(y AS DECIMAL(10)[]) END AS r FROM t",
    ],
)
def test_a_cast_inside_and_outside_a_list_names_the_column_then_the_element(sql):
    """The checker numbers `i` and the element alike. The column's bound comes first, and
    once it is stated the report names the element."""
    tables = {"t": {"i": "BIGINT", "y": "BIGINT[]"}}
    first = sv.verify(sql, tables=tables)
    assert first.verdict == "unproved" and first.needs
    assert all("i" in str(n) for n in first.needs)
    bounded = sv.verify(sql, tables=tables, requires={"t": [_.i >= 0, _.i < 1000]})
    assert bounded.verdict == "unproved" and not bounded.needs
    (issue,) = bounded.errors
    assert "CAST(element AS DECIMAL(10, 0))" in str(bounded)
    assert "it reads an element of a list" in str(issue.hint)


def test_names_past_lambdas():
    from sverify._user_text import past_lambdas

    assert past_lambdas("($0 + $1)", 0) == "($0 + $1)"
    assert past_lambdas("($0 + $2)", 1) == "(element + $1)"
    assert past_lambdas("(($0 + $1) * $2)", 2) == "((x1 + x0) * $0)"
