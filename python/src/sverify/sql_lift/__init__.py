"""DuckDB SQL to Substrait plans, through SQLGlot (#231, M1: #239).

A toolkit for engine packages, documented and outside the 1.x promise
(`docs/stability.md`): it may change in any minor release. What a front-end
returns, `Lifted`, is `sverify.profiles.Lifted`, part of the plugin interface.
Users reach the lift through `sv.sql(query, dialect="duckdb", semantics=...)`.

    import ibis
    from sverify_duckdb.sql import lift_duckdb

    plan = lift_duckdb("SELECT region, sum(amount) AS total FROM orders GROUP BY region",
                       {"orders": ibis.schema({"region": "string", "amount": "float64"})},
                       semantics="duckdb")

SQLGlot parses the query (`read="duckdb"`, strict) and resolves and types its
names against the inputs' schemas (`qualify`). The lift then
writes one Substrait plan, reading each input as a named table, in which every
choice DuckDB's SQL leaves implicit is explicit: casts where DuckDB coerces,
the output type of every function, the options Substrait defines for them
(`on_division_by_zero`, …), and the direction and NULL order of every sort
key. SQLGlot is trusted for parsing and name resolution only; the types of
expressions come from the profile, not from SQLGlot's typing.

How the SQL text reads is the dialect's `Surface`, which the dialect's front
end passes to `lift` (DuckDB's is `sverify_duckdb.sql.DUCKDB_SQL`; #866): the
lift reads every dialect fact from it and from its profiles, never a dialect's
name. DuckDB's text reads the
same in both modes (`engines/duckdb/facts/`, F1–F3): `/` divides as doubles,
`//` divides integers, NULLs sort last, an integer literal is an `INTEGER`, or a
`BIGINT` where it does not fit, `1.5` is a `DECIMAL(2, 1)`. The **semantics** (`Profile`) is
what the functions then do where DuckDB and the portable semantics (#185, #209) differ:

* `semantics="duckdb"` (`DUCKDB`): DuckDB's own, wherever the portable semantics gives a
  value (D54, as amended). A double `/` by a zero requires a nonzero divisor, as
  under the default semantics (D76, U-2026-11-29-d76-division-nonzero), where
  DuckDB gives `±inf`; `∞ / ∞` is NaN (`on_division_by_zero: IEEE`). The plan
  means what DuckDB computes, and the checker proves contracts of that. Where
  Lean's generated lift table has an entry (`lift_table`, #268: `+`, `-`, `*`,
  `/`, `%` of doubles, `log`, `sign`, `greatest`/`least`, casts between BIGINT
  and DOUBLE, `avg` of integers), the lift writes that entry, which Lean proves
  means what DuckDB computes, NaN and ±inf included, on the inputs the
  precondition admits (`DuckFn.excepted`); the other rules are written by hand,
  pending generation.
* `semantics="portable"` (`PORTABLE`): sverify's portable profile. A double `/`
  by zero raises (`ERROR`, decided on #185). A cast of a double or decimal
  to an integer is refused, with the spellings that mean the same under both
  semantics (`CAST(round(x) AS BIGINT)`): DuckDB's cast rounds and the
  portable profile's (R9, decided on #209) truncates, and the lift refines the
  dialect (D54). The written SQL is guarded where DuckDB differs.

`docs/portable-semantics.md`, section "What the SQL lift reads", lists what
the lift reads and the refusals that name an exit. Anything else, unknown
functions (`Anonymous`) included, raises `Unsupported` saying what.
"""

import importlib

from sverify.plan_json import SqlUnsupported, literal

# Re-exported: what other modules, tests and tools import from `sverify.sql_lift`.
from sverify.profiles import Lifted  # noqa: F401
from sverify.sql_lift._base import lift  # noqa: F401
from sverify.sql_lift.parse import expand_table_shorthand, parse  # noqa: F401
from sverify.sql_lift.surface import (  # noqa: F401
    DUCKDB,
    IS_PREDICATES,
    OVER,
    PORTABLE,
    Profile,
    Surface,
    full_name,
    parse_schemas,
    reading,
    transform_up,
)
from sverify.sql_lift.toolkit import RULES, E, LiftTable, fn, lift_table, read_once, register  # noqa: F401

# The front-end's toolkit beside the lift itself: what a dialect's
# translations (`Surface.translations`) build with. `E` is a lifted
# expression, `fn` a call, `literal` a constant, `RULES` the rule of each
# SQLGlot node type, `IS_PREDICATES` the `IS` predicates, `read_once` a
# rule's operands read once, `transform_up` a rewrite of each node after its
# children, `ignore_argument` lets an argument its engine ignores pass the guard,
# `input_names` the column names a select's sources declare, and
# `SqlUnsupported` a refusal with its hint.
__all__ = [
    "DUCKDB",
    "IS_PREDICATES",
    "OVER",
    "PORTABLE",
    "RULES",
    "E",
    "Lifted",
    "Profile",
    "SqlUnsupported",
    "Surface",
    "fn",
    "ignore_argument",
    "input_names",
    "lift",
    "literal",
    "parse",
    "parse_schemas",
    "read_once",
    "reading",
    "transform_up",
]

#: The areas, each a module that registers its rules in `RULES`, imported in
#: this order.
AREAS = ("core", "strings", "temporal", "nested", "relations", "casts", "blackbox")

for _area in AREAS:
    importlib.import_module(f"{__name__}.{_area}")

# Re-exported for a dialect's translations (`Surface.translations`): `%` with
# or without the raise at `MIN % -1`, a number as DuckDB types it, and the
# options of exact arithmetic and an elementary function as the generated
# table lifts it.
from sverify.sql_lift.arguments import ignore_argument  # noqa: E402, F401
from sverify.sql_lift.core import _number, generated_elementary, modulus  # noqa: E402, F401
from sverify.sql_lift.relations import input_names  # noqa: E402, F401
from sverify.sql_lift.toolkit import _option, _overflow  # noqa: E402, F401
