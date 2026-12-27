"""The columns whose doubles a column adds up, which set how far two results of
an engine may lie apart (#5564): not those of a condition, a count or a key."""

from __future__ import annotations

from typing import Any

import ibis
import pytest

from sverify._lineage import doubles_of
from sverify.contracts import _key_sources
from sverify.ibis_substrait.relations import SQLModel

SCHEMA = {"k": "int64", "x": "float64", "y": "float64", "big": "float64"}
T, U = ibis.table(SCHEMA, name="t"), ibis.table(SCHEMA, name="u")
NAMES = {"t": list(SCHEMA), "u": list(SCHEMA)}
WITH = "WITH a AS (SELECT * FROM t) SELECT sum(a.x + u.y) AS m FROM a JOIN u ON a.k = u.k"
WINDOW = "SELECT avg(CASE WHEN big > 0 THEN x END) OVER (PARTITION BY big) AS m FROM t"
UY = ("u", "y")
CASE: Any = ibis.ifelse(T.big > 0, T.x, T.y)
COUNT = T.group_by("k").aggregate(m=T.x.mean() / T.big.count())
JOINED = T.join(U, (T.k == U.k) & (T.big < U.big)).select(T.k, a=T.x, b=U.y)
T_OP: Any = T.op()
STEP: Any = SQLModel(
    "SELECT k, avg(x) FILTER (WHERE big > 0) AS a, max(big) AS b FROM r GROUP BY k",
    (T_OP,),
    ("r",),
    ibis.schema({"k": "int64", "a": "float64", "b": "float64"}),
).to_expr()


@pytest.mark.parametrize(
    ("query", "want"),
    [
        (T.group_by("k").aggregate(m=T.x.mean(), h=T.big.max()), {("t", "x")}),
        (T.group_by("big").aggregate(m=T.x.sum(where=T.big > 0)), {("t", "x")}),
        (T.aggregate(m=CASE.sum()), {("t", "x"), ("t", "y")}),
        (T.mutate(m=T.x.mean().over(group_by="big", order_by="y")), {("t", "x")}),
        (COUNT, {("t", "x")}),
        (T.aggregate(m=(T.x * T.big).sum()), {("t", "x"), ("t", "big")}),
        (T.aggregate(m=T.k.mean()), set()),
        (JOINED.filter(JOINED.b > 0).aggregate(m=(JOINED.a + JOINED.b).sum()), {("t", "x"), UY}),
        (T.select(m="x").union(U.select(m="big")), {("t", "x"), ("u", "big")}),
        (STEP.select(m=STEP.a * 2), {("t", "x")}),
        ("SELECT avg(x) AS m, max(big) AS h FROM t", {("t", "x")}),
        ("SELECT sum(X) FILTER (WHERE big > 0) / count(big) AS m FROM T", {("t", "x")}),
        (WINDOW, {("t", "x")}),
        (WITH, {("t", "x"), UY}),
        ("SELECT nothing AS other FROM t", set()),
    ],
)
def test_doubles_of(query: Any, want: set[tuple[str, str]]) -> None:
    assert doubles_of(query, "m", NAMES) == want


@pytest.mark.parametrize("name", ["$k", "@k", '"k"', "we ird", "a.b", "Mixed"])
def test_a_name_reaches_the_trace_unparsed(name: str) -> None:
    """SQLGlot read the column `$k` as `k`, so the bound and the advice named `k` (#6359)."""
    quoted = '"' + name.replace('"', '""') + '"'
    query = f"SELECT {quoted}, k FROM t"
    assert doubles_of(query, name, {"t": ["k", name]}) == {("t", name)}
    schemas = {"t": {"k": "int64", name: "int64"}}
    assert _key_sources(query, [name], schemas) == ("t", [name])
