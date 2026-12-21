"""Toy SQL's runtime: DuckDB's, at Toy SQL's version, behind a token."""

from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

from sverify_duckdb import DuckDBRuntime

#: The engine's version, the one its Lean table states (`ToyEngine.lean`).
VERSION = "0.1.0"


def run_toysql(
    con: Any, plan_json: str, session: Any, *, credentials: Mapping[str, Any], **run: Any
) -> Any:
    """Runs a plan on Toy SQL's engine, over the tables of `con`.

    A runner reads its secrets when it connects. Toy SQL's engine is DuckDB in
    this process, so it only reads the token, which raises where none is
    configured, and runs the plan as DuckDB's runner does.
    """
    credentials["token"].value()
    assert DuckDBRuntime.run is not None
    return DuckDBRuntime.run(con, plan_json, session, **run)


class ToysqlRuntime(DuckDBRuntime):
    """DuckDB's runtime, at Toy SQL's version, behind a token."""

    version = staticmethod(lambda: VERSION)
    run = staticmethod(run_toysql)
    #: The secret `run_toysql` takes, by the name the configuration looks it
    #: up by: `toysql-token`, by default the variable `TOYSQL_TOKEN`.
    credentials = MappingProxyType({"token": "toysql-token"})
