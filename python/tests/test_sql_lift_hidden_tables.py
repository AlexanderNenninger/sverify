"""`t.id` in a subquery whose own table has a column `t` (#6615): DuckDB and Spark read the field
`id` of that column, and SQLGlot the outer table `t`. Such a name is refused, and every other
text is read as DuckDB reads it."""

import re

import ibis
import pyarrow as pa
import pytest

from sverify.plan_json import SqlUnsupported
from sverify.sql_lift.parse import parse
from sverify.sql_lift.surface import reading
from sverify_dev.lift import check
from sverify_duckdb.sql import DUCKDB_SQL

I64 = pa.int64()
FIELD = pa.struct([("id", I64)])


def _inner(kind, values):
    return pa.table({"id": pa.array([2, 3], I64), "j": pa.array([7, 8], I64), "t": values(kind)})


def _of(value):
    return lambda kind: pa.array([value, value], kind)


OUTER = pa.table({"id": pa.array([1, 2], I64), "k": pa.array([10, 20], I64)})
TABLES = {
    "t": OUTER,
    "v": OUTER,
    "u": _inner(FIELD, _of({"id": 1})),
    "m": _inner(pa.map_(pa.string(), I64), _of([("id", 1)])),
    "untyped": _inner(pa.null(), _of(None)),
    "n": _inner(I64, _of(1)),
    "l": _inner(pa.list_(I64), _of([1])),
    "w": pa.table({"id": pa.array([2, 3], I64)}),
}
SCHEMAS = {n: ibis.Schema.from_pyarrow(t.schema) for n, t in TABLES.items()}


def _exists(sub):
    return f"SELECT t.k FROM t WHERE EXISTS ({sub})"


HIDDEN = {
    "EXISTS": _exists("SELECT 1 FROM u WHERE u.id = t.id"),
    "NOT EXISTS": "SELECT t.k FROM t WHERE NOT EXISTS (SELECT 1 FROM u WHERE u.id = t.id)",
    "IN": "SELECT t.k FROM t WHERE t.id IN (SELECT u.id FROM u WHERE u.id = t.id)",
    "IN's list": "SELECT t.k FROM t WHERE t.id IN (SELECT t.id FROM u)",
    "scalar": "SELECT t.k, (SELECT max(u.j) FROM u WHERE u.id = t.id) AS m FROM t",
    "map": _exists("SELECT 1 FROM m WHERE m.id = t.id"),
    "untyped": _exists("SELECT 1 FROM untyped WHERE untyped.id = t.id"),
    "no such field": _exists("SELECT 1 FROM u WHERE u.id = t.k"),
    "another case": "SELECT T.k FROM t AS T WHERE EXISTS (SELECT 1 FROM u WHERE u.id = T.id)",
    "quoted": _exists('SELECT 1 FROM u WHERE u.id = "t"."id"'),
    "alias outside": "SELECT t.k FROM v AS t WHERE EXISTS (SELECT 1 FROM u WHERE u.id = t.id)",
    "alias inside": _exists("SELECT 1 FROM u AS x WHERE x.id = t.id"),
    "an alias list": _exists("SELECT 1 FROM u AS x(id, j, T) WHERE x.id = t.id"),
    "a CTE inside": _exists("WITH c AS (SELECT * FROM u) SELECT 1 FROM c WHERE c.id = t.id"),
    "a CTE's column list": _exists(
        "WITH c(id, t) AS (SELECT u.id, u.t FROM u) SELECT 1 FROM c WHERE c.id = t.id"
    ),
    "a CTE outside": "WITH c AS (SELECT * FROM u) " + _exists("SELECT 1 FROM c WHERE c.id = t.id"),
    "a derived table": _exists("SELECT 1 FROM (SELECT id, t FROM u) d WHERE d.id = t.id"),
    "a union": _exists(
        "SELECT 1 FROM (SELECT id, t FROM u UNION ALL SELECT id, t FROM u) d WHERE d.id = t.id"
    ),
    "a join": _exists("SELECT 1 FROM w JOIN u ON w.id = u.id WHERE w.id = t.id"),
    "ON": _exists("SELECT 1 FROM w JOIN u ON w.id = u.id AND u.id = t.id"),
    "a middle subquery": _exists(
        "SELECT 1 FROM u WHERE EXISTS (SELECT 1 FROM w WHERE w.id = t.id AND w.id = u.id)"
    ),
    "LATERAL": "SELECT t.k, l.id FROM t, LATERAL (SELECT u.id FROM u WHERE u.id = t.id) l",
    "a computed struct": _exists(
        "SELECT 1 FROM (SELECT id, {'id': j} AS t FROM u) d WHERE d.id = t.id"
    ),
    "a chosen struct": _exists(
        "SELECT 1 FROM (SELECT id, CASE WHEN j > 7 THEN u.t END AS t FROM u) d WHERE d.id = t.id"
    ),
    "UNNEST": _exists("SELECT 1 FROM w, UNNEST([{'id': 1}]) AS e(t) WHERE w.id = t.id"),
}

READ = {
    "a number": _exists("SELECT 1 FROM n WHERE n.id = t.id"),
    "a list": _exists("SELECT 1 FROM l WHERE l.id = t.id"),
    "a computed number": _exists(
        "SELECT 1 FROM (SELECT id, id + 1 AS t FROM u) d WHERE d.id = t.id"
    ),
    "a bare name": _exists("SELECT 1 FROM u WHERE u.id = k"),
    "renamed away": _exists("SELECT 1 FROM (SELECT id, t AS z FROM u) d WHERE d.id = t.id"),
    "a CTE's column list away": "WITH c(id, z) AS (SELECT u.id, u.t FROM u) "
    + _exists("SELECT 1 FROM c WHERE c.id = t.id"),
    "a CTE's column list, a number": "WITH c(id, t) AS (SELECT u.id, u.j FROM u) "
    + _exists("SELECT 1 FROM c WHERE c.id = t.id"),
    "a number computed from a CTE": "WITH c AS (SELECT u.id, u.j FROM u) "
    + _exists("SELECT 1 FROM (SELECT c.id, c.j * 2 AS t FROM c) d WHERE d.id = t.id"),
    "an alias list away": _exists("SELECT 1 FROM u AS x(id, j, z) WHERE x.id = t.id"),
    "the subquery's own t": _exists("SELECT 1 FROM u AS t WHERE t.id = 2"),
    "the way out": "SELECT outer_t.k FROM t AS outer_t "
    "WHERE EXISTS (SELECT 1 FROM u WHERE u.id = outer_t.id)",
}


@pytest.mark.parametrize("name", HIDDEN)
def test_a_name_that_a_column_of_the_subquery_hides_is_refused(name):
    with (
        reading(DUCKDB_SQL),
        pytest.raises(SqlUnsupported, match=r"may be the column .* of the outer table .* or the f"),
    ):
        parse(HIDDEN[name], SCHEMAS)


@pytest.mark.parametrize(
    "ctes",
    ["c AS (SELECT c.id, c.t FROM c)", "c AS (SELECT d.id, d.t FROM d), d AS (SELECT * FROM c)"],
)
def test_ctes_that_read_themselves_or_each_other_are_refused(ctes):
    query = _exists(f"WITH RECURSIVE {ctes} SELECT 1 FROM c WHERE c.id = t.id")
    with reading(DUCKDB_SQL), pytest.raises(SqlUnsupported):
        parse(query, SCHEMAS)


def test_the_refusal_names_both_readings_and_the_way_out():
    with reading(DUCKDB_SQL), pytest.raises(SqlUnsupported) as e:
        parse(HIDDEN["EXISTS"], SCHEMAS)
    assert (
        "t.id in a subquery may be the column id of the outer table t or the field id of the "
        "column t of u" in str(e.value)
    )
    assert "write `outer_t.id` for the outer table's column" in str(e.value)


@pytest.mark.backend("duckdb")
@pytest.mark.parametrize("name", READ)
def test_every_other_name_is_read_as_duckdb_reads_it(name):
    read = {n: t for n, t in TABLES.items() if re.search(rf"\b{n}\b", READ[name])}
    result = check(READ[name], read)
    # The rows are compared first. The round trip after it has no SQL for a struct (#94).
    no_sql = result.stage == "round trip" and "struct columns have no SQL form" in result.detail
    assert result.ok or no_sql, f"{result.stage}: {result.detail}"


@pytest.mark.backend("spark")
@pytest.mark.parametrize("name", ["a number", "a list", "a computed number"])
def test_in_sparks_sql_a_column_of_any_type_hides_the_table(name):
    """Spark raises there (spark-alias-hidden-by-column)."""
    from sverify_spark.sql import spark_sql

    with reading(spark_sql()), pytest.raises(SqlUnsupported, match="of the outer table"):
        parse(READ[name], SCHEMAS)
