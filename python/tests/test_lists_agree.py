"""List-valued expressions on Polars against DuckDB (#5126): each is verified and run
on both, and gives the same rows or is refused by Polars. In 0.11.0 four proved
plans gave other rows on Polars, all through one list constructor, and no test ran
them. An error of Polars's own fails the test; only sverify may refuse."""

import ibis
import pyarrow as pa
import pytest

import sverify as sv

INTS = pa.list_(pa.int64())
ROWS = pa.table(
    {
        "id": [1, 2, 3, 4, 5, 6],
        "g": [1, 1, 2, 2, 3, 3],
        "i": pa.array([1, None, 3, 4, 5, 6]),
        "c": [True, False, True, None, False, True],
        "a": pa.array([[1, 2], None, [], [3], [3], [None]], INTS),
        "b": pa.array([[3], [4], [None], [3], None, [5, 6]], INTS),
    }
)
T = ibis.table(
    {
        "id": "int64",
        "g": "int64",
        "i": "int64",
        "c": "boolean",
        "a": "array<int64>",
        "b": "array<int64>",
    },
    name="t",
)
U = T.view().select(rid="id", ra="b")
W = ibis.window(group_by="g", order_by="id")
LIT = ibis.array([1, 2])
A, B, ID = T.a, T.b, T.id


def pair(*items):
    return ibis.array(list(items))


#: One expression per row.
SCALAR = {
    "scalars": pair(T.i, ID),
    "a literal list": LIT,
    "literal lists": pair(LIT, pair(3)),
    "lists": pair(A, B),
    "one list": pair(A),
    "length of lists": pair(A, B).length(),
    "length of a list and a literal": pair(A, LIT).length(),
    "length of lists of lists": pair(pair(A), pair(B)).length(),
    "item of lists": pair(A, B)[0],
    "item": A[0],
    "CASE": ibis.ifelse(T.c, A, B),
    "CASE with a literal": ibis.ifelse(T.c, A, LIT),
    "COALESCE": ibis.coalesce(A, B),
    "COALESCE with a literal": A.fill_null(LIT),
    "NULLIF": A.nullif(B),
    "=": A == B,
    "= a literal": pair(3) == A,
    "IN": A.isin([B, pair(3)]),
    "IS NOT DISTINCT FROM": A.identical_to(B),
    "<": A < B,
    "GREATEST": ibis.greatest(A, B),
    "LEAST": ibis.least(A, B),
    "LAG": A.lag().over(W),
    "FIRST_VALUE": A.first().over(W),
    "LAST_VALUE": A.last().over(W),
    "NTH_VALUE": A.nth(1).over(W),
}
#: One expression per group.
GROUPED = {
    "ARRAY_AGG": T.i.collect(order_by=ID),
    "ARRAY_AGG of lists": A.collect(order_by=ID),
    "FIRST": A.first(order_by=ID),
    "LAST": A.last(order_by=ID),
    "COUNT": A.count(),
    "COUNT DISTINCT": A.nunique(),
    "ARG_MAX": A.argmax(ID),
    "length of aggregated lists": pair(A.first(order_by=ID), B.first(order_by=ID)).length(),
    "length of collected lists": pair(T.i.collect(order_by=ID), ID.collect(order_by=ID)).length(),
}
QUERIES = {
    **{name: T.select("id", x=e) for name, e in SCALAR.items()},
    **{f"{name} by group": T.group_by("g").aggregate(x=e) for name, e in GROUPED.items()},
    "filter on a length": T.filter(pair(A, B).length() == 2).select("id"),
    "GROUP BY a list": T.group_by("a").aggregate(n=T.count()),
    "DISTINCT lists": T.select("a").distinct(),
    "join on a list": T.join(U, U.ra == A).select("id", "rid"),
    "UNION ALL": T.select("id", x="a").union(T.select("id", x="b")),
}
#: What Polars's translator does not run: an order of lists, and lists of lists collected.
REFUSED = {"<", "GREATEST", "LEAST", "ARRAY_AGG of lists by group"}


@pytest.mark.parametrize("engine", ["polars"])
@pytest.mark.parametrize("name", QUERIES)
def test_a_list_expression_gives_duckdbs_rows(name: str, engine: str) -> None:
    report = sv.verify(QUERIES[name], on_inferred="ignore")

    def rows(on: str) -> list[str]:
        con = sv.connect()
        con.put("t", ROWS)
        return sorted(repr(tuple(r.values())) for r in report.run(con, on).to_pylist())

    if name in REFUSED:
        with pytest.raises(sv.errors.SverifyError):
            rows(engine)
        return
    assert rows(engine) == rows("duckdb")
