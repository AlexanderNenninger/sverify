"""A column that holds a constant has the constant's type in the written SQL (#6056).

The SQL writer took a double constant for an integer. A sum of its column was an integer sum,
in a proved plan, and other steps over the column were refused.
"""

import datetime as dt
import math
from decimal import Decimal

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from _engines import PROFILED

T = pa.table({"n": pa.array([1, 2, 3], pa.int64()), "x": [1.5, 2.5, None]})
#: Where a constant can become a column: a step of its own, a joined row, the padded side of a
#: join, both inputs of a union.
WAYS = {
    "column": "(SELECT n, x, {c} AS z FROM t) q",
    "joined": "t CROSS JOIN (SELECT {c} AS z) q",
    "padded": "t LEFT JOIN (SELECT {c} AS z, 1 AS k) q ON t.n = q.k",
    "union": "(SELECT n, x, {c} AS z FROM t UNION ALL SELECT n, x, {c} AS z FROM t WHERE n < 0) q",
}


def values(query, engine):
    if engine == "spark":
        from spark_session import session

        session()  # skips without pyspark or a JVM
    con = sv.connect()
    con.put("t", T)
    tables = {"t": T.schema} if isinstance(query, str) else None
    return sv.verify(query, tables=tables, counterexamples=0).run(con, engine).to_pylist()


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("way", WAYS)
def test_a_sum_of_a_double_constant_is_a_double(engine, way):
    of = WAYS[way].format(c="CAST(3.25 AS DOUBLE)")
    rows = values(f"SELECT sum(z) AS a, sum(DISTINCT z) AS b FROM {of}", engine)
    assert rows == [{"a": 3.25 if way == "padded" else 9.75, "b": 3.25}]
    assert isinstance(rows[0]["a"], float)
    grouped = values(f"SELECT n, sum(z) AS a FROM {of} GROUP BY n", engine)
    assert [r["a"] for r in sorted(grouped, key=lambda r: r["n"])][0] == 3.25


@pytest.mark.parametrize("engine", PROFILED)
def test_a_sum_of_a_constant_lists_elements_is_a_double(engine):
    of = "(SELECT unnest([3.5::DOUBLE]) AS z FROM t) q"
    assert values(f"SELECT sum(z) AS a FROM {of}", engine) == [{"a": 10.5}]


#: A step over the column `z`, a constant 3.25, with its value beside `n = 1` and `x = 1.5`.
STEPS = {
    "x + z": 4.75,
    "z + n": 4.25,
    "z * 2": 6.5,
    "-z": -3.25,
    "abs(z)": 3.25,
    "sqrt(z)": math.sqrt(3.25),
    "floor(z)": 3.0,
    "round(z)": 3.0,
    "CAST(z AS BIGINT)": 3,
    "greatest(x, z)": 3.25,
    "sum(z) OVER (ORDER BY n)": 3.25,
    "avg(z) OVER (ORDER BY n)": 3.25,
}


@pytest.mark.parametrize("engine", PROFILED)
def test_a_step_over_a_double_constants_column_runs(engine):
    of = WAYS["column"].format(c="CAST(3.25 AS DOUBLE)")
    outs = ", ".join(f"{e} AS c{i}" for i, e in enumerate(STEPS))
    first = min(values(f"SELECT n, {outs} FROM {of}", engine), key=lambda r: r["n"])
    assert dict(zip(STEPS, list(first.values())[1:], strict=True)) == STEPS


#: Constants of other types, each with steps over their column and the values.
OTHERS = {
    "DATE '2024-01-31'": {
        "year(z)": 2024,
        "date_trunc('month', z)": dt.date(2024, 1, 1),
        "max(z) OVER ()": dt.date(2024, 1, 31),
    },
    "CAST(3.25 AS DECIMAL(10, 2))": {
        "z + z": Decimal("6.50"),
        "sum(z) OVER (ORDER BY n)": Decimal("3.25"),
    },
    "7": {"z + 1": 8, "sum(z) OVER (ORDER BY n)": 7},
    "'007'": {"z || 'a'": "007a", "max(z) OVER ()": "007"},
}


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("constant", OTHERS)
def test_another_constants_column_keeps_its_type(engine, constant):
    steps = OTHERS[constant]
    outs = ", ".join(f"{e} AS c{i}" for i, e in enumerate(steps))
    of = WAYS["column"].format(c=constant)
    first = min(values(f"SELECT n, {outs} FROM {of}", engine), key=lambda r: r["n"])
    got = [v.date() if isinstance(v, dt.datetime) else v for v in list(first.values())[1:]]
    assert dict(zip(steps, got, strict=True)) == steps


@pytest.mark.parametrize("engine", PROFILED)
def test_an_ibis_constant_in_a_column(engine):
    t = ibis.table(T.schema, name="t").mutate(z=ibis.literal(3.25))
    assert values(t.aggregate(v=t.z.sum()), engine) == [{"v": 9.75}]
    rows = values(t.filter(t.n == 1).select(v=t.x + t.z), engine)
    assert rows == [{"v": 4.75}]
