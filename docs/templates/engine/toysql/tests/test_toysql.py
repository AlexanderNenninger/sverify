"""Toy SQL from its text to a run on its engine.

`python/tests/test_engine_plugin_tutorial.py` installs the package beside
sverify and runs the tests that need no checker of Toy SQL's own. The Outside
engine workflow builds that checker, copies it beside `sverify_toysql` and runs
them all.
"""

import json
import subprocess

import ibis
import pyarrow as pa
import pytest
import sverify as sv
from sverify import engines
from sverify.engines.plan import settings_of
from sverify.errors import SecretError, UnsupportedError
from sverify_toysql import CHECKER
from sverify_toysql.dialect import lift_toysql

SCHEMAS = {"orders": ibis.schema({"id": "int64", "amount": "int64"})}
QUERY = "SELECT id, amount + 1 AS next FROM orders WHERE amount > 0"

#: The tests that verify under `semantics="toysql"`: they need the checker
#: built over the built-in engines and `toysql`.
needs_checker = pytest.mark.skipif(
    not CHECKER.exists(), reason="Toy SQL's checker is not built (outside-engine.yml)"
)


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


@needs_checker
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


def test_the_profile_names_its_checker_once_it_is_built() -> None:
    """Until then sverify's own checker answers for the portable semantics, and a
    call that asks what Toy SQL runs or assumes raises."""
    from sverify._plugins import checker
    from sverify.errors import EngineMissingError

    assert checker() == ((CHECKER, "toysql") if CHECKER.exists() else None)
    if not CHECKER.exists():
        with pytest.raises(EngineMissingError, match="no profile of the engine 'toysql'"):
            settings_of("toysql")


@needs_checker
def test_toysql_keeps_duckdbs_settings_and_refusals() -> None:
    """Toy SQL runs on DuckDB, so DuckDB's assumed settings and its refusal
    of a plan it can't state hold under `"toysql"` too (#4277)."""
    toysql = engines.plugins()["toysql"].profile
    duckdb = engines.plugins()["duckdb"].profile
    assert toysql is not None and duckdb is not None
    assert settings_of("toysql") == settings_of("duckdb") != ()
    assert toysql.refuse_plan is duckdb.refuse_plan is not None


@needs_checker
def test_the_checker_states_toysql_s_theorem() -> None:
    """The Lean half: the registry entry `ToyEngine.lean` states, with the
    theorem that its run is sound and the side condition it holds under."""
    done = subprocess.run(
        [CHECKER, "--realizability"], capture_output=True, check=True, text=True
    )
    entry = json.loads(done.stdout)["toysql"]
    assert (entry["theorem"], entry["side"]) == (
        "ToyEngine.Engine.toy_sound",
        "Engine.NoRaiseSide",
    )


@needs_checker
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


@needs_checker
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
