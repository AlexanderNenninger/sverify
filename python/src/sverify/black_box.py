"""Black-box functions (#325): DuckDB functions the checker treats as opaque.

Internal: not part of sverify's public API.

The table is `engines/duckdb/Sverify/DuckDB/Boxes.lean`'s, read from the
snapshot of `substrait-check --black-boxes` (`sverify._lean_tables`) for the
lift (`sverify.sql_lift.blackbox`) and the SQL writers
(`sverify.sql.core.black_box`). Each Lean row holds the SQL DuckDB computes the
function with.

A row gives a function's name (DuckDB's, and the Substrait extension
function's, under `URN`), its argument and result types, how it treats NULL,
whether it may raise, and its laws: properties of the result the contract
checker uses, which hold of the model by construction and are checked on
random data against DuckDB.
"""

from __future__ import annotations

import functools
import json
from dataclasses import dataclass
from importlib import resources
from typing import Literal

from sverify._lean_tables import export
from sverify._unsupported import OPEN_COVERAGE, not_yet

#: Where #806 is: the black boxes of a string's casts.
ISSUE_806 = "see #806, https://github.com/AlexanderNenninger/sverify/issues/806"

#: The URN of sverify's black-box functions (`BlackBox.blackBoxUrn`).
URN = "extension:io.sverify:black_box"

Ty = Literal[
    "int", "double", "str", "bool", "date", "timestamp", "atom", "doubles", "ints", "strs", "any"
]
"""`atom` is an integer, string or boolean (`BlackBox.Ty.atom`); `doubles`,
`ints` and `strs` are lists of doubles, integers and strings."""

#: A law of the result: `("non_null",)`, `("at_least", k)` or `("at_most", k)`.
#: Bounds of a double are on its code (`core/Sverify/Core/Float.lean`): `0` is
#: `+0.0`.
Law = tuple[str] | tuple[str, int]


@dataclass(frozen=True)
class BlackBox:
    """A row of the table (`BlackBox.Scalar`, `BlackBox.Aggregate`)."""

    name: str
    kind: Literal["scalar", "aggregate"]
    args: tuple[Ty, ...]
    result: Ty
    sql: str
    """DuckDB's SQL, with `{0}`, `{1}`, … for the arguments (an aggregate's
    one argument is the column of its values)."""
    strict: bool = True
    """NULL in, NULL out (a scalar's)."""
    raises: bool = False
    """May raise, on some non-NULL arguments (a scalar's) or some values (an
    aggregate's)."""
    laws: tuple[Law, ...] = ()
    empty: float | int | str | bool | None = None
    """An aggregate's result without values (NULLs are skipped)."""


def _empty(v: dict) -> float | None:
    """An aggregate's `empty`, a literal as Lean writes it: NULL, or `+0.0`
    (code 0, `entropy`'s)."""
    if "null" in v:
        return None
    assert v == {"fp64": 0}, v
    return 0.0


def _row(r: dict) -> BlackBox:
    return BlackBox(
        r["name"],
        r["kind"],
        tuple(r["args"]),
        r["result"],
        r["sql"],
        strict=r.get("strict", True),
        raises=r["raises"],
        laws=tuple(tuple(law) for law in r["laws"]),
        empty=_empty(r["empty"]) if "empty" in r else None,
    )


#: The table, in `engines/duckdb/Sverify/DuckDB/Boxes.lean`'s order (scalars, then
#: aggregates): each row's anchor is 700 plus its index.
TABLE: tuple[BlackBox, ...] = tuple(_row(r) for r in export("black-boxes"))

SCALARS: dict[str, BlackBox] = {b.name: b for b in TABLE if b.kind == "scalar"}
AGGREGATES: dict[str, BlackBox] = {b.name: b for b in TABLE if b.kind == "aggregate"}
NAMES = frozenset(SCALARS) | frozenset(AGGREGATES)


#: The guards the checker's parser reads beside the model's functions: `AND` and
#: `OR` that run each operand only where the earlier ones leave the result open
#: (`Expr.andG`, `Guard.lean`; `plan_json.logical` writes them).
_LOGICAL = frozenset({"sverify_and", "sverify_or"})


@functools.cache
def standard_names() -> frozenset[str]:
    """The standard functions (ruling 409 R1-4): the model's (`Functions.lean`,
    through the snapshot, and its guards), and Substrait's extensions'
    (`_substrait_extensions.json`), less the black boxes. Each runs on every
    engine unless it is an extra or its engine refuses it; any other name runs
    only where an engine lists it."""
    text = resources.files("sverify").joinpath("_substrait_extensions.json").read_text("utf-8")
    model = {r["name"] for r in export("functions")} | _LOGICAL
    names = model | set(json.loads(text)["functions"])
    return frozenset(names - NAMES)


#: Why Polars and Spark refuse a cast of a string column, `CAST` and `TRY_CAST` (ruling 373,
#: #806): the core has no semantics of parsing, so the cast is DuckDB's black box, and an
#: engine that parses by its own rules (whitespace, signs, separators, special values, date
#: formats) would change values at the edges.
_CAST_RULE = "parses by DuckDB's rules (#806), which {engine} does not share"


def refusal(name: str, engine: str) -> str:
    """Why `engine` refuses the black box `name`: only DuckDB has them yet; the casts of a
    string are refused by design (ruling 373) on every engine but DuckDB."""
    if _is_string_cast(name) and not_yet(engine) == OPEN_COVERAGE:
        return (
            f"a cast of a string column (the black box {name}) "
            + _CAST_RULE.format(engine=engine.capitalize())
            + f"; it runs on DuckDB: run it with engine='duckdb' (ruling 373, {ISSUE_806})"
        )
    return (
        f"the black box {name} is not yet supported on {engine}; "
        f"run it with engine='duckdb' ({not_yet(engine)})"
    )


def _is_string_cast(name: str) -> bool:
    return name.removeprefix("try_").startswith("varchar_")
