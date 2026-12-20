"""Toy SQL from its text to a run on its engine, through the checker built
over the built-in engines and `toysql` (`docs/templates/engine/outside/`).

The Outside engine workflow builds that checker, copies it beside
`sverify_toysql`, installs the package and runs these tests.
"""

import json
import subprocess

import ibis
import pyarrow as pa
import pytest
import sverify as sv
from sverify import profiles
from sverify.errors import UnsupportedError
from sverify_toysql import CHECKER

SCHEMAS = {"orders": ibis.schema({"id": "int64", "amount": "int64"})}
QUERY = "SELECT id, amount + 1 AS next FROM orders WHERE amount > 0"


def test_the_checker_is_the_one_the_profile_names() -> None:
    assert profiles.checker() == (CHECKER, "toysql")


def test_toysql_keeps_duckdbs_settings_and_refusals() -> None:
    """Toy SQL runs on DuckDB, so DuckDB's assumed settings and its refusal
    of a plan it can't state hold under `"toysql"` too (#4277)."""
    toysql = profiles.plugins()["toysql"].profile
    duckdb = profiles.plugins()["duckdb"].profile
    assert toysql is not None and duckdb is not None
    assert toysql.settings == duckdb.settings and toysql.settings
    assert toysql.refuse is duckdb.refuse is not None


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


def test_toysql_is_proved_under_its_own_profile() -> None:
    orders = ibis.table(SCHEMAS["orders"], name="orders")
    step = sv.sql(
        QUERY, dialect="toysql", semantics="toysql", tables={"orders": orders}
    )
    report = sv.verify(step, tables=SCHEMAS, semantics="toysql")
    assert report.meaning is not None
    assert (report.meaning.semantics, report.meaning.proved) == ("toysql", True)
    assert [(r.dialect, r.package) for r in report.sql_front_ends] == [
        ("toysql", "sverify-toysql")
    ]


def test_a_verified_query_runs_on_toysql() -> None:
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


def test_toysql_refuses_what_it_does_not_read() -> None:
    orders = ibis.table(SCHEMAS["orders"], name="orders")
    with pytest.raises(UnsupportedError, match=r"Toy SQL does not read 'amount / 2'"):
        sv.sql(
            "SELECT amount / 2 AS half FROM orders",
            dialect="toysql",
            tables={"orders": orders},
        )
