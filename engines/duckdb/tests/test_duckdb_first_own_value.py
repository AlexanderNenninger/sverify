"""DuckDB SQL's `first(x)` and `last(x)` give DuckDB's own value, the sign of a zero and of a NaN
included (#7007). The SQL lift writes them as `first([x])[1]`, since DuckDB's keep NULLs, and
DuckDB's `first` of a list gives the list's canonical value (duckdb-first-last-ties): the writer
runs DuckDB's own call on `x` and builds the list around it (ruling 655, amendment H)."""

from __future__ import annotations

import struct

import duckdb
import ibis
import pytest
from ibis import _

import sverify as sv
from sverify.engine import connect

T = ibis.table({"k": "int64", "i": "int64", "x": "float64", "s": "string"}, name="t")
#: Group 1: -0.0 first, a NaN with its sign set last; 2: a NULL first and last; 3: only NULLs;
#: 4: no row the filter `i > 0` keeps.
ROWS = """(1, 1, '-0.0', 'a'), (1, 2, '3.0', 'b'), (1, 3, '-nan', NULL),
  (2, 4, NULL, NULL), (2, 5, '-0.0', 'c'), (2, 6, NULL, NULL),
  (3, 7, NULL, NULL), (3, 8, NULL, NULL), (4, -1, '-0.0', 'd'), (4, -2, '1.0', 'e')"""
REQUIRES = {"t": [_.k.notnull(), _.i.notnull(), sv.unique("i")]}
LENSES = [None, sv.equivalent(), sv.equivalent(zeros="canon")]
QUERIES = {
    "grouped": "SELECT k, first(x ORDER BY i) AS f, last(x ORDER BY i) AS l FROM t GROUP BY k",
    "sign": "SELECT k, signbit(first(x ORDER BY i)) AS f, signbit(last(x ORDER BY i)) AS l "
    "FROM t GROUP BY k",
    "filter": "SELECT k, first(x ORDER BY i) FILTER (WHERE i > 0) AS f, "
    "last(x ORDER BY i) FILTER (WHERE i > 0) AS l FROM t GROUP BY k",
    "no row kept": "SELECT first(x ORDER BY i) FILTER (WHERE i > 99) AS f FROM t",
    "whole table": "SELECT first(x ORDER BY i) AS f, last(s ORDER BY i) AS l, sum(i) AS n FROM t",
    "no row": "SELECT first(x ORDER BY i) AS f, last(x ORDER BY i) AS l FROM t WHERE i > 99",
    "strings": "SELECT k, first(s ORDER BY i) AS f, last(s ORDER BY i DESC) AS l FROM t GROUP BY k",
    "a NULL": "SELECT k, first(NULL::DOUBLE ORDER BY i) AS f, last(NULL::VARCHAR ORDER BY i) AS l "
    "FROM t GROUP BY k",
    "a NULL of the whole table": "SELECT first(NULL::DOUBLE ORDER BY i) AS f FROM t",
    "a CASE of NULLs": "SELECT k, first(CASE WHEN x > 0 THEN NULL::DOUBLE END ORDER BY i) AS f "
    "FROM t GROUP BY k",
}


def bits(rows: list[tuple]) -> list[list]:
    return sorted(
        ([struct.pack(">d", v).hex() if isinstance(v, float) else v for v in r] for r in rows),
        key=repr,
    )


def check(report: sv.Report, query: str) -> None:
    """The SQL sverify writes and its run give what DuckDB gives for `query`, bit by bit."""
    for threads in (1, 4):
        con = duckdb.connect()
        con.execute(f"SET threads={threads}")
        con.execute(
            "CREATE TABLE t AS SELECT k::BIGINT AS k, i::BIGINT AS i, x::DOUBLE AS x, s "
            f"FROM (VALUES {ROWS}) v(k, i, x, s)"
        )
        own = bits(con.execute(query).fetchall())
        assert bits(con.execute(report.to_sql("duckdb")).fetchall()) == own, threads
    engine = connect("duckdb")
    engine.put("t", con.sql("SELECT * FROM t").to_arrow_table())
    for lens in LENSES:
        out = report.run(engine, reproducible=lens)
        assert bits([tuple(r.values()) for r in out.to_pylist()]) == own, lens


@pytest.mark.parametrize("semantics", ["portable", "duckdb"])
@pytest.mark.parametrize("name", QUERIES)
def test_duckdbs_own_value_under_every_lens(name: str, semantics: str) -> None:
    query = QUERIES[name]
    check(
        sv.verify(
            sv.sql(query, tables={"t": T}),
            requires=REQUIRES,
            semantics=semantics,
            counterexamples=0,
        ),
        query,
    )


def test_ibis_first_with_its_nulls() -> None:
    """Ibis's `first(include_null=True)`, which the producer writes over `[x]` too."""
    query = T.group_by("k").aggregate(
        f=_.x.first(order_by=_.i, include_null=True), l=_.x.last(order_by=_.i, include_null=True)
    )
    check(sv.verify(query, requires=REQUIRES, counterexamples=0), QUERIES["grouped"])


def test_a_list_of_the_data_is_picked_as_it_stands() -> None:
    """Only the one-element list `[x]` a plan builds is taken apart."""
    lists = ibis.table({"k": "int64", "i": "int64", "l": "array<int64>"}, name="u")
    query = lists.group_by("k").aggregate(f=_.l.first(order_by=_.i))
    sql = sv.verify(query, counterexamples=0).to_sql("duckdb")
    assert "COUNT(*)" not in sql and "[first(" not in sql
