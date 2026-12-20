"""A refresh whose batch breaks an assumed precondition (#575: an overflow to
`±∞`): the node whose batch breaks it writes nothing. The stored node upstream
of it, whose committed table it reads, keeps the epoch it committed, so a
refresh of several nodes is atomic per node, not across them."""

import math

import pyarrow as pa
import pytest
from deltalake import DeltaTable
from ibis import _

import sverify as sv
from _engines import PROFILED
from _pipelines import make_orders, paid
from sverify import _exact_sum
from sverify.conditions import PreconditionError
from sverify.incremental import _raising
from sverify.io import DeltaSink, from_frame


@sv.transform()
def scaled(paid):
    return paid.select(paid.id, v=paid.amount.cast("float64") * 1e306)


def test_a_node_whose_batch_overflows_writes_nothing(tmp_path) -> None:
    orders = make_orders(tmp_path / "orders", [(1, "ada", 500)])
    up = paid(orders).write(DeltaSink(str(tmp_path / "up")))
    down = scaled(up).write(DeltaSink(str(tmp_path / "down")))
    report = scaled.report
    assert report is not None and [i.kind for i in report.assumed] == ["overflow to infinity"]
    # The batch overflows: the node holds (ruling 258) and `down` writes nothing.
    r = sv.group(up, down).refresh()
    held = {s.node: s.held for s in r.nodes}
    assert r.outcome == "held"
    # The check of the assumed precondition fires before the run (#4647).
    assert str(held[down.name]).startswith(
        "a run-time check fired: overflow to infinity; the batch breaks an assumed "
        "precondition, amount * 1e+306 stays finite on finite inputs"
    )
    assert DeltaTable(str(tmp_path / "up")).to_pyarrow_table().num_rows == 1
    with pytest.raises(Exception):  # noqa: B017 - nothing was written
        DeltaTable(str(tmp_path / "down"))


# -- an exact double measure of a node's state (ruling 483) --------------------

BOUNDED = [_.x.notnull(), _.x >= 0, _.x <= 1.7e308]


def _sums(name, read=True, requires=BOUNDED, **options):
    def body(samples):
        agg = samples.group_by("g").aggregate(n=samples.count(), s=samples.x.sum())
        return agg if read else agg.select("g", "n")

    body.__name__ = name
    return sv.transform(requires={"samples": requires}, **options)(body)


def _frame(rows):
    return pa.table({"g": [g for g, _ in rows], "x": pa.array([x for _, x in rows], pa.float64())})


def _job(transform, source):
    node = transform(from_frame(lambda: source["t"], name="samples"))
    return node, lambda: sv.group(node).refresh()


@pytest.mark.parametrize("read", [True, False], ids=["read", "unread"])
def test_a_sum_of_finite_doubles_that_overflows_holds_the_refresh(read):
    """#4647, ruling 483: the reference raises where a SUM of finite doubles
    is ±inf, and `Report.run` refuses such a batch. A refresh holds instead of
    committing `inf`, on its first build and on a later batch, whether or not
    the view reads the sum (A4); its state and versions stay."""
    source = {"t": _frame([(1, 1e308), (2, 1.0)])}
    node, refresh = _job(_sums("sums", read), source)
    assert refresh().outcome != "held"
    view = node._stage.view
    before, versions = view.rows(), dict(view.versions)
    source["t"] = _frame([(1, 1e308), (1, 1e308), (2, 1.0)])
    r = refresh()
    assert r.outcome == "held"
    held = str(r.nodes[0].held)
    assert "a run-time check fired: overflow to infinity: sum(x) stays finite" in held
    assert view.rows() == before and view.versions == versions
    # The first build of the same rows holds too.
    first, refresh_first = _job(_sums("first", read), source)
    assert refresh_first().outcome == "held" and first._stage is None


def test_a_profile_that_gives_infinity_keeps_it_in_the_state():
    """Ruling 483, A3: the exact state raises on an overflow where the profile's
    `float_overflow` raises, the portable one's, and keeps `inf` where it gives
    it, DuckDB's. The refresh itself does what `Report.run` does: a report under
    DuckDB's semantics assumes the SUM stays finite too (C7)."""
    exact = [_exact_sum.Exact(0, "fsum"), _exact_sum.Exact(1, "var")]
    assert _raising("portable", exact) == {0, 1}
    assert _raising("duckdb", exact) == frozenset()
    big = _exact_sum.scaled(1e308)
    mo = [2 * big, 0, 0, 0]
    assert _exact_sum.overflows("fsum", mo, _exact_sum.finish("fsum", mo, 2))


def test_an_exact_state_view_keeps_infinity_under_duckdb_semantics():
    """D5, D6: under DuckDB's profile a SUM of doubles past the largest is
    +inf, as DuckDB gives it, and a view that finishes the SUM from exact
    state keeps it: it does not rest on the report's assumption about the
    engine's running sum, which `Report.run` needs."""
    source = {"t": _frame([(1, 1e308), (1, 1e308)])}
    node, refresh = _job(_sums("duck", semantics="duckdb"), source)
    assert refresh().outcome != "held"
    assert node._stage.view.rows() == [(1, 2, math.inf)]


def test_a_view_without_exact_state_holds_under_duckdb_semantics():
    """D6: a double SUM beside a MIN has no exact state; under DuckDB's
    semantics the view checks the report's assumption and holds, as
    `Report.run` refuses the batch."""

    @sv.transform(requires={"samples": BOUNDED}, semantics="duckdb")
    def duck_mins(samples):
        agg = samples.group_by("g").aggregate(m=samples.x.min(), s=samples.x.sum())
        return agg.select("g", "m")

    source = {"t": _frame([(1, 1.0)])}
    node, refresh = _job(duck_mins, source)
    assert refresh().outcome != "held"
    source["t"] = _frame([(1, 1.0), (1, 1.7e308), (1, 1.7e308)])
    assert refresh().outcome == "held"


def test_an_avg_whose_exact_sum_is_past_the_largest_double_is_finite():
    """Ruling 483, A5: AVG of three 1.7e308 is 1.7e308, from the exact sum."""

    @sv.transform(requires={"samples": BOUNDED})
    def avgs(samples):
        return samples.group_by("g").aggregate(a=samples.x.mean())

    node, refresh = _job(avgs, {"t": _frame([(1, 1.7e308)] * 3)})
    assert refresh().outcome != "held"
    assert node._stage.view.rows() == [(1, 1.7e308)]


def test_a_sum_with_an_infinity_among_its_values_keeps_it():
    """Ruling 483, A5: +inf among the values is no overflow."""
    node, refresh = _job(
        _sums("infinite", requires=[_.x.notnull(), _.x >= 0]),
        {"t": _frame([(1, math.inf), (1, 1.0)])},
    )
    assert refresh().outcome != "held"
    assert node._stage.view.rows() == [(1, 2, math.inf)]


@sv.transform(requires={"samples": BOUNDED})
def squares_unread(samples):
    return samples.mutate(y=samples.x * samples.x).select("g", "x")


def test_an_unread_value_that_overflows_holds_the_refresh():
    """Ruling 483, A7: the report assumes `x * x` stays finite, and the
    maintained plan never computes `y`. Each refresh checks the assumption on
    every row of the view's inputs, and holds where it breaks."""
    source = {"t": _frame([(1, 1.0), (2, 2.0)])}
    node, refresh = _job(squares_unread, source)
    assert refresh().outcome != "held"
    # A batch that keeps it is checked on every row, and the summary says so.
    source["t"] = _frame([(1, 1.0), (2, 2.0), (3, 3.0)])
    assert "every input row checked: x * x stays finite" in str(refresh())
    view = node._stage.view
    before, versions = view.rows(), dict(view.versions)
    source["t"] = _frame([(1, 1.0), (2, 2.0), (3, 3.0), (4, 1.7e308)])
    r = refresh()
    assert r.outcome == "held"
    assert str(r.nodes[0].held).startswith("a run-time check fired: overflow to infinity;")
    assert view.rows() == before and view.versions == versions
    # The first build checks it too.
    first, refresh_first = _job(squares_unread, {"t": _frame([(1, 1.7e308)])})
    assert refresh_first().outcome == "held" and first._stage is None


# -- ruling 483, amendment C ------------------------------------------------


@sv.transform(requires={"samples": BOUNDED})
def squares_inner(samples):
    return samples.mutate(y=samples.x * samples.x).select("g", "x")


@sv.transform()
def plain_outer(squares_inner):
    return squares_inner.select("g", "x")


def test_an_upstream_transform_s_unread_value_is_checked():
    """C3: the inner transform assumes `x * x` stays finite and never computes
    it; the outer one, fused into the same node, assumes nothing. The refresh
    must not commit where the inner report's check refuses."""
    node = plain_outer(squares_inner(from_frame(lambda: _frame([(1, 1.7e308)]), name="samples")))
    r = sv.group(node).refresh()
    assert r.outcome == "held"
    held = str(r.nodes[0].held)
    assert held.startswith(
        "a run-time check fired: overflow to infinity; the batch breaks an assumed "
        "precondition, x * x stays finite on finite inputs"
    )


@sv.transform(requires={"samples": [_.x.notnull(), _.x >= 0, _.x <= 2**62 + 1]})
def int_counts(samples):
    agg = samples.group_by("g").aggregate(n=samples.count(), s=samples.x.sum())
    return agg.select("g", "n")


def _ints(xs):
    return pa.table({"g": [1] * len(xs), "x": pa.array(xs, pa.int64())})


#: What a node holds on when a sum the state keeps leaves 64 bits, the same
#: on every engine (ruling 485).
SUM_HELD = (
    "a run-time check fired: SUM overflow; the batch breaks an assumed precondition, "
    "sum(x) fits 64 bits in every group; nothing was committed"
)


@pytest.mark.parametrize("case", ["product", "sum"])
@pytest.mark.parametrize("engine", PROFILED)
def test_an_unread_integer_sum_past_64_bits_commits_nothing(engine, case):
    """C7, D1, E1, ruling 485: an integer SUM the view drops, past 64 bits. The view
    takes no whole-input check for it: no build and no refresh commits a group
    whose sum left 64 bits, on every engine. "product": a batch of two equal
    rows, whose contribution multiplies 2^62 by 2; "sum": rows 2^62 - 1 and
    2^62 + 1, with no product past 64 bits."""
    first = int_counts(from_frame(lambda: _ints([2**62] * 3), name="samples"))
    assert first.refresh(engine=engine).outcome == "held" and first._stage is None
    source = {"t": _ints([2**62])}
    node = int_counts(from_frame(lambda: source["t"], name="samples"))
    assert node.refresh(engine=engine).outcome != "held"
    view = node._stage.view
    assert not view.assumed
    before, versions = view.rows(), dict(view.versions)
    source["t"] = _ints([2**62] * 3 if case == "product" else [2**62, 2**62 - 1, 2**62 + 1])
    r = node.refresh(engine=engine)
    assert r.outcome == "held" and r.nodes[0].held.startswith(SUM_HELD), r.nodes[0].held
    assert view.rows() == before and view.versions == versions


def test_an_unread_double_sum_without_exact_state_holds():
    """C7: a double SUM beside a MIN has no exact state (its touched groups
    are recomputed); the view drops the SUM."""

    @sv.transform(requires={"samples": BOUNDED})
    def mins(samples):
        agg = samples.group_by("g").aggregate(m=samples.x.min(), s=samples.x.sum())
        return agg.select("g", "m")

    source = {"t": _frame([(1, 1.0)])}
    node, refresh = _job(mins, source)
    assert refresh().outcome != "held"
    source["t"] = _frame([(1, 1.0), (1, 1.7e308), (1, 1.7e308)])
    r = refresh()
    assert r.outcome == "held", str(r)


@sv.transform(requires={"samples": BOUNDED}, ensures=BOUNDED)
def bounded(samples):
    return samples.select("g", "x")


def test_a_view_over_an_input_it_computes_itself_checks_its_fused_report():
    """C2, C4, F (G2, G4): `squares_unread` assumes `x * x` stays finite and
    reads its input, `bounded`'s result computed in the same view, which no
    refresh holds. The view checks the report of its fused query over the
    stored `samples` instead: it builds, and a batch that breaks the
    assumption holds the refresh."""
    source = {"t": _frame([(1, 1.0)])}
    node = squares_unread(bounded(from_frame(lambda: source["t"], name="samples")))
    assert node.refresh().outcome != "held"
    view = node._stage.view
    assert [a.report.assumed for a in view.assumed]
    before, versions = view.rows(), dict(view.versions)
    source["t"] = _frame([(1, 1.0), (2, 1.7e308)])
    r = node.refresh()
    assert r.outcome == "held"
    assert str(r.nodes[0].held).startswith("a run-time check fired: overflow to infinity;")
    assert view.rows() == before and view.versions == versions


@sv.transform(requires={"samples": BOUNDED})
def small_unstated(samples):
    return samples.filter(samples.x.between(0, 10)).select("g", "x")


def test_a_fused_report_that_assumes_nothing_builds_with_no_check():
    """Ruling 483, G (H2): `small_unstated` bounds `x` without stating it, so
    `squares_unread`'s own report, which knows its input by the stated
    guarantees alone, assumes `x * x` stays finite. The fused query's report
    sees the bound and assumes nothing: the view is built, with nothing to
    check."""
    source = {"t": _frame([(1, 1.0), (2, 1.7e308)])}
    node = squares_unread(small_unstated(from_frame(lambda: source["t"], name="samples")))
    assert node.refresh().outcome != "held"
    assert node._stage.view.assumed == []


def _int_frame(rows):
    return pa.table({"g": [g for g, _ in rows], "x": pa.array([x for _, x in rows], pa.int64())})


@sv.transform(requires={"samples": [_.x.notnull(), _.x >= 0]})
def ints(samples):
    return samples.select("g", "x")


@sv.transform(requires={"samples": [_.x.notnull(), _.x >= 0]})
def int_totals(samples):
    return sv.sql(
        "SELECT g, coalesce(sum(x), 1) AS total FROM samples GROUP BY g",
        tables={"samples": samples},
    )


def test_a_fused_touched_groups_sum_past_64_bits_holds():
    """Ruling 483, G (H3): the SQL-model views' shape with the bound free. A
    fused SQL view that recomputes touched groups over `ints`, computed in the
    same view, checks its fused report: a batch whose integer SUM leaves 64
    bits holds and commits nothing."""
    source = {"t": _int_frame([(1, 2**62)])}
    node = int_totals(ints(from_frame(lambda: source["t"], name="samples")))
    assert node.refresh().outcome != "held"
    view = node._stage.view
    assert view.linear is None and view.assumed
    before, versions = view.rows(), dict(view.versions)
    source["t"] = _int_frame([(1, 2**62), (1, 2**62), (1, 2**62)])
    r = node.refresh()
    assert r.outcome == "held"
    assert "overflow" in str(r.nodes[0].held)
    assert view.rows() == before and view.versions == versions


@sv.transform(requires={"samples": [_.x.notnull(), _.x >= -(2**62), _.x <= 2**62]})
def int_sums(samples):
    return samples.group_by("g").aggregate(n=samples.count(), s=samples.x.sum())


@pytest.mark.parametrize("engine", PROFILED)
def test_a_batch_whose_contribution_leaves_64_bits_commits_the_group_sum(engine):
    """#4665, ruling 485: a group at -2^62 and a batch of two equal rows of
    2^62, one entry of weight 2 whose contribution is 2^63. The group's sum,
    2^62, fits: the batch commits it on every engine."""
    source = {"t": _ints([-(2**62)])}
    node = int_sums(from_frame(lambda: source["t"], name="samples"))
    assert node.refresh(engine=engine).outcome != "held"
    source["t"] = _ints([-(2**62), 2**62, 2**62])
    r = node.refresh(engine=engine)
    assert r.outcome != "held", str(r)
    assert node._stage.view.rows() == [(1, 3, 2**62)]


INT_BOUNDS = [_.x.notnull(), _.x >= -(2**62), _.x <= 2**62]


@sv.transform(requires={"samples": [*INT_BOUNDS, _.y.notnull(), _.y >= 0, _.y <= 1]})
def int_and_double_sums(samples):
    return samples.group_by("g").aggregate(s=samples.x.sum(), f=samples.y.sum())


@sv.transform(requires={"samples": INT_BOUNDS})
def int_sum_and_min(samples):
    return samples.group_by("g").aggregate(s=samples.x.sum(), m=samples.x.min())


def _rows(xs, ys=None):
    t = _ints(xs)
    return t if ys is None else t.append_column("y", pa.array(ys, pa.float64()))


@pytest.mark.parametrize("engine", PROFILED)
def test_a_wide_contribution_beside_a_double_sum_commits_the_group_sum(engine):
    """#4665: as above, in a view whose state also keeps a double SUM's exact
    moments, where the batch's contributions are added up per group before
    the merge (ruling 485: that pre-aggregate stays wide)."""
    source = {"t": _rows([-(2**62)], [0.5])}
    node = int_and_double_sums(from_frame(lambda: source["t"], name="samples"))
    assert node.refresh(engine=engine).outcome != "held"
    source["t"] = _rows([-(2**62), 2**62, 2**62], [0.5, 0.25, 0.25])
    r = node.refresh(engine=engine)
    assert r.outcome != "held", str(r)
    assert node._stage.view.rows() == [(1, 2**62, 1.0)]


@pytest.mark.parametrize("engine", PROFILED)
def test_a_wide_contribution_beside_a_min_that_deletes_commits_the_group_sum(engine):
    """#4665: as above, in a view with a MIN, whose batch also deletes from
    the group, so the group is recomputed (`regroup`)."""
    source = {"t": _ints([-(2**62), 5])}
    node = int_sum_and_min(from_frame(lambda: source["t"], name="samples"))
    assert node.refresh(engine=engine).outcome != "held"
    source["t"] = _ints([-(2**62), 2**62, 2**62])
    r = node.refresh(engine=engine)
    assert r.outcome != "held", str(r)
    assert node._stage.view.rows() == [(1, 2**62, -(2**62))]


@pytest.mark.parametrize("engine", PROFILED)
def test_a_stored_integer_sum_state_resumes_under_the_wide_plans(engine, tmp_path):
    """#4665, ruling 485: the state keeps its BIGINT sums, so a state stored
    before resumes as it is, not computed again; the next batch, whose
    contribution leaves 64 bits, gives what a full recompute gives."""
    source = {"t": _ints([-(2**62)])}

    def job():
        node = int_sums(from_frame(lambda: source["t"], name="samples"))
        return node.write(DeltaSink(str(tmp_path / "sums")))

    job().refresh(engine=engine)
    node = job()
    entry = node.refresh(engine=engine)[node.name]
    assert entry.started is not None and entry.started.startswith("resumed from")
    source["t"] = _ints([-(2**62), 2**62, 2**62])
    r = node.refresh(engine=engine)
    assert r.outcome != "held", str(r)
    view = node._stage.view
    assert view.rows() == view.recompute() == [(1, 3, 2**62)]


@sv.transform(requires={"samples": [_.x.notnull(), _.x >= 0, _.x <= 2**62]}, on_inferred="warn")
def narrow_cast_sums(samples):
    return samples.group_by("g").aggregate(s=samples.x.cast("int32").sum())


@pytest.mark.parametrize("engine", PROFILED)
def test_a_users_cast_guard_is_checked_before_the_first_build(engine):
    """Ruling 485 B2: the user's own guards in `init` and `regroup` are the
    report's preconditions, checked on the same input before the plan runs,
    so a check that fires inside it is a sum the state keeps (`_decides`
    takes only those). A cast out of range stops at its own precondition."""
    node = narrow_cast_sums(from_frame(lambda: _ints([2**40]), name="samples"))
    with pytest.raises(PreconditionError, match=r"_\.x < 2\*\*31"):
        node.refresh(engine=engine)


@sv.transform(on_unproved="warn")
def unproved_cast_sums(samples):
    return samples.group_by("g").aggregate(s=samples.x.cast("int32").sum())


@pytest.mark.parametrize("engine", PROFILED)
def test_an_unverified_users_cast_guard_is_checked_before_the_first_build(engine):
    """Ruling 485 C: an unverified node checks the same preconditions on its
    input before `init`, so its own cast never fires as a sum's check."""
    node = unproved_cast_sums(from_frame(lambda: _ints([2**40]), name="samples"))
    with pytest.raises(PreconditionError, match=r"_\.x < 2\*\*31"):
        node.refresh(engine=engine, unverified=True)
