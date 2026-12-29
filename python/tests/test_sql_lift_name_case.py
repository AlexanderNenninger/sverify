"""The lift names its output columns as DuckDB does (#3116): names resolve
without case, and each output column keeps the case of its definition, a
table's column or an alias as written. A name SQLGlot would parse as something
else, such as `$id`, is only a name (#6359)."""

import duckdb
import ibis
import pytest

import sverify as sv
from _sql_lift import NAME_QUERIES, ODD_NAMES, assert_names_are_only_names
from sverify.plan_json import Unsupported
from sverify_duckdb.sql import lift_duckdb as lift

pytestmark = pytest.mark.backend("duckdb")

HITS = {"hits": ibis.schema({"RegionID": "int64", "UserID": "int64"})}

QUERIES = [
    # The ClickBench query as Ibis compiles it (catalogue clickbench-q09).
    'SELECT * FROM (SELECT "t0"."RegionID", COUNT(*) AS "c", COUNT(DISTINCT "t0"."UserID")'
    ' AS "u" FROM "hits" AS "t0" GROUP BY 1) AS "t1" ORDER BY "t1"."u" DESC LIMIT 10',
    "SELECT regionid FROM hits",
    "SELECT * FROM hits",
    'SELECT RegionID AS "RID", count(*) AS C FROM hits GROUP BY 1',
    "WITH t AS (SELECT RegionID AS Foo FROM hits) SELECT foo FROM t",
    "SELECT t.* FROM (SELECT UserID AS Who FROM hits) t",
    "SELECT regionid FROM hits UNION ALL SELECT userid FROM hits",
    "SELECT * FROM (VALUES (1, 2)) AS v(A, b)",
    # A CTE's column list: `qualify` writes it as `col0 AS x` (sql_export/cte_names.test).
    "WITH r0(x) AS MATERIALIZED (VALUES (1)), r1(y) AS MATERIALIZED (VALUES (2))"
    " SELECT x, y FROM r0, r1",
    "WITH lhs(i, j) AS (VALUES (100, 10)), rhs(p, q) AS (VALUES (100, 10))"
    " SELECT lhs.*, rhs.* FROM lhs, rhs",
]


@pytest.mark.parametrize("query", QUERIES)
def test_names_are_duckdbs(query):
    con = duckdb.connect()
    con.execute('CREATE TABLE hits ("RegionID" BIGINT, "UserID" BIGINT)')
    duckdbs = [d[0] for d in con.execute(query).description]
    assert [*lift(query, HITS, "duckdb").schema] == duckdbs


def test_a_contract_names_the_column_as_written():
    table = sv.sql(QUERIES[0], tables={"hits": ibis.table(HITS["hits"], name="hits")})
    report = sv.verify(table, ensures=[sv.unique("RegionID")], counterexamples=0)
    assert not report.errors
    assert [c.label for c in report.unproved] == []


@pytest.mark.parametrize("shape", NAME_QUERIES)
@pytest.mark.parametrize("name", ODD_NAMES)
def test_an_odd_name_is_only_a_name(name, shape):
    """SQLGlot parses the names of its schema, and read `$id` as `id` (#6359)."""
    assert_names_are_only_names(lambda q, s: lift(q, s, "duckdb"), "duckdb", name, shape)


def test_a_star_keeps_a_column_named_as_a_parameter():
    """The query of #6359, `proved` without its second column, and a condition on
    the same table, which couldn't be read."""
    con = duckdb.connect()
    con.execute('CREATE TABLE z (id INTEGER, "$id" INTEGER); INSERT INTO z VALUES (1, 2)')
    query = "SELECT * FROM z"
    report = sv.verify(
        query,
        tables={"z": {"id": "INTEGER", "$id": "INTEGER"}},
        requires={"z": ['"$id" > 1']},
        ensures=['"$id" > 0'],
        counterexamples=0,
    )
    assert report.verdict.name == "PROVED"
    assert (
        con.execute(report.to_sql("duckdb")).to_arrow_table() == con.execute(query).to_arrow_table()
    )


def test_an_input_named_as_a_parameter_is_not_the_plain_table():
    """`main.$o` was the table `o`, so a query of `o` read it (#6359)."""
    tables = {"main.$o": ibis.schema({"a": "int64"})}
    assert [*lift('SELECT a FROM main."$o"', tables, "duckdb").schema] == ["a"]
    with pytest.raises(Unsupported, match="only the inputs' tables can be read"):
        lift("SELECT a FROM main.o", tables, "duckdb")
    # A blank or a comment around a name belongs to it.
    for key in (" o", "\to", "/*x*/o", "-- x\no", "o ", "o;"):
        named = {key: ibis.schema({"a": "int64"})}
        quoted = '"' + key + '"'
        assert [*lift(f"SELECT a FROM {quoted}", named, "duckdb").schema] == ["a"]
        for query in ("SELECT a FROM o", "SELECT a FROM main.o"):
            with pytest.raises(Unsupported, match="could not be resolved|only the inputs' tables"):
                lift(query, named, "duckdb")
    # The names between the dots, as before.
    spaced = {"main.my o": ibis.schema({"a": "int64"})}
    assert [*lift('SELECT a FROM main."my o"', spaced, "duckdb").schema] == ["a"]


def test_a_condition_is_read_on_a_table_with_an_odd_name():
    """`k >= 0` was refused as `unknown column z.id` (#6359)."""
    report = sv.verify(
        "SELECT k FROM z",
        tables={"z": {"k": "INTEGER", "$id": "INTEGER"}},
        requires={"z": ["k IS NULL OR k >= 0"]},
        ensures=["k IS NULL OR k >= 0"],
        counterexamples=0,
    )
    assert report.verdict.name == "PROVED"


@pytest.mark.parametrize(
    ("key", "table"),
    [
        ("z", "z"),
        ("shop.z", "shop.z"),
        ("main.z", "z"),
        ("my z", '"my z"'),
        ('"my z"', '"my z"'),
        ('"main.z"', '"main.z"'),
        ('shop."my z"', 'shop."my z"'),
        ("$id", '"$id"'),
    ],
)
def test_a_condition_is_read_on_a_table_with_any_key(key, table):
    """The key was quoted as one name, so `shop.z` was not found (#6389)."""
    report = sv.verify(
        f"SELECT k FROM {table}",
        tables={key: {"k": "INTEGER"}},
        requires={key: ["k > 0"]},
        ensures=["k > 0"],
        counterexamples=0,
    )
    assert report.verdict.name == "PROVED"


@pytest.mark.parametrize(("path", "name"), [("main.z", '"main.z"'), ("shop.z", '"shop.z"')])
def test_a_condition_counts_for_its_own_table_alone(path, name):
    """One on `shop.z` was taken for the table `"shop.z"` (#6389)."""
    verdicts = [
        sv.verify(
            f"SELECT k FROM {table}",
            tables={key: {"k": "INTEGER"} for key in (path, name)},
            requires={path: ["k > 0"]},
            ensures=["k > 0"],
            counterexamples=0,
        ).verdict.name
        for table in (path, name)
    ]
    assert verdicts == ["PROVED", "UNPROVED"]


@pytest.mark.parametrize("columns", [("Zq", "Zq", "Zq"), ("Zq", "zq", "ZQ"), ("zq", "Zq", "zQ")])
@pytest.mark.parametrize(
    "query",
    [
        'SELECT * FROM a JOIN b USING ("Zq")',
        "SELECT * FROM a NATURAL JOIN b",
        "SELECT ZQ, j FROM a LEFT JOIN b USING (zq)",
        "SELECT * FROM a RIGHT JOIN b USING (zq)",
        "SELECT * FROM a FULL JOIN b USING (zq)",
        "SELECT * FROM a JOIN b USING (zq) JOIN c USING (zq)",
        "SELECT * FROM a RIGHT JOIN b USING (zq) LEFT JOIN c USING (zq)",
        "SELECT * FROM a FULL JOIN b USING (zq) RIGHT JOIN c USING (zq)",
        "SELECT * FROM a FULL JOIN b USING (zq) FULL JOIN c USING (zq)",
        "SELECT * FROM (SELECT * FROM a JOIN b USING (zq)) s",
        "SELECT zq, COUNT(*) AS n FROM a JOIN b USING (zq) GROUP BY zq",
        "SELECT zq AS Mine FROM a JOIN b USING (zq)",
    ],
)
def test_a_joins_key_is_named_as_duckdbs(query, columns):
    """The key's name had lost its case."""
    con = duckdb.connect()
    tables: dict[str, ibis.Schema] = {}
    for table, key, other in zip("abc", columns, "ijk", strict=True):
        con.execute(f'CREATE TABLE {table} ("{key}" BIGINT, {other} BIGINT)')
        tables[table] = ibis.schema({key: "int64", other: "int64"})
    duckdbs = [d[0] for d in con.execute(query).description]
    assert [*lift(query, tables, "duckdb").schema] == duckdbs
