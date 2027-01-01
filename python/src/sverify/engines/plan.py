"""Plans, the low-level layer under `sverify.engines`. Outside the 1.x
promise: these take and give sverify's internal plan, whose form may change
in a minor release (`docs/stability.md`).

    from sverify.engines.plan import substrait_json, to_sql, written_plan

    plan = written_plan(substrait_json(con, "SELECT id FROM orders"))
    print(to_sql(plan, "duckdb"))

* `to_sql` writes any plan in sverify's internal form as SQL.
* `substrait_json` compiles DuckDB's SQL with sverify's lift.
* `written_plan` is a plan as the checker parsed and wrote it back, the
  form `sverify.engines.run` and `to_sql` take.
* `delta_plans` are the weighted delta plans the checker derives for
  incremental maintenance.

For an engine's runner (`sverify.engines.Runner`), which gets a plan in
this form:

* `read_tables` names the tables a plan reads, and `rename_tables` renames
  them in place.
* `widen_tables` casts an Arrow input to the width the plan declares.
* `engine_plan` is the plan with the engine's own shims written in, the form
  the engine's translation takes (each route to a SQL writer already passes
  through it).
* `settings_of` lists the settings the engine's profile holds under
  (`sverify.engines.Setting`), as the checker states them.
* `asof_joins` lists the as-of joins of such a plan, for a translation that
  runs each as the engine's own as-of join (a SQL writer does so itself).

For an engine that reads the plan itself, outside SQL:

* `function_names` maps the plan's function anchors to their names.
* `objects` lists the JSON objects of a plan, at any depth.
* `quantile_fraction` reads a quantile's fraction exactly, for an engine
  that finds its neighbours by integer arithmetic.
* `sum_digits`, `avg_digits` and `mod_digits` are the model's decimal
  types of `SUM`, `AVG` and `%`, as `(precision, scale)`.
* `MIN_MOD_GUARD` and `RANGE_GUARD` are the messages of the guards an engine
  lists (its profile's `functions.guards`), and `DECIMAL_MOD_38` the model's refusal of a
  decimal `%` past 38 digits, which an engine's own refusal repeats.
* `stop_message` is the error of a check at the engine's own limit, where the portable
  semantics has a value: a route lists the same check in the same words.

For any part of an engine's package:

* `per_install` is a cache for a function that reads an installed engine or the checker's
  tables, in place of `functools.cache`.
"""

from __future__ import annotations

import importlib
import json
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Literal

from sverify._decimals import avg_digits, mod_digits, sum_digits
from sverify._plan_read import function_names, objects, quantile_fraction
from sverify._stops import stop_message
from sverify._unsupported import DECIMAL_MOD_38, MIN_MOD_GUARD, RANGE_GUARD

if TYPE_CHECKING:
    from sverify._checker import per_install
    from sverify._engine_settings import settings_of
    from sverify.engine import engine_plan, read_tables, substrait_json, written_plan
    from sverify.incremental import delta_plans
    from sverify.sql.core import asof_joins

# The names that load the engine and the SQL writer, imported on first use
# (PEP 562): an engine that only reads plans (`function_names`, the decimal
# types) does not load them.
_LAZY = {
    "per_install": "sverify._checker",
    "engine_plan": "sverify.engine",
    "settings_of": "sverify._engine_settings",
    "read_tables": "sverify.engine",
    "substrait_json": "sverify.engine",
    "written_plan": "sverify.engine",
    "delta_plans": "sverify.incremental",
    "asof_joins": "sverify.sql.core",
}


def __getattr__(name: str) -> Any:
    if name not in _LAZY:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(_LAZY[name]), name)
    globals()[name] = value
    return value


def to_sql(
    plan: dict | str,
    dialect: Any,
    *,
    deterministic: bool = False,
    finite: bool | Literal["aggregates"] = True,
    rows: Literal["sequence", "multiset"] | None = None,
) -> str:
    """SQL for a plan in sverify's internal form, with the semantics
    `Rel.eval` gives it, every run-time check written.

    The SQL leaves no check out: a plan runs without its checks only inside
    `Report.run`, which checks the preconditions on the same data first
    (ruling 322).

    Args:
        plan: A Substrait JSON plan, as a string or parsed (`json.loads`),
            such as a node's `internal_plan` or `written_plan`'s output.
        dialect: The engine to write SQL for, by name (`"duckdb"`,
            `"snowflake"`, `"spark"`), or its `Dialect`.
        deterministic: Promise that no two rows tie on any sort's keys or any
            window's PARTITION BY and ORDER BY columns (`Report.deterministic`).
            Default: False.
        finite: Write the check that finite doubles do not overflow to
            `±∞`, the portable profile's precondition (#575). Default: True.
            `"aggregates"` for a plan verified with `semantics="duckdb"`: an
            operation's `±∞` is DuckDB's value there, and an aggregate's sum,
            which can overflow where the exact sum does not, keeps the check,
            as a run of such a plan does. False writes no check.
        rows: `"multiset"` leaves the order of rows open where the portable semantics
            does; `"sequence"` writes the portable profile's order. Default: what the
            engine's runner writes.

    Returns:
        One SQL query in the dialect, reading the plan's tables by their
        names.

    Raises:
        sverify.errors.UnsupportedError: The plan is outside the model, or
            the dialect cannot express it.
    """
    # Every sort key states its NULL placement before the writer sees it
    # (`stated_plan`, ruling 289 O1), a dialect that takes the engine plan gets
    # the checker's shims (#2902), and the dialect's refusals hold
    # (`writer_plan`); a stated plan without an aggregate costs no checker call.
    from sverify.engine import write_sql

    return write_sql(
        plan if isinstance(plan, str) else json.dumps(plan),
        dialect,
        deterministic=deterministic,
        finite=finite,
        rows=rows,
    )


def widen_tables(plan: dict | str, tables: Mapping[str, Any]) -> dict[str, Any]:
    """`tables` with each Arrow table read at the width the plan declares: a
    float32, integer or decimal column narrower than its declared type is cast to
    that type, also as the elements of a list or the fields of a struct, so no
    engine does the plan's arithmetic in the narrower type. Other inputs are
    returned as they are."""
    import pyarrow as pa

    from sverify._run_schema import declared_columns, widened

    declared = declared_columns(json.loads(plan) if isinstance(plan, str) else plan)
    return {
        name: widened(t, declared[name][0]) if isinstance(t, pa.Table) and declared.get(name) else t
        for name, t in tables.items()
    }


def rename_tables(plan: dict, names: dict[str, str]) -> None:
    """Rename the named tables a plan (parsed, `json.loads`) reads, in place:
    a table named in `names` takes its value, others keep theirs."""
    for o in objects(plan):
        if "namedTable" in o:
            name = ".".join(o["namedTable"]["names"])
            o["namedTable"]["names"] = [names.get(name, name)]


__all__ = [
    "DECIMAL_MOD_38",
    "MIN_MOD_GUARD",
    "RANGE_GUARD",
    "asof_joins",
    "avg_digits",
    "mod_digits",
    "sum_digits",
    "delta_plans",
    "engine_plan",
    "function_names",
    "objects",
    "per_install",
    "quantile_fraction",
    "read_tables",
    "rename_tables",
    "settings_of",
    "stop_message",
    "substrait_json",
    "widen_tables",
    "to_sql",
    "written_plan",
]
