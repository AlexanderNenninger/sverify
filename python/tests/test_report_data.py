"""What a tool built on sverify reads from it as data (#177's API notes):
one `UnsupportedError` for every refusal, each postcondition's condition and
reason, the needed preconditions as `Needed`, and DuckDB type names in
`verify(tables=...)`."""

import re

import ibis
import pytest

import sverify as sv
import sverify.engines
import sverify.errors
from sverify.contracts import input_schema
from sverify.errors import UnsupportedError
from sverify.report import Needed


def _needed(report):
    """The labels of `report.needs` per input table."""
    out: dict[str, list[str]] = {}
    for n in report.needs:
        out.setdefault(n.table, []).append(n.label)
    return out


T = {"t": {"k": "BIGINT", "q": "BIGINT", "s": "VARCHAR"}}


def test_one_unsupported_for_every_refusal() -> None:
    assert sverify.engines.UnsupportedError is sverify.errors.UnsupportedError
    assert issubclass(sverify.errors.UnsupportedError, ValueError)
    # The SQL lift's refusal, which used to escape `except engines.UnsupportedError`.
    with pytest.raises(sverify.errors.UnsupportedError, match="WITH RECURSIVE"):
        sv.verify("with recursive c as (select 1 as x) select * from c", tables=T)
    # The SQL writer's.
    from sverify.sql import Unsupported as WriterRefused

    assert issubclass(WriterRefused, sverify.errors.UnsupportedError)


def test_a_postcondition_keeps_its_condition_and_reason() -> None:
    key = sv.unique("k")
    report = sv.verify(
        "select k, q, 'a' as s from t where q > 0",
        tables=T,
        semantics="duckdb",
        ensures=["q > 0", "s = 'b'", key, "q > 5", "k IS NOT NULL"],
    )
    got = {c.label: (c.condition, c.reason) for c in report.ensures}
    assert got == {
        "q > 0": ("q > 0", None),
        "s = 'b'": ("s = 'b'", "always_false"),
        "unique(k)": (key, "not_a_key"),
        "q > 5": ("q > 5", "may_be_false"),
        "k IS NOT NULL": ("k IS NOT NULL", "may_be_false"),
    }


def test_reason_of_a_condition_that_may_be_null() -> None:
    report = sv.verify(
        "select q from t", tables=T, requires={"t": ["q IS NULL OR q > 0"]}, ensures=["q > 0"]
    )
    [c] = report.ensures
    assert (c.proved, c.value, c.reason) == (False, "TRUE or NULL", "may_be_null")
    assert c.why.startswith("it may be NULL on some rows")


def test_needs_as_data() -> None:
    report = sv.verify("select q + 1 as a, k * 3 as b from t", tables=T, semantics="duckdb")
    assert report.verdict == sv.Verdict.UNPROVED
    needs = report.needs
    assert [(n.table, n.column, n.op, n.value) for n in needs] == [
        ("t", "q", "<", "9000000000000000000"),
        ("t", "k", ">=", "-3000000000000000000"),
        ("t", "k", "<", "3000000000000000000"),
    ]
    first = needs[0]
    assert isinstance(first, Needed)
    assert first.sql == '"q" IS NULL OR "q" < 9000000000000000000'
    assert first.label == "_.q.isnull() | (_.q < 9 * 10**18)"
    assert first.code == "_.q.isnull() | (_.q < 9 * 10**18)"
    assert first.issue is not None and first.issue.shown == "q + 1"
    assert [n.label for n in needs] == [lab for labs in _needed(report).values() for lab in labs]


def test_needs_code_is_what_requires_takes() -> None:
    t = ibis.table({"g": "int64", "total": "int64", "qty": "int64"}, name="t")
    report = sv.verify(t.select(t.g, per=t.total // t.qty))
    codes = [n.code for n in report.needs]
    assert "_.qty.isnull() | (_.qty != 0)" in codes
    from ibis import _

    proved = sv.verify(
        t.select(t.g, per=t.total // t.qty),
        requires={"t": [eval(c, {"_": _}) for c in codes]},  # noqa: S307 - our own code
    )
    assert proved.verdict == sv.Verdict.PROVED


def test_needs_is_empty_when_inferred_bounds_are_assumed() -> None:
    report = sv.verify("select q + 1 as a from t", tables=T, on_inferred="ignore")
    assert report.needs == [] and report._inferred


def test_tables_take_duckdb_type_names() -> None:
    report = sv.verify(
        "select id, n, s from t",
        tables={"t": {"id": "BIGINT", "n": "HUGEINT", "s": "VARCHAR NOT NULL", "x": "!int64"}},
        ensures=["s IS NOT NULL"],
    )
    assert report.verdict == sv.Verdict.PROVED
    assert report.output["id"] == ibis.dtype("int64")
    assert report.output["n"] == ibis.dtype("decimal(38, 0)")
    with pytest.raises(ValueError, match="neither an Ibis type nor one of DuckDB's"):
        sv.verify("select a from t", tables={"t": {"a": "frob"}})


def test_a_sql_query_reads_type_names_as_duckdb_does() -> None:
    """DuckDB's `INT8` is BIGINT and its `FLOAT` a 4-byte REAL, also with
    Ibis's `!` (#3144): a product proved over Ibis's 8-bit `int8` overflows
    on DuckDB."""
    schema = {"big": "INT8", "f": "FLOAT", "g": "!FLOAT", "h": "float64", "s": "!string"}
    report = sv.verify("select big * 1000000 as y, f, g, h, s from t", tables={"t": schema})
    assert report.verdict != sv.Verdict.PROVED, report
    out = report.output
    assert out["f"] == ibis.dtype("float32") and out["g"] == ibis.dtype("!float32")
    assert out["h"] == ibis.dtype("float64") and out["s"] == ibis.dtype("!string")
    # An Ibis expression's tables keep Ibis's names.
    assert input_schema(schema)["big"] == ibis.dtype("int8")


#: A type name DuckDB and Spark read differently: no zone, and an instant.
STAMPS = {"duckdb": "timestamp(6)", "spark": "timestamp('UTC')"}


def _spark(dialect: str) -> None:
    if dialect == "spark":
        pytest.importorskip("sverify_spark")


@pytest.mark.parametrize("dialect", sorted(STAMPS))
def test_every_reader_of_a_dialects_type_names_reads_them_alike(tmp_path, dialect: str) -> None:
    """`verify`, the command line and the OpenLineage reader read a query's
    type names by its dialect (ruling 502, #4943); sverify-dbt's test is its
    own."""
    from sverify import openlineage as ol
    from sverify.cli._sql import read_schemas
    from sverify.profiles import dialect_tables

    _spark(dialect)
    want, schema = ibis.dtype(STAMPS[dialect]), {"ts": "TIMESTAMP"}
    assert dialect_tables(dialect, {"t": schema})["t"].schema()["ts"] == want
    if dialect == "spark":  # its lift reads no timestamp column yet (#3499), and names the type
        with pytest.raises(UnsupportedError, match=re.escape(f"t.ts is a {want}")):
            sv.verify("select ts from t", dialect=dialect, tables={"t": schema})
    else:
        report = sv.verify("select ts from t", dialect=dialect, tables={"t": schema})
        assert report.output["ts"] == want
    path = tmp_path / "s.json"
    path.write_text('{"t": {"ts": "TIMESTAMP"}}')
    assert read_schemas(path, dialect)["t"]["ts"] == want
    up = ol.Upstream("s3://lake", "t", [{"name": "ts", "type": "TIMESTAMP"}])
    query = ol.Query("j", "r", "select ts from t", "select ts from t", dialect, [up], None)
    assert query._for_verify()[2]["t"].schema()["ts"] == want


def test_a_dialects_timestamp_and_decimal_names() -> None:
    """Spark prints `timestamp` for the type with a local time zone alone
    (`spark-type-names`), so the bare name is an instant in every schema, and
    a name sverify writes reads back as the same type (ruling 502, amendment B)."""
    from sverify.profiles import dialect_tables, sql_front_end

    def read(dialect: str, *names: str) -> list[str]:
        schema = dialect_tables(dialect, {"t": {n: n for n in names}})["t"].schema()
        return [str(t) for t in schema.values()]

    names = ("TIMESTAMP", "TIMESTAMP_NTZ", "TIMESTAMP_LTZ", "TIMESTAMPTZ", "DECIMAL")
    assert read("duckdb", *names) == [
        "timestamp(6)",
        "timestamp(6)",
        "timestamp('UTC')",
        "timestamp('UTC', 6)",
        "decimal(18, 3)",
    ]
    _spark("spark")
    spark = ("TIMESTAMP", "TIMESTAMP_NTZ", "TIMESTAMP_LTZ", "ARRAY<TIMESTAMP_NTZ>", "DECIMAL")
    assert read("spark", *spark) == [
        "timestamp('UTC')",
        "timestamp",
        "timestamp('UTC')",
        "array<timestamp>",
        "decimal(10, 0)",
    ]
    types = sql_front_end("spark")[1].types
    for t in map(ibis.dtype, ("timestamp", "timestamp('UTC')", "array<timestamp>")):
        written = types.to_string(t)
        assert "TIMESTAMP_" in written and types.from_string(written) == t


def test_a_decimal_without_a_scale_has_scale_0() -> None:
    """`DECIMAL(5)` holds 12345 (IB-12, #5650): read as a `DECIMAL(5, 3)`, a bound of
    100 was proved of it."""
    from sverify import odcs
    from sverify import openlineage as ol
    from sverify.profiles import dialect_tables

    query = "select a from t"
    for name in ("DECIMAL(5) NOT NULL", "NUMERIC(5) NOT NULL"):
        tables = {"t": {"a": name}}
        assert sv.verify(query, tables=tables, ensures=["a < 100"]).verdict == sv.Verdict.UNPROVED
        report = sv.verify(query, tables=tables, ensures=["a <= 99999"])
        assert report.verdict == sv.Verdict.PROVED
    want = ibis.dtype("decimal(5, 0)")
    names = {"a": "NUMERIC(5)", "b": "DECIMAL(5)[]"}
    for schema in (input_schema(names), dialect_tables("duckdb", {"t": names})["t"].schema()):
        assert schema == ibis.schema({"a": want, "b": ibis.dtype("array<decimal(5, 0)>")})
    assert dialect_tables("duckdb", {"t": {"a": "DECIMAL"}})["t"].a.type() == ibis.dtype(
        "decimal(18, 3)"
    )
    assert odcs._ibis_type({"physicalType": "NUMERIC(5)"}) == want
    assert ol._ibis_type("NUMERIC(5)") == want
    for mapper in ("PostgresType", "SnowflakeType", "TrinoType", "MSSQLType"):
        assert ol._ibis_type("NUMERIC(5)", mapper) == want, mapper


def test_a_name_the_dialect_lacks_is_refused_or_the_callers_to_read() -> None:
    from sverify.profiles import _dialect_tables, dialect_tables

    with pytest.raises(ValueError, match="column 'a' has type 'float64', which duckdb does not"):
        dialect_tables("duckdb", {"t": {"a": "float64"}})
    read = _dialect_tables("duckdb", {"t": {"a": "float64"}}, lambda _, t: ibis.dtype(t))
    assert read["t"].schema() == ibis.schema({"a": "float64"})


@pytest.mark.parametrize(
    ("key", "source"),
    [("shop.main.orders", "shop.main.orders"), ("Orders", "Orders"), ("orders", "orders")],
)
def test_a_dialects_query_finds_its_tables_by_every_key(key: str, source: str) -> None:
    """A key may be qualified, as an OpenLineage dataset's name is, or in the
    case the query writes; the query's other tables are left out."""
    from sverify.engine import tables_read_of

    _spark("spark")
    schema, other = {"id": "BIGINT"}, {"z": "TIMESTAMP"}
    query, tables = f"select id from {source}", {key: schema, "shop.main.other": other}
    assert tables_read_of(query, tables, "spark") == {key: schema}
    report = sv.verify(query, dialect="spark", tables=tables)
    assert report.output == {"id": ibis.dtype("int64")}


def test_a_sql_string_in_a_dialect_is_its_sv_sql() -> None:
    """`verify(sql, dialect=, tables=)` is `verify` of `sv.sql` over tables of
    those schemas, and a SQL condition beside it stays DuckDB's: `"n"` is a
    column there and a string in Spark's SQL (ruling 502, #4943)."""
    _spark("spark")
    query, contract = (
        "select id, n + 1 as m, `n` from t",
        {"requires": {"t": ['"n" between 0 and 9']}, "ensures": ['"m" >= 1']},
    )
    t = ibis.table({"id": "int64", "n": "int32"}, name="t")
    text = sv.verify(query, dialect="spark", tables={"t": {"id": "BIGINT", "n": "INT"}}, **contract)
    built = sv.verify(sv.sql(query, dialect="spark", tables={"t": t}), **contract)
    assert text.verdict == built.verdict == sv.Verdict.PROVED
    assert str(text) == str(built)
    with pytest.raises(TypeError, match="dialect is a SQL string's"):
        sv.verify(t, dialect="spark")
    # A table the query does not read changes nothing, whatever its columns.
    unread = {"s": "STRUCT<a: INT>", "z": "TIMESTAMP_LTZ"}
    more = sv.verify(
        query,
        dialect="spark",
        tables={"t": {"id": "BIGINT", "n": "INT"}, "u": unread},
        **contract,
    )
    assert more.verdict == text.verdict and more.output == text.output


def test_checker_pipes_close() -> None:
    from sverify.engine import _CHECKER

    sv.verify("select k from t", tables=T)
    proc = _CHECKER.proc
    assert proc is not None
    _CHECKER.close()
    assert proc.stdin is not None and proc.stdin.closed
    assert proc.stdout is not None and proc.stdout.closed
