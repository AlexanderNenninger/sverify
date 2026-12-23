"""Runs that share a Spark session read their own tables (#4499, Z9): a table
no run has cached gets a view name no other run uses, so two runs that read
`t` with different rows never resolve each other's input."""

from concurrent.futures import ThreadPoolExecutor

import ibis
import pyarrow as pa
import pytest

from sverify.engine import connect, plan_json, put_table, written_plan
from sverify_spark import engine

pytestmark = pytest.mark.backend("spark")


def test_runs_beside_each_other_read_their_own_rows(spark):
    t = ibis.table({"i": "!int64"}, name="t")
    con = connect()
    put_table(con, "t", pa.table({"i": [0]}))
    plan = written_plan(plan_json(con, t.select("i")))

    def run(n: int) -> list[int]:
        return engine.run(plan, {"t": pa.table({"i": [n]})}, spark)["i"].to_pylist()

    with ThreadPoolExecutor(8) as pool:
        got = list(pool.map(run, range(48)))
    assert got == [[n] for n in range(48)]
