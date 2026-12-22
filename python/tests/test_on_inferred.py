"""`on_inferred=` (#655): a precondition sverify infers is an error by
default, assumed with a warning on "warn", assumed silently on "ignore"."""

import warnings

import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from sverify.errors import InferredWarning, PreconditionError, RouteError, VerificationError
from sverify.io import StaticSource


def _needed(report):
    """The labels of `report.needs` per input table."""
    out: dict[str, list[str]] = {}
    for n in report.needs:
        out.setdefault(n.table, []).append(n.label)
    return out


@pytest.fixture
def con():
    c = sv.connect()
    c.put("t", pa.table({"k": ["a", "b"], "qty": [1, 0], "total": [10, 20]}))
    return c


def test_an_inferred_precondition_is_an_error_by_default(con) -> None:
    t = con.table("t")
    report = sv.verify(t.select(t.k, per=t.total // t.qty))
    assert report.verdict == sv.Verdict.UNPROVED
    assert _needed(report) == {
        "t": ["_.total.isnull() | (_.total >= -9 * 10**18)", "_.qty.isnull() | (_.qty != 0)"]
    }
    text = report.details()
    assert (
        "needs: _.total.isnull() | (_.total >= -9 * 10**18) and _.qty.isnull() | (_.qty != 0) "
        "on t, inferred from `total // qty` "
        "(overflow or division by zero otherwise): declare them in requires (each run then "
        "checks them on the data), or rewrite so no row needs them "
        "(`t.filter((_.total.isnull() | (_.total >= -9 * 10**18)) "
        "& (_.qty.isnull() | (_.qty != 0)))` first, or a CASE)"
    ) in text
    assert "requires t: _.qty.isnull() | (_.qty != 0)" not in text
    md = report._repr_markdown_()
    assert (
        "needs | ❌ _.total.isnull() \\| (_.total >= -9 * 10**18) "
        "and _.qty.isnull() \\| (_.qty != 0) on t" in md
    )
    assert "assumed (inferred)" not in md


def test_the_refusal_names_both_fixes(con) -> None:
    t = con.table("t")
    report = sv.verify(t.select(t.k, per=t.total // t.qty))
    with pytest.raises(
        RouteError,
        match=r"not verified: needs .*declare them in requires.*filter.*\(see report.needs\)",
    ):
        report.run(con)


def test_declaring_it_proves_the_plan_and_checks_it(con) -> None:
    t = con.table("t")
    report = sv.verify(
        t.select(t.k, per=t.total // t.qty),
        requires={"t": [_.qty != 0, _.total >= 0]},
    )
    assert report.verdict == sv.Verdict.PROVED and _needed(report) == {}
    with pytest.raises(PreconditionError, match=r"violate _.qty.isnull\(\) \| \(_.qty != 0\)"):
        report.run(con)


def test_filtering_first_needs_no_precondition(con) -> None:
    t = con.table("t")
    kept = t.filter(t.qty != 0)
    report = sv.verify(
        kept.select(kept.k, per=kept.total // kept.qty), requires={"t": [_.total >= 0]}
    )
    assert report.verdict == sv.Verdict.PROVED
    assert report.run(con).to_pylist() == [{"k": "a", "per": 10}]


def test_warn_and_silent_assume_it(con) -> None:
    t = con.table("t")
    expr = t.select(t.k, per=t.total // t.qty)
    with pytest.warns(
        InferredWarning, match=r"_.qty.isnull\(\) \| \(_.qty != 0\) on t, inferred from"
    ):
        warned = sv.verify(expr, on_inferred="warn")
    assert warned.verdict == sv.Verdict.PROVED and _needed(warned) == {}
    with warnings.catch_warnings():
        warnings.simplefilter("error", InferredWarning)
        silent = sv.verify(expr, on_inferred="ignore")
    assert silent.verdict == sv.Verdict.PROVED
    assert (
        "requires t: _.qty.isnull() | (_.qty != 0) (inferred from total // qty)" in silent.details()
    )
    with pytest.raises(PreconditionError, match="inferred from `total // qty`"):
        silent.run(con)
    with pytest.raises(ValueError, match="on_inferred must be"):
        sv.verify(expr, on_inferred="never")  # type: ignore[arg-type]


def test_a_transform_raises_unless_told(con) -> None:
    src = StaticSource(pa.table({"id": [1], "amount": [3]}), name="orders")

    @sv.transform(requires={"orders": [_.amount >= 0]})
    def doubled(orders):
        return orders.select(orders.id, x=orders.amount * 2)

    with pytest.raises(
        VerificationError,
        match=r"needs: _.amount.isnull\(\) \| \(_.amount < 2\*\*62\) on orders, inferred from "
        r"`amount \* 2`",
    ):
        src.pipe(doubled)

    @sv.transform(requires={"orders": [_.amount >= 0]}, on_inferred="ignore")
    def assumed(orders):
        return orders.select(orders.id, x=orders.amount * 2)

    node = src.pipe(assumed)
    assert node.refresh()["assumed"].route is not None

    @sv.transform(requires={"orders": [_.amount >= 0, _.amount < 2**62]})
    def stated(orders):
        return orders.select(orders.id, x=orders.amount * 2)

    src.pipe(stated).refresh()


def test_infer_false_still_turns_inference_off(con) -> None:
    t = con.table("t")
    report = sv.verify(t.select(t.k, per=t.total // t.qty), on_inferred="off")
    assert report._inferred == {} and _needed(report) == {}
    assert any(i.kind == "division by zero" for i in report.errors)


def test_an_assumed_precondition_is_checked_beside_a_column_sverify_does_not_read() -> None:
    """The run checks an inferred precondition over the columns it names: a
    float32 column the query never reads does not refuse the run (#860,
    found by Ibis's `test_value_counts_on_expr`)."""
    c = sv.connect()
    c.put("t", pa.table({"x": pa.array([1.5], pa.float32()), "n": pa.array([1], pa.int64())}))
    t = c.table("t")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", InferredWarning)
        report = sv.verify(t.select(m=t.n + 1), on_inferred="warn")
    assert report.run(c, "duckdb").column("m").to_pylist() == [2]


def test_a_quoted_and_an_unquoted_precondition_are_both_checked_beside_float32() -> None:
    """Declared SQL preconditions are often unquoted (`amount > 0`); the run
    checks them over the columns they read, found by SQLGlot, also beside an
    inferred one that quotes its column (#860)."""
    c = sv.connect()
    c.put(
        "t",
        pa.table(
            {
                "x": pa.array([1.5, 2.5], pa.float32()),
                "n": pa.array([1, 2], pa.int64()),
                "Amount": pa.array([5, 0], pa.int64()),
            }
        ),
    )
    t = c.table("t")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", InferredWarning)
        report = sv.verify(t.select(m=t.n + 1), requires={"t": ["amount > 0"]}, on_inferred="warn")
    with pytest.raises(PreconditionError, match="refused before the run"):
        report.run(c, "duckdb")
    c.put(
        "t",
        pa.table(
            {
                "x": pa.array([1.5], pa.float32()),
                "n": pa.array([1], pa.int64()),
                "Amount": pa.array([5], pa.int64()),
            }
        ),
    )
    assert report.run(c, "duckdb").column("m").to_pylist() == [2]
