"""DuckDB SQL to Substrait plans, through SQLGlot (#231, M1: #239).

Internal: not part of sverify's public API (`docs/stability.md`); it may
change in any release. Users
reach it through `sv.sql(query, dialect="duckdb", semantics=...)`.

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
`//` divides integers, NULLs sort last, an integer literal has the narrowest
type that holds it, `1.5` is a `DECIMAL(2, 1)`. The **semantics** (`Profile`) is
what the functions then do where DuckDB and the reference (#185, #209) differ:

* `semantics="duckdb"` (`DUCKDB`): DuckDB's own, wherever the reference gives a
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
* `semantics="portable"` (`PORTABLE`): sverify's reference profile. A double `/`
  by zero raises (`ERROR`, decided on #185). A cast of a double or decimal
  to an integer is refused, with the spellings that mean the same under both
  semantics (`CAST(round(x) AS BIGINT)`): DuckDB's cast rounds and the
  reference's (R9, decided on #209) truncates, and the lift refines the
  dialect (D54). The written SQL is guarded where DuckDB differs.

The subset (#239): SELECT, WHERE, arithmetic, comparisons, AND/OR/NOT,
IS NULL, IS [NOT] DISTINCT FROM, BETWEEN, IN lists, CASE, CAST, COALESCE,
NULLIF; numbers (`power`, `abs`, `round`, `floor`, `ceil`, `sign`, `isnan`,
`greatest`, `least`, square roots, logarithms, `exp` and trigonometry); dates and timestamps
(`date_trunc`, date parts: `EXTRACT`, `date_part`, `year()`, …, a date or
timestamp plus or minus a constant interval, `DATE - DATE`, `datediff`);
strings (`length`, `substring`, `trim`, `strpos`, `contains`, `starts_with`,
LIKE and ILIKE, `||`, `concat`, `replace`, `repeat`, `left`, `upper`,
`lower`); inner, left, right, full, semi, anti and cross joins; subqueries
in FROM, uncorrelated scalar, IN and EXISTS subqueries, correlated [NOT] EXISTS
and [NOT] IN as conjuncts of WHERE (a semi or anti join, #345), correlated scalar
subqueries of an aggregate per key (a left join with it grouped, #3119), and non-recursive
CTEs; GROUP BY with `count`, `sum`, `avg`, `min` and
`max`, DISTINCT and FILTER (WHERE …) in them, HAVING; window functions
(ranking, `lag`/`lead`, first/last/nth value, aggregates; ROWS and RANGE
frames); DISTINCT, ORDER BY, LIMIT and OFFSET; and the black boxes of
`sverify.black_box` (#325: `base64(encode(s))`, `entropy`), in `blackbox.py`. Anything else, unknown
functions (`Anonymous`) included, raises `Unsupported` saying what.
"""

import importlib

from sverify.plan_json import SqlUnsupported, literal

# Re-exported: what other modules, tests and tools import from `sverify.sql_lift`.
from sverify.sql_lift._base import (  # noqa: F401
    DUCKDB,
    IS_PREDICATES,
    PORTABLE,
    RULES,
    E,
    Lifted,
    LiftTable,
    Profile,
    Surface,
    expand_table_shorthand,
    fn,
    full_name,
    lift,
    lift_table,
    parse,
    read_once,
    reading,
    register,
)

# The front-end's toolkit beside the lift itself: what a dialect's
# translations (`Surface.translations`) build with. `E` is a lifted
# expression, `fn` a call, `literal` a constant, `RULES` the rule of each
# SQLGlot node type, `IS_PREDICATES` the `IS` predicates, `read_once` a
# rule's operands read once, and `SqlUnsupported` a refusal with its hint.
__all__ = [
    "DUCKDB",
    "IS_PREDICATES",
    "PORTABLE",
    "RULES",
    "E",
    "Lifted",
    "Profile",
    "SqlUnsupported",
    "Surface",
    "fn",
    "lift",
    "literal",
    "parse",
    "read_once",
    "reading",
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
from sverify.sql_lift._base import _option, _overflow  # noqa: E402, F401
from sverify.sql_lift.core import _number, generated_elementary, modulus  # noqa: E402, F401
