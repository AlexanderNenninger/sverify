"""A `unique` of a hash: the report says that the column is one, and which of the result's
columns it is computed from."""

from __future__ import annotations

import pytest

import sverify as sv
from sverify import report_json

T = {"t": {"id": "BIGINT", "s": "VARCHAR", "n": "BIGINT"}, "u": {"id": "BIGINT", "w": "VARCHAR"}}
KEY = "md5(coalesce(cast(id as varchar), '_') || '-' || coalesce(s, '_'))"


def _made_of(query: str, column: str = "k") -> tuple[str, ...] | None:
    r = sv.verify(
        query,
        tables=T,
        requires={"t": [sv.unique("id")]},
        ensures=[sv.unique(column)],
        dialect="duckdb",
        counterexamples=0,
    )
    [c] = r.ensures
    assert not c.proved and c.reason == "not_a_key"
    assert ("is a hash" in c.why) == (c.hash_of is not None)
    assert report_json.checked(report_json.checked_json(c)).hash_of == c.hash_of
    return c.hash_of


@pytest.mark.parametrize(
    ("query", "columns"),
    [
        (f"select {KEY} as k, id, s from t", ("id", "s")),
        ("select sha256(s) as k, s as label from t", ("label",)),
        # Named only where the result has them all.
        (f"select {KEY} as k, id from t", ()),
        (f"select {KEY} as k from t", ()),
        # Through a CTE, a filter, a window's QUALIFY and a join.
        (
            f"with a as (select {KEY} as h, id as i, s from t where n > 1)"
            " select h as k, s, i, w from a join u on a.i = u.id"
            " qualify row_number() over (partition by i order by w) = 1",
            ("i", "s"),
        ),
        # Of a column a CTE computes, which the result has, or whose own inputs it has.
        ("with a as (select id, s, upper(s) as v from t) select md5(v) as k, v from a", ("v",)),
        ("with a as (select id, s, upper(s) as v from t) select md5(v) as k, s from a", ("s",)),
        ("select md5('x') as k, id from t", ()),
        # The same column twice, and the hash twice.
        ("select md5(s || s) as k, s from t", ("s",)),
        ("select md5(s) as k, md5(s) as j, s from t", ("s",)),
        # A hash of a hash: a key of `j` and `id` isn't proved, of the columns below is.
        ("select md5(j || s) as k, j, s, n from (select md5(s || n) as j, * from t)", ("s", "n")),
        ("select md5(j || s) as k, j, s from (select md5(s || n) as j, * from t)", ()),
        # Of a group's columns.
        (
            "select md5(s) as k, s, id from (select s, id, sum(n) as x from t group by s, id)",
            ("s",),
        ),
    ],
)
def test_a_hash_names_the_columns_it_is_made_of(query: str, columns: tuple[str, ...]) -> None:
    assert _made_of(query) == columns


@pytest.mark.parametrize(
    "query",
    [
        "select s as k from t",
        "select upper(s) as k, s from t",
        # A hash is one of the inputs only.
        "select md5(s) || 'x' as k, s from t",
        "select max(md5(s)) as k, n from t group by n",
        # Grouping by the hash alone, or one row per hash, makes it a key, which a join may
        # lose: a key on the other table brings it back.
        "with g as (select md5(s) as k, sum(n) as n from t group by 1)"
        " select k, w from g left join u on g.n = u.id",
        "with g as (select md5(s) as k, n from t"
        " qualify row_number() over (partition by md5(s) order by id) = 1)"
        " select k, w from g left join u on g.n = u.id",
        # A column of a union is several.
        "select md5(s) as k from t union all select w from u",
    ],
)
def test_another_column_is_no_hash(query: str) -> None:
    assert _made_of(query) is None


def test_a_struct_beside_the_hash_moves_no_column() -> None:
    """A read's names include those of a struct's fields."""
    t = {"id": "int64", "s": "struct<p: int64, q: int64>", "a": "string", "b": "string"}
    r = sv.verify(
        "select md5(a) as k, upper(b) as u, lower(b) as z, a, id from t",
        tables={"t": t},
        ensures=[sv.unique("k"), sv.unique("u"), sv.unique("z")],
        dialect="duckdb",
        counterexamples=0,
    )
    assert [c.hash_of for c in r.ensures] == [("a",), None, None]


def test_the_report_says_what_to_state_instead() -> None:
    r = sv.verify(
        f"select {KEY} as k, id, s from t",
        tables=T,
        requires={"t": [sv.unique("id")]},
        ensures=[sv.unique("k"), sv.unique("id", "s")],
        dialect="duckdb",
        counterexamples=0,
    )
    key, inputs = r.ensures
    assert "`sv.unique('id', 's')`" in key.why and "does not say that the hash is unique" in key.why
    assert inputs.proved  # as the text says it may be
    assert "is a hash" in str(r)
