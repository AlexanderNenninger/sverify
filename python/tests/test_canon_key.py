"""`Dialect.canon_key`: where the shared writer asks a dialect for a key's canonical form."""

from __future__ import annotations

import ibis
import pytest

from sverify.ibis_substrait import to_substrait_json
from sverify.sql import dialect_of
from sverify.sql.core import to_sql

T = ibis.table({"id": "int64", "x": "float64", "s": "string"}, name="t")
W = ibis.window


def _marking(kinds: list):
    """DuckDB's dialect, which marks each key and keeps the kinds it was asked with."""

    class Marking(type(dialect_of("duckdb"))):  # type: ignore[misc]
        def canon_key(self, expr: str, kind) -> str:
            kinds.append(kind)
            return f"key({expr})"

    return Marking("duckdb")


@pytest.mark.parametrize(
    ("expr", "rows", "kinds", "written"),
    [
        (T.order_by(["x", "id"]).limit(3), "sequence", {"float", "int"}, "ORDER BY key("),
        (
            T.mutate(r=ibis.rank().over(W(group_by=["s", "x"], order_by="id"))),
            "multiset",
            {"str", "float", "int"},
            "PARTITION BY key(",
        ),
        # A deduplication that keeps the first row's place.
        (T.select("x").distinct().limit(2), "sequence", {"float"}, "PARTITION BY key("),
    ],
    ids=["sort", "window", "distinct"],
)
def test_the_writer_asks_for_each_sort_and_partition_key(
    expr: ibis.Table, rows, kinds: set, written: str
) -> None:
    asked: list = []
    sql = to_sql(to_substrait_json(expr), _marking(asked), rows=rows)
    assert set(asked) == kinds and written in sql, sql


def test_groups_and_joins_are_not_asked() -> None:
    asked: list = []
    joined = T.group_by("x").aggregate(n=T.count()).join(T.view().select(y="x"), [("x", "y")])
    to_sql(to_substrait_json(joined), _marking(asked), rows="multiset")
    assert asked == []


def test_the_default_changes_nothing() -> None:
    d = dialect_of("duckdb")
    assert d.canon_key("x", "float") == "x" and d.canon_key("s", "str") == "s"
