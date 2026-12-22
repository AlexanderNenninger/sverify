"""X45 (#4475): an inferred condition on a nullable column reads the same in SQL and in
Ibis. The SQL form lets NULL pass (`col IS NULL OR ...`); the Ibis text a report shows
for pasting must too, or a NULL row the SQL form allows is refused."""

from __future__ import annotations

from datetime import date, datetime

import duckdb
import ibis
import pyarrow as pa
import pytest

from sverify.proposers import Infer

# One column per kind of condition: (type, needs, a non-NULL value).
KINDS = {
    "int bounds": ("int64", {"lo": "0", "hi": "1000"}, 5),
    "int ne": ("int64", {"ne": "0"}, 5),
    "decimal bounds": ("decimal(10, 2)", {"lo": "0", "hi": "100000"}, 1),
    "decimal ne": ("decimal(10, 2)", {"ne": "0"}, 1),
    "double bounds": ("float64", {"lo": str(2**62), "hi": str(2**62 + 10**12)}, 2.0),
    "double positive": ("float64", {"lo": "1", "hi": None}, 2.0),
    "double ne": ("float64", {"ne": "0"}, 2.0),
    "timestamp bounds": ("timestamp", {"lo": "0", "hi": str(10**15)}, datetime(2020, 1, 1)),
    "date bounds": ("date", {"lo": "0", "hi": "20000"}, date(2020, 1, 1)),
    "ascii": ("string", {"text": "ascii"}, "abc"),
    "plain": ("string", {"text": "plain"}, "abc"),
    "upper": ("string", {"text": "upper_agreed"}, "abc"),
    "lower": ("string", {"text": "lower_agreed"}, "abc"),
}


@pytest.mark.parametrize("kind", KINDS)
def test_the_ibis_text_lets_null_pass_where_the_sql_does(kind):
    dtype, needs, value = KINDS[kind]
    schema = {"x": ibis.dtype(dtype)}
    got = Infer.conditions([{"table": "t", "col": 0, **needs}], {"t": ibis.schema(schema)})["t"]
    assert got
    data = pa.table({"x": pa.array([None, value], type=ibis.schema(schema).to_pyarrow()[0].type)})
    t = ibis.memtable(data)
    con = duckdb.connect()
    con.register("t", data)
    for cond in got:
        shown = eval(  # noqa: S307 - the text is Ibis code
            cond.text, {"_": ibis._, "ibis": ibis, "date": date, "datetime": datetime}
        )
        ibis_ok = t.select(ok=shown.resolve(t))["ok"].to_pyarrow().to_pylist()
        sql_ok = [r[0] for r in con.sql(f"SELECT ({cond}) FROM t").fetchall()]
        assert sql_ok[0] is True, cond
        assert ibis_ok == sql_ok, (str(cond), cond.text)
