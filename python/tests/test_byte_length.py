"""`strlen(s)` and `octet_length(encode(s))`, the UTF-8 bytes of a string, on every engine (#6642),
and the condition on ASCII text that sverify prints as SQL with them."""

from __future__ import annotations

from typing import Any

import pyarrow as pa
import pytest

import sverify as sv
from _engines import PROFILED
from sverify.errors import PreconditionError

TEXTS = [None, "", "a", "héllo", "ß", "e\u0301", "😀a", "\x00", "a" * 300]


def _run(report: sv.Report, t: pa.Table, engine: str) -> pa.Table:
    pytest.importorskip(f"sverify_{engine}")
    on: Any = engine
    if engine == "spark":
        from spark_session import session

        on = session()  # skips without pyspark or a JVM
    con = sv.connect()
    con.put("t", t)
    return report.run(con, on)


@pytest.mark.parametrize("engine", PROFILED)
def test_the_bytes_of_a_string(engine: str) -> None:
    """Also inside arithmetic past an INT, in a filter and in a sum."""
    t = pa.table({"s": pa.array(TEXTS, pa.string())})
    query = (
        "SELECT s, strlen(s) AS n, octet_length(encode(s)) AS o,"
        " least(strlen(s), 1000) * 10000000000 AS big FROM t"
    )
    out = _run(sv.verify(query, tables={"t": {"s": "string"}}), t, engine)
    assert out.schema.field("n").type == out.schema.field("o").type == pa.int64()
    want = {s: None if s is None else len(s.encode()) for s in TEXTS}
    # `least` skips a NULL.
    got = {r["s"]: (r["n"], r["o"], r["big"]) for r in out.to_pylist()}
    assert got == {s: (n, n, (1000 if n is None else n) * 10**10) for s, n in want.items()}
    query = "SELECT SUM(strlen(s)) AS n FROM t WHERE strlen(s) > 1"
    total = _run(sv.verify(query, tables={"t": {"s": "string"}}), t, engine)
    assert total.to_pylist() == [{"n": sum(n for n in want.values() if n and n > 1)}]


@pytest.mark.parametrize("engine", PROFILED)
def test_the_sql_of_an_ascii_condition_runs(engine: str) -> None:
    report = sv.verify(
        "SELECT s ILIKE 'a%' AS u FROM t",
        tables={"t": {"s": "string"}},
        requires={"t": ['"s" IS NULL OR (strlen("s") = length("s"))']},
    )
    good = pa.table({"s": pa.array([None, "", "Ab", "b"], pa.string())})
    rows = _run(report, good, engine)["u"].to_pylist()
    assert sorted(rows, key=str) == [False, False, None, True]
    with pytest.raises(PreconditionError):
        _run(report, pa.table({"s": ["Ab", "é"]}), engine)


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize(
    "call",
    [
        "strlen(NULL)",
        "length(NULL)",
        "upper(NULL)",
        "lower(NULL)",
        "reverse(NULL)",
        "ascii(NULL)",
        "trim(NULL)",
        "trim(s, NULL)",
        "repeat(NULL, 2)",
        "substring(NULL, 1, 1)",
        "strpos(NULL, 'a')",
        "strpos(s, NULL)",
        "starts_with(NULL, 'a')",
        "ends_with(s, NULL)",
        "NULL || s",
        "replace(NULL, 'a', 'b')",
        "replace(s, 'a', NULL)",
        "NULL LIKE 'a%'",
        "regexp_matches(NULL, 'a')",
        "regexp_extract(NULL, 'a')",
        "regexp_replace(NULL, 'a', 'b')",
    ],
)
def test_a_string_function_of_a_bare_null_is_null(call: str, engine: str) -> None:
    report = sv.verify(f"SELECT {call} AS x FROM t", tables={"t": {"s": "string"}})
    assert _run(report, pa.table({"s": ["ab", "b"]}), engine)["x"].to_pylist() == [None, None]
