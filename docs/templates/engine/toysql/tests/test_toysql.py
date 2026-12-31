"""Toy SQL from its text to a run on its engine.

`python/tests/test_engine_plugin_tutorial.py` installs the package beside
sverify and runs these tests with DuckDB's manifest under Toy SQL's name. The
Outside engine workflow runs them with the manifest its Lean build prints.
"""

import duckdb
import ibis
import pyarrow as pa
import pytest
import sverify as sv
from sverify import engines
from sverify.engines.plan import settings_of
from sverify.errors import EngineVersionError, SecretError, UnsupportedError
from sverify_toysql.dialect import lift_toysql

SCHEMAS = {"orders": ibis.schema({"id": "int64", "amount": "int64"})}
QUERY = "SELECT id, amount + 1 AS next FROM orders WHERE amount > 0"


def test_the_plugin_is_installed() -> None:
    plugin = engines.plugins()["toysql"]
    assert (plugin.title, plugin.sql and plugin.sql.read) == ("Toy SQL", "toysql")


def test_the_lift_reads_what_toysql_reads() -> None:
    lifted = lift_toysql(QUERY, SCHEMAS, "portable")
    assert lifted.schema.names == ("id", "next")


def test_toysql_refuses_what_it_does_not_read() -> None:
    with pytest.raises(UnsupportedError, match=r"Toy SQL does not read 'amount / 2'"):
        lift_toysql("SELECT amount / 2 AS half FROM orders", SCHEMAS, "portable")
    with pytest.raises(ValueError, match="not 'spark'"):
        lift_toysql(QUERY, SCHEMAS, "spark")


def test_toysql_is_proved_under_the_portable_semantics() -> None:
    orders = ibis.table(SCHEMAS["orders"], name="orders")
    step = sv.sql(QUERY, dialect="toysql", tables={"orders": orders})
    report = sv.verify(step, tables=SCHEMAS, requires={"orders": ["amount < 1000"]})
    assert report.verdict == "proved"
    assert [(r.dialect, r.package) for r in report.sql_front_ends] == [
        ("toysql", "sverify-toysql")
    ]


def test_a_run_reads_the_token(monkeypatch: pytest.MonkeyPatch) -> None:
    con = sv.connect("toysql")  # type: ignore[arg-type]
    con.put("orders", pa.table({"id": [1, 2, 3], "amount": [5, 0, -2]}))
    step = sv.sql(QUERY, dialect="toysql", tables={"orders": con.table("orders")})
    report = sv.verify(step, requires={"orders": ["amount < 1000"]})
    monkeypatch.delenv("TOYSQL_TOKEN", raising=False)
    with pytest.raises(SecretError, match="TOYSQL_TOKEN"):
        report.run(con)
    monkeypatch.setenv("TOYSQL_TOKEN", "a-token")
    assert report.run(con).to_pylist() == [{"id": 1, "next": 6}]


def test_toysql_keeps_duckdbs_settings_and_refusals() -> None:
    """Toy SQL runs on DuckDB, so DuckDB's assumed settings and its refusal
    of a plan it can't state hold under `"toysql"` too (#4277)."""
    toysql = engines.plugins()["toysql"].profile
    duckdb = engines.plugins()["duckdb"].profile
    assert toysql is not None and duckdb is not None
    assert settings_of("toysql") == settings_of("duckdb") != ()
    assert toysql.refuse_plan is duckdb.refuse_plan is not None


def test_toysql_is_proved_under_its_own_profile() -> None:
    orders = ibis.table(SCHEMAS["orders"], name="orders")
    step = sv.sql(
        QUERY, dialect="toysql", semantics="toysql", tables={"orders": orders}
    )
    # Without the bound `amount + 1` may overflow, so nothing is proved, under no profile (#6326).
    unbounded = sv.verify(step, tables=SCHEMAS, semantics="toysql")
    assert unbounded.meaning is not None
    assert unbounded.meaning.verdict == sv.Verdict.UNPROVED
    bound = {"orders": ["amount < 1000"]}
    report = sv.verify(step, tables=SCHEMAS, requires=bound, semantics="toysql")
    assert report.meaning is not None
    assert (report.meaning.semantics, report.meaning.verdict) == ("toysql", sv.Verdict.PROVED)


def test_a_verified_query_runs_on_toysql(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TOYSQL_TOKEN", "a-token")
    con = sv.connect("toysql")  # type: ignore[arg-type]
    con.put("orders", pa.table({"id": [1, 2, 3], "amount": [5, 0, -2]}))
    step = sv.sql(
        QUERY,
        dialect="toysql",
        semantics="toysql",
        tables={"orders": con.table("orders")},
    )
    # `amount + 1` overflows at the top of int64: the run checks the bound on the data.
    report = sv.verify(step, requires={"orders": ["amount < 1000"]}, semantics="toysql")
    assert report.run(con).to_pylist() == [{"id": 1, "next": 6}]


def test_a_run_compares_duckdbs_version_with_the_probed_ones(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TOYSQL_TOKEN", "a-token")
    con = sv.connect("toysql")  # type: ignore[arg-type]
    con.put("orders", pa.table({"id": [1], "amount": [5]}))
    step = sv.sql(
        "SELECT id FROM orders", dialect="toysql", tables={"orders": con.table("orders")}
    )
    report = sv.verify(step)
    assert report.run(con).to_pylist() == [{"id": 1}]
    monkeypatch.setattr(duckdb, "__version__", "1.0.0")
    with pytest.raises(EngineVersionError, match=r"toysql 1\.0\.0 .* probed at 2\."):
        report.run(con)
