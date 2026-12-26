"""DuckDB column types sverify refuses by their declared type (#1253).

Arrow exports a UUID as `string`, an ENUM as `dictionary<string>` and a BIT as
`binary`; DuckDB compares and orders them by its own rules. The refusal names
the exit, a cast to text in the source query, and after the cast DuckDB agrees
with the text model (duckdb-uuid-text-order, duckdb-uuid-string-cast,
duckdb-enum-order)."""

import duckdb
import pytest

from sverify.errors import UnsupportedError
from sverify_dev.slt import Replay  # noqa: F401  (the replay's check is this one)
from sverify_duckdb.declared import refuse_unmodelled

UUIDS = [
    "ffffffff-0000-0000-0000-000000000000",
    "00000000-0000-0000-0000-000000000001",
    "7fffffff-ffff-ffff-ffff-ffffffffffff",
    "80000000-0000-0000-0000-000000000000",
    "0a000000-0000-0000-0000-000000000000",
]


def _db() -> duckdb.DuckDBPyConnection:
    db = duckdb.connect()
    db.execute("CREATE TYPE mood AS ENUM ('sad', 'ok', 'happy')")
    db.execute("CREATE TABLE u(id UUID)")
    db.executemany("INSERT INTO u VALUES (?)", [(u,) for u in UUIDS])
    db.execute("CREATE TABLE e(m mood)")
    db.execute("INSERT INTO e VALUES ('happy'), ('sad'), ('ok')")
    return db


def _refuse(db: duckdb.DuckDBPyConnection, ddl_type: str) -> None:
    rel = db.sql(f"SELECT CAST(NULL AS {ddl_type}) AS c")
    refuse_unmodelled(rel.columns, rel.types, " of t")


@pytest.mark.parametrize(
    ("ddl_type", "exit_"),
    [
        ("UUID", "CAST(c AS VARCHAR)"),
        ("mood", "CAST(c AS VARCHAR)"),
        ("BIT", "CAST(c AS VARCHAR)"),
        ("TIMETZ", "CAST(c AS VARCHAR)"),
        ("TIMETZ[]", "epoch_us(c::TIME) - 1000000 * extract('timezone' FROM c)"),
        ("BIGNUM", "CAST(c AS DECIMAL(p, 0))"),
        ("UUID[]", "CAST(c AS VARCHAR)"),
        ("STRUCT(a mood)", "CAST(c AS VARCHAR)"),
    ],
)
def test_refused_with_its_exit(ddl_type: str, exit_: str) -> None:
    with pytest.raises(ValueError, match="column c of t is") as e:
        _refuse(_db(), ddl_type)
    assert exit_ in str(e.value)


def test_uuid_message_names_the_exit() -> None:
    with pytest.raises(ValueError) as e:
        _refuse(_db(), "UUID")
    assert "lower-case hyphenated form" in str(e.value)


@pytest.mark.parametrize(
    "ddl_type",
    ["BIGINT", "DOUBLE", "DECIMAL(10, 2)", "VARCHAR", "DATE", "TIMESTAMP", "INTEGER[]",
     "STRUCT(a INT, b VARCHAR)", "MAP(VARCHAR, INT)", "HUGEINT", "BLOB", "INTERVAL"],
)  # fmt: skip
def test_modelled_types_pass(ddl_type: str) -> None:
    _refuse(_db(), ddl_type)


def test_ibis_uuid_names_the_exit() -> None:
    import ibis

    from sverify.plan_json import type_json

    with pytest.raises(UnsupportedError, match="CAST.*AS VARCHAR"):
        type_json(ibis.dtype("uuid"))


def test_uuid_after_cast_agrees() -> None:
    db = _db()
    q = db.execute
    text = [r[0] for r in q("SELECT CAST(id AS VARCHAR) FROM u ORDER BY id").fetchall()]
    assert text == sorted(UUIDS)
    assert text == [r[0] for r in q("SELECT id::VARCHAR FROM u ORDER BY id::VARCHAR").fetchall()]
    lo, hi = q("SELECT min(id)::VARCHAR, max(id)::VARCHAR FROM u").fetchall()[0]
    assert (lo, hi) == (min(UUIDS), max(UUIDS))
    assert q("SELECT min(id::VARCHAR), max(id::VARCHAR) FROM u").fetchall() == [(lo, hi)]


def test_uuid_equality_casts_the_string() -> None:
    db = _db()
    # The reason the column is refused as text: every spelling matches.
    assert db.execute("SELECT count(*) FROM u WHERE id = upper(id::VARCHAR)").fetchone() == (5,)
    assert db.execute(
        "SELECT count(*) FROM u WHERE id::VARCHAR = upper(id::VARCHAR)"
    ).fetchone() == (2,)
    with pytest.raises(duckdb.ConversionException):
        db.execute("SELECT id = 'nope' FROM u")


def test_enum_orders_by_declaration() -> None:
    db = _db()
    rows = db.execute("SELECT m::VARCHAR FROM e ORDER BY m").fetchall()
    assert [r[0] for r in rows] == ["sad", "ok", "happy"]
    assert db.execute("SELECT min(m)::VARCHAR, max(m)::VARCHAR FROM e").fetchone() == (
        "sad",
        "happy",
    )


def test_empty_struct_is_modelled() -> None:
    db = duckdb.connect()
    db.execute("CREATE TABLE t AS SELECT [row()] AS l FROM range(3)")
    rel = db.sql("SELECT * FROM t LIMIT 0")
    refuse_unmodelled(rel.columns, rel.types, " of t")


def _ibis_table(ddl: str):
    import ibis

    con = ibis.duckdb.connect()
    con.raw_sql("CREATE TYPE mood AS ENUM ('sad', 'ok', 'happy')")
    con.raw_sql(f"CREATE TABLE t(id BIGINT, c {ddl})")
    return con.table("t")


def test_ibis_enum_table_is_refused_with_its_exit() -> None:
    from sverify.ibis_substrait import to_substrait_json

    t = _ibis_table("mood")
    assert str(t.schema()["c"]) == "string"  # what hides it from the producer
    with pytest.raises(UnsupportedError, match=r"column c of t is ENUM.*CAST\(c AS VARCHAR\)"):
        to_substrait_json(t.filter(t.c < "ok"))


def test_verify_of_sql_over_an_ibis_table_refuses_the_order_of_its_enum() -> None:
    """Ibis types the column `string`, so its order was proved as text's (#5377).
    What takes no order of it is read, and so is a table that has another."""
    import sverify as sv
    from sverify._unsupported import Unsupported

    t = _ibis_table("mood")
    for table in (t, t.filter(t.id > 0)):
        with pytest.raises(Unsupported, match="orders an ENUM"):
            sv.verify("SELECT max(c) AS r FROM t", tables={"t": table})
        for query in ("SELECT id FROM t WHERE c = 'ok'", "SELECT max(id) AS r FROM t"):
            assert sv.verify(query, tables={"t": table}).verdict == sv.Verdict.PROVED
    text = _ibis_table("VARCHAR")
    assert sv.verify("SELECT max(c) AS r FROM t", tables={"t": text}).verdict == sv.Verdict.PROVED


def test_ibis_modelled_table_is_not_refused() -> None:
    from sverify.ibis_substrait import to_substrait_json

    t = _ibis_table("VARCHAR")
    to_substrait_json(t.filter(t.c < "ok"))


def test_engines_without_a_hook_are_not_asked() -> None:
    from sverify.engines import plugins

    unset = {
        e
        for e, p in plugins().items()
        if p.runner is None or p.runner.refuse_declared_types is None
    }
    assert {"polars", "spark", "snowflake", "substrait"} <= unset
    runner = plugins()["duckdb"].runner
    assert runner is not None and runner.refuse_declared_types is not None


def test_dictionary_encoded_arrow_is_text_not_enum() -> None:
    """`verify(tables=...)` and `Connection.put` take Arrow: DuckDB reads a
    dictionary-encoded string as VARCHAR, so that path carries no ENUM."""
    import pyarrow as pa

    db = duckdb.connect()
    db.register("t", pa.table({"m": pa.array(["sad", "ok", "happy"]).dictionary_encode()}))
    rel = db.sql("SELECT * FROM t LIMIT 0")
    assert [str(t) for t in rel.types] == ["VARCHAR"]
    assert db.sql("SELECT m FROM t ORDER BY m").fetchall() == [("happy",), ("ok",), ("sad",)]


def _timetz() -> tuple[duckdb.DuckDBPyConnection, str]:
    """Pairs of `TIMETZ` values, and the key of a column that the refusal recommends."""
    db = duckdb.connect()
    values = [
        f"('{h:02d}:{m}{o}'::TIMETZ)"
        for h in (0, 1, 10, 12, 22, 23)
        # As a DOUBLE number of seconds, the fraction gave another order (#5985).
        for m in ("00:00", "30:00", "00:00.333333")
        for o in ("+00", "+02", "-02", "+05:30", "-11", "+14")
    ]
    db.execute(f"CREATE TABLE v AS SELECT * FROM (VALUES {', '.join(values)}) t(z)")
    db.execute("CREATE TABLE p AS SELECT x.z AS a, y.z AS b FROM v x, v y")
    return db, "(epoch_us({c}::TIME) - 1000000 * extract('timezone' FROM {c}))"


def test_a_timetz_compares_as_its_exits_do() -> None:
    db, key = _timetz()
    a, b = key.format(c="a"), key.format(c="b")
    wrong = db.execute(
        "SELECT count(*) FILTER ((a = b) <> (a::VARCHAR = b::VARCHAR)), "
        f"count(*) FILTER (a < b AND {a} > {b}), "
        f"count(*) FILTER ({a} = {b} AND (a < b) <> "
        "(extract('timezone' FROM a) > extract('timezone' FROM b))) FROM p"
    ).fetchone()
    assert wrong == (0, 0, 0)
    # The time at UTC wraps at midnight, and drops the offset that equality reads.
    at_utc = "({} AT TIME ZONE 'UTC')::TIME"
    a, b = at_utc.format("a"), at_utc.format("b")
    n = db.execute(f"SELECT count(*) FILTER ((a = b) <> ({a} = {b})) FROM p").fetchone()
    assert n is not None and n[0] > 0


@pytest.mark.parametrize("of_ibis", [False, True], ids=["type names", "Ibis table"])
def test_a_query_that_reads_a_timetz_is_refused(of_ibis: bool) -> None:
    import ibis

    import sverify as sv

    con = ibis.duckdb.connect()
    con.raw_sql("CREATE TABLE t(a BIGINT, z TIMETZ, m TIME, s VARCHAR)")
    names = {"a": "BIGINT", "z": "TIMETZ", "m": "TIME", "s": "VARCHAR"}
    tables = {"t": con.table("t") if of_ibis else names}
    for query in ("SELECT a FROM t ORDER BY z", "SELECT * FROM t", "SELECT count(z) AS n FROM t"):
        with pytest.raises(UnsupportedError, match="'z' of 't': TIME WITH TIME ZONE"):
            sv.verify(query, tables=tables)
    # The other columns keep their types: a time is none with an offset, and text no ENUM.
    for query in ("SELECT a FROM t ORDER BY m", "SELECT max(s) AS r FROM t"):
        assert sv.verify(query, tables=tables).verdict == sv.Verdict.PROVED


def test_a_cast_to_timetz_is_refused() -> None:
    import sverify as sv

    for cast in ("CAST(m AS TIMETZ)", "m::TIME WITH TIME ZONE", "TIMETZ '10:00:00+02'"):
        with pytest.raises(UnsupportedError, match="TIME WITH TIME ZONE"):
            sv.verify(f"SELECT {cast} AS r FROM t", tables={"t": {"m": "TIME"}})
