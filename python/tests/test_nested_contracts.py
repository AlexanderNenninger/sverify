"""Contracts on list columns (#925).

The abstract domain describes a list column by its length and by one
abstract value for its elements, so bounds and NOT NULL pass through
`cardinality`, `transform` (Ibis `map`), `filter`, list elements and
`UNNEST` (`docs/nested-values.md`, "Abstract values"). Relations between the
elements of one list are out of scope.
"""

import ibis
from ibis import _

import sverify as sv

T = ibis.table({"id": "int64", "tags": "array<string>", "xs": "array<int64>"}, name="t")


def test_a_filtered_list_keeps_its_length_bound():
    # `filter` keeps some of the elements, so a list of at most 5 tags stays one.
    expr = T.select(T.id, tags=T.tags.filter(lambda s: s != ""))
    report = sv.verify(
        expr,
        requires={"t": [_.tags.notnull(), _.tags.length() <= 5]},
        ensures=[_.tags.length() <= 5, _.tags.length() >= 0],
    )
    assert report.verdict == sv.Verdict.PROVED, report.unproved
    assert str(report.facts["tags"]) == "a list (length ≤ 5; of a string or NULL)"


def test_elements_are_not_null_after_fill_null():
    # `fill_null` on every element, then one row per element: none is NULL.
    expr = T.select(T.id, xs=T.xs.map(lambda x: x.fill_null(0))).unnest("xs")
    report = sv.verify(expr, ensures=[_.xs.notnull()])
    assert report.verdict == sv.Verdict.PROVED, report.unproved
    # Without it, an element may be NULL.
    report = sv.verify(T.select(T.id, T.xs).unnest("xs"), ensures=[_.xs.notnull()])
    assert report.verdict == sv.Verdict.UNPROVED


def test_unnest_keeps_an_element_bound():
    # Elements clipped into [0, 9] stay there once unnested (`clip` keeps NULL).
    clipped = T.xs.map(lambda x: x.fill_null(0).clip(lower=0, upper=9))
    expr = T.select(T.id, xs=clipped).unnest("xs")
    report = sv.verify(expr, ensures=[_.xs >= 0, _.xs <= 9])
    assert report.verdict == sv.Verdict.PROVED, report.unproved


def test_an_element_in_range_is_not_null():
    # A list of at least one non-NULL element has a first element.
    expr = T.select(first=T.xs.map(lambda x: x.fill_null(0))[0])
    report = sv.verify(
        expr, requires={"t": [_.xs.notnull(), _.xs.length() >= 1]}, ensures=[_.first.notnull()]
    )
    assert report.verdict == sv.Verdict.PROVED, report.unproved
    # Without the length, the list may be empty.
    report = sv.verify(expr, requires={"t": [_.xs.notnull()]}, ensures=[_.first.notnull()])
    assert report.verdict == sv.Verdict.UNPROVED


def test_a_position_in_a_list_depends_on_the_order_of_its_elements():
    """An element access (`xs[0]`) reads where an element sits: `[b, a]` and `[a, b]`
    are equal under the default lens (`elements="multiset"`), so the postcondition
    is not proved there; with `elements="sequence"` it is, and a length read
    through `cardinality` is (#2005)."""
    expr = T.select(T.id, xs=T.xs.map(lambda x: x.fill_null(0)))
    first = _.xs[0] == _.id
    default = sv.verify(expr, requires={"t": [_.xs.notnull(), _.xs.length() >= 1]}, ensures=[first])
    assert "elements" in default.ensures[0].ignores, default.ensures[0]
    assert default.verdict != sv.Verdict.PROVED
    exact = sv.verify(
        expr,
        requires={"t": [_.xs.notnull(), _.xs.length() >= 1]},
        ensures=[sv.equivalent(elements="sequence"), first],
    )
    assert not exact.ensures[0].ignores
    sized = sv.verify(expr, requires={"t": [_.xs.notnull()]}, ensures=[_.xs.length() >= 0])
    assert sized.verdict == sv.Verdict.PROVED, sized.unproved


def test_not_null_does_not_depend_on_the_order_of_elements():
    """#6349: equal results have their NULLs in the same places, so `IS NOT NULL` on a list
    or on a BLOB, which might hold one, is proved. A condition that also reads the list
    another way still depends on the order."""
    t = ibis.table({"id": "int64", "xs": "array<int64>", "b": "binary"}, name="t")
    given = {"t": [_.xs.notnull(), _.xs.length() >= 1, _.b.notnull()]}
    report = sv.verify(t.select("id", "xs", "b"), requires=given, ensures=[_.xs.notnull()])
    assert report.verdict == sv.Verdict.PROVED, report.unproved
    report = sv.verify(t.select("id", "xs", "b"), requires=given, ensures=[_.b.notnull()])
    assert report.verdict == sv.Verdict.PROVED, report.unproved
    filled = t.select("id", xs=t.xs.map(lambda x: x.fill_null(0)))
    both = _.xs.notnull() & (_.xs[0] == _.id)
    report = sv.verify(filled, requires=given, ensures=[both])
    assert "elements" in report.ensures[0].ignores
    assert report.verdict != sv.Verdict.PROVED


def test_unnest_keep_empty_gives_an_empty_or_null_list_one_row_of_null():
    # #1917: a project replaces such a list by `[NULL]` before the unnest.
    from sverify.engine import connect

    t = ibis.table({"id": "int64", "xs": "array<int64>", "ss": "array<string>"}, name="t")
    rows = [(1, [1, 2], ["a"]), (2, [], []), (3, None, None), (4, [None, 5], [None])]
    con = connect()
    con.create("t", t.schema(), rows)
    for col, ids in (("xs", [1, 1, 2, 3, 4, 4]), ("ss", [1, 2, 3, 4])):
        report = sv.verify(t.unnest(col, keep_empty=True))
        duck = report.run(con, engine="duckdb").to_pylist()
        assert {r["id"]: r[col] for r in duck if r["id"] in (2, 3)} == {2: None, 3: None}
        assert sorted(r["id"] for r in duck) == ids
        assert sorted(map(str, report.run(con, engine="polars").to_pylist())) == sorted(
            map(str, duck)
        )
