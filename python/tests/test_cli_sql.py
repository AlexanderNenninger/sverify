"""`sverify check query.sql --schema FILE` (#1362): a bare SQL file as a target, its exit
codes and the same JSON and SARIF documents as for a Python file."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sverify.cli import main

SCHEMA = "orders:\n  id: BIGINT NOT NULL\n  amount: INTEGER\n"


def _run(capsys, *argv: str) -> tuple[int, str]:
    code = main(list(argv))
    return code, capsys.readouterr().out


def _files(tmp_path: Path, sql: str, schema: str = SCHEMA, name: str = "schema.yaml"):
    q = tmp_path / "model.sql"
    q.write_text(sql)
    s = tmp_path / name
    s.write_text(schema)
    return str(q), str(s)


def test_a_proved_query_exits_0(tmp_path, capsys) -> None:
    q, s = _files(tmp_path, "SELECT id, amount FROM orders WHERE amount > 10;")
    code, out = _run(capsys, "check", q, "--schema", s)
    assert code == 0 and "proved" in out


def test_a_query_that_can_raise_exits_1_naming_the_precondition(tmp_path, capsys) -> None:
    q, s = _files(tmp_path, "SELECT id, amount * 2 AS d FROM orders")
    code, out = _run(capsys, "check", q, "--schema", s)
    assert code == 1 and "overflow" in out


def test_yaml_one_one_booleans_are_names_in_a_schema(tmp_path) -> None:
    """`on`, `yes`, `no` and `off` name columns and tables: PyYAML reads them as
    booleans, which merged `on` and `yes` into one column called `True` (#4502, Z58)."""
    from sverify.cli._sql import read_schemas

    path = tmp_path / "s.yaml"
    path.write_text("off:\n  on: BIGINT\n  yes: VARCHAR\n  no: BIGINT\n  n: BIGINT\n")
    schema = read_schemas(path, "duckdb")
    assert list(schema) == ["off"]
    assert list(schema["off"]) == ["on", "yes", "no", "n"]


def test_a_decimal_without_a_scale_has_scale_0_in_a_schema(tmp_path) -> None:
    from sverify.cli._sql import read_schemas

    path = tmp_path / "s.yaml"
    path.write_text("t:\n  a: DECIMAL(5)\n")
    assert str(read_schemas(path, "duckdb")["t"]["a"]) == "decimal(5, 0)"


def test_json_schema_file_and_the_json_document(tmp_path, capsys) -> None:
    q, s = _files(
        tmp_path,
        "SELECT id FROM orders",
        '{"orders": {"id": "BIGINT NOT NULL"}}',
        "schema.json",
    )
    code, out = _run(capsys, "check", q, "--schema", s, "--format", "json")
    doc = json.loads(out)
    assert code == 0 and doc["command"] == "check" and doc["exit"] == 0
    (item,) = doc["items"]
    assert item["name"] == "model" and item["status"] == "proved"
    assert "report" in item


def test_the_sarif_document(tmp_path, capsys) -> None:
    q, s = _files(tmp_path, "SELECT id, amount * 2 AS d FROM orders")
    code, out = _run(capsys, "check", q, "--schema", s, "--format", "sarif")
    assert code == 1 and json.loads(out)["version"] == "2.1.0"


@pytest.mark.parametrize(
    "sql, query",
    [
        ("select id\nfrom orders; -- end of file\n", "select id\nfrom orders;"),
        ("SELECT id, ';' AS s FROM orders; /* c */", "SELECT id, ';' AS s FROM orders;"),
        ("SELECT id FROM orders;\n", "SELECT id FROM orders;\n"),
    ],
)
def test_a_trailing_comment_keeps_the_query_as_written(tmp_path, sql, query) -> None:
    from sverify.cli._sql import read_query

    q, _ = _files(tmp_path, sql)
    assert read_query(Path(q), "duckdb") == query


def test_the_sarif_document_is_valid(tmp_path, capsys) -> None:
    from _sarif import valid_sarif

    q, s = _files(tmp_path, "SELECT id, amount * 2 AS d FROM orders")
    code, out = _run(capsys, "check", q, "--schema", s, "--format", "sarif")
    assert code == 1 and valid_sarif(out)["runs"][0]["results"]


@pytest.mark.parametrize(
    ("sql", "text"),
    [
        ("SELECT id FROM orders; SELECT 1", "one query per file"),
        ("", "one query per file"),
        ("SELECT 1 AS one", "the query reads no table"),
        ("SELECT id FROM orders PIVOT x", "cannot parse"),
        ("SELECT 'unterminated FROM orders", "cannot parse"),
        ("SELECT id FROM nowhere", "no schema for: nowhere"),
    ],
)
def test_a_file_that_is_not_one_query_over_the_schema_is_a_usage_error(
    tmp_path, capsys, sql: str, text: str
) -> None:
    q, s = _files(tmp_path, sql)
    code, out = _run(capsys, "check", q, "--schema", s)
    assert code == 2 and text in out


def test_a_missing_schema_flag_or_file_is_a_usage_error(tmp_path, capsys) -> None:
    q, s = _files(tmp_path, "SELECT id FROM orders")
    assert _run(capsys, "check", q)[0] == 2
    assert _run(capsys, "check", q, "--schema", str(tmp_path / "none.yaml"))[0] == 2
    (tmp_path / "bad.yaml").write_text("orders: [id]")
    assert _run(capsys, "check", q, "--schema", str(tmp_path / "bad.yaml"))[0] == 2


def test_an_outside_the_subset_construct_exits_3_by_name(tmp_path, capsys) -> None:
    q, s = _files(tmp_path, "SELECT id, TRY_CAST(amount AS BIGINT) AS a FROM orders")
    code, out = _run(capsys, "check", q, "--schema", s)
    assert code == 3 and "unsupported" in out


def test_dialect_and_semantics_are_svs(tmp_path, capsys) -> None:
    q, s = _files(tmp_path, "SELECT id FROM orders")
    assert _run(capsys, "check", q, "--schema", s, "--dialect", "duckdb")[0] == 0
    assert _run(capsys, "check", q, "--schema", s, "--semantics", "duckdb")[0] == 0
    assert _run(capsys, "check", q, "--schema", s, "--dialect", "snowflake")[0] == 2


def test_the_sql_flags_are_refused_for_a_python_file(tmp_path, capsys) -> None:
    py = tmp_path / "p.py"
    py.write_text("x = 1\n")
    assert _run(capsys, "check", str(py), "--schema", "s.yaml")[0] == 2
    q, s = _files(tmp_path, "SELECT id FROM orders")
    assert _run(capsys, "check", q, "--schema", s, "--fix")[0] == 2


def test_the_schema_names_types_as_the_dialect_does(tmp_path, capsys) -> None:
    # DuckDB's INT8 is BIGINT and its INT is INTEGER, not Ibis's int8 and int64 (#3128).
    schema = "t:\n  big: INT8\n  i: INT\n"
    q, s = _files(tmp_path, "SELECT big * 1000000 AS scaled, i + 1 AS n FROM t", schema)
    code, out = _run(capsys, "check", q, "--schema", s)
    assert code == 1 and "_.big < 9 * 10**12" in out and "_.i < 2 * 10**9" in out


def test_a_type_the_dialect_does_not_name_is_a_usage_error(tmp_path, capsys) -> None:
    q, s = _files(tmp_path, "SELECT id FROM orders", "orders:\n  id: '!int64'\n")
    code, out = _run(capsys, "check", q, "--schema", s)
    assert code == 2 and "which duckdb does not name" in out


def _dialects() -> list[str]:
    from sverify.profiles import sql_front_ends

    return sorted(sql_front_ends())


@pytest.mark.parametrize("dialect", _dialects())
def test_each_dialect_verifies_the_query_as_its_own(tmp_path, capsys, dialect: str) -> None:
    # A double-quoted name is a column in DuckDB's SQL and a string in Spark's
    # (#3129): Spark's lift reads the string, and refuses its cast by name.
    # T-SQL's lift reads no CAST yet (#3016), and refuses it by name.
    q, s = _files(tmp_path, 'SELECT id, CAST("amount" AS BIGINT) AS n FROM orders')
    code, out = _run(capsys, "check", q, "--schema", s, "--dialect", dialect)
    if dialect == "spark":
        assert code == 3 and "CAST('amount' AS BIGINT)" in out
    elif dialect == "tsql":
        assert code == 3 and "CAST([amount] AS BIGINT)" in out and "3016" in out
    else:
        assert code == 0 and "proved" in out


def test_a_malformed_yaml_schema_file_is_a_usage_error(tmp_path, capsys) -> None:
    """As a malformed JSON one is (Z57)."""
    q, s = _files(tmp_path, "SELECT id FROM orders", "orders: [unclosed\n")
    assert _run(capsys, "check", q, "--schema", s)[0] == 2


def test_an_empty_dialect_is_no_dialect(tmp_path, capsys) -> None:
    """`--dialect ""` is a name sverify does not know, not the default (Z94)."""
    q, s = _files(tmp_path, "SELECT id FROM orders")
    assert _run(capsys, "check", q, "--schema", s, "--dialect", "")[0] == 2
    assert _run(capsys, "check", q, "--schema", s, "--semantics", "")[0] == 2


def test_a_schema_file_names_its_tables_as_the_query_does(tmp_path, capsys) -> None:
    """SQL reads `Orders` as `orders`, and the schema file may write it either way (Z56)."""
    q, s = _files(tmp_path, "SELECT id FROM orders", "Orders:\n  id: BIGINT NOT NULL\n")
    code, out = _run(capsys, "check", q, "--schema", s)
    assert code == 0, out


def test_a_batch_gives_the_sql_options_to_its_sql_targets_only(tmp_path, capsys) -> None:
    """`check orders.py totals.sql --schema s.yaml`: the schema is the .sql
    target's, and the Python target is checked without it (#4941). A batch
    with no .sql target still rejects the flag."""
    q, s_ = _files(tmp_path, "SELECT id, amount FROM orders WHERE amount > 10;")
    py = tmp_path / "plain.py"
    py.write_text("x = 1\n")
    code, out = _run(capsys, "check", str(py), q, "--schema", s_, "--format", "json")
    docs = [json.loads(line) for line in out.splitlines()]
    assert [d["status"] for d in docs] == ["skipped", "proved"] and code == 0
    code, out = _run(capsys, "check", str(py), str(py), "--schema", s_, "--format", "json")
    assert code == 2
    assert {json.loads(line)["status"] for line in out.splitlines()} == {"usage"}
