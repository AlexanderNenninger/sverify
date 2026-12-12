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

For an engine's runtime (`sverify.profiles.Runtime`), which gets a plan in
this form:

* `read_tables` names the tables a plan reads, and `rename_tables` renames
  them in place.
* `engine_plan` is the plan with the engine's own shims written in, the form
  the engine's translation takes (each route to a SQL writer already passes
  through it).
* `asof_joins` lists the as-of joins of such a plan, for a translation that
  runs each as the engine's own as-of join (a SQL writer does so itself).
"""

from __future__ import annotations

import json
from typing import Any, Literal

from sverify._plan_read import objects
from sverify.engine import engine_plan, read_tables, substrait_json, writer_plan, written_plan
from sverify.incremental import delta_plans
from sverify.sql.core import asof_joins
from sverify.sql.core import to_sql as _to_sql


def to_sql(
    plan: dict | str,
    dialect: Any,
    *,
    deterministic: bool = False,
    finite: bool = True,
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
        deterministic: Promise that windows have no ties on their PARTITION
            BY and ORDER BY columns (`Report.deterministic`). Default: False.
        finite: Write the check that finite doubles do not overflow to
            `±∞`, the reference's precondition (#575). Default: True; False
            for a plan verified with `semantics="duckdb"`.
        rows: `"multiset"` leaves the order of rows open where the reference
            does; `"sequence"` writes the reference's order. Default: what the
            engine's runner writes.

    Returns:
        One SQL query in the dialect, reading the plan's tables by their
        names.

    Raises:
        sverify.errors.UnsupportedError: The plan is outside the model, or
            the dialect cannot express it.
    """
    # Every sort key states its NULL placement before the writer sees it
    # (`stated_plan`, ruling 289 O1), and a dialect that takes the engine plan
    # gets the checker's shims (`writer_plan`, #2902); a stated plan without an
    # aggregate costs no checker call.
    plan = writer_plan(plan if isinstance(plan, str) else json.dumps(plan), dialect)
    return _to_sql(plan, dialect, deterministic=deterministic, finite=finite, rows=rows)


def rename_tables(plan: dict, names: dict[str, str]) -> None:
    """Rename the named tables a plan (parsed, `json.loads`) reads, in place:
    a table named in `names` takes its value, others keep theirs."""
    for o in objects(plan):
        if "namedTable" in o:
            name = ".".join(o["namedTable"]["names"])
            o["namedTable"]["names"] = [names.get(name, name)]


__all__ = [
    "asof_joins",
    "delta_plans",
    "engine_plan",
    "read_tables",
    "rename_tables",
    "substrait_json",
    "to_sql",
    "written_plan",
]
