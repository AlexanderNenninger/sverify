"""Composing contracted transformations: a downstream precondition on an
upstream result is proved from the upstream contract, never checked on data."""

from datetime import datetime
from typing import Any

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _pipelines import bound_orders, spy_on
from sverify.conditions import label, range_conditions
from sverify.contracts import _NO_OVERFLOW, provenance
from sverify.errors import (
    CompositionError,
    PreconditionError,
    UnprovedWarning,
    VerificationError,
)
from sverify.io import StaticSource
from sverify_dev.examples import orders

#: What a step hands on of `amount` beside its `ensures` (`Provenance.ranges`).
FITS = [label(c) for c in range_conditions({"amount": _NO_OVERFLOW})]


@sv.transform(
    requires={"orders": [_.amount >= 0, _.amount < 1_000_000_000]},
    ensures=[_.amount >= 0, _.amount < 1_000_000_000, _.amount.notnull()],
)
def paid(orders):
    return orders.filter(orders.amount.notnull())


@sv.transform(
    requires={"t": [_.amount >= 0, _.amount < 1_000_000_000, _.amount.notnull()]},
    ensures=[_.doubled >= 0, _.doubled < 2_000_000_000, _.doubled.notnull()],
)
def doubled(t):
    return t.select(t.id, doubled=t.amount * 2)


@sv.transform(requires={"t": ["doubled > 0"]}, ensures=["doubled > 0"])
def positive(t):
    return t


def test_composed_contracts_connect():
    result = doubled(paid(orders))
    report = doubled.report
    assert report is not None and report.verdict == sv.Verdict.PROVED
    # `doubled` was proved against `paid`'s guarantees, not against `orders`.
    assert report.requires == {
        "paid": [
            "(_.amount >= 0)",
            "(_.amount < 1000000000)",
            "_.amount.notnull()",
            *FITS,
        ]
    }
    prov = provenance(result)
    assert prov is not None and prov.transform is doubled
    assert {t: [label(c) for c in cs] for t, cs in prov.external.items()} == {
        "orders": ["(_.amount >= 0)", "(_.amount < 1000000000)"]
    }
    assert not prov.unproved_links


def test_broken_link_names_both_sides():
    @sv.transform(ensures=[_.amount.notnull()])
    def not_null(orders):
        return orders.filter(orders.amount.notnull())

    with pytest.raises(CompositionError) as e:
        doubled(not_null(orders))
    msg = str(e.value)
    assert msg.startswith("doubled needs (_.amount >= 0) (it may be FALSE on some rows), ")
    assert "not_null only guarantees _.amount.notnull(); state it in not_null's `ensures`" in msg
    assert msg.endswith('or set `on_unproved="check"` to check it on the data')


def test_a_link_the_lenses_undo_names_its_condition():
    """`unique(id, ids)` on `collected` is proved by the key `id`, but rests
    on the order of `ids`, which the observation ignores: the composition
    fails and names it, where `report.unproved` was empty (ruling 496, #4936)."""

    @sv.transform(ensures=[sv.unique("id")])
    def collected(orders):
        return orders.group_by("id").aggregate(ids=orders.amount.collect())

    @sv.transform(requires={"collected": [sv.unique("id", "ids")]})
    def keys(collected):
        return collected.select("id")

    with pytest.raises(CompositionError) as e:
        keys(collected(orders))
    assert "keys needs unique(id, ids) (" in str(e.value)
    assert [c.label for c in e.value.report.unproved] == ["unique(id, ids)"]


def test_obligation_may_follow_from_more_than_the_ensures():
    # `positive` needs `doubled > 0`, which `doubled` does not promise but
    # establishes from what `strictly_paid` guarantees.
    @sv.transform(
        requires={"orders": [_.amount > 0, _.amount < 1_000_000_000]},
        ensures=[_.amount > 0, _.amount < 1_000_000_000],
    )
    def strictly_paid(orders):
        return orders.filter(orders.amount.notnull())

    positive(doubled(strictly_paid(orders)))
    with pytest.raises(CompositionError, match="positive needs doubled > 0"):
        positive(doubled(paid(orders)))


def test_links_are_not_checked_on_data(monkeypatch):
    checked = spy_on(
        monkeypatch,
        "sverify.contracts.checked_counts",
        lambda t, name, conds, *a: [label(c) for c in conds],
    )
    data = bound_orders([(1, "ada", 5), (2, "bob", 7)])
    result = doubled(paid(data))
    # Only the base table's precondition is checked on the data.
    assert checked == [["(_.amount >= 0)", "(_.amount < 1000000000)"]]
    assert sorted(result.execute()["doubled"]) == [10, 14]


def test_plain_ibis_in_the_chain():
    # A plain expression carries no guarantees, but obligations that follow
    # from its own operations are still proved...
    doubled(paid(orders).filter(_.id > 3))
    doubled(orders.filter(orders.amount > 0))
    # ...and the rest are checked on the data like a base table's.
    with pytest.raises(PreconditionError, match="violate"):
        doubled(bound_orders([(1, "ada", -5)]).filter(_.id > 0))
    prov = provenance(doubled(bound_orders([(1, "ada", 5)]).filter(_.id > 0)))
    assert prov is not None and prov.unproved_links


def test_keys_propagate_through_links():
    @sv.transform(
        requires={"orders": [sv.unique("id"), _.amount < 1_000_000_000]},
        ensures=[sv.unique("id"), _.amount < 1_000_000_000],
    )
    def big(orders):
        return orders.filter(orders.amount > 10)

    @sv.transform(
        requires={"t": [sv.unique("id"), _.amount < 1_000_000_000]}, ensures=[sv.unique("id")]
    )
    def tagged(t):
        return t.mutate(tag=t.amount + 1)

    tagged(big(orders))
    assert tagged.report is not None
    assert tagged.report.requires == {
        "big": [
            "unique(id)",
            "(_.amount < 1000000000)",
            *FITS,
        ]
    }
    with pytest.raises(CompositionError, match=r"tagged needs unique\(id\)"):
        tagged(paid(orders))


def test_two_contracted_inputs():
    @sv.transform(
        requires={
            "a": [_.doubled.notnull(), _.doubled < 2_000_000_000],
            "b": [_.amount.notnull(), _.amount < 1_000_000_000],
        },
        ensures=[_.total.notnull()],
    )
    def combine(a, b):
        j = a.join(b, a.id == b.id)
        return j.select(total=j.doubled + j.amount)

    combine(doubled(paid(orders)), paid(orders))
    assert combine.report is not None
    assert set(combine.report.requires) == {"doubled", "paid"}


def test_runtime_mode_checks_a_broken_link_on_data():
    @sv.transform(ensures=[_.amount.notnull()])
    def not_null(orders):
        return orders.filter(orders.amount.notnull())

    @sv.transform(requires={"t": [_.amount >= 0]}, ensures=[_.amount >= 0], on_unproved="check")
    def lenient(t):
        return t

    lenient(not_null(bound_orders([(1, "ada", 5)])))
    with pytest.raises(PreconditionError, match="violate"):
        lenient(not_null(bound_orders([(1, "ada", -5)])))
    prov = provenance(lenient(not_null(bound_orders([(1, "ada", 5)]))))
    assert prov is not None and prov.unproved_links == ["lenient: (_.amount >= 0) on t"]


def test_an_incremental_view_over_an_unproved_link_names_its_exit():
    """#1051: a link checked on data cannot be kept by a view; the message says
    to prove it in the producer's `ensures`."""
    from sverify.contracts import view_contract

    @sv.transform(ensures=[_.amount.notnull()])
    def not_null(orders):
        return orders.filter(orders.amount.notnull())

    @sv.transform(requires={"t": [_.amount >= 0]}, ensures=[_.amount >= 0], on_unproved="check")
    def lenient(t):
        return t

    with pytest.raises(ValueError, match=r"not proved.*state them in the `ensures` of the"):
        view_contract(lenient(not_null(bound_orders([(1, "ada", 5)]))))


def test_a_key_of_one_column_named_with_a_comma_is_not_a_key_of_two():
    """#4352, M11: `unique("a, b")` and `unique("a", "b")` share a label, and
    only the second is the key `down` needs, so the link is proved, and fails."""

    @sv.transform(requires={"t": [sv.unique("a, b")]}, ensures=[sv.unique("a, b")])
    def up(t):
        return t.select("a, b", "a", "b")

    @sv.transform(requires={"v": [sv.unique("a", "b")]})
    def down(v):
        return v.select("a", "b")

    t = ibis.table({"a, b": "int64", "a": "int64", "b": "int64"}, name="t")
    with pytest.raises(CompositionError, match=r"down needs unique\(a, b\)"):
        down(up(t))


def test_a_transform_proves_each_timestamp_precision_on_its_own():
    """#4352, M6: Ibis's SQL is `TO_TIMESTAMP(x)` for a cast to every
    precision; the second call proves its own plan, which floors to seconds."""

    @sv.transform(requires={"t": [_.x.notnull() & (_.x >= -1_000_000) & (_.x <= 1_000_000)]})
    def stamp(t, ty):
        return t.select(y=t.x.cast(ty))

    t = ibis.table({"x": "float64"}, name="t")
    plans = []
    for ty in ("timestamp(6)", "timestamp(0)"):
        stamp(t, ty)
        assert stamp.report is not None
        plans.append(str(stamp.report.internal_plan))
    assert ["date_trunc" in p for p in plans] == [False, True]


def test_a_plain_input_is_non_null_where_its_plan_proves_it():
    """#4326: Ibis types `lag()` of a non-NULL column as non-NULL, and the
    placeholder of a plain input takes its nullability from the proof."""
    t = ibis.table({"x": "!int64"}, name="t")

    @sv.transform(ensures=[_.prev.notnull()])
    def lagged(w):
        return w

    @sv.transform(ensures=[_.x.notnull()])
    def kept(w):
        return w

    with pytest.raises(sv.errors.VerificationError):
        lagged(t.select(prev=t.x.lag().over(order_by=t.x)))
    kept(t.filter(t.x > 0))  # proved: the filter keeps x non-NULL


def test_tables_must_give_the_expressions_own_schema():
    """#4324: the plan reads `t` as (a, b); conditions on (b, a) would name
    the wrong columns."""
    t = ibis.table({"a": "int64", "b": "int64"}, name="t")
    with pytest.raises(ValueError, match=r"tables\['t'\] is \(b int64, a int64\)"):
        sv.verify(
            t,
            tables={"t": ibis.schema({"b": "int64", "a": "int64"})},
            requires={"t": [sv.unique("b")]},
            ensures=[sv.unique("a")],
        )


def test_two_tables_of_one_name_are_refused():
    """#4328: a plan names a table without its database."""
    east = ibis.table({"id": "int64"}, name="orders", database="east")
    west = ibis.table({"id": "int64"}, name="orders", database="west")
    with pytest.raises(sv.errors.UnsupportedError, match="two tables named 'orders'"):
        sv.verify(east.union(west))


def test_a_computed_timestamp_is_not_taken_to_lie_in_the_calendar():
    """#4475 X7: the consumer's placeholder reads `x` as a table column, which
    the checker takes to lie in 0001–9999; the producer has to prove it."""
    t = ibis.table({"ts": "timestamp", "n": "int64"}, name="t")
    bounded = {"t": [(_.n >= 0) & (_.n < 2**40)]}
    later = t.ts + t.n.as_interval("s")
    shift = sv.transform(requires=bounded)(lambda t: t.select(x=later))
    year = sv.transform()(lambda s: s.select(y=s.x.year()))
    assert sv.verify(t.select(y=later.year()), requires=bounded).verdict != "proved"
    with pytest.raises(CompositionError, match=r"TIMESTAMP '9999-12-31 23:59:59.999999'") as e:
        year(shift(t))
    assert "For x: that is the portable profile's calendar, 0001–9999" in str(e.value)
    same = sv.transform()(lambda t: t.select(x=t.ts))
    year(same(t))  # a column read lies in the calendar by its type
    # A producer whose bounds keep the timestamp in the calendar proves it.
    early = {"t": [(_.n >= 0) & (_.n < 1000), _.ts < ibis.timestamp("9999-01-01")]}
    kept = sv.transform(requires=early)(lambda t: t.select(x=later))
    prov = provenance(year(kept(t)))
    assert prov is not None and prov.unproved_links == []


_NS = ibis.table({"k": "int64", "x": "timestamp(9)", "y": "timestamp(6)"}, name="t")


@pytest.mark.parametrize("ensures", [[], [_.k > 0]])
@pytest.mark.parametrize("x", [_NS.x, _NS.x.coalesce(_NS.x), ibis.ifelse(_NS.k > 1, _NS.x, _NS.x)])
def test_a_transform_reads_anothers_nanosecond_column(x, ensures):
    """#6925: no condition compares nanoseconds with the calendar's ends. The values
    are ones that were read, which lie in it."""
    first = sv.transform(ensures=ensures)(lambda t: t.filter(t.k > 0).select("k", x=x))
    second = sv.transform(ensures=[_.k > 1])(lambda rows: rows.filter(rows.k > 1))
    prov = provenance(second(first(_NS)))
    assert prov is not None and prov.unproved_links == []


@pytest.mark.parametrize(
    "x", [_NS.y.cast("timestamp(9)"), _NS.x + ibis.interval(days=9)], ids=["cast", "add"]
)
def test_a_computed_nanosecond_timestamp_is_still_refused(x):
    """The producer's plan is read though it guarantees nothing: an operation that makes
    a new timestamp in nanoseconds could leave the calendar (#6925, #2318)."""
    first = sv.transform()(lambda t: t.select("k", x=x))
    second = sv.transform()(lambda rows: rows.filter(rows.k > 1))
    with pytest.raises(
        sv.errors.UnsupportedError, match="timestamp in nanoseconds is not supported"
    ):
        second(first(_NS))


@pytest.mark.parametrize("ts", ["timestamp", "date", "string"])
@pytest.mark.parametrize("mode", ["error", "warn", "check"])
def test_a_missing_guarantee_is_named_beside_a_timestamp(mode, ts):
    """#5910: a calendar column of the producer's changes nothing about the error."""
    events = ibis.table({"ts": ts, "v": "int64"}, name="events")
    first = sv.transform()(lambda events: events.select("ts", "v"))
    second = sv.transform(requires={"rows": [_.v >= 0]}, on_unproved=mode)(
        lambda rows: rows.select("v")
    )
    if mode == "warn":
        with pytest.warns(UnprovedWarning, match=r"needs \(_\.v >= 0\)") as w:
            assert second(first(events)).columns == ("v",)
        said = str(w[0].message)
    else:
        with pytest.raises(CompositionError, match=r"needs \(_\.v >= 0\)") as e:
            second(first(events))
        said = str(e.value)
    assert "calendar" not in said


def test_a_timestamp_with_a_time_zone_composes_as_a_plain_one():
    """#4475 X7 for `timestamp('UTC')`: the checker gives a timestamp with a
    time zone no range by its type, so a link asks no calendar of it, and a
    passed-through one composes proved. Before, the link's condition compared
    it with a naive TIMESTAMP and could not be read (#1725)."""
    t = ibis.table({"ts": "timestamp('UTC')", "n": "int64"}, name="t")
    keep = sv.transform()(lambda s: s.filter(s.x.notnull()))
    same = sv.transform()(lambda t: t.select(x=t.ts))
    prov = provenance(keep(same(t)))
    assert prov is not None and prov.unproved_links == []
    # Without the obligation nothing more is proved: the year of a computed
    # time-zoned timestamp is unproved directly and through a link alike.
    # (Arithmetic on one is refused, #1725, so it is computed by a cast.)
    u = ibis.table({"ts": "timestamp", "n": "int64"}, name="u")
    bounded = {"u": [(_.n >= 0) & (_.n < 1000)]}
    later = (u.ts + u.n.as_interval("s")).cast("timestamp('UTC')")
    assert sv.verify(u.select(y=later.year()), requires=bounded).verdict != "proved"
    shift = sv.transform(requires=bounded)(lambda u: u.select(x=later))
    year = sv.transform()(lambda s: s.select(y=s.x.year()))
    with pytest.raises(VerificationError, match="DATE_PART_year"):
        year(shift(u))


def test_a_computed_timestamp_is_checked_on_the_data_where_asked():
    """Ruling 477 D1: under `on_unproved="check"` the calendar is checked on
    the producer's rows, passing inside it and failing past 9999."""
    shift = sv.transform(requires={"t": [(_.n >= 0) & (_.n < 10**6)]})(
        lambda t: t.select(x=t.ts + t.n.as_interval("s"))
    )
    year = sv.transform(on_unproved="check")(lambda s: s.select(y=s.x.year()))

    def rows(seconds):
        con = sv.connect()
        schema = ibis.schema({"ts": "timestamp", "n": "int64"})
        con.create("t", schema, [(datetime(9999, 12, 31, 23, 0), seconds)])
        return con.table("t")

    year(shift(rows(60)))
    with pytest.raises(PreconditionError, match="violate"):
        year(shift(rows(7200)))


def test_a_computed_timestamp_in_a_list_is_refused_until_it_can_be_stated():
    """Ruling 477 C5: the checker grants a list's elements (and a struct's
    fields) the calendar, and no condition states it of them yet; a
    passed-through column composes."""
    t = ibis.table({"ts": "timestamp", "s": "array<timestamp>"}, name="t")
    computed = sv.transform()(lambda t: t.select(s=ibis.array([t.ts])))
    passed = sv.transform()(lambda t: t.filter(t.ts.notnull()).select("s"))
    read = sv.transform()(lambda u: u.select(y=u.s.length()))
    with pytest.raises(CompositionError, match="cannot yet state that of nested values"):
        read(computed(t))
    read(passed(t))


# -- a choice left open upstream (#4474) ---------------------------------------


@sv.transform(on_unproved="warn")
def _top(t):
    return t.order_by(_.amount.desc()).limit(1)


@sv.transform(on_unproved="warn")
def _large(t):
    return t.filter(_.amount > 10)


@sv.transform()
def _ids(u):
    return u.select("id")


def _amounts():
    import pyarrow as pa

    return StaticSource(pa.table({"id": [1, 2], "amount": [30, 30]}), name="t")


def test_a_projection_over_an_open_limit_is_not_determined():
    """#4474: `_ids` is proved over a placeholder for `_top`, one fixed
    table, but `_top`'s LIMIT picks between two rows that tie. The node's
    report says so, and its view keeps the row ordinal for the choice."""
    node = _amounts().pipe(_top).pipe(_ids)
    node.refresh()
    assert node.report is not None and not node.report.deterministic
    stage = node._stage
    assert stage is not None
    assert not stage.view.deterministic
    assert stage.view.lens_rows == "sequence"


def test_a_projection_over_a_determined_input_stays_determined():
    node = _amounts().pipe(_large).pipe(_ids)
    assert node.report is not None and node.report.deterministic


def test_a_projection_over_a_stored_choice_stays_determined(tmp_path):
    """The stored node's rows are data: the choice was made when they were
    written."""
    from sverify.io import DeltaSink

    stored = _amounts().pipe(_top).write(DeltaSink(str(tmp_path / "top")))
    node = stored.pipe(_ids)
    assert node.report is not None and node.report.deterministic


@pytest.mark.parametrize(("semantics", "same"), [("portable", True), ("duckdb", False)])
def test_a_projection_over_an_engines_open_option_is_not_determined(semantics, same):
    """#5203: the portable semantics fixes which group has the smallest sum of
    doubles; DuckDB's profile leaves the order of the additions open, and so
    the group. The view over both says so, though the last step reads one
    fixed table."""
    import pyarrow as pa

    from sverify.contracts import view_contract

    @sv.transform(on_unproved="warn", semantics=semantics)
    def smallest(t):
        return t.group_by("id").agg(s=_.x.sum()).order_by(["s", "id"]).limit(1)

    @sv.transform(on_unproved="warn", semantics=semantics)
    def ids(u):
        return u.select("id")

    result = ids(smallest(ibis.memtable(pa.table({"id": [1, 2], "x": [0.5, 1.5]}))))
    assert ids.report is not None and ids.report.deterministic and not ids.report._own_open
    assert view_contract(result).deterministic is same
    # The same through nodes, whose view the store reads.
    rows = pa.table({"id": [1, 2], "x": [0.5, 1.5]})
    node = StaticSource(rows, name="t").pipe(smallest).pipe(ids)
    assert view_contract(node._query()._expr).deterministic is same


@pytest.mark.parametrize("requires", [None, {"t": [_.n >= 0, _.n < 1000]}])
@pytest.mark.parametrize("node", [False, True])
def test_a_transform_that_only_calls_others(requires, node):
    """#5234: its own body reads no table, and a condition on its input raised a
    `KeyError`."""

    @sv.transform(ensures=[sv.unique("g")])
    def counts(t):
        return t.group_by("g").aggregate(n=t.count())

    @sv.transform()
    def many(c):
        return c.filter(c.n > 1)

    @sv.transform(requires=requires)
    def busy(t):
        return many(counts(t))

    def source(rows: pa.Table) -> Any:
        if node:
            return StaticSource(rows, name="t")
        con = sv.connect()
        con.put("t", rows)
        return con.table("t")

    rows = pa.table({"g": [1, 1, 2], "n": [3, 4, 5]})
    result: Any = busy(source(rows))
    assert busy.report is not None and busy.report.verdict == sv.Verdict.PROVED
    if node:
        result.refresh()
        assert result.to_arrow().to_pylist() == [{"g": 1, "n": 2}]
    bad = pa.table({"g": [1], "n": [1000]})
    if requires is None:
        busy(source(bad))
        return
    with pytest.raises(PreconditionError, match="n < 1000"):
        result = busy(source(bad))
        if node:
            result.refresh()
