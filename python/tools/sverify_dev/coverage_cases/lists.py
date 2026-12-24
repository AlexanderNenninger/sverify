"""Coverage cases: lists."""

from __future__ import annotations

import ibis

from sverify._engines import SUPPORTED
from sverify_dev.coverage_cases._common import (
    NO_LISTS_SNOWFLAKE,
    Case,
    V,
    case,
    ls,
    t,
)

CASES: list[Case] = [
    case("lists", "unnest column", V, lambda: ls.unnest("xs")),
    case("lists", "unnest keep_empty", V, lambda: ls.unnest("xs", keep_empty=True)),
    case(
        "lists",
        "list literal",
        V,
        lambda: t.select("id", xs=ibis.literal([1, 2], "array<int64>")),
    ),
    case("lists", "list column", V, lambda: ls.filter(ls.k > 0)),
    case("lists", "concat of lists", V, lambda: ls.select("k", x=ls.xs.concat([1], ls.xs))),
    case("lists", "index of a value", V, lambda: ls.select("k", x=ls.xs.index(ls.k))),
    # #804: Ibis writes it as the UNNEST of a list of structs; the producer
    # writes the UNION ALL it means.
    case(
        "lists",
        "pivot_longer",
        V,
        lambda: t.select("id", "amount", "qty").pivot_longer(
            ibis.selectors.cols("amount", "qty"), names_to="k", values_to="v"
        ),
    ),
]

#: `list_concat` and `list_position`, which only the DuckDB writer has.
DUCKDB_LISTS = {
    **{e: r"runs on duckdb only" for e in SUPPORTED if e != "duckdb"},
    **NO_LISTS_SNOWFLAKE,
}

REFUSED: dict[str, dict[str, str]] = {
    "unnest column": NO_LISTS_SNOWFLAKE,
    "unnest keep_empty": NO_LISTS_SNOWFLAKE,
    "list literal": NO_LISTS_SNOWFLAKE,
    "concat of lists": DUCKDB_LISTS,
    "index of a value": DUCKDB_LISTS,
}
