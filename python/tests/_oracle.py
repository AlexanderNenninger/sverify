"""The rows the engine tests compare, from one written plan over the same
tables (#3384): an engine's against DuckDB's, the oracle (`engine_rows`), or
against the reference's, `Rel.eval` (`reference_rows`).

An engine is a name or, for Spark, the session (the `target` fixture of
`_suite` gives either from a test's `engine` parameter)."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping
from typing import Any, Literal

import pyarrow as pa

from sverify._lean_eval import inline_tables, lean_rows
from sverify.engine import (
    _run_plan,
    canonical,
    connect,
    plan_json,
    put_table,
    run_plan,
    written_plan,
)

Key = Callable[[tuple], Any]


def written(tables: Mapping[str, pa.Table], query: Any) -> tuple[Any, str]:
    """A connection holding `tables`, and the written plan of `query` (SQL or
    Ibis) over them."""
    con = connect()
    for name, table in tables.items():
        put_table(con, name, table)
    return con, written_plan(plan_json(con, query))


def rows_of(table: pa.Table, *, key: Key | None = None, canon: bool = False) -> list[tuple]:
    """`table`'s rows as tuples, sorted by `key` if given. With `canon`, each
    value as the model compares it: one zero (`canonical`) and one NaN, equal
    to itself."""
    if canon:
        table = canonical(table)
    rows = [
        tuple("NaN" if canon and v != v else v for v in r.values())  # noqa: PLR0124 - NaN
        for r in table.to_pylist()
    ]
    return rows if key is None else sorted(rows, key=key)


def engine_rows(
    tables: Mapping[str, pa.Table],
    query: Any,
    engines: Iterable[Any],
    *,
    key: Key | None = None,
    canon: bool = False,
    tie_free: bool = False,
) -> list[list[tuple]]:
    """Each engine's rows of `query`'s written plan over `tables`, in order:
    `engine_rows(tables, q, ("duckdb", target))` is DuckDB's, then the engine's."""
    con, plan = written(tables, query)
    return [
        rows_of(run_plan(con, plan, e, tie_free=tie_free), key=key, canon=canon) for e in engines
    ]


def reference_rows(
    tables: Mapping[str, pa.Table],
    query: Any,
    engine: Any,
    *,
    key: Key = repr,
    rows_mode: Literal["sequence", "multiset"] | None = None,
    tie_free: bool = False,
) -> tuple[list[tuple], list[tuple]]:
    """The reference's rows of `query`'s written plan over `tables` and the
    engine's, each sorted by `key`; `rows_mode` and `tie_free` are `_run_plan`'s
    `rows` and `tie_free` (`run_plan` takes no `rows`)."""
    con, plan = written(tables, query)
    rows = {name: table.to_pylist() for name, table in tables.items()}
    lean = lean_rows(json.dumps(inline_tables(json.loads(plan), rows)))
    got = _run_plan(con, plan, engine, rows=rows_mode, tie_free=tie_free)
    return sorted(lean, key=key), rows_of(got, key=key)
