"""Toy SQL's runner: DuckDB's, which also requires a token."""

from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from sverify_duckdb import PLUGIN as DUCKDB


def run_toysql(
    con: Any, plan_json: str, session: Any, *, credentials: Mapping[str, Any], **run: Any
) -> Any:
    """Runs a plan on Toy SQL's engine, over the tables of `con`.

    A runner reads its secrets when it connects. Toy SQL's engine is DuckDB in
    this process, so it only reads the token, which raises where none is
    configured, and runs the plan as DuckDB's runner does.
    """
    credentials["token"].value()
    return DUCKDB.runner.run(con, plan_json, session, **run)


#: DuckDB's runner, which also requires a token. It reports DuckDB's version, which the profile's
#: facts were probed at.
RUNNER = replace(
    DUCKDB.runner,
    run=run_toysql,
    # The secret `run_toysql` takes, by the name the configuration looks it
    # up by: `toysql-token`, by default the variable `TOYSQL_TOKEN`.
    credentials={"token": "toysql-token"},
)
