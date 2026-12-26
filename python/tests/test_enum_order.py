"""An `ENUM` column that a SQL query reads (#5377). DuckDB orders it by its values'
positions, and beside text by spelling; the plan holds text. Each query runs in
DuckDB over the ENUM columns and over the same rows as text. One whose rows differ
is refused."""

import itertools
import json

import duckdb
import ibis
import pytest

import sverify as sv
from sverify._enums import holds_enum
from sverify._plugins import _dialect_tables, lift_sql
from sverify._unsupported import Unsupported
from sverify.engines import dialect_tables

LEVEL, OTHER = "ENUM('low', 'mid', 'high')", "ENUM('high', 'low', 'zz')"
COLUMNS = {
    "a": "BIGINT", "b": "BOOLEAN", "s": LEVEL, "s2": LEVEL, "o": OTHER, "v": "VARCHAR",
    "l": f"{LEVEL}[]", "n": f"STRUCT(x {LEVEL}, y VARCHAR)",
}  # fmt: skip
ROWS = """
    (1, true, 'low', 'mid', 'high', 'low', ['low', 'high'], {'x': 'low', 'y': 'p'}),
    (2, false, 'mid', 'high', 'low', 'zz', ['mid'], {'x': 'mid', 'y': 'q'}),
    (3, NULL, 'high', 'low', 'zz', 'a', [], {'x': 'high', 'y': 'r'}),
    (4, true, NULL, NULL, NULL, NULL, NULL, NULL),
    (5, false, 'low', 'high', 'low', 'mid', ['high', 'mid'], {'x': 'low', 'y': 'z'})"""

#: Values that are ENUMs in DuckDB, and one that holds some.
ENUMS = [
    "s", "o", "l[1]", "coalesce(s, s2)", "CASE WHEN b THEN s END", "if(b, s, s2)",
    "CASE v WHEN 'low' THEN s ELSE NULL END", "nullif(s, 'low')", "(SELECT s FROM e WHERE a = 2)",
    "list_append(l, s)[1]", "[s, s2][1]", "l", "[s]",
]  # fmt: skip
#: Values that are text there, though one or more ENUMs are in them.
TEXTS = [
    "v", "CAST(s AS VARCHAR)", "coalesce(s, 'zz')", "coalesce(s, v)",
    "CASE WHEN b THEN s ELSE 'zz' END", "[s, 'zz'][1]",
]  # fmt: skip
ORDERS = [
    "SELECT a FROM e ORDER BY {0} NULLS LAST, a",
    "SELECT {0} AS r, a FROM e ORDER BY 1 DESC NULLS LAST, a LIMIT 2",
    "SELECT max({0}) AS r FROM e",
    "SELECT a, min({0}) OVER () AS r FROM e ORDER BY a",
    "SELECT a, rank() OVER (ORDER BY {0}) AS r FROM e ORDER BY a",
    "SELECT max(r) AS m FROM (SELECT first_value({0}) OVER (ORDER BY a) AS r FROM e)",
    "WITH c AS (SELECT a, {0} AS r FROM e) SELECT max(r) AS m FROM c",
    "SELECT max(r) AS m FROM (SELECT {0} AS r FROM e UNION ALL SELECT {0} FROM e)",
    "SELECT a, {0} < {0} AS r, greatest({0}, {0}) AS g FROM e ORDER BY a",
    "SELECT a, {0} BETWEEN {0} AND {0} AS r FROM e ORDER BY a",
]
#: What takes no order of the column.
FREE = [
    "SELECT a, {0} AS r FROM e ORDER BY a",
    "SELECT a FROM e WHERE {0} = {0} ORDER BY a",
    "SELECT count(DISTINCT {0}) AS r FROM e",
    "SELECT any_value({0} ORDER BY a) AS r FROM e",
    "SELECT x.a, y.a AS b FROM e x JOIN e y ON x.s = y.o ORDER BY ALL",
]
#: Of scalars only, or beside text.
MORE_ORDERS = [
    "SELECT arg_max(a, s) AS r FROM e",
    "SELECT string_agg(v, ',' ORDER BY s, a) AS r FROM e",
    "SELECT quantile_disc(s, 0.5) AS r FROM e",
    "SELECT median(s) AS r FROM e",
    "SELECT mode(a ORDER BY s) AS r FROM e",
    "SELECT max(r) AS m FROM (SELECT lag(s, 1, 'low') OVER (ORDER BY a) AS r FROM e)",
    "SELECT max(r) AS m FROM (SELECT DISTINCT l[1] AS r FROM e)",
    "SELECT a, s < o AS r FROM e ORDER BY a",
    "SELECT x.a, y.a AS b FROM e x JOIN e y ON x.s < y.s2",
]
BESIDE_TEXT = [
    "SELECT a, s < 'mid' AS r, 'mid' >= s AS q, s < v AS t FROM e ORDER BY a",
    "SELECT a, s BETWEEN 'high' AND 'low' AS r, s BETWEEN s2 AND 'mid' AS q FROM e ORDER BY a",
    "SELECT a, s IN ('zz', 'low') AS r, greatest(s, 'mid') AS q FROM e ORDER BY a",
    "SELECT max(r) AS m FROM (SELECT s AS r FROM e UNION ALL SELECT v FROM e)",
    "SELECT max(CAST(s AS VARCHAR)) AS r FROM e",
]


@pytest.fixture(scope="module")
def con() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    for schema, text in (("enums", False), ("texts", True)):
        types = {
            c: t.replace(LEVEL, "VARCHAR").replace(OTHER, "VARCHAR") if text else t
            for c, t in COLUMNS.items()
        }
        con.execute(f"CREATE SCHEMA {schema}")
        con.execute(f"CREATE TABLE {schema}.e ({', '.join(f'{c} {t}' for c, t in types.items())})")
        con.execute(f"INSERT INTO {schema}.e VALUES {ROWS}")
    return con


def _same_rows(con: duckdb.DuckDBPyConnection, query: str) -> bool:
    found = []
    for schema in ("enums", "texts"):
        con.execute(f"USE {schema}")
        rows = con.execute(query).fetchall()
        found.append(rows if "ORDER BY" in query.rsplit(")", 1)[-1] else sorted(rows, key=repr))
    return found[0] == found[1]


def _lift(query: str) -> str:
    tables = _dialect_tables("duckdb", {"e": COLUMNS})
    return json.dumps(lift_sql("duckdb", query, {"e": tables["e"].schema()}, "duckdb").plan)


@pytest.mark.parametrize(
    "query",
    [*(q.format(x) for q, x in itertools.product(ORDERS, ENUMS)), *MORE_ORDERS],
)
def test_an_order_of_enums_is_refused(query: str) -> None:
    with pytest.raises(Unsupported, match="orders an ENUM") as e:
        _lift(query)
    assert "cast it to VARCHAR" in str(e.value)


@pytest.mark.parametrize(
    "query",
    [
        *(q.format(x) for q, x in itertools.product(ORDERS, TEXTS)),
        *(q.format(x) for q, x in itertools.product(FREE, [*ENUMS, *TEXTS])),
        *BESIDE_TEXT,
    ],
)
def test_what_duckdb_reads_as_text_is_read_and_gives_the_same_rows(con, query: str) -> None:
    _lift(query)
    assert _same_rows(con, query)


def test_the_orders_do_differ(con) -> None:
    assert not any(_same_rows(con, q.format("s")) for q in (*ORDERS[:3], *MORE_ORDERS[:2]))


def test_verify_refuses_the_order_and_holds_text_elsewhere() -> None:
    tables = {"e": {"a": "BIGINT", "s": LEVEL, "u": "UUID"}}
    with pytest.raises(Unsupported, match="orders an ENUM"):
        sv.verify("SELECT max(s) AS r FROM e", tables=tables)
    report = sv.verify("SELECT s, count(*) AS n FROM e WHERE s <> 'low' GROUP BY s", tables=tables)
    assert report.verdict == sv.Verdict.PROVED
    assert report.output["s"] == ibis.dtype("string")
    # The public reader of type names gives Ibis's types.
    schema = dialect_tables("duckdb", {"e": COLUMNS})["e"].schema()
    assert not any(map(holds_enum, schema.values()))
    schema.to_pyarrow()


def test_the_command_line_refuses_the_order(tmp_path, capsys) -> None:
    from sverify.cli import main

    (tmp_path / "s.json").write_text(json.dumps({"e": {"s": LEVEL}}))
    for query, code in (("SELECT max(s) AS r FROM e", 3), ("SELECT s FROM e", 0)):
        (tmp_path / "q.sql").write_text(query)
        try:
            got = main(["check", str(tmp_path / "q.sql"), "--schema", str(tmp_path / "s.json")])
        except SystemExit as e:
            got = e.code
        out = capsys.readouterr()
        assert got == code, out
        assert ("orders an ENUM" in out.out + out.err) == bool(code)


#: Queries over the text of an `ENUM`, whose SQL ordered it by position (#5657).
CAST_TO_TEXT = [
    "SELECT a, CAST(s AS VARCHAR) < CAST(s2 AS VARCHAR) AS r FROM t",
    "SELECT a, s BETWEEN s2 AND 'mid' AS r FROM t",
    "SELECT max(CAST(s AS VARCHAR)) AS r FROM t",
    "SELECT a FROM t ORDER BY CAST(s AS VARCHAR), a LIMIT 2",
    "SELECT a, CAST(l AS VARCHAR[])[1] < CAST(l AS VARCHAR[])[2] AS r FROM t",
]


@pytest.mark.parametrize("declared", [True, False], ids=["type names", "Ibis table"])
@pytest.mark.parametrize("query", CAST_TO_TEXT)
def test_to_sql_reads_an_enum_as_the_text_that_was_proved(query: str, declared: bool) -> None:
    con = ibis.duckdb.connect()
    raw = con.con
    raw.execute(f"CREATE TABLE t(a BIGINT, s {LEVEL}, s2 {LEVEL}, l {LEVEL}[])")
    raw.execute(
        "INSERT INTO t VALUES (1, 'low', 'mid', ['low', 'mid']), "
        "(2, 'mid', 'high', ['mid', 'high']), (3, 'high', 'low', ['high', 'low'])"
    )
    types = {"a": "BIGINT", "s": LEVEL, "s2": LEVEL, "l": f"{LEVEL}[]"}
    report = sv.verify(query, tables={"t": types if declared else con.table("t")})
    assert report.verdict == sv.Verdict.PROVED
    want = sorted(raw.execute(query).fetchall())
    for optimize in (False, True):
        sql = report.to_sql("duckdb", optimize=optimize)
        assert sorted(raw.execute(sql).fetchall()) == want, sql


def test_to_sql_casts_no_other_column() -> None:
    query = "SELECT a, v FROM t WHERE v < 'mid'"
    text = sv.verify(query, tables={"t": {"a": "BIGINT", "v": "VARCHAR"}}).to_sql("duckdb")
    with_enum = {"a": "BIGINT", "v": "VARCHAR", "s": LEVEL}
    assert "CAST(" not in text
    assert "CAST(" not in sv.verify(query, tables={"t": with_enum}).to_sql("duckdb")
    # The SQL is kept by plan, and the same plan over an ENUM needs the cast.
    enum = sv.verify(query, tables={"t": {"a": "BIGINT", "v": LEVEL}}).to_sql("duckdb")
    assert 'CAST("v" AS VARCHAR)' in enum
