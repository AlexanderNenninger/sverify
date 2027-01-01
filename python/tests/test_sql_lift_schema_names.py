"""A column written with its schema, `old.orders.k`, is read from that table and no other of its
name. SQLGlot drops the schema, and read the nearest `orders`, so both sides of
`old.orders.k = cur.orders.k` in a subquery were one column (#7036)."""

import re

import ibis
import pyarrow as pa
import pytest

from sverify.plan_json import SqlUnsupported
from sverify.sql_lift.parse import parse
from sverify.sql_lift.surface import reading
from sverify_dev.lift import check, duckdb_result
from sverify_duckdb.sql import DUCKDB_SQL

I64 = pa.int64()
FIELD = pa.struct([("k", I64)])
NESTED = pa.struct([("orders", FIELD)])


def _k(*values):
    return pa.table({"k": pa.array(values, I64)})


TABLES = {
    "cur.orders": _k(1, 2, 3, None),
    "old.orders": _k(2, None),
    "sales.sales": _k(11),
    "lone": _k(5),
    "u": pa.table({"z": pa.array([6], I64), "orders": pa.array([{"k": 50}], FIELD)}),
    "w": pa.table(
        {"z": pa.array([6], I64), "cur": pa.array([{"orders": {"k": 50}}], NESTED)},
    ),
    "d": pa.table(
        {"db": pa.array([{"cur": {"orders": {"k": 50}}}], pa.struct([("cur", NESTED)]))},
    ),
    "address": pa.table({"k": pa.array([7], I64), "address": pa.array([{"k": 8}], FIELD)}),
}
SCHEMAS = {n: ibis.Schema.from_pyarrow(t.schema) for n, t in TABLES.items()}


def _where(condition):
    return f"SELECT cur.orders.k FROM cur.orders WHERE {condition}"


#: Two tables that the name could be for SQLGlot, or none. DuckDB reads each of the first ones.
REFUSED = {
    "EXISTS": _where("EXISTS (SELECT 1 FROM old.orders WHERE old.orders.k = cur.orders.k)"),
    "NOT EXISTS": _where("NOT EXISTS (SELECT 1 FROM old.orders WHERE old.orders.k = cur.orders.k)"),
    "IN": _where("k IN (SELECT old.orders.k FROM old.orders WHERE cur.orders.k > 1)"),
    "scalar": "SELECT (SELECT max(old.orders.k) FROM old.orders WHERE old.orders.k < cur.orders.k) "
    "AS m FROM cur.orders",
    "a join": "SELECT cur.orders.k FROM cur.orders JOIN old.orders ON cur.orders.k = old.orders.k",
    "with its catalog": _where(
        "EXISTS (SELECT 1 FROM old.orders WHERE old.orders.k = memory.cur.orders.k)"
    ),
    "another case": _where("EXISTS (SELECT 1 FROM old.orders WHERE old.orders.k = CUR.Orders.K)"),
    "a field of the table's column": "SELECT address.address.k FROM address",
    "the same with the schema": "SELECT main.address.address.k FROM address",
    "a field of an alias": "SELECT cur.orders.k FROM old.orders, u AS cur",
    "a field of an alias inside": "SELECT (SELECT cur.orders.k FROM u AS cur) AS q FROM cur.orders",
    "a field of a column inside": _where("EXISTS (SELECT 1 FROM w WHERE cur.orders.k = 50)"),
    "a field of another table's column": "SELECT w.cur.orders.k FROM cur.orders, w",
    "a field of an alias's column": "SELECT x.cur.orders.k FROM cur.orders, w AS x",
    "a field of a column named like a catalog": "SELECT db.cur.orders.k FROM cur.orders, d",
    # DuckDB reads the table here, and would read `u.orders` without the schema.
    "a column of the table's name inside": _where(
        "EXISTS (SELECT 1 FROM u WHERE cur.orders.k = 1)"
    ),
}

#: DuckDB refuses these too.
NO_TABLE = {
    "another schema": "SELECT cur.orders.k FROM old.orders",
    "an alias": "SELECT cur.orders.k FROM cur.orders AS orders",
    "a CTE": "WITH orders AS (SELECT 4 AS k) SELECT main.orders.k FROM orders",
    "a derived table": "SELECT cur.orders.k FROM (SELECT * FROM cur.orders) AS orders",
}

READ = {
    "one table": "SELECT cur.orders.k FROM cur.orders",
    "the default schema": "SELECT main.lone.k FROM lone",
    "no schema on the table's default": "SELECT lone.k FROM main.lone",
    "the catalog": "SELECT memory.cur.orders.k FROM cur.orders",
    "the catalog on the table": "SELECT cur.orders.k FROM memory.cur.orders",
    "another case": "SELECT CUR.Orders.K FROM cur.orders",
    "a schema of the table's name": "SELECT sales.sales.k FROM sales.sales",
    "a join": "SELECT cur.orders.k FROM cur.orders JOIN lone ON cur.orders.k < main.lone.k",
    "groups": "SELECT max(cur.orders.k) AS m FROM cur.orders GROUP BY cur.orders.k "
    "HAVING count(cur.orders.k) > 0",
    "each side of a union": "SELECT cur.orders.k FROM cur.orders UNION ALL "
    "SELECT old.orders.k FROM old.orders",
    "a CTE beside it": "WITH a AS (SELECT cur.orders.k FROM cur.orders) "
    "SELECT a.k FROM a JOIN old.orders ON a.k = old.orders.k",
    "from a subquery": _where("EXISTS (SELECT 1 FROM lone WHERE main.lone.k > cur.orders.k)"),
    "beside an alias of the schema's name": "SELECT cur.orders.k FROM cur.orders, lone AS cur",
    "the way out": "SELECT c.k FROM cur.orders AS c "
    "WHERE EXISTS (SELECT 1 FROM old.orders AS o WHERE o.k = c.k)",
}


def _tables(query):
    return {n: t for n, t in TABLES.items() if re.search(rf"\b{n}\b", query, re.IGNORECASE)}


@pytest.mark.parametrize("name", REFUSED)
def test_a_name_that_sqlglot_reads_elsewhere_is_refused(name):
    duckdb_result(REFUSED[name], _tables(REFUSED[name]))  # DuckDB runs it
    with reading(DUCKDB_SQL), pytest.raises(SqlUnsupported, match=r"which table|may be the column"):
        parse(REFUSED[name], SCHEMAS)


@pytest.mark.parametrize("name", NO_TABLE)
def test_a_name_of_no_table_in_from_is_refused(name):
    with pytest.raises(Exception, match="not found"):
        duckdb_result(NO_TABLE[name], _tables(NO_TABLE[name]))
    with reading(DUCKDB_SQL), pytest.raises(SqlUnsupported, match="can't tell which table"):
        parse(NO_TABLE[name], SCHEMAS)


def test_the_refusal_names_the_way_out():
    with reading(DUCKDB_SQL), pytest.raises(SqlUnsupported) as e:
        parse(REFUSED["EXISTS"], SCHEMAS)
    assert "cur.orders.k: sverify can't tell which table this names" in str(e.value)
    assert "give each table in FROM an alias" in str(e.value)


@pytest.mark.backend("duckdb")
@pytest.mark.parametrize("name", READ)
def test_every_other_name_is_read_as_duckdb_reads_it(name):
    result = check(READ[name], _tables(READ[name]))
    # The rows are compared first. The round trip after it can't read a table with a schema.
    no_run = result.stage == "round trip" and "is read by a qualified name" in result.detail
    assert result.ok or no_run, f"{result.stage}: {result.detail}"
