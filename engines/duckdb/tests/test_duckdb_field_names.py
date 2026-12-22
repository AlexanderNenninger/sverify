"""DuckDB reads a name as it is written, or the engine refuses (#4492, Y20, Y31).

DuckDB's names are case-insensitive, so an Arrow table whose fields differ only
in case reads its second field as the first (duckdb-F4). A table is held under
its whole name, so a plan that reads `s.t` by its parts finds no table."""

import json

import ibis
import pyarrow as pa
import pytest

from sverify.engine import connect, plan_json, put_table, run_plan, written_plan
from sverify.errors import UnsupportedError


def test_fields_that_differ_only_in_case_are_refused():
    t = ibis.table({"a": "int64", "A": "int64"}, name="t")
    con = connect()
    put_table(con, "t", pa.table({"a": [1], "A": [2]}))
    with pytest.raises(UnsupportedError, match="'a' and 'A'"):
        run_plan(con, written_plan(plan_json(con, t)), "duckdb")


def test_fields_that_differ_in_more_than_case_are_read():
    t = ibis.table({"a": "int64", "é": "int64", "É": "int64"}, name="t")
    con = connect()
    put_table(con, "t", pa.table({"a": [1], "é": [2], "É": [3]}))
    got = run_plan(con, written_plan(plan_json(con, t)), "duckdb")
    assert got.to_pylist() == [{"a": 1, "é": 2, "É": 3}]


def test_a_qualified_read_is_refused_not_looked_up_as_a_schema():
    t = ibis.table({"a": "int64"}, name="t")
    con = connect()
    put_table(con, "s.t", pa.table({"a": [1]}))
    plan = json.dumps(json.loads(written_plan(plan_json(con, t))), separators=(",", ":"))
    plan = plan.replace('"names":["t"]', '"names":["s","t"]')
    with pytest.raises(UnsupportedError, match="qualified name"):
        run_plan(con, plan, "duckdb")
