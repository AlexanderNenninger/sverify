"""Toy SQL's runner: DuckDB's, at Toy SQL's version, behind a token."""

from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from sverify_duckdb import PLUGIN as DUCKDB

#: The engine's version, the one its Lean table states (`ToyEngine.lean`).
VERSION = "0.1.0"


def run_toysql(
    con: Any,
    plan_json: str,
    session: Any,
    *,
    credentials: Mapping[str, Any],
    **run: Any,
) -> Any:
    """Runs a plan on Toy SQL's engine, over the tables of `con`.

    A runner reads its secrets when it connects. Toy SQL's engine is DuckDB in
    this process, so it only reads the token, which raises where none is
    configured, and runs the plan as DuckDB's runner does.
    """
    credentials["token"].value()
    return DUCKDB.runner.run(con, plan_json, session, **run)


#: DuckDB's runner, at Toy SQL's version, behind a token.
RUNNER = replace(
    DUCKDB.runner,
    run=run_toysql,
    version=lambda: VERSION,
    # The secret `run_toysql` takes, by the name the configuration looks it
    # up by: `toysql-token`, by default the variable `TOYSQL_TOKEN`.
    credentials={"token": "toysql-token"},
)
