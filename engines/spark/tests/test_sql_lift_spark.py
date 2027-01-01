"""Spark's SQL through sverify's lift (#866, `sverify_spark.sql`), ruling 288
and its amendment: each construct the lift reads rests on a Spark fact (H1),
its values are Lean's `Profile.spark` (H4), its doubles are read through
Spark's generated lift (H5), names resolve by their case (C2), reading
imports no pyspark (E1), and each construct's lift gives what Spark 4.3
computes under `SPARK_CONF` (H2: the queries run on a local Spark session,
compared with `Rel.eval`)."""

from __future__ import annotations

import datetime
import itertools
import json
import math
import re
import struct
import subprocess
import sys
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

import ibis
import ibis.expr.datatypes as dt
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import sqlglot as sg
import sqlglot.expressions as sge

import sverify as sv
from _repo import needs_repo
from _sql_lift import NAME_QUERIES, ODD_NAMES, assert_names_are_only_names
from sverify._lean_eval import lean_values, with_tables
from sverify.engines.plan import settings_of
from sverify.plan_json import Unsupported
from sverify.routes import _options_json
from sverify.sql_lift import lift_table
from sverify.testing import LeanRaised, canonical
from sverify_spark import ASSUMES
from sverify_spark import sql as spark_sql_module
from sverify_spark.engine import put_tables
from sverify_spark.sql import RULES, lift_spark, spark_profile, spark_sql

#: NaN with its sign bit set, which Spark groups, deduplicates and joins with NaN.
_NEG_NAN = struct.unpack(">d", bytes.fromhex("fff8000000000000"))[0]

TABLES = {
    "t": pa.table(
        {
            "a": pa.array([1, 2, None, -7, 2**62], pa.int64()),
            "c": pa.array([3, None, 3, 4, -2], pa.int32()),
            "b": pa.array(["x", "y", None, "x", ""], pa.string()),
            "p": pa.array([True, False, None, True, False], pa.bool_()),
            "d": pa.array([1.5, -0.0, math.nan, math.inf, None], pa.float64()),
            "e": pa.array([0.5, -math.inf, 2.0, math.inf, 4.0], pa.float64()),
            "f": pa.array([1.9, -1.9, -0.0, 2.0**62, None], pa.float64()),
        }
    ),
    "u": pa.table({"k": pa.array([1, 2, 2, None], pa.int64()), "v": ["one", "two", "deux", "n"]}),
    # Both zeros, NaN with either sign, an infinity and NULL, for comparisons and keys
    # (spark-nan-equality, spark-nan-order, spark-zero-order).
    "z": pa.table(
        {
            "k": pa.array([1, 2, 3, 4, 5, 6], pa.int64()),
            "x": pa.array([0.0, -0.0, math.nan, _NEG_NAN, 1.0, None], pa.float64()),
            "y": pa.array([-0.0, 0.0, math.nan, 2.0, math.inf, None], pa.float64()),
        }
    ),
}
SCHEMAS = {n: ibis.Schema.from_pyarrow(t.schema) for n, t in TABLES.items()}
ROWS = {n: [tuple(r.values()) for r in t.to_pylist()] for n, t in TABLES.items()}

#: A query of each construct that compares doubles (#3257), by its node class, over
#: `z`'s zeros of either sign, NaN of either sign, an infinity and NULL. Each is the
#: reference's comparison: NaN equals NaN and is the largest, `-0.0` equals `0.0`.
DOUBLE_QUERIES = {
    # Derived tables, and the operands of a set operation (spark-derived-table).
    "Subquery": "SELECT s.a, s.m FROM (SELECT a, max(c) AS m FROM t GROUP BY a) s WHERE m > 2",
    "Subquery column list": "SELECT x, y FROM (SELECT a, c FROM t) AS s(x, y)",
    "Subquery star list": "WITH w(m, n) AS (SELECT * FROM u) SELECT x, y"
    " FROM (SELECT * FROM (SELECT * FROM w) q) s(x, y)",
    "Subquery top": "SELECT sum(c) AS n FROM (SELECT c FROM t ORDER BY a DESC LIMIT 3)",
    "Subquery join": "SELECT s.a, r.v FROM (SELECT a FROM t WHERE p) s"
    " LEFT JOIN (SELECT k, v FROM u) r ON s.a = r.k",
    "Subquery with": "WITH q AS (SELECT 1 AS n) SELECT n FROM (WITH q AS (SELECT 2 AS n)"
    " SELECT n FROM q) s",
    "Subquery operand": "(SELECT a FROM t ORDER BY a DESC LIMIT 1) UNION ALL (SELECT k FROM u)",
    "Subquery CTE": "WITH q AS ((SELECT a FROM t)) SELECT a FROM q",
    "Subquery joined": "SELECT s.v FROM ((SELECT a FROM t) y JOIN u ON y.a = u.k) s",
    "Exists": "SELECT a FROM t WHERE EXISTS (SELECT 1 FROM u WHERE u.k = t.a)",
    "Subquery scalar": "SELECT a, (SELECT max(k) FROM u) AS m FROM t",
    "Subquery in": "SELECT a FROM t WHERE a NOT IN (SELECT k FROM u WHERE k > 1) OR p",
    "Subquery rank": "SELECT b, c FROM (SELECT b, c, row_number() OVER (PARTITION BY b"
    " ORDER BY a DESC) AS r FROM t) s WHERE r = 1",
    "EQ": "SELECT k, x = y AS r, x = x AS s FROM z",
    "NEQ": "SELECT k, x <> y AS r FROM z",
    "NullSafeEQ": "SELECT k, x <=> y AS r FROM z",
    "NullSafeNEQ": "SELECT k, NOT (x <=> y) AS r FROM z",
    "LT": "SELECT k, x < y AS r, y < x AS s FROM z",
    "LTE": "SELECT k, x <= y AS r FROM z",
    "GT": "SELECT k, x > y AS r FROM z",
    "GTE": "SELECT k, x >= y AS r FROM z",
    "Min": "SELECT min(x) AS r, min(y) AS s FROM z",
    "Max": "SELECT max(x) AS r, max(y) AS s FROM z",
    "Count": "SELECT count(DISTINCT x) AS n, count(DISTINCT y) AS m FROM z",
    "Group": "SELECT x, count(*) AS n FROM z GROUP BY x",
    "Distinct": "SELECT DISTINCT x FROM z",
    "Union": "SELECT x FROM z UNION SELECT y FROM z",
    "Intersect": "SELECT x FROM z INTERSECT SELECT y FROM z",
    "Except": "SELECT y FROM z EXCEPT SELECT x FROM z",
    "Join": "SELECT a.k, b.k AS j FROM z AS a JOIN z AS b ON a.x = b.y",
    "Order": "SELECT d FROM t ORDER BY d",
}

#: A query of each construct in `RULES` (its node class in the key), as Spark
#: runs it and as the lift reads it.
QUERIES = {
    "Where": "SELECT a FROM t WHERE p",
    "Having": "SELECT b, count(*) AS n FROM t GROUP BY b HAVING count(*) > 1",
    "Group": "SELECT b, max(a) AS m FROM t GROUP BY b",
    "Join": "SELECT t.a, u.v FROM t JOIN u ON t.a = u.k",
    "Join left": "SELECT t.a, u.v FROM t LEFT JOIN u ON t.a = u.k",
    # Spark's CROSS JOIN with ON is the inner join (#4331).
    "Join cross on": "SELECT t.a, u.v FROM t CROSS JOIN u ON t.a = u.k",
    "Order": "SELECT a, b FROM t ORDER BY a",
    "Ordered": "SELECT a, c FROM t ORDER BY c DESC, a",
    # An integer literal's column is named by its digits (order-by-alias.sql.out).
    "Order literal name": "SELECT 2, a FROM t ORDER BY `2`, a DESC",
    "Limit": "SELECT a FROM t ORDER BY a DESC LIMIT 2",
    "Distinct": "SELECT DISTINCT b FROM t",
    "Union": "SELECT a FROM t UNION ALL SELECT k FROM u",
    "Intersect": "SELECT a FROM t INTERSECT SELECT k FROM u",
    "Except": "SELECT a FROM t EXCEPT SELECT k FROM u",
    "Literal": "SELECT 1 AS i, 'z' AS s, 2147483648 AS big FROM t",
    "Null": "SELECT NULL AS n, a FROM t",
    "Boolean": "SELECT TRUE AS y, NOT p AS q FROM t",
    "And": "SELECT p AND a > 1 AS r FROM t",
    "Or": "SELECT p OR a > 1 AS r FROM t",
    "Not": "SELECT NOT p AS r FROM t",
    "In": "SELECT a IN (1, 2, NULL) AS r, b IN ('x') AS s FROM t",
    "Between": "SELECT a BETWEEN 1 AND c AS r, NOT a BETWEEN 2 AND 1 AS s, d BETWEEN e AND d AS u,"
    " c BETWEEN NULL AND 1 AS v, c BETWEEN 9 AND NULL AS w FROM t",
    "Is": "SELECT a IS NULL AS r, b IS NOT NULL AS s, (a = c) IS NULL AS u FROM t",
    "EQ": "SELECT a = c AS r, b = 'x' AS s FROM t",
    "NEQ": "SELECT a <> c AS r FROM t",
    "NullSafeEQ": "SELECT a <=> c AS r FROM t",
    "NullSafeNEQ": "SELECT NOT (a <=> c) AS r FROM t",
    "LT": "SELECT a < c AS r FROM t",
    "LTE": "SELECT a <= c AS r FROM t",
    "GT": "SELECT c > 3 AS r FROM t",
    "GTE": "SELECT a >= c AS r FROM t",
    "Case": "SELECT CASE WHEN a > 1 THEN 'big' WHEN a IS NULL THEN 'none' ELSE b END AS r FROM t",
    # Always NULL, it is VOID and takes the type it is used at (#5262).
    "Case of NULLs": "SELECT CASE WHEN a > 1 THEN NULL END AS n,"
    " coalesce(CASE WHEN a > 1 THEN NULL END, b) AS r,"
    " coalesce(CASE WHEN a > 1 THEN NULL END, 7) + 1 AS s,"
    " coalesce(coalesce(NULL, NULL), c) AS u FROM t",
    "If": "SELECT if(p, a, c) AS r FROM t",
    "Coalesce": "SELECT coalesce(a, c, 0) AS r FROM t",
    # `END` ends an operand: the `+` is binary (#4351, L61).
    "Case plus": "SELECT CASE WHEN a > 1 THEN 1 ELSE 2 END + 1 AS r FROM t",
    # A DECIMAL(38, 38) each, by their unscaled digits, not two doubles (#4351, L20).
    "Literal of 38 digits": "SELECT 0.12345678901234567890123456789012345678"
    " = 0.12345678901234567890123456789012345679 AS r FROM t",
    "Add": "SELECT a + c AS r, c + 1 AS s FROM t WHERE a < 1000",
    "Sub": "SELECT a - c AS r FROM t WHERE a < 1000",
    "Mul": "SELECT c * c AS r FROM t",
    "Neg": "SELECT -a AS r FROM t",
    "Mod": "SELECT a % 3 AS r, -7 % c AS s FROM t WHERE c <> 0",
    "Abs": "SELECT abs(c) AS r FROM t",
    "DPipe": "SELECT b || '!' AS r FROM t",
    "Count": "SELECT count(*) AS n, count(b) AS m, count(DISTINCT c) AS d FROM t",
    "Min": "SELECT min(a) AS r FROM t",
    "Max": "SELECT max(c) AS r FROM t",
    **{f"{k} double": q for k, q in DOUBLE_QUERIES.items()},
    # Windows (ruling 481 S1): ties only where the function is the same on them.
    "Window": "SELECT a, count(*) OVER (PARTITION BY b) AS n, min(c) OVER (PARTITION BY b) AS m,"
    " max(a) OVER () AS x, count(c) OVER (ORDER BY a) AS r FROM t",
    "Window named": "SELECT a, cume_dist() OVER w AS r, max(c) OVER w AS m FROM t"
    " WINDOW w AS (ORDER BY c)",
    # Literal bounds, empty frames among them (spark-window-values: NULL, and 0 for count).
    "WindowSpec": "SELECT a,"
    " count(c) OVER (ORDER BY a ROWS BETWEEN 1 PRECEDING AND 1 FOLLOWING) AS n,"
    " min(c) OVER (ORDER BY a ROWS BETWEEN CURRENT ROW AND 1 PRECEDING) AS e,"
    " count(*) OVER (ORDER BY a ROWS BETWEEN 3 FOLLOWING AND 5 FOLLOWING) AS z,"
    " max(c) OVER (ORDER BY c RANGE BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS m FROM t",
    "WindowSpec range": "SELECT a,"
    " count(*) OVER (ORDER BY c RANGE BETWEEN 1 PRECEDING AND 2 FOLLOWING) AS n,"
    " max(c) OVER (PARTITION BY p ORDER BY c DESC RANGE BETWEEN 3 PRECEDING AND CURRENT ROW) AS m"
    " FROM t",
    "RowNumber": "SELECT a, row_number() OVER (ORDER BY a) AS r FROM t",
    "Rank": "SELECT a, rank() OVER (ORDER BY c) AS r FROM t",
    "DenseRank": "SELECT a, dense_rank() OVER (ORDER BY c) AS r FROM t",
    "Ntile": "SELECT a, ntile(2) OVER (ORDER BY a) AS r FROM t",
    "PercentRank": "SELECT a, percent_rank() OVER (ORDER BY c) AS r FROM t",
    "CumeDist": "SELECT a, cume_dist() OVER (ORDER BY c) AS r FROM t",
    "Lag": "SELECT a, lag(c) OVER (ORDER BY a) AS r, lag(c, 2, 0) OVER (ORDER BY a) AS s FROM t",
    "Lead": "SELECT a, lead(a, 1, -1) OVER (ORDER BY a) AS r,"
    " lead(c, 0) OVER (ORDER BY a) AS s FROM t",
    "NthValue": "SELECT a, nth_value(c, 2) OVER (ORDER BY a ROWS BETWEEN UNBOUNDED PRECEDING"
    " AND UNBOUNDED FOLLOWING) AS r, nth_value(c, 9) OVER (ORDER BY a) AS s FROM t",
    "FirstValue": "SELECT a, first_value(c) OVER (PARTITION BY b ORDER BY a) AS r FROM t",
    "LastValue": "SELECT a, last_value(c) OVER (ORDER BY a) AS r FROM t",
    "IgnoreNulls": "SELECT a, first_value(c) IGNORE NULLS OVER (ORDER BY a) AS r,"
    " last_value(c, true) OVER (ORDER BY a) AS s FROM t",
}

#: A query of each construct Spark reads through its generated lift (H5), by
#: its node class, with NaN, the infinities and `-0.0` among the doubles. Under
#: `"portable"` the reference's table of Spark's SQL reads them (#3120).
GENERATED = {
    "Add": "SELECT a, d + e AS r, c + d AS s FROM t",
    "Sub": "SELECT a, d - e AS r FROM t",
    "Mul": "SELECT a, d * e AS r, d * 2 AS s FROM t",
    "Div": "SELECT a, d / e AS r, a / c AS s FROM t WHERE c <> 0",
    "Mod": "SELECT a, d % e AS r FROM t",
    "Literal": "SELECT a, 1e0 AS r, d, d * 1e0 AS s FROM t",
    "Cast": "SELECT a, CAST(f AS BIGINT) AS r FROM t",
    "Sum": "SELECT 0 AS a, sum(d) AS r, sum(e) AS s, sum(f) AS u FROM t",
    "Avg": "SELECT 0 AS a, avg(d) AS r, avg(f) AS s, avg(a) AS u, avg(c) AS w FROM t",
    "Sum grouped": "SELECT b AS a, sum(e) AS r, avg(e) AS s, avg(c) AS u FROM t GROUP BY b",
    "Cast bigint": "SELECT a, CAST(a AS DOUBLE) AS r FROM t",
    # The elementary functions (#3259, spark-math-domain): `d` and `f` hold NaN, both
    # infinities, `-0.0`, NULL and values outside the domains (1.5, -1.9 and 1.9).
    **{
        name: f"SELECT a, {sql.format('d')} AS r, {sql.format('f')} AS s FROM t"
        for name, sql in {
            "Sqrt": "sqrt({})",
            "Exp": "exp({})",
            "Ln": "ln({})",
            "Ln log": "log({})",
            "Log": "log10({})",
            "Log two": "log2({})",
            "Sin": "sin({})",
            "Cos": "cos({})",
            "Tan": "tan({})",
            "Asin": "asin({})",
            "Acos": "acos({})",
            "Atan": "atan({})",
        }.items()
    },
    # `Math.signum` (#3259, spark-sign): ±1.0, and NaN and either zero as given.
    "Sign": "SELECT a, sign(d) AS r, signum(f) AS s, sign(e) AS u FROM t",
}

#: A query of each construct with double arms or a double operand (#3258), by its
#: node class, over `t`'s NaN, infinity, `-0.0` and NULL. Each `untaken` query has
#: an arm that raises (`d / 0e0`, ANSI) on no row that reaches it
#: (spark-exec-evaluation-order).
ARMS = {
    "Neg": "SELECT a, -d AS r, -f AS s, -(-d) AS u FROM t",
    "Case": "SELECT a, CASE WHEN p THEN d ELSE e END AS r, CASE WHEN a > 1 THEN -d END AS s FROM t",
    # A nested COALESCE is lazy too: `e` is never NULL (#4351, L60).
    "Coalesce nested": "SELECT a, coalesce(coalesce(e, d / 0e0), 0e0) AS r FROM t",
    "Case widened": "SELECT a, CASE WHEN p THEN c ELSE d END AS r FROM t",
    "Case untaken": "SELECT a, CASE WHEN a < -100 THEN d / 0e0 ELSE -d END AS r FROM t",
    "If": "SELECT a, if(p, d, -e) AS r, if(p, c, f) AS s FROM t",
    "If untaken": "SELECT a, if(a < -100, d / 0e0, d) AS r FROM t",
    "Coalesce": "SELECT a, coalesce(d, e) AS r, coalesce(d, c) AS s, coalesce(f, -d) AS u FROM t",
    "Coalesce untaken": "SELECT a, coalesce(e, d / 0e0) AS r FROM t",
}
#: `power` lifts under `"portable"` only (ruling 389): its domain behaviour under
#: Spark's own semantics has no fact yet.
PORTABLE_ONLY = {"Pow": "SELECT a, power(d, e) AS r, pow(f, d) AS s FROM t"}
_PORTABLE = {**GENERATED, **PORTABLE_ONLY}

#: Queries Spark raises on, with ANSI mode: the reference raises too.
RAISES = {
    "overflow": "SELECT a * a AS r FROM t",
    "zero divisor": "SELECT a % 0 AS r FROM t",
    "double zero divisor": "SELECT d / 0e0 AS r FROM t",
    "integer zero divisor": "SELECT a / 0 AS r FROM t",
}


#: Decimals: Weaverstack's `Sales.OrderSummary` sums a `DECIMAL(18,2)` and casts the sum
#: back (#2977). `m.x` holds the type's largest values, so a group's sum leaves it.
_BIG = Decimal("9999999999999999.99")
DECIMAL_TABLES = {
    "m": pa.table(
        {
            "k": ["a", "a", "b", "b", "c", "c"],
            "x": pa.array(
                [Decimal("1.25"), Decimal("-0.50"), _BIG, Decimal("-0.99"), None, None],
                pa.decimal128(18, 2),
            ),
            "y": pa.array(
                [Decimal("12.34"), None, -_BIG, _BIG, Decimal("0.00"), Decimal("-0.01")],
                pa.decimal128(28, 2),
            ),
            "i": pa.array([1, -2, 2**62, None, 0, 7], pa.int64()),
        }
    ),
    "w": pa.table(
        {
            "k": ["a", "a"],
            "x": pa.array([_BIG, Decimal("0.01")], pa.decimal128(18, 2)),
            "y": pa.array([Decimal("1.00"), _BIG + Decimal("0.01")], pa.decimal128(28, 2)),
        }
    ),
}
DECIMAL_SCHEMAS = {n: ibis.Schema.from_pyarrow(t.schema) for n, t in DECIMAL_TABLES.items()}

#: Queries of `sum` of a decimal (spark-sum-decimal) and of a `CAST` to a decimal that
#: keeps or widens the scale (spark-cast-decimal).
DECIMAL_QUERIES = {
    "Sum": "SELECT k, sum(x) AS s, CAST(sum(x) AS DECIMAL(18,2)) AS c, sum(y) AS t "
    "FROM m GROUP BY k",
    "Sum of all": "SELECT 'all' AS k, sum(x) AS s, sum(y) AS t FROM m",
    "Avg": "SELECT k, avg(x) AS a, avg(y) AS b FROM m GROUP BY k",
    "Cast": "SELECT k, CAST(x AS DECIMAL(20,4)) AS w, CAST(y AS DECIMAL(18,2)) AS n, "
    "CAST(x AS DECIMAL(38,10)) AS v, CAST(i AS DECIMAL(38,2)) AS j, i FROM m",
}

#: Queries over decimals Spark raises on, with ANSI mode: the reference raises too.
DECIMAL_RAISES = {
    "sum cast back": "SELECT k, CAST(sum(x) AS DECIMAL(18,2)) AS c FROM w GROUP BY k",
    "narrower precision": "SELECT CAST(y AS DECIMAL(18,2)) AS n FROM w",
    "integer": "SELECT CAST(i AS DECIMAL(18,2)) AS n FROM m",
    # A bare DECIMAL is Spark's DECIMAL(10, 0) (#4333).
    "bare": "SELECT CAST(i AS DECIMAL) AS n FROM m",
}


def test_a_decimal_sum_has_spark_s_type() -> None:
    """Spark's `sum` of a `DECIMAL(p, s)` is a `DECIMAL(min(38, p + 10), s)`
    (spark-decimal-arith, spark-sum-decimal), the reference's
    `Measure.sumDigits`, for every `p`: a partial sum past 38 digits, which
    raises in Spark by the order of the rows, is a partial sum the plan states
    (ruling 400 R5)."""
    for p, want in ((3, 13), (18, 28), (28, 38), (29, 38), (38, 38)):
        schemas = {"m": ibis.schema({"x": f"decimal({p}, 2)"})}
        got = lift_spark("SELECT sum(x) AS s FROM m", schemas).schema["s"]
        assert isinstance(got, dt.Decimal)
        assert (got.precision, got.scale) == (want, 2)


FACTS = Path(__file__).resolve().parents[1] / "facts"


@needs_repo
def test_every_construct_rests_on_a_spark_fact() -> None:
    """H1: the table names a fact of Spark's for each construct it reads."""
    for construct, fact in RULES.items():
        assert (FACTS / f"{fact}.json").is_file(), (construct, fact)


def test_every_construct_has_its_query() -> None:
    """H2 checks each construct the lift reads."""
    assert set(RULES) <= {k.split()[0] for k in {**QUERIES, **GENERATED, **PORTABLE_ONLY}}


def test_the_profile_is_lean_profile_spark() -> None:
    """H4: each value the lift reads is `Profile.spark`'s one choice
    (`substrait-check --options`), and the fields whose choice is not one
    value are read by no construct of `RULES`."""
    data = _options_json()
    rows = {(r["group"], r["option"]): r["choice"] for r in data["choices"]["spark"]}

    def one(group: str | None, option: str) -> str:
        choice = rows.get((group, option)) or rows[(None, option)]
        assert len(choice["behaviours"]) == 1, (group, option, choice)
        return choice["behaviours"][0]

    spark = spark_profile()
    assert spark.overflow == one(None, "overflow") == "ERROR"
    assert spark.on_division_by_zero == one(None, "on_division_by_zero") == "ERROR"
    assert spark.min_mod_neg_one == one(None, "min_mod_neg_one") == "ZERO"
    assert spark.float_division_by_zero == one("fp.div", "on_division_by_zero") == "ERROR"
    # `domain_error`, `log_zero` and `corr_degenerate` are open in `Profile.spark`: the
    # elementary functions are read through the generated table, never through them.
    assert "Corr" not in RULES
    assert ASSUMES.startswith(f"Spark {data['versions']['spark']} SQL")


def test_the_report_names_every_setting_the_reading_assumes() -> None:
    """C1: the front end's label names the version, and each setting the checker
    states with the value the profile holds under."""
    settings = settings_of("spark")
    values = [s.expected[0] for s in settings]
    named = [str(v).lower() if isinstance(v, bool) else v for v in values]
    pairs = [x.partition("=") for x in ASSUMES.partition(" SQL under ")[2].split(", ")]
    listed = {name: value for name, _, value in pairs}
    # The label spells a value as Spark does, the checker in lower case.
    assert {k: v.lower() for k, v in listed.items()} == {
        s.name: v for s, v in zip(settings, named, strict=True)
    }


@pytest.mark.parametrize("query", list(DOUBLE_QUERIES.values()), ids=list(DOUBLE_QUERIES))
@pytest.mark.parametrize("semantics", ["spark", "portable"])
def test_doubles_are_read_in_comparisons_and_keys(query: str, semantics: str) -> None:
    """#3257: the comparisons, `min`, `max`, `count(DISTINCT)` and the keys of doubles
    lift under both semantics, where Spark computes the reference's value."""
    assert lift_spark(query, SCHEMAS, semantics).plan


@pytest.mark.parametrize("query", list(ARMS.values()), ids=list(ARMS))
@pytest.mark.parametrize("semantics", ["spark", "portable"])
def test_doubles_are_read_in_arms_and_negation(query: str, semantics: str) -> None:
    """#3258: `CASE`, `IF`, `COALESCE` with double arms and `-x` of a double lift
    under both semantics."""
    assert lift_spark(query, SCHEMAS, semantics).plan


@pytest.mark.parametrize("query", list(_PORTABLE.values()), ids=list(_PORTABLE))
def test_portable_reads_the_generated_constructs(query: str) -> None:
    """#3120: the reference has a generated table of Spark's SQL too, so
    `"portable"` reads what `"spark"` reads through Spark's."""
    assert spark_sql().generated == {"spark": "spark", "portable": "spark-portable"}
    assert lift_spark(query, SCHEMAS, "portable").plan


def test_portable_has_a_guarded_power() -> None:
    """Ruling 389: the reference's table lifts `power` guarded on `pow_one_inf`'s class
    (`SparkFn.meaningIn`), not refused. Under Spark's own semantics it is refused: no
    fact pins its domain behaviour yet (the amendment to ruling 389)."""
    assert "template" in lift_table().scalars["spark-portable"]["power(DOUBLE, DOUBLE)"]
    entry = lift_table().scalars["spark"].get("power(DOUBLE, DOUBLE)")
    assert entry is None or "refused" in entry
    with pytest.raises(Unsupported, match="power"):
        lift_spark(PORTABLE_ONLY["Pow"], SCHEMAS)
    assert lift_spark(PORTABLE_ONLY["Pow"], SCHEMAS, "portable").plan


def _verified_issues(query: str) -> list[str]:
    """The kinds of issue `sv.verify` reports for Spark's `query` over a double column `x`,
    under `"portable"`, without inferred preconditions."""
    import sverify as sv

    f = ibis.table({"x": "float64", "y": "float64"}, name="f")
    body = sv.sql(query, dialect="spark", tables={"f": f}, semantics="portable")
    return [i.kind for i in sv.verify(body, on_inferred="off").issues]


def test_power_may_create_a_nan_under_portable() -> None:
    """Ruling 389, P4: `power(1, inf)` is NaN in Spark and a domain error in the
    reference (`nan_creation`), so a plan over doubles that may be infinite is not proved;
    `power(x, 2)` needs no precondition."""
    assert "domain error" in _verified_issues("SELECT power(x, y) AS r FROM f")
    assert "domain error" not in _verified_issues("SELECT power(x, 2e0) AS r FROM f")


def test_power_of_one_is_nan_for_nan_and_raises_for_infinity() -> None:
    """Ruling 389, P4: `power(1, NaN)` is NaN (Spark's own); `power(1, inf)` raises in the
    reference, where Spark gives NaN (`powOneInf`)."""
    nan = {"t": pa.table({"x": pa.array([math.nan], pa.float64())})}
    query = "SELECT power(1e0, x) AS r FROM t"
    got = _lean_rows_in(query, nan, "portable")
    assert len(got) == 1 and math.isnan(got[0][0])
    inf = {"t": pa.table({"x": pa.array([math.inf], pa.float64())})}
    with pytest.raises(LeanRaised):
        _lean_rows_in(query, inf, "portable")


@pytest.mark.parametrize(
    "query",
    [
        "SELECT A FROM t",
        "SELECT a FROM T",
        "SELECT X.a FROM t x",
        # A string column parses as Spark's, not the reference's (spark-cast-string).
        "SELECT CAST(b AS BIGINT) AS r FROM t",
        # String and boolean order: no Spark fact states it yet (#2629).
        "SELECT b < 'y' AS r FROM t",
        "SELECT min(b) AS r FROM t",
        "SELECT a FROM t ORDER BY b",
        "SELECT max(p) AS r FROM t",
        # Spark counts no argument as 0 (count.sql.out L127).
        "SELECT count() AS n FROM t",
        # A TINYINT: Spark widens `n + 100`, DuckDB's literal rule would not.
        "SELECT n + 100 AS r FROM s",
        # SQLGlot drops a unary +, which casts a string in Spark (SG-12).
        "SELECT + a AS r FROM t",
        "SELECT (+a) AS r FROM t",
        # Spark's length is an INT, the lift's a BIGINT (char_length, operators.sql.out L522).
        "SELECT length(b) AS r FROM t",
        # Spark binds IN looser than a comparison, SQLGlot tighter (SG-14):
        # `(p = p) IN (…)` to Spark, `p = (p IN (…))` here.
        "SELECT p = p IN (true, false) AS r FROM t",
        "SELECT p = p NOT IN (true) AS r FROM t",
        # Two outputs named `1`: Spark raises on the name as ambiguous.
        "SELECT 1, 1 FROM t ORDER BY `1`",
        "SELECT 1, a AS `1` FROM t ORDER BY `1`",
        # Doubles outside arithmetic, comparisons and keys: the constructs of
        # #3499's slices.
        "SELECT d IN (1e0) AS r FROM t",
        "SELECT abs(d) AS r FROM t",
        # Of a BIGINT Spark's `sign` is a DOUBLE, which no entry states.
        "SELECT sign(a) AS r FROM t",
        # `power` under Spark's own semantics and a two-argument `log` (the base first,
        # where `log10(x)` is its own function) stay refused.
        "SELECT power(d, e) AS r FROM t",
        "SELECT log(10, d) AS r FROM t",
        "SELECT log(d, e) AS r FROM t",
        "SELECT CAST(c AS DOUBLE) AS r FROM t",
        "SELECT CAST(f AS INT) AS r FROM t",
        "SELECT TRY_CAST(f AS BIGINT) AS r FROM t",
        "SELECT CAST(round(f) AS BIGINT) AS r FROM t",
        "SELECT 1.5D AS r FROM t",
        # A cast to a narrower decimal scale rounds (#322); a decimal to a double waits
        # for #3499's slices. Decimal arithmetic: the tests of #3261 below.
        "SELECT CAST(x AS DECIMAL(18,1)) AS r FROM m",
        "SELECT CAST(x AS DOUBLE) AS r FROM m",
        "SELECT CAST(d AS DECIMAL(18,2)) AS r FROM t",
        # Spark counts the rows where every argument is non-NULL (#4332).
        "SELECT count(a, c) AS n FROM t",
        # Spark's WHERE reads no output alias: UNRESOLVED_COLUMN (#4599).
        "SELECT a AS z FROM t WHERE z > 0",
        # A CTE `T` beside the table `t`: Spark reads `t` as the table (#4351, L34).
        "WITH T AS (SELECT 7 AS a) SELECT a FROM t",
        # Over a window, only `WINDOW_AGGREGATES` (ruling 481 G2).
        "SELECT abs(a) OVER () AS r FROM t",
    ],
)
def test_refused(query: str) -> None:
    """C2 (names that resolve only in another case), a construct with no
    fact (`sum`: a partial sum of BIGINT raises in Spark, spark-sum-int), an
    order no fact states, a narrow integer and a unary plus."""
    with pytest.raises(Unsupported):
        lift_spark(query, {**SCHEMAS, **DECIMAL_SCHEMAS, "s": ibis.schema({"n": "int8"})})


@pytest.mark.parametrize(
    ("query", "column"),
    [
        ("SELECT current_timestamp() AS r FROM t", "now"),
        ("SELECT now() AS r FROM t", "now"),
        ("SELECT a FROM t WHERE curdate() IS NULL", "today"),
        ("SELECT a FROM t WHERE current_date() > '2024-01-01'", "today"),
    ],
)
def test_the_clock_reads_the_context(query: str, column: str) -> None:
    """One value per query (spark-current-timestamp-per-query), from the input that
    sverify supplies (ruling 386)."""
    reads = json.dumps(lift_spark(query, SCHEMAS).plan)
    assert "sverify_context" in reads and f'"{column}"' in reads


def test_the_clock_in_a_joins_condition_is_refused() -> None:
    with pytest.raises(Unsupported, match="CURRENT_DATE in a join's condition"):
        lift_spark("SELECT t.a FROM t JOIN u ON t.a = u.k AND current_date() IS NULL", SCHEMAS)


@pytest.mark.parametrize(
    "query", ["SELECT current_timestamp(3) AS r FROM t", "SELECT localtimestamp() AS r FROM t"]
)
def test_other_clock_functions_stay_refused(query: str) -> None:
    """Ruling 386, K1: only `current_timestamp()`, `now()` and `current_date()`."""
    with pytest.raises(Unsupported, match="no Spark fact"):
        lift_spark(query, SCHEMAS)


def _spark_rows(spark, query: str, tables: dict[str, pa.Table]) -> list[tuple]:
    put_tables(tables, spark)
    try:
        return _query(spark, query)
    finally:
        # Put back only the tables `tables` replaced.
        put_tables({n: TABLES[n] for n in tables if n in TABLES}, spark)


def _lean_rows_in(query: str, tables: dict[str, pa.Table], semantics: str) -> list[tuple]:
    schemas = {n: ibis.Schema.from_pyarrow(t.schema) for n, t in tables.items()}
    rows = {n: [tuple(r.values()) for r in t.to_pylist()] for n, t in tables.items()}
    plan = lift_spark(query, schemas, semantics).plan
    return lean_values(json.dumps(with_tables(plan, rows)))


def _lean_rows(query: str, tables: dict[str, pa.Table]) -> list[tuple]:
    return _lean_rows_in(query, tables, "spark")


def test_avg_of_bigints_is_the_avg_of_their_doubles(spark) -> None:
    """Ruling 304 C2, C3: `avg(BIGINT)` converts each value to a double and sums
    the doubles (spark-avg-int), the lifted `avg(CAST(x AS DOUBLE))`: `2⁵³ + 1`
    twice is `2⁵³`, two BIGINT maxima `9.223372036854776E18`, no overflow."""
    for xs, want in (([2**53 + 1] * 2, 2.0**53), ([2**63 - 1] * 2, 2.0**63)):
        tables = {"t": pa.table({"x": pa.array(xs, pa.int64())})}
        q = "SELECT avg(x) AS r FROM t"
        assert _spark_rows(spark, q, tables) == [(want,)]
        assert _lean_rows(q, tables) == [(want,)]


def test_sum_of_doubles_is_an_order_of_additions(spark) -> None:
    """Ruling 304 C1, C3: Spark's `sum` adds in the order rows arrive
    (spark-sum-double), which `sum_order` holds: the lifted plan states the
    exact sum, rounded once, and Spark's value is one an order of additions gives."""
    xs = [1e16, 1.0, -1e16, 1.0]
    tables = {"t": pa.table({"x": pa.array(xs, pa.float64())})}
    q = "SELECT sum(x) AS r FROM t"
    ((got,),) = _spark_rows(spark, q, tables)
    orders = set()
    for perm in itertools.permutations(xs):
        acc = 0.0
        for v in perm:
            acc += v
        orders.add(acc)
    assert got in orders
    assert _lean_rows(q, tables) == [(2.0,)]


def test_the_cast_at_2_63_raises_in_the_model_where_spark_saturates(spark) -> None:
    """Ruling 304: Spark's `CAST(2⁶³ AS BIGINT)` is `2⁶³ - 1`, where the reference
    raises (`Spark.ftoiExcepted`), so the plan's inferred preconditions rule the
    double out and wherever the plan gives a value, it is Spark's
    (`SparkFn.castDoubleBigint_not_excepted`)."""
    tables = {"t": pa.table({"x": pa.array([2.0**63], pa.float64())})}
    q = "SELECT CAST(x AS BIGINT) AS r FROM t"
    assert _spark_rows(spark, q, tables) == [(2**63 - 1,)]
    with pytest.raises(LeanRaised):
        _lean_rows(q, tables)


#: SG-14's IS half, each with Spark's reading, which SQLGlot gives since 30.24
#: (tobymao/sqlglot#8676).
_IS_BESIDE_A_COMPARISON = {
    "SELECT p = p IS NULL AS r FROM t": "SELECT (p = p) IS NULL AS r FROM t",
    "SELECT p <> p IS TRUE AS r FROM t": "SELECT (p <> p) IS TRUE AS r FROM t",
    "SELECT p IS DISTINCT FROM p = p AS r FROM t": "SELECT p IS DISTINCT FROM (p = p) AS r FROM t",
    "SELECT p <=> p IS NULL AS r FROM t": "SELECT (p <=> p) IS NULL AS r FROM t",
    "SELECT a FROM t WHERE p = p IS NULL": "SELECT a FROM t WHERE (p = p) IS NULL",
}


@pytest.mark.parametrize("query", list(_IS_BESIDE_A_COMPARISON))
def test_is_beside_a_comparison_is_read_as_spark_does(query: str) -> None:
    """SG-14: the lift reads `p = p IS NULL` as Spark's `(p = p) IS NULL`,
    never as `p = (p IS NULL)`."""
    assert lift_spark(query, SCHEMAS) == lift_spark(_IS_BESIDE_A_COMPARISON[query], SCHEMAS)


def test_a_comparison_chain_is_refused() -> None:
    """SG-18: Spark reads `p = p < p` left to right, SQLGlot as `p = (p < p)`."""
    for query in ("SELECT p = p < p AS r FROM t", "SELECT a <> c >= a AS r FROM t"):
        with pytest.raises(Unsupported, match="SG-18"):
            lift_spark(query, SCHEMAS)


def test_reading_imports_no_pyspark() -> None:
    """E1: the front end reads Spark's SQL without a JVM."""
    code = (
        "import sys, ibis; from sverify_spark.sql import lift_spark; "
        "lift_spark('SELECT a FROM t', {'t': ibis.schema({'a': 'int64'})}); "
        "assert 'pyspark' not in sys.modules"
    )
    subprocess.run([sys.executable, "-c", code], check=True)


def _lean(query: str, semantics: str = "spark") -> list[tuple]:
    plan = lift_spark(query, SCHEMAS, semantics).plan
    return lean_values(json.dumps(with_tables(plan, ROWS)))


@pytest.fixture(scope="module")
def spark(spark):
    """The session (`_suite.spark`), with `TABLES` in it."""
    put_tables(TABLES, spark)
    return spark


def _query(spark, query: str) -> list[tuple]:
    return [tuple(r) for r in spark.sql(query).collect()]


#: Spark's rows for each query over `TABLES`, asked once per worker: the tests
#: below compare one query under both semantics, and the generated ones twice.
_SPARK_ROWS: dict[str, list[tuple]] = {}


def _spark(spark, query: str) -> list[tuple]:
    if query not in _SPARK_ROWS:
        _SPARK_ROWS[query] = _query(spark, query)
    return _SPARK_ROWS[query]


def _by_a(rows: list[tuple]) -> list[tuple]:
    """Rows in the order of their first column, which no two rows share."""
    return sorted(rows, key=lambda r: repr(r[0]))


def _assert_close(got: list[tuple], want: list[tuple]) -> None:
    """The same rows by their first column, each value `_close`."""
    got, want = _by_a(got), _by_a(want)
    assert len(got) == len(want)
    pairs = [(g, w) for r, q in zip(got, want, strict=True) for g, w in zip(r, q, strict=True)]
    assert all(_close(g, w) for g, w in pairs), (got, want)


@pytest.mark.parametrize("query", list(QUERIES.values()), ids=list(QUERIES))
@pytest.mark.parametrize("semantics", ["spark", "portable"])
def test_the_lift_gives_what_spark_computes(spark, query: str, semantics: str) -> None:
    """H2: Spark's own result for the text, and `Rel.eval` of the lifted plan,
    as bags of rows (in order under ORDER BY)."""
    got = _lean(query, semantics)
    want = _spark(spark, query)
    if sg.parse_one(query, read="spark").args.get("order") is not None:
        # Each query sorts by keys no two rows share: one order.
        assert [repr(r) for r in got] == [repr(r) for r in want]
    else:
        assert sorted(canonical(got)) == sorted(canonical(want))


def _close(got: object, want: object) -> bool:
    """Equal, where Lean prints a double with six decimals (`lean_values`):
    NULL, NaN, the infinities and the sign of a zero exactly, the other
    doubles to that precision."""
    if isinstance(got, float) and isinstance(want, float):
        if not (math.isfinite(got) and math.isfinite(want)):
            return repr(got) == repr(want)
        if got == 0 or want == 0:
            return got == want and math.copysign(1, got) == math.copysign(1, want)
        return math.isclose(got, want, rel_tol=1e-6, abs_tol=1e-6)
    return got == want


@pytest.mark.parametrize("query", list(GENERATED.values()), ids=list(GENERATED))
def test_the_generated_lift_gives_what_spark_computes(spark, query: str) -> None:
    """H2 for the generated constructs, under Spark's semantics: the same
    doubles, NaN, infinities and the sign of zero included, row by row (by
    `a`, which no two rows share)."""
    _assert_close(_lean(query), _spark(spark, query))


@pytest.mark.parametrize("query", list(_PORTABLE.values()), ids=list(_PORTABLE))
def test_the_portable_lift_gives_spark_s_value_where_it_gives_one(spark, query: str) -> None:
    """D54 under `"portable"` (#3120): where the reference's plan gives values they
    are Spark's, row by row; where it raises, Spark gives NaN or an infinity, which
    the reference refuses to create."""
    want = _spark(spark, query)
    try:
        got = _lean(query, "portable")
    except LeanRaised:
        values = [v for r in want for v in r if isinstance(v, float)]
        assert any(not math.isfinite(v) for v in values), want
        return
    _assert_close(got, want)


@pytest.mark.parametrize("query", list(ARMS.values()), ids=list(ARMS))
@pytest.mark.parametrize("semantics", ["spark", "portable"])
def test_arms_and_negation_give_what_spark_computes(spark, query: str, semantics: str) -> None:
    """#3258: the same doubles row by row, a zero's sign included, and no raise from
    an arm no row takes."""
    _assert_close(_lean(query, semantics), _spark(spark, query))


@pytest.mark.parametrize("query", list(RAISES.values()), ids=list(RAISES))
def test_the_lift_raises_where_spark_does(spark, query: str) -> None:
    with pytest.raises(Exception):  # noqa: B017, PT011 - Spark's ArithmeticException
        _query(spark, query)
    with pytest.raises(LeanRaised):
        _lean(query)


@pytest.mark.parametrize("query", list(DECIMAL_QUERIES.values()), ids=list(DECIMAL_QUERIES))
def test_the_decimal_lift_gives_what_spark_computes(spark, query: str) -> None:
    """H2 for decimals: the same exact values, as bags of rows."""
    got = _lean_rows(query, DECIMAL_TABLES)
    want = _spark_rows(spark, query, DECIMAL_TABLES)
    assert sorted(got, key=repr) == sorted(want, key=repr)


@pytest.mark.parametrize("query", list(DECIMAL_RAISES.values()), ids=list(DECIMAL_RAISES))
def test_the_decimal_lift_raises_where_spark_does(spark, query: str) -> None:
    """A sum or a cast past its type raises in Spark under ANSI
    (`NUMERIC_VALUE_OUT_OF_RANGE`, spark-cast-decimal) and in the model."""
    with pytest.raises(Exception):  # noqa: B017, PT011 - Spark's ArithmeticException
        _spark_rows(spark, query, DECIMAL_TABLES)
    with pytest.raises(LeanRaised):
        _lean_rows(query, DECIMAL_TABLES)


#: Decimal arithmetic, comparisons, keys and `avg` (#3261), at the limits of each type:
#: `e` holds 10^37 and `z` 4 places of a `DECIMAL(4, 4)`.
_E37 = Decimal(10**37)
DECIMAL_ARITH_TABLES = {
    "n": pa.table(
        {
            "k": ["a", "a", "b", "b"],
            "d": pa.array(
                [Decimal("12.34"), Decimal("3.00"), Decimal("99999999.99"), None],
                pa.decimal128(10, 2),
            ),
            "h": pa.array(
                [Decimal("0.5"), Decimal("3.0"), Decimal("-9999.9"), Decimal("3.0")],
                pa.decimal128(5, 1),
            ),
            "e": pa.array([_E37, Decimal(-1), Decimal(5), None], pa.decimal128(38, 0)),
            "g": pa.array(
                [Decimal("1.01"), Decimal("-2.00"), Decimal("9" * 26 + ".99"), None],
                pa.decimal128(28, 2),
            ),
            "f": pa.array(
                [Decimal("1.5"), Decimal("-1234567.0123456789"), Decimal(0), None],
                pa.decimal128(38, 10),
            ),
            "z": pa.array(
                [Decimal("0.5000"), Decimal("-0.9999"), Decimal("0.0001"), None],
                pa.decimal128(4, 4),
            ),
            # `i` is an `INT` to the lift only: the test engine loads every integer as
            # a `BIGINT` (`spark_type`), so the queries Spark runs read `j`.
            "i": pa.array([7, -3, 2**31 - 1, None], pa.int32()),
            "m": pa.array(
                [Decimal(10**35), Decimal("-0.01"), Decimal(5), None], pa.decimal128(38, 2)
            ),
            "u": pa.array([Decimal(1)] * 3 + [None], pa.decimal128(38, 6)),
            "q": pa.array([Decimal(1)] * 3 + [None], pa.decimal128(38, 7)),
            "j": pa.array([7, -3, 2**31 - 1, None], pa.int64()),
            "b": pa.array([2**62, -1, 0, None], pa.int64()),
        }
    ),
    # Spark's `avg` at its scale, `s + 4`: 1/32 = 0.03125 is a tie
    # (`test_spark_rounds_a_decimal_avg_half_away_from_zero`).
    "t": pa.table(
        {
            "k": ["a"] * 32 + ["b"] * 32,
            "x": pa.array(
                [Decimal(1)] + [Decimal(0)] * 31 + [Decimal(-1)] + [Decimal(0)] * 31,
                pa.decimal128(5, 0),
            ),
        }
    ),
    "o": pa.table(
        {
            "e": pa.array([Decimal(10**38 - 1)], pa.decimal128(38, 0)),
            "h": pa.array([Decimal(0)], pa.decimal128(5, 1)),
            "d": pa.array([Decimal("1.00")], pa.decimal128(10, 2)),
            "m": pa.array([Decimal("9" * 36 + ".99")], pa.decimal128(38, 2)),
        }
    ),
}
DECIMAL_ARITH_SCHEMAS = {
    n: ibis.Schema.from_pyarrow(t.schema) for n, t in DECIMAL_ARITH_TABLES.items()
}

#: A query of each decimal construct the lift reads, typed and computed as Spark does
#: (spark-decimal-arith, spark-decimal-modulus, spark-decimal-negate,
#: spark-decimal-int-literal-digits, spark-decimal-compare-scale).
DECIMAL_ARITH_QUERIES = {
    "Add": "SELECT k, d + h AS r, d + 1 AS s, j + d AS t, b - d AS u, e + e AS v, "
    "z + 0.5 AS w, d - NULL AS x FROM n",
    "Mul": "SELECT k, d * h AS r, d * 100 AS s, z * z AS t, b * d AS u, e * 2 AS v, "
    "m * h AS w FROM n",
    "Money": "SELECT k, m + m AS r, m - g AS s FROM n",
    "Mod": "SELECT k, d % h AS r, f % j AS s, d % 7 AS t, -d % h AS u FROM n",
    "Neg": "SELECT k, -d AS r, -z AS s, -1.5 AS t, 0.5 AS u, -g AS v FROM n",
    "Compare": "SELECT k, d > h AS r, d = 12.34 AS s, z < 0.5 AS t, j >= d AS u, "
    "d <=> h AS v FROM n",
    "In": "SELECT k, d FROM n WHERE d IN (12.34, 3, 99999999.99)",
    "Group": "SELECT d, count(*) AS c, min(h) AS lo, max(h) AS hi FROM n GROUP BY d",
    "Distinct": "SELECT DISTINCT h FROM n",
    "Join": "SELECT a.k, b.k AS l, a.d FROM n a JOIN n b ON a.d = b.h",
    "Union": "SELECT d AS v FROM n UNION SELECT h FROM n",
    "Order": "SELECT k, d FROM n ORDER BY d DESC LIMIT 2",
}

#: Decimal queries Spark raises on under ANSI: the reference raises too.
DECIMAL_ARITH_RAISES = {
    "sum past 38 digits": "SELECT e + e AS r FROM o",
    "difference past 38 digits": "SELECT 0 - e - e AS r FROM o",
    "product past 38 digits": "SELECT e * d AS r FROM o",
    "money sum past 38 digits": "SELECT m + m AS r FROM o",
    "remainder by zero": "SELECT d % h AS r FROM o",
}


@pytest.mark.parametrize(
    ("query", "want"),
    [
        # Hive's types (spark-decimal-arith): the larger scale with a digit more,
        # the sum of precisions and scales; an INT as 10 digits, a BIGINT as 20 and
        # a literal as its own (spark-decimal-int-literal-digits).
        ("SELECT d + h AS r FROM n", (11, 2)),
        ("SELECT d * h AS r FROM n", (16, 3)),
        ("SELECT d - 1 AS r FROM n", (11, 2)),
        ("SELECT d * 100 AS r FROM n", (14, 2)),
        ("SELECT i - d AS r FROM n", (13, 2)),
        ("SELECT b - d AS r FROM n", (23, 2)),
        # Past 38 digits a scale of at most 6 stays (allowPrecisionLoss).
        ("SELECT e + e AS r FROM n", (38, 0)),
        ("SELECT e * g AS r FROM n", (38, 2)),
        # Ruling 397 A4: the money shapes past 38 digits.
        ("SELECT m + m AS r FROM n", (38, 2)),
        ("SELECT m * d AS r FROM n", (38, 4)),
        # The reference's `%` (spark-decimal-modulus).
        ("SELECT d % h AS r FROM n", (6, 2)),
        ("SELECT f % i AS r FROM n", (20, 10)),
        # A literal at its unscaled digits.
        ("SELECT 0.5 AS r FROM n", (1, 1)),
        # A bare DECIMAL is a DECIMAL(10, 0), and DECIMAL(p) a DECIMAL(p, 0) (#4333).
        ("SELECT CAST(i AS DECIMAL) AS r FROM n", (10, 0)),
        ("SELECT CAST(i AS DECIMAL(5)) AS r FROM n", (5, 0)),
        ("SELECT -1.50 AS r FROM n", (3, 2)),
        ("SELECT sum(d) AS r FROM n", (20, 2)),
    ],
)
def test_decimal_arithmetic_has_spark_s_type(query: str, want: tuple[int, int]) -> None:
    t = lift_spark(query, DECIMAL_ARITH_SCHEMAS).schema["r"]
    assert isinstance(t, dt.Decimal)
    assert (t.precision, t.scale) == want


@pytest.mark.parametrize(
    "query",
    [
        # Spark cuts a scale past 6 and rounds.
        "SELECT f + f AS r FROM n",
        "SELECT f * z AS r FROM n",
        # Scale 7 past 38 digits (ruling 397 A4).
        "SELECT q + q AS r FROM n",
        # An operand past 38 digits at the larger scale, which the reference checks (D56):
        # 10^32 + -(10^32 - 10^-6) fits, where the reference raises on 10^32.
        "SELECT e + 0.5 AS r FROM n",
        "SELECT e + u AS r FROM n",
        "SELECT b + q AS r FROM n",
        # Spark negates past 34 digits rounded (SP-1).
        "SELECT -e AS r FROM n",
        # Spark rounds the quotient (#27).
        "SELECT d / h AS r FROM n",
        # A common type past 38 digits rounds the larger scale.
        "SELECT e = f AS r FROM n",
        "SELECT e FROM n UNION SELECT f FROM n",
        "SELECT d FROM n UNION SELECT i FROM n",
        # Not read yet.
        "SELECT abs(d) AS r FROM n",
        "SELECT coalesce(d, h) AS r FROM n",
    ],
)
def test_decimal_arithmetic_is_refused_where_spark_differs(query: str) -> None:
    with pytest.raises(Unsupported):
        lift_spark(query, DECIMAL_ARITH_SCHEMAS)


@pytest.mark.parametrize(
    "query", list(DECIMAL_ARITH_QUERIES.values()), ids=list(DECIMAL_ARITH_QUERIES)
)
def test_the_decimal_arithmetic_lift_gives_what_spark_computes(spark, query: str) -> None:
    """H2 for decimal arithmetic: Spark's types, and the same exact values as bags of
    rows."""
    put_tables(DECIMAL_ARITH_TABLES, spark)
    want_types = [
        (f.dataType.precision, f.dataType.scale)
        for f in spark.sql(query).schema.fields
        if f.dataType.typeName() == "decimal"
    ]
    got_types = [
        (t.precision, t.scale)
        for t in lift_spark(query, DECIMAL_ARITH_SCHEMAS).schema.values()
        if isinstance(t, dt.Decimal)
    ]
    assert got_types == want_types
    got = _lean_rows(query, DECIMAL_ARITH_TABLES)
    want = _spark_rows(spark, query, DECIMAL_ARITH_TABLES)
    assert sorted(got, key=repr) == sorted(want, key=repr)


@pytest.mark.parametrize(
    "query", list(DECIMAL_ARITH_RAISES.values()), ids=list(DECIMAL_ARITH_RAISES)
)
def test_the_decimal_arithmetic_lift_raises_where_spark_does(spark, query: str) -> None:
    with pytest.raises(Exception):  # noqa: B017, PT011 - Spark's ArithmeticException
        _spark_rows(spark, query, DECIMAL_ARITH_TABLES)
    with pytest.raises(LeanRaised):
        _lean_rows(query, DECIMAL_ARITH_TABLES)


def _decimal_table(**columns: tuple[str, int, int]) -> dict[str, pa.Table]:
    """A one-row table `n` of decimals, `name=(value, p, s)`."""
    return {
        "n": pa.table(
            {k: pa.array([Decimal(v)], pa.decimal128(p, s)) for k, (v, p, s) in columns.items()}
        )
    }


#: Sums at the edge of `Parse.decimalCall`'s operand check (D56): each exact sum
#: fits the result's `DECIMAL(38, s)`, and an operand brought to scale `s` fits
#: 38 digits exactly where the case says it isn't checked.
_OPERAND_CHECK_CASES = [
    # 10^32 at scale 6 is 10^38, one digit past 38; the sum is 10^-6.
    (
        "SELECT a + b AS r FROM n",
        _decimal_table(a=("1" + "0" * 32, 38, 0), b=("-" + "9" * 32 + ".999999", 38, 6)),
        True,
    ),
    (
        "SELECT a - b AS r FROM n",
        _decimal_table(a=("1" + "0" * 37, 38, 0), b=("9" * 37 + ".9", 38, 1)),
        True,
    ),
    # A decimal literal at its own digits: 0.5 is a DECIMAL(1, 1).
    ("SELECT a + 0.5 AS r FROM n", _decimal_table(a=("1" + "0" * 37, 38, 0)), True),
    (
        "SELECT a + b AS r FROM n",
        _decimal_table(a=("9" * 32, 32, 0), b=("-" + "9" * 31 + "8.999999", 38, 6)),
        False,
    ),
    (
        "SELECT a + b AS r FROM n",
        _decimal_table(a=("9" * 36 + ".99", 38, 2), b=("-" + "9" * 36 + ".98", 38, 2)),
        False,
    ),
    # An integer literal at its own digits, 6.
    ("SELECT 100000 + b AS r FROM n", _decimal_table(b=("-" + "9" * 32 + ".999999", 38, 6)), False),
]


@pytest.mark.parametrize(("query", "tables", "checked"), _OPERAND_CHECK_CASES)
def test_the_operand_check_is_decimal_call_s(monkeypatch, query, tables, checked) -> None:
    """Ruling 397 A2: the lift refuses `+` and `-` exactly where the reference
    raises on an operand on its own (D56). Without the refusal, the lifted plan
    raises in the checker on these rows exactly where `operand_checked` refuses,
    so the predicate and `Parse.decimalCall` cannot drift apart."""
    schemas = {n: ibis.Schema.from_pyarrow(t.schema) for n, t in tables.items()}
    refused = False
    try:
        lift_spark(query, schemas)
    except Unsupported:
        refused = True
    assert refused == checked
    monkeypatch.setattr(spark_sql_module, "operand_checked", lambda _: False)
    try:
        _lean_rows(query, tables)
        raised = False
    except LeanRaised:
        raised = True
    assert raised == checked


def test_spark_rounds_a_decimal_avg_half_away_from_zero(spark) -> None:
    """Spark's `avg` of a `DECIMAL(p, s)` is a `DECIMAL(p + 4, s + 4)`, the mean
    rounded half away from zero at that scale, the reference's `decimalAvgs`
    (ruling 397 Q3 and C2, spark-decimal-arith): ±1/32 is ±0.0313, where half to
    even gives 0.0312 and toward +∞ -0.0312. The lift reads `avg` of a decimal
    with #3260 (ruling 400), at Spark's value."""
    query = "SELECT k, avg(x) AS a FROM t GROUP BY k"
    try:
        put_tables({"t": DECIMAL_ARITH_TABLES["t"]}, spark)
        frame = spark.sql(query)
        a = frame.schema["a"].dataType
        assert (a.precision, a.scale) == (9, 4)
        rows = sorted(tuple(r) for r in frame.collect())
    finally:
        put_tables({"t": TABLES["t"]}, spark)
    assert rows == [("a", Decimal("0.0313")), ("b", Decimal("-0.0313"))]
    assert sorted(_lean_rows(query, {"t": DECIMAL_ARITH_TABLES["t"]})) == rows


# `sum` of an integer and the integer casts (#3260, ruling 400).

_I64 = pa.int64()
_MAX = 2**63 - 1


def _ints(xs: Sequence[int | None], t: pa.DataType = _I64) -> dict[str, pa.Table]:
    return {"t": pa.table({"x": pa.array(xs, t)})}


@pytest.mark.parametrize("t", ["int8", "int16", "int32", "int64"])
def test_an_integer_sum_is_a_bigint(t: str) -> None:
    """Ruling 400 R4: `sum` of `TINYINT`, `SMALLINT`, `INT` and `BIGINT` is a
    `BIGINT` (spark-sum-int)."""
    got = lift_spark("SELECT sum(x) AS r FROM t", {"t": ibis.schema({"x": t})}).schema["r"]
    assert got == dt.int64


def _sum_parts(tables: dict[str, pa.Table], sql: str = "SELECT sum(x) AS r FROM t") -> tuple:
    """The lifted `sum`'s measures on `tables`: the total, then the partial
    sums of the positive and of the negative values (ruling 400 R3), read by
    widening the plan's output to every measure."""
    schemas = {n: ibis.Schema.from_pyarrow(t.schema) for n, t in tables.items()}
    rows = {n: [tuple(r.values()) for r in t.to_pylist()] for n, t in tables.items()}
    plan = lift_spark(sql, schemas).plan
    root = plan["relations"][0]["root"]
    root["input"]["project"]["common"]["emit"]["outputMapping"] = [0, 1, 2]
    root["names"] = ["r", "p", "n"]
    ((got),) = lean_values(json.dumps(with_tables(plan, rows)))
    return tuple(got)


def _some_order_raises(xs: list[int]) -> bool:
    """Whether a 64-bit sum of `xs` in some order of the rows passes 64 bits,
    as Spark's ANSI `sum` raises (spark-sum-int)."""
    for perm in itertools.permutations(xs):
        acc = 0
        for v in perm:
            acc += v
            if not -(2**63) <= acc < 2**63:
                return True
    return False


@pytest.mark.parametrize(
    "xs",
    [[_MAX, 1, -2], [_MAX, -2], [-(2**63), -1, 5], [-(2**63), 5], [_MAX, 1], [2**62, 2**62, -1]],
)
def test_the_partial_sums_raise_where_some_order_does(xs: list[int]) -> None:
    """Ruling 400 R2: on data at the limit, the plan's partial sums of the
    positive and of the negative values pass 64 bits exactly where some
    order of the rows does, where Spark raises; the total alone does not
    (2⁶³ - 1, 1 and -2 sum to 2⁶³ - 2)."""
    total, pos, neg = _sum_parts(_ints(xs))
    assert total == sum(xs)
    assert (pos, neg) == (sum(x for x in xs if x > 0) or None, sum(x for x in xs if x < 0) or None)
    fits = all(v is None or -(2**63) <= v < 2**63 for v in (pos, neg))
    assert fits != _some_order_raises(xs)


@pytest.mark.parametrize(
    ("xs", "t", "want"),
    [
        ([_MAX, -2], _I64, _MAX - 2),
        ([-(2**63), 5], _I64, -(2**63) + 5),
        ([2**31 - 1, 2**31 - 1], pa.int32(), 2**32 - 2),
        ([127, 127, -128], pa.int8(), 126),
        ([32767, 32767], pa.int16(), 65534),
        ([None, None], _I64, None),
        ([None, 3, None], pa.int32(), 3),
    ],
)
def test_an_integer_sum_at_the_limits(xs, t, want) -> None:
    """Sums whose positive and negative parts fit 64 bits, at the types'
    limits, and NULLs, which `sum` skips: NULLs only give NULL (ruling 400 R4)."""
    assert _lean_rows("SELECT sum(x) AS r FROM t", _ints(xs, t)) == [(want,)]


def test_the_report_names_the_partial_sum() -> None:
    """Ruling 400 R3, R4: the partial sums' issue is inferred and named by its
    cause and fact; an `INT` sum of fewer than 2³² rows proves it absent."""
    import sverify as sv

    t = ibis.table({"x": "int64", "i": "int32"}, name="t")

    def report(q: str, table: ibis.Table) -> sv.Report:
        return sv.verify(sv.sql(q, dialect="spark", semantics="spark", tables={"t": table}))

    shown = [str(i) for i in report("SELECT sum(x) AS r FROM t", t).assumed]
    assert len(shown) == 2, shown
    for sign, s in zip(("positive", "negative"), shown, strict=True):
        assert f"the {sign} values of x (a partial sum of sum(x)" in s
        assert "past 64 bits" in s
        assert "spark-sum-int" in s
    # 2³² rows of INT would prove it too (-2³¹·2³² = -2⁶³ fits), but the
    # checker's bound is symmetric, |N| < 2⁶³, so it is one row short: less
    # precise, not unsound.
    bounded = report("SELECT sum(i) AS r FROM t", t.limit(2**32 - 1))
    assert bounded.verdict == "proved", bounded.details()
    assert not bounded.issues


#: Integer casts at their targets' limits, which fit or raise under ANSI as in
#: the reference (spark-cast-int-narrow), and a NULL.
_INT_CASTS = [
    ("TINYINT", [127, -128, None], False),
    ("TINYINT", [128], True),
    ("TINYINT", [-129], True),
    ("SMALLINT", [32767, -32768], False),
    ("SMALLINT", [32768], True),
    ("INT", [2**31 - 1, -(2**31)], False),
    ("INT", [-(2**31) - 1], True),
    ("BIGINT", [_MAX, -(2**63)], False),
]


@pytest.mark.parametrize(("to", "xs", "raises"), _INT_CASTS)
def test_an_integer_cast_raises_where_it_does_not_fit(to, xs, raises) -> None:
    q = f"SELECT CAST(x AS {to}) AS r FROM t"
    if raises:
        with pytest.raises(LeanRaised):
            _lean_rows(q, _ints(xs))
    else:
        assert _lean_rows(q, _ints(xs)) == [(x,) for x in xs]


@pytest.mark.parametrize(("to", "xs", "raises"), _INT_CASTS)
def test_spark_casts_integers_as_the_lift_does(spark, to, xs, raises) -> None:
    q = f"SELECT CAST(x AS {to}) AS r FROM t"
    if raises:
        with pytest.raises(Exception):  # noqa: B017, PT011 - Spark's CAST_OVERFLOW
            _spark_rows(spark, q, _ints(xs))
    else:
        assert _spark_rows(spark, q, _ints(xs)) == [(x,) for x in xs]


#: String constants cast to integers: Spark's value (spark-cast-string), or None
#: where Spark raises and the lift refuses.
_STRING_CASTS = [
    ("' 12 '", "INT", 12),
    ("'+7'", "BIGINT", 7),
    ("'-128'", "TINYINT", -128),
    ("'9223372036854775807'", "BIGINT", _MAX),
    ("'128'", "TINYINT", None),
    ("'1e3'", "BIGINT", None),
    ("'0x10'", "BIGINT", None),
    ("'1.5'", "INT", None),
    ("''", "INT", None),
    ("'1_000'", "INT", None),
    ("'12abc'", "INT", None),
]


@pytest.mark.parametrize(("text", "to", "want"), _STRING_CASTS)
def test_a_string_constant_casts_as_spark_parses_it(text, to, want) -> None:
    q = f"SELECT CAST({text} AS {to}) AS r FROM t"
    if want is None:
        with pytest.raises(Unsupported, match="spark-cast-string"):
            lift_spark(q, {"t": ibis.schema({"x": "int64"})})
    else:
        assert _lean_rows(q, _ints([1])) == [(want,)]


@pytest.mark.parametrize(("text", "to", "want"), _STRING_CASTS)
def test_spark_parses_a_string_constant_as_the_lift_does(spark, text, to, want) -> None:
    """The pin of the refusals: Spark raises on each string the lift refuses."""
    q = f"SELECT CAST({text} AS {to}) AS r FROM t"
    if want is None:
        with pytest.raises(Exception):  # noqa: B017, PT011 - Spark's CAST_INVALID_INPUT
            _spark_rows(spark, q, _ints([1]))
    else:
        assert _spark_rows(spark, q, _ints([1])) == [(want,)]


def test_spark_raises_at_a_partial_sum_in_some_order(spark) -> None:
    """Ruling 400 R2, the pin of the partial sums: of 2⁶³ - 1, 1 and -2 in an
    inline table, one order raises in Spark and the other gives 2⁶³ - 2
    (spark-sum-int), where the lifted plan raises (above)."""
    outcomes = set()
    for rows in ("(9223372036854775807L), (1L), (-2L)", "(-2L), (1L), (9223372036854775807L)"):
        try:
            got = spark.sql(f"SELECT sum(x) AS r FROM VALUES {rows} AS v(x)").collect()
            outcomes.add(got[0][0])
        except Exception:  # noqa: BLE001 - Spark's ARITHMETIC_OVERFLOW
            outcomes.add("raised")
    assert "raised" in outcomes
    assert outcomes <= {"raised", _MAX - 1}


#: What Spark rejects when it analyses the query, where the shared rule builds a
#: plan (spark-window-analysis, ruling 481 L4 and N6), and what each refusal says.
SPARK_REJECTS = {
    "lead unordered": ("SELECT lead(a) OVER () AS r FROM t", "LEAD(a) needs an ORDER BY"),
    "rank unordered": (
        "SELECT rank() OVER (PARTITION BY b) AS r FROM t",
        "RANK() needs an ORDER BY",
    ),
    "ntile unordered": ("SELECT ntile(2) OVER () AS r FROM t", "NTILE(2) needs an ORDER BY"),
    "named unordered": (
        "SELECT row_number() OVER w AS r FROM t WINDOW w AS (PARTITION BY b)",
        "ROW_NUMBER() needs an ORDER BY",
    ),
    "rank framed": (
        "SELECT rank() OVER (ORDER BY a ROWS BETWEEN 1 PRECEDING AND CURRENT ROW) AS r FROM t",
        "RANK() takes no window frame",
    ),
    "lag framed": (
        "SELECT lag(a) OVER (ORDER BY a ROWS BETWEEN 1 PRECEDING AND CURRENT ROW) AS r FROM t",
        "LAG(a) takes no window frame",
    ),
    "bounds reversed": (
        "SELECT count(*) OVER (ORDER BY a ROWS BETWEEN 1 FOLLOWING AND 1 PRECEDING) AS n FROM t",
        "lower bound lies after its upper bound",
    ),
    "bounds reversed preceding": (
        "SELECT count(*) OVER (ORDER BY a ROWS BETWEEN 1 PRECEDING AND 2 PRECEDING) AS n FROM t",
        "lower bound lies after its upper bound",
    ),
    "range offset without a key": (
        "SELECT count(*) OVER (RANGE BETWEEN 1 PRECEDING AND CURRENT ROW) AS n FROM t",
        "has 0 ORDER BY keys",
    ),
    "range offset over two keys": (
        "SELECT count(*) OVER w AS n FROM t"
        " WINDOW w AS (ORDER BY a, c RANGE BETWEEN 1 PRECEDING AND CURRENT ROW)",
        "has 2 ORDER BY keys",
    ),
    "named window undefined": ("SELECT count(*) OVER w AS n FROM t", "the window w is not defined"),
    "named window extended": (
        "SELECT count(*) OVER (w ORDER BY a) AS n FROM t WINDOW w AS (PARTITION BY b)",
        "adds to a named window",
    ),
    "named window framed": (
        "SELECT count(*) OVER (w ROWS BETWEEN 1 PRECEDING AND CURRENT ROW) AS n FROM t"
        " WINDOW w AS (ORDER BY a)",
        "adds to a named window",
    ),
    "aggregate in ORDER BY": (
        "SELECT b, sum(a) AS s, rank() OVER (ORDER BY b) AS r FROM t GROUP BY b ORDER BY sum(a)",
        "in the ORDER BY of a GROUP BY query with a window function",
    ),
    "aggregate in an ORDER BY expression": (
        "SELECT b, rank() OVER (ORDER BY b) AS r FROM t GROUP BY b ORDER BY count(*) + 1",
        "in the ORDER BY of a GROUP BY query with a window function",
    ),
}


@pytest.mark.parametrize(("query", "says"), list(SPARK_REJECTS.values()), ids=list(SPARK_REJECTS))
def test_what_spark_rejects_is_refused(query: str, says: str) -> None:
    with pytest.raises(Unsupported, match="Spark rejects the query") as e:
        lift_spark(query, SCHEMAS)
    assert says in str(e.value)


@pytest.mark.parametrize(
    "query",
    [
        # By an alias or a group key Spark orders the GROUP BY query (spark-window-analysis).
        "SELECT c, sum(a) AS s, cume_dist() OVER (ORDER BY c) AS r FROM t GROUP BY c ORDER BY s",
        "SELECT c, cume_dist() OVER (ORDER BY c) AS r FROM t GROUP BY c ORDER BY c",
        # An empty frame by its bounds is no error to Spark (spark-window-values).
        "SELECT a, count(*) OVER (ORDER BY a ROWS BETWEEN CURRENT ROW AND 1 PRECEDING) AS n FROM t",
    ],
)
def test_what_spark_takes_is_read(query: str) -> None:
    lift_spark(query, SCHEMAS)


@pytest.mark.parametrize(
    ("query", "says"),
    [
        ("SELECT sum(a) OVER (PARTITION BY b) AS r FROM t", "SUM(t.a) over a window of int64"),
        ("SELECT avg(a) OVER (PARTITION BY b) AS r FROM t", "AVG(t.a) over a window of int64"),
        ("SELECT avg(c) OVER () AS r FROM t", "AVG(t.c) over a window of int32"),
        ("SELECT k, sum(x) OVER (PARTITION BY k) AS r FROM m", "over a window of decimal(18, 2)"),
        ("SELECT k, avg(x) OVER (PARTITION BY k) AS r FROM m", "over a window of decimal(18, 2)"),
    ],
)
def test_a_windowed_sum_of_integers_or_decimals_is_refused(query: str, says: str) -> None:
    """Spark sums them into an accumulator whose partial sums raise by the
    frame's order (ruling 481 K3a, N5): its gate refuses them, before the
    shared partial-sum guard."""
    with pytest.raises(Unsupported, match="is not read in Spark SQL yet") as e:
        lift_spark(query, {**SCHEMAS, **DECIMAL_SCHEMAS})
    assert says in str(e.value)


def test_a_windowed_sum_of_doubles_is_read() -> None:
    lifted = lift_spark(
        "SELECT a, sum(d) OVER (PARTITION BY b) AS s, avg(e) OVER (ORDER BY a) AS v FROM t",
        SCHEMAS,
    )
    assert lifted.schema["s"].is_float64() and lifted.schema["v"].is_float64()


#: Subqueries in expressions over `t(a, b)`, `u(k, v)` with a NULL key and `w`
#: without one (spark-in-subquery, spark-scalar-subquery).
SUBQUERY_QUERIES = [
    "SELECT a FROM t WHERE a IN (SELECT k FROM u)",
    "SELECT a FROM t WHERE a NOT IN (SELECT k FROM u)",
    "SELECT a FROM t WHERE a NOT IN (SELECT k FROM w)",
    "SELECT a FROM t WHERE NOT (a IN (SELECT k FROM w)) AND b IS NULL",
    "SELECT a FROM t WHERE a NOT IN (SELECT k FROM u WHERE k > 9)",
    "SELECT a FROM t WHERE a IN (SELECT k FROM u) OR b = 40",
    "SELECT a FROM t WHERE a NOT IN (SELECT k FROM w) OR (b > 10 AND a IN (SELECT k FROM u))",
    "SELECT a FROM t WHERE a IN (SELECT w.k FROM w WHERE w.v < t.b)",
    "SELECT a FROM t WHERE a NOT IN (SELECT w.k FROM w WHERE w.v > t.b)",
    "SELECT a FROM t WHERE EXISTS (SELECT 1 FROM u WHERE u.k = t.a)",
    "SELECT a FROM t WHERE NOT EXISTS (SELECT 1 FROM u WHERE u.k = t.a)",
    "SELECT a FROM t WHERE EXISTS (SELECT k FROM u WHERE k > 9) OR a = 1",
    "SELECT a, (SELECT max(k) FROM u) AS m FROM t",
    "SELECT a, (SELECT max(k) FROM u WHERE k > 9) AS m FROM t",
    "SELECT a FROM t WHERE b > (SELECT max(v) FROM w)",
    "SELECT a, (SELECT max(v) FROM u WHERE u.k = t.a) AS m FROM t",
    "SELECT a, (SELECT count(*) FROM u WHERE u.k = t.a) AS n FROM t",
    "SELECT a, (SELECT count(*) + 1 FROM u WHERE u.k = t.a) AS n FROM t",
    "SELECT a FROM t WHERE (SELECT count(*) FROM u WHERE u.k = t.a) = 0",
    "SELECT a, (SELECT k FROM w ORDER BY k DESC LIMIT 1) AS k FROM t",
    "SELECT s.a FROM (SELECT a FROM t WHERE a IN (SELECT k FROM w)) s ORDER BY s.a",
]


@pytest.mark.parametrize("query", SUBQUERY_QUERIES)
def test_subqueries_in_expressions_are_sparks(spark, tmp_path, query: str) -> None:
    """Over Parquet files, so Spark runs its joins and folds no table of constants."""
    data = {
        "t": {"a": [1, 2, 3, None], "b": [10, 20, None, 40]},
        "u": {"k": [1, 1, 2, None], "v": [1, 2, 3, 4]},
        "w": {"k": [1, 2], "v": [5, 60]},
    }
    tables = {
        name: pa.table({c: pa.array(xs, pa.int64()) for c, xs in columns.items()})
        for name, columns in data.items()
    }
    try:
        for name, table in tables.items():
            pq.write_table(table, tmp_path / f"{name}.parquet")
            spark.read.parquet(str(tmp_path / f"{name}.parquet")).createOrReplaceTempView(name)
        want = [tuple(r) for r in spark.sql(query).collect()]
    finally:
        put_tables({n: TABLES[n] for n in tables if n in TABLES}, spark)
    assert sorted(_lean_rows(query, tables), key=str) == sorted(want, key=str)


def test_spark_gives_false_for_a_null_in(spark) -> None:
    """The pin of the refusal: 3 is not among 1, 2 and NULL, and NULL not known
    to be (SPARK-60026)."""
    tables = {
        "t": pa.table({"a": pa.array([1, 3, None], pa.int64())}),
        "u": pa.table({"k": pa.array([1, 2, None], pa.int64())}),
    }
    q = "SELECT a, a IN (SELECT k FROM u) AS r FROM t"
    assert set(_spark_rows(spark, q, tables)) == {(1, True), (3, False), (None, False)}


@pytest.mark.parametrize(
    ("query", "says"),
    [
        # Spark's ASSIGNMENT_ARITY_MISMATCH (spark-derived-table).
        ("SELECT x FROM (SELECT a, c FROM t) s(x)", "names 1 columns of a query of 2"),
        ("SELECT x FROM (SELECT a FROM t UNION SELECT k FROM u) s(x, y)", "names 2 columns"),
        ("WITH s(x) AS (SELECT a, c FROM t) SELECT x FROM s", "names 1 columns of a query of 2"),
        # Without LATERAL a derived table reads no column of its neighbour.
        ("SELECT * FROM t, (SELECT v FROM u WHERE k = t.a) s", "cannot resolve"),
        # As a value, Spark's `IN` is FALSE for NULL, and `EXISTS` beside an
        # aggregate of no rows NULL (spark-in-subquery).
        ("SELECT a IN (SELECT k FROM u) AS r FROM t", "only in WHERE"),
        ("SELECT a FROM t WHERE (a IN (SELECT k FROM u)) IS NULL", "only in WHERE"),
        # Spark's rows are none here, and every row with one pair of parentheses.
        ("SELECT a FROM t WHERE a NOT IN ((SELECT k FROM u WHERE k > 99))", "doubled parentheses"),
        ("SELECT a FROM t WHERE NOT (p AND a IN (SELECT k FROM u))", "only in WHERE"),
        ("SELECT a FROM t WHERE NOT (NOT a IN (SELECT k FROM u))", "only in WHERE"),
        ("SELECT a FROM t WHERE coalesce(a IN (SELECT k FROM u), true)", "only in WHERE"),
        ("SELECT b, count(*) AS n FROM t GROUP BY b HAVING b IN (SELECT v FROM u)", "only in"),
        ("SELECT t.a FROM t JOIN u ON t.a = u.k AND t.a IN (SELECT k FROM u)", "only in WHERE"),
        ("SELECT count(*) AS n, EXISTS (SELECT 1 FROM u) AS r FROM t", "only in WHERE"),
        ("SELECT a FROM (t JOIN u ON t.a = u.k)", "a join in parentheses"),
        ("SELECT count(*) AS r FROM ((SELECT a FROM t) y, u) s", "a comma or a CROSS JOIN"),
        ("SELECT p FROM ((SELECT a FROM t) y JOIN u ON y.a = u.k) s(p)", "or of a join"),
        ("SELECT t.a FROM t JOIN u ON ((SELECT true))", "in a join's condition"),
        ("SELECT t.a FROM t JOIN u ON t.a > (SELECT min(k) FROM u)", "in a join's condition"),
        # The shared lift's refusals (#5329, #5350) hold here too.
        ("SELECT a FROM ((SELECT a FROM t) LIMIT 1) s", "LIMIT after a query"),
        ("SELECT a FROM t UNION ALL ((SELECT k FROM u) ORDER BY k LIMIT 1)", "after a query"),
        ("SELECT count(*) AS n FROM ((SELECT a FROM t) y JOIN u ON y.a = u.k)", "a join in paren"),
        ("SELECT x FROM (SELECT * FROM u) s(x)", "names 1 columns of a query of 2"),
        ("SELECT x FROM (SELECT u.* FROM u) s(x, y)", "with a `*`"),
        ("WITH s(x) AS (SELECT t.*, 1 AS o FROM t) SELECT x FROM s", "with a `*`"),
        # `b` is the alias, not a column of `s`: Spark's LATERAL_COLUMN_ALIAS_IN_GROUP_BY.
        ("SELECT a + 1 AS b, b AS g FROM (SELECT a FROM t) s GROUP BY g", "reads another alias"),
    ],
)
def test_a_subquery_spark_rejects_or_no_fact_covers_is_refused(query: str, says: str) -> None:
    with pytest.raises(Unsupported) as e:
        lift_spark(query, SCHEMAS)
    assert says in str(e.value)


#: RANGE frames with an offset (ruling 481 S2), each bound's side and an empty frame.
RANGE_FRAMES = [
    "1 PRECEDING AND CURRENT ROW",
    "CURRENT ROW AND 2 FOLLOWING",
    "UNBOUNDED PRECEDING AND 1 PRECEDING",
    "1 FOLLOWING AND UNBOUNDED FOLLOWING",
    "2 PRECEDING AND 1 PRECEDING",
    "1 FOLLOWING AND 3 FOLLOWING",
    "0 PRECEDING AND 0 FOLLOWING",
    # Empty, but for a NULL key, whose frame holds its peers.
    "CURRENT ROW AND 1 PRECEDING",
    "1 FOLLOWING AND CURRENT ROW",
]


@pytest.mark.parametrize("order", ["k", "k NULLS LAST", "k DESC", "k DESC NULLS FIRST"])
@pytest.mark.parametrize("frame", RANGE_FRAMES)
def test_a_range_offset_over_integers_is_sparks(spark, frame: str, order: str) -> None:
    """spark-window-range: ties, a gap and two NULL keys, in each direction and
    NULL order; an empty frame counts 0 and has a NULL maximum."""
    keys = [1, 2, 2, 4, None, None, 7, -128, 127]
    tables = {"t": pa.table({"id": pa.array(range(9), pa.int32()), "k": pa.array(keys, pa.int8())})}
    over = f"OVER (ORDER BY CAST(k AS INT) {order[1:]} RANGE BETWEEN {frame})"
    q = f"SELECT id, count(*) {over} AS n, min(id) {over} AS lo, max(id) {over} AS hi FROM t"
    assert sorted(_lean_rows(q, tables)) == sorted(_spark_rows(spark, q, tables))


@pytest.mark.parametrize("bits", [8, 16, 32, 64])
@pytest.mark.parametrize("desc", ["", " DESC"])
@pytest.mark.parametrize("frame", RANGE_FRAMES)
def test_the_plan_raises_wherever_a_range_bound_raises_in_spark(
    spark, frame: str, desc: str, bits: int
) -> None:
    """spark-range-offset-cast: on keys at either end of their type, the plan
    raises wherever Spark does, and where it gives rows, they are Spark's. It
    raises on more only between neighbouring keys: Spark skips an upper bound
    past the type where no row is left to compare with it."""
    # Cast in the query: Spark reads the Arrow column as a BIGINT (`put_tables`).
    narrow = {8: "TINYINT", 16: "SMALLINT", 32: "INT", 64: "BIGINT"}[bits]
    q = (
        f"WITH u AS (SELECT CAST(k AS {narrow}) AS k FROM t)"
        f" SELECT k, count(*) OVER (ORDER BY k{desc} RANGE BETWEEN {frame}) AS n FROM u"
    )
    lo, hi = -(2 ** (bits - 1)), 2 ** (bits - 1) - 1
    for keys in ([lo, 0], [hi, 0], [lo, lo + 1], [hi, hi - 1]):
        tables = {"t": pa.table({"k": pa.array(keys, pa.int64())})}
        try:
            want = sorted(_spark_rows(spark, q, tables))
        except Exception as e:  # noqa: BLE001 - PySpark's error, of a class it may move
            assert "ARITHMETIC_OVERFLOW" in str(e)
            want = None
        try:
            got = sorted(_lean_rows(q, tables))
        except LeanRaised:
            assert want is None or 0 not in keys, keys
            continue
        assert got == want


def test_spark_skips_a_range_bound_no_row_is_left_for(spark) -> None:
    """The pin of the case where the plan raises and Spark does not: Spark reads
    no row past 127, so it never computes 127 + 1 (spark-range-offset-cast)."""
    q = (
        "WITH u AS (SELECT CAST(k AS TINYINT) AS k FROM t)"
        " SELECT k, count(*) OVER (ORDER BY k RANGE BETWEEN CURRENT ROW AND 1 FOLLOWING) AS n"
        " FROM u"
    )
    near, far = ({"t": pa.table({"k": pa.array(ks, pa.int64())})} for ks in ([126, 127], [0, 127]))
    assert sorted(_spark_rows(spark, q, near)) == [(126, 2), (127, 1)]
    with pytest.raises(Exception, match="ARITHMETIC_OVERFLOW"):
        _spark_rows(spark, q, far)
    for tables in (near, far):
        with pytest.raises(LeanRaised):
            _lean_rows(q, tables)


@pytest.mark.parametrize(
    "query",
    [
        # SQLGlot filters before the limit, and groups by the constant 1 (SG-19).
        "FROM t |> ORDER BY a |> LIMIT 1 |> WHERE a > 1",
        "FROM t |> AGGREGATE max(c) AS m GROUP BY 1",
        "FROM t |> SELECT a",
    ],
)
def test_pipe_syntax_is_refused(query: str) -> None:
    """#5276: SQLGlot folds the steps into one SELECT, in another order."""
    with pytest.raises(Unsupported, match="pipe syntax") as e:
        lift_spark(query, SCHEMAS)
    assert e.value.construct == "PIPE SYNTAX"


@pytest.mark.parametrize("strings", ["'a' 'b'", "'a'\n'b'", "'a''b'", "'a' \"b\""])
def test_two_strings_side_by_side_are_refused(strings: str) -> None:
    """#6937: Spark joins them, as no fact states yet."""
    with pytest.raises(Unsupported, match="side by side") as e:
        lift_spark(f"SELECT a FROM t WHERE 'ab' = {strings}", SCHEMAS)
    assert e.value.construct == "ADJACENT STRINGS"


@pytest.mark.parametrize(("arg", "want"), [("* EXCEPT (b)", 3), ("DISTINCT *", 2), ("*, a", 3)])
def test_a_count_of_a_star_spark_reads_as_its_columns_is_refused(
    spark, arg: str, want: int
) -> None:
    """#5329: Spark counts the rows, or the distinct rows, whose columns hold no
    NULL; the lift read `count(*)`."""
    tables = {
        "t": pa.table({"a": pa.array([1, 2, 2, None]), "b": pa.array([1, 2, 2, 3])}),
    }
    query = f"SELECT count({arg}) AS n FROM t"
    assert _spark_rows(spark, query, tables) == [(want,)]
    with pytest.raises(Unsupported, match="doesn't count every row"):
        _lean_rows(query, tables)


def _temporal_table() -> pa.Table:
    """A DATE, a TIMESTAMP_NTZ and a TIMESTAMP column (`d`, `n`, `z`)."""
    day = [
        datetime.date(1, 1, 1),
        datetime.date(1582, 10, 4),
        datetime.date(1582, 10, 15),
        datetime.date(1969, 12, 31),
        datetime.date(2024, 2, 29),
        datetime.date(9999, 12, 31),
        None,
        datetime.date(2024, 2, 29),
    ]
    at = [
        datetime.datetime(1, 1, 1),
        datetime.datetime(1582, 10, 4, 23, 59, 59, 999999),
        datetime.datetime(1969, 12, 31, 23, 59, 59, 999999),
        datetime.datetime(2024, 3, 10, 2, 30),
        datetime.datetime(2024, 3, 10, 2, 30, 0, 1),
        datetime.datetime(9999, 12, 31, 23, 59, 59, 999999),
        None,
        datetime.datetime(2024, 3, 10, 2, 30),
    ]
    return pa.table(
        {
            "id": pa.array(range(8), pa.int64()),
            "g": pa.array([0, 0, 1, 1, 0, 1, 0, 1], pa.int64()),
            "d": pa.array(day, pa.date32()),
            "n": pa.array(at, pa.timestamp("us")),
            "z": pa.array(at, pa.timestamp("us")).cast(pa.timestamp("us", tz="UTC")),
        }
    )


def _counted(rows: list[tuple]) -> list[tuple]:
    """`rows` in one order, a date as its day number and a timestamp as its
    microseconds, which no Python float rounds."""
    epoch = datetime.datetime(1970, 1, 1)

    def count(v: Any) -> Any:
        if isinstance(v, datetime.datetime):
            return (v.replace(tzinfo=None) - epoch) // datetime.timedelta(microseconds=1)
        return (v - epoch.date()).days if isinstance(v, datetime.date) else v

    return sorted((tuple(count(v) for v in row) for row in rows), key=str)


#: Queries over a temporal column `k`, and those the checker reads for an
#: instant too (spark-temporal-order).
TEMPORAL_QUERIES = [
    "SELECT id, k FROM t",
    "SELECT id, k IS NULL AS r FROM t WHERE k >= k",
    "SELECT k AS r, count(*) AS c FROM t GROUP BY k",
    "SELECT DISTINCT k AS r FROM t",
    "SELECT k AS r FROM t UNION SELECT k FROM t",
    "SELECT g, min(k) AS a, max(k) AS b, count(k) AS c FROM t GROUP BY g",
    "SELECT a.id, b.id AS j FROM t a JOIN t b ON a.k = b.k",
    "SELECT a.id, b.id AS j FROM t a JOIN t b ON a.k < b.k",
    "SELECT a.id, b.id AS j, a.k <=> b.k AS r FROM t a JOIN t b ON a.g = b.g",
    "SELECT a.id, b.id AS j FROM t a JOIN t b ON a.k BETWEEN b.k AND b.k",
    "SELECT id, k IN (k) AS r FROM t",
    "SELECT id, k FROM t ORDER BY k, id LIMIT 3",
    "SELECT id, k FROM t ORDER BY k DESC, id LIMIT 3",
    "SELECT id, row_number() OVER (PARTITION BY g ORDER BY k DESC, id) AS r FROM t",
    "SELECT id FROM (SELECT id, row_number() OVER (PARTITION BY g ORDER BY k DESC, id) AS r"
    " FROM t) s WHERE r = 1",
    "SELECT id, count(*) OVER (ORDER BY k) AS r FROM t",
    "SELECT id, max(k) OVER (PARTITION BY g ORDER BY id) AS r FROM t",
]
ZONELESS_QUERIES = [
    "SELECT id, lag(k) OVER (ORDER BY id) AS r FROM t",
    "SELECT id, first_value(k) OVER (PARTITION BY g ORDER BY k DESC) AS r FROM t",
    "SELECT id, CASE WHEN id > 3 THEN k END AS r FROM t",
    "SELECT a.id, b.id AS j, coalesce(a.k, b.k) AS r FROM t a JOIN t b ON a.g = b.g",
]


@pytest.mark.parametrize(
    ("column", "query"),
    [(c, q) for c in "dnz" for q in TEMPORAL_QUERIES + (ZONELESS_QUERIES if c != "z" else [])],
)
def test_temporal_columns_are_sparks(spark, column: str, query: str) -> None:
    """spark-temporal-order: the first and the last day, days around 1582 and
    1970, two values a microsecond apart, a tie and a NULL."""
    query = re.sub(r"\bk\b", column, query)
    tables = {"t": _temporal_table()}
    put_tables(tables, spark)
    try:
        # Through Arrow: PySpark's own rows round a far timestamp's microseconds.
        want = [tuple(r.values()) for r in spark.sql(query).toArrow().to_pylist()]
    finally:
        put_tables({"t": TABLES["t"]}, spark)
    assert _counted(_lean_rows(query, tables)) == _counted(want)


RANGED = "SELECT count(*) OVER (ORDER BY {} RANGE BETWEEN {} PRECEDING AND CURRENT ROW) AS r FROM t"

#: Constants beside the columns `d` and `n`, and casts between them.
CONSTANT_QUERIES = [
    "SELECT id FROM t WHERE d = '2024-02-29' OR d <=> ' 0001-01-01 '",
    "SELECT id FROM t WHERE '2024-02-29' > d",
    "SELECT id FROM t WHERE d >= DATE '1582-10-15' AND d <> '9999-12-31'",
    "SELECT id FROM t WHERE d IN ('2024-02-29', DATE '0001-01-01')",
    "SELECT id FROM t WHERE d NOT IN ('2024-02-29', NULL)",
    "SELECT id FROM t WHERE d BETWEEN '1582-10-04' AND '1970-01-01'",
    "SELECT id FROM t WHERE '2024-02-29' BETWEEN d AND d OR n BETWEEN d AND '2024-03-10 02:30:00'",
    "SELECT id FROM t WHERE d BETWEEN n AND DATE '9999-12-31' OR '1582-10-04' BETWEEN d AND NULL",
    "SELECT id FROM t WHERE n = '2024-03-10 02:30:00.000001' OR n < '1582-10-04'",
    "SELECT id FROM t WHERE n > TIMESTAMP_NTZ '2024-03-10T02:30' OR n = '0001-01-01'",
    "SELECT id FROM t WHERE z = TIMESTAMP '2024-03-10 04:30:00+02:00'",
    "SELECT CAST('2024-03-10 04:30:00+18:00' AS TIMESTAMP_LTZ) AS r, TIMESTAMP_LTZ"
    " '2024-03-10 04:30:00.5Z' AS q",
    "SELECT id FROM t WHERE d = TIMESTAMP_NTZ '2024-02-29 00:00:00' OR d < n",
    "SELECT id, coalesce(d, n) AS r, CASE WHEN id > 3 THEN d ELSE DATE '2024-01-01' END AS q"
    " FROM t",
    "SELECT d AS r FROM t UNION SELECT n FROM t",
    "SELECT id, CAST(d AS TIMESTAMP_NTZ) AS r, CAST(n AS DATE) AS q FROM t",
    "SELECT CAST(n AS DATE) AS r, count(*) AS c FROM t GROUP BY CAST(n AS DATE)",
    "SELECT id, (SELECT max(d) FROM t) AS r FROM t WHERE n > (SELECT min(n) FROM t)",
    "SELECT id, (SELECT max(x.z) FROM t x WHERE x.g = t.g) AS r FROM t",
    "SELECT CAST('2024-02-29' AS DATE) AS r, TIMESTAMP_NTZ '2024-02-29' AS q,"
    " CAST(NULL AS DATE) AS s",
]


@pytest.mark.parametrize("query", CONSTANT_QUERIES)
def test_temporal_constants_are_sparks(spark, query: str) -> None:
    """spark-temporal-literals."""
    tables = {"t": _temporal_table()}
    put_tables(tables, spark)
    try:
        want = [tuple(r.values()) for r in spark.sql(query).toArrow().to_pylist()]
    finally:
        put_tables({"t": TABLES["t"]}, spark)
    assert _counted(_lean_rows(query, tables)) == _counted(want)


@pytest.mark.parametrize(
    ("query", "says"),
    [
        # Spark reads these spellings, and cuts the time of day off.
        ("SELECT d = '2024-2-29' AS r FROM t", "cannot read '2024-2-29' as a date"),
        ("SELECT DATE '2024' AS r", "cannot read '2024' as a date"),
        ("SELECT d = '2024-02-29 10:00:00' AS r FROM t", "as a date"),
        ("SELECT n = '2024-02-29 10:00:00Z' AS r FROM t", "has a time zone"),
        ("SELECT d = 'epoch' AS r FROM t", "cannot read 'epoch'"),
        # Spark compares the text with each bound at that bound's type.
        ("SELECT '2024-02-29 10:30:00' BETWEEN n AND d AS r FROM t", "each in its own way"),
        ("SELECT '2024-02-29' NOT BETWEEN d AND n AS r FROM t", "each in its own way"),
        ("SELECT '2024-02-29' BETWEEN ' 2024-03-01' AND d AS r FROM t", "each in its own way"),
        # The session's time zone decides.
        ("SELECT TIMESTAMP '2024-02-29 10:00:00' AS r", "session's time zone"),
        # The setting `spark.sql.timestampType` decides.
        ("SELECT CAST('2024-02-29 10:00:00+02:00' AS TIMESTAMP) AS r", "spark.sql.timestampType"),
        ("SELECT z::TIMESTAMP AS r FROM t", "spark.sql.timestampType"),
        ("SELECT CAST(d AS TIMESTAMP) AS r FROM t", "spark.sql.timestampType"),
        ("SELECT TIMESTAMP('2024-02-29 10:00:00') AS r", "spark.sql.timestampType"),
        ("SELECT z > '2024-02-29' AS r FROM t", "session time zone"),
        ("SELECT n = z AS r FROM t", "session time zone"),
        ("SELECT d < z AS r FROM t", "session time zone"),
        ("SELECT CAST(z AS DATE) AS r FROM t", "session time zone"),
        # Spark rejects these.
        ("SELECT DATE '2024-02-30' AS r", "cannot read '2024-02-30'"),
        ("SELECT d = '\u00a02024-02-29' AS r FROM t", "as a date"),
        ("SELECT TIMESTAMP '2024-02-29 10:30+02:00' AS r", "which Spark rejects"),
        ("SELECT z > '2024-02-29 10:30:00+19:00' AS r FROM t", "which Spark rejects"),
        ("SELECT CAST('2024-02-29 10:30:00-02:60' AS TIMESTAMP_LTZ) AS r", "which Spark rejects"),
        ("SELECT CAST(id AS DATE) AS r FROM t", "which is not read in Spark SQL yet"),
        # What waits for a fact, or for the model.
        ("SELECT CAST(b AS DATE) AS r FROM s", "parses a string column as Spark does"),
        ("SELECT d + 1 AS r FROM t", "which is not read in Spark SQL yet"),
        ("SELECT coalesce(d, '2024-02-29') AS r FROM t", "CASE of date, string"),
        ("SELECT d FROM t UNION ALL SELECT '2024-02-29'", "UNION of date, string"),
        ("SELECT t.id FROM t JOIN (SELECT '2024-02-29' AS d) u USING (d)", "date, string"),
        (RANGED.format("d", 1), "frame offset 1 over a key of type date"),
        (RANGED.format("n", 1), "frame offset 1 over a key of type timestamp"),
        (RANGED.format("z", 0), "frame offset 0 over a key of type timestamp"),
    ],
)
def test_temporal_values_the_lift_does_not_state_are_refused(query: str, says: str) -> None:
    schemas = {
        "t": ibis.Schema.from_pyarrow(_temporal_table().schema),
        "s": ibis.schema({"b": "string"}),
    }
    with pytest.raises(Unsupported) as e:
        lift_spark(query, schemas)
    assert says in str(e.value)


@pytest.mark.parametrize(
    "query",
    [
        "SELECT a, 'from' AS r FROM t WHERE b IN ('to', 'from')",
        "SELECT a, `from` FROM (SELECT a, b AS `from` FROM t) s",
        "SELECT 2 * a AS r, t.* EXCEPT (a, b, d, e, p) FROM t",
    ],
)
def test_text_like_a_select_lists_is_read(query: str) -> None:
    """A string, a quoted name or a product is no clause (#5397)."""
    lift_spark(query, SCHEMAS)


@pytest.mark.parametrize("bounds", ["b BETWEEN 'a' AND 'b'", "p BETWEEN false AND true"])
def test_between_waits_for_an_order_as_a_comparison_does(bounds: str) -> None:
    """No fact states Spark's order of strings (#2629) or booleans."""
    with pytest.raises(Unsupported, match="an order Spark SQL is not read with yet"):
        lift_spark(f"SELECT {bounds} AS r FROM t", SCHEMAS)


@pytest.mark.parametrize("name", ["row_number", "rank", "dense_rank", "ntile"])
def test_int_ranks_are_read_under_a_cast_to_int(name: str) -> None:
    """spark-rank: Spark types them INT and raises past 2^31 - 1 rows in a
    partition; the lift reads the shared function under a `CAST` to INT, which
    raises there too (ruling 481 amendment F)."""
    arg = "2" if name == "ntile" else ""
    lifted = lift_spark(f"SELECT {name}({arg}) OVER (ORDER BY a) AS r FROM t", SCHEMAS)
    assert lifted.schema["r"].is_int32()
    assert json.dumps(lifted.plan).count('"cast"') == 1


@pytest.mark.parametrize(
    ("query", "ranks"),
    [
        ("SELECT a, lag(row_number() OVER (ORDER BY a)) OVER (ORDER BY a) AS r FROM t", 1),
        ("SELECT a, rank() OVER (ORDER BY row_number() OVER (ORDER BY a)) AS r FROM t", 2),
        ("SELECT rank() OVER (PARTITION BY ntile(2) OVER (ORDER BY a) ORDER BY a) AS r FROM t", 2),
    ],
)
def test_a_rank_inside_another_window_keeps_its_cast_and_is_refused(query: str, ranks: int) -> None:
    """X4 (ruling 481 amendment H): each rank keeps its cast to INT when it
    sits inside another window, and the shared lift refuses the nesting, as
    Spark's analysis does."""
    tree = spark_sql_module._check_windows(sg.parse_one(query, read="spark"))
    casts = [c for c in tree.find_all(sge.Cast) if isinstance(c.this, sge.Window)]
    assert len(casts) == ranks
    with pytest.raises(Unsupported, match="is not supported yet"):
        lift_spark(query, SCHEMAS)


def test_a_rank_is_proved_under_a_row_bound_of_at_most_2_31_minus_1() -> None:
    """R3 (ruling 481 amendment F): the cast is proved once the table holds at
    most 2^31 - 1 rows, and not past it (#4676)."""
    import sverify as sv

    t = ibis.table({"k": "int32", "t": "int64"}, name="t")
    q = "SELECT k, rank() OVER (PARTITION BY k ORDER BY t) AS r FROM t"

    def verdict(rows: int) -> str:
        body = sv.sql(q, dialect="spark", semantics="spark", tables={"t": t})
        return sv.verify(body, requires={"t": [sv.max_rows(rows)]}).verdict

    assert verdict(2**31 - 1) == "proved"
    assert verdict(2**31) == "unproved"


def test_the_hint_for_a_spark_rank_names_the_row_cap() -> None:
    """#4770: a Spark rank is an INT, and no column bound keeps it in range;
    the hint names the row cap of its one input table, and that cap proves it."""
    import sverify as sv

    t = ibis.table({"k": "int32", "t": "int64"}, name="t")
    q = "SELECT k, rank() OVER (PARTITION BY k ORDER BY t) AS r FROM t"
    body = sv.sql(q, dialect="spark", semantics="spark", tables={"t": t})
    [issue] = [i for i in sv.verify(body).errors if i.kind == "cast out of range"]
    assert issue.hint == (
        "it reads a row number or rank, which is at most the number of rows the window"
        " reads: state `sv.max_rows(2**31 - 1)` on the table it reads"
        " (over a join, caps whose product is at most that)"
    )
    capped = sv.verify(body, requires={"t": [sv.max_rows(2**31 - 1)]})
    assert capped.verdict == "proved", capped.details()


def test_percent_rank_and_cume_dist_are_doubles() -> None:
    lifted = lift_spark(
        "SELECT percent_rank() OVER (ORDER BY a) AS pr, cume_dist() OVER (ORDER BY a) AS cd FROM t",
        SCHEMAS,
    )
    assert lifted.schema["pr"].is_float64() and lifted.schema["cd"].is_float64()


def test_an_empty_frame_is_null_and_a_count_of_zero() -> None:
    """The model's value over a ROWS frame that holds no row is spark-window-values'
    (ruling 481 N7): NULL for `sum`, `avg`, `min`, `max` and the value functions, 0
    for `count`."""
    rows = _lean(
        "SELECT a, sum(e) OVER (ORDER BY a ROWS BETWEEN CURRENT ROW AND 1 PRECEDING) AS s,"
        " avg(e) OVER (ORDER BY a ROWS BETWEEN 5 FOLLOWING AND 7 FOLLOWING) AS v,"
        " min(c) OVER (ORDER BY a ROWS BETWEEN CURRENT ROW AND 1 PRECEDING) AS lo,"
        " count(c) OVER (ORDER BY a ROWS BETWEEN CURRENT ROW AND 1 PRECEDING) AS n,"
        " first_value(c) OVER (ORDER BY a ROWS BETWEEN 5 FOLLOWING AND 7 FOLLOWING) AS f"
        " FROM t"
    )
    assert [r[1:] for r in rows] == [(None, None, None, 0, None)] * 5


_WINDOW_CONSTRUCTS = {
    "Window": "WINDOW",
    "WindowSpec": "ROWS",
    "IgnoreNulls": "IGNORE NULLS",
    "RowNumber": "row_number",
    "Rank": "rank",
    "DenseRank": "dense_rank",
    "Ntile": "ntile",
    "PercentRank": "percent_rank",
    "CumeDist": "cume_dist",
    "Lag": "lag",
    "Lead": "lead",
    "NthValue": "nth_value",
    "FirstValue": "first_value",
    "LastValue": "last_value",
}


@needs_repo
def test_each_window_construct_is_named_by_its_fact() -> None:
    """G2: every fact the window entries of `RULES` and `WINDOW_AGGREGATES`
    rest on names the function among its `constructs`."""
    named = {
        **{k: (RULES[k], c) for k, c in _WINDOW_CONSTRUCTS.items()},
        **{
            k: (fact, f"{k.lower()} OVER")
            for k, (fact, _) in spark_sql_module.WINDOW_AGGREGATES.items()
        },
    }
    for construct, (fact, name) in named.items():
        constructs = json.loads((FACTS / f"{fact}.json").read_text())["constructs"]
        assert name in constructs, (construct, fact, name)


def test_names_in_two_tables_that_differ_in_case_are_read_where_qualified() -> None:
    """`l.k` and `r.K`, each in its own table, are two names to Spark: a
    reference qualified with the table that has it, in its case, is read,
    and the others are refused (#4599)."""
    schemas = {
        "l": ibis.schema({"k": "int64", "x": "int64"}),
        "r": ibis.schema({"K": "int64", "y": "int64"}),
    }
    plan = json.dumps(lift_spark("SELECT l.x AS a FROM l JOIN r ON l.k = r.K", schemas).plan)
    join = plan[plan.index('"join"') :]
    # l.k is field 0 of the join's input, r.K field 2.
    assert join.index('"field": 0') < join.index('"field": 2')
    for query in (
        "SELECT k FROM l JOIN r ON l.k = r.K",
        "SELECT l.K AS a FROM l JOIN r ON l.k = r.K",
    ):
        with pytest.raises(Unsupported, match="differ only in case"):
            lift_spark(query, schemas)
    # A star names no column: both stars would give two outputs k, which
    # the lift refuses; one table's star keeps its columns, in its case.
    for stars in ("*", "l.*, r.*"):
        query = f"SELECT {stars} FROM l JOIN r ON l.k = r.K"
        with pytest.raises(Unsupported, match="two output columns named k"):
            lift_spark(query, schemas)
    star = lift_spark("SELECT r.*, l.x FROM l JOIN r ON l.k = r.K", schemas)
    assert [n for n, _ in star.schema.items()] == ["K", "y", "x"]
    assert '"outputMapping": [2, 3, 1]' in json.dumps(star.plan)


@needs_repo
def test_the_key_of_a_chain_of_joins_has_sparks_type() -> None:
    """The types the fact `spark-using-key-type` records, for every chain of
    up to three joins: along them inner and LEFT keep the key and RIGHT takes
    the right column. A FULL one gives a COALESCE, which the lift doesn't read
    over decimals yet (#3499): also where a RIGHT one follows, whose condition
    compares it."""
    schemas = {
        "a": ibis.schema({"k": "decimal(10,2)"}),
        "b": ibis.schema({"k": "decimal(12,4)"}),
        "c": ibis.schema({"k": "decimal(9,3)"}),
        "d": ibis.schema({"k": "decimal(15,1)"}),
    }
    fact = json.loads((FACTS / "spark-using-key-type.json").read_text())
    seen = 0
    for row in fact["provenance"][0]["evidence"]:
        if "{}" not in row["sql"]:
            continue
        template = row["sql"].split("  --")[0]
        for chain in row["observed"].split("; "):
            sides, want = chain.split(": ")
            query = template.format(*sides.split())
            if "FULL" in sides:
                with pytest.raises(Unsupported, match="COALESCE.* gives decimal"):
                    lift_spark(query, schemas)
                continue
            got = lift_spark(query, schemas).schema["k"]
            assert str(got).replace(", ", ",").upper() == want, query
            seen += 1
    # Of 84 chains, those without a FULL join.
    assert seen == 3 + 9 + 27
    # Of one decimal type too, whose COALESCE isn't read either.
    same = lift_spark("SELECT k FROM a JOIN e USING (k)", {**schemas, "e": schemas["a"]})
    assert str(same.schema["k"]) == "decimal(10, 2)" and "coalesce" not in json.dumps(same.plan)


@pytest.mark.parametrize("join", ["JOIN r USING (k)", "JOIN r USING (K)", "NATURAL JOIN r"])
def test_a_join_key_the_sides_spell_differently_is_refused(join) -> None:
    """#4351, L44: `k` and `K` are no common column to Spark. USING raises
    there and NATURAL is a cross join; SQLGlot joins on the two."""
    schemas = {
        "l": ibis.schema({"k": "int64", "x": "int64"}),
        "r": ibis.schema({"K": "int64", "y": "int64"}),
    }
    with pytest.raises(Unsupported, match="not a column of both sides in this case"):
        lift_spark(f"SELECT l.x AS a FROM l {join}", schemas)
    schemas["r"] = ibis.schema({"k": "int64", "y": "int64"})
    lift_spark(f"SELECT l.x AS a FROM l {join.replace('K', 'k')}", schemas)


@pytest.mark.parametrize(
    ("query", "says"),
    [
        ("SELECT 128Y AS r", "128Y is past its type's range"),
        ("SELECT 32768S AS r", "32768S is past its type's range"),
        ("SELECT 1E309 AS r", "past the range of a DOUBLE"),
        ("SELECT 1234567890123456789012345678901234567890.0 AS r", "more than 38 digits"),
        ("SELECT a FROM t WHERE a IN ()", "IN \\(\\) with no values"),
        ("SELECT * EXCLUDE (b) FROM t", "\\* EXCLUDE, which Spark rejects"),
        ("SELECT t.* EXCLUDE b FROM t", "\\* EXCLUDE"),
        ("SELECT * EXCEPT b FROM t", "\\* EXCEPT without parentheses"),
        ("SELECT * REPLACE (a + 1 AS a) FROM t", "\\* REPLACE"),
        ("SELECT a, * RENAME (a AS z) FROM t", "\\* RENAME"),
        ("SELECT * ILIKE 'a%' FROM t", "\\* ILIKE"),
        ("SELECT * EXCEPT `b` FROM t", "\\* EXCEPT without parentheses"),
        ("SELECT * EXCEPT (b) REPLACE (a + 1 AS a) FROM t", "with a REPLACE or RENAME after it"),
        ("SELECT a, FROM t", "a comma with nothing after it"),
        ("SELECT a FROM t WHERE a IN (1, 2,)", "a comma with nothing after it"),
        ("SELECT a FROM t GROUP BY a,", "a comma with nothing after it"),
        ("SELECT a BETWEEN ASYMMETRIC 1 AND 3 AS r FROM t", "BETWEEN ASYMMETRIC"),
        ("WITH q(a) USING KEY (a) AS (SELECT a FROM t) SELECT a FROM q", "USING KEY on the CTE q"),
        ("SELECT a BETWEEN 1 AND 2 IS NULL AS r FROM t", "a predicate on another"),
        ("SELECT a IS NULL IN (true) AS r FROM t", "a predicate on another"),
        ("WITH r1 AS (SELECT * FROM r2), r2 AS (SELECT 1 AS x) SELECT 2 AS y", "defines after it"),
        ("SELECT * FROM u GROUP BY k, v, 1", "grouped by a position"),
        ("SELECT a AS l, l + 1 AS m FROM t GROUP BY a, m", "reads another alias"),
        ("SELECT a AS l, l + 1 AS m FROM t GROUP BY ALL", "reads another alias"),
        ("SELECT * FROM u AS w(x)", "names 1 of the table's 2 columns"),
        # The golden file `order-by-and-having-on-top-of-aggregate-with-join`.
        (
            "SELECT count(v) AS s FROM u NATURAL JOIN z GROUP BY k HAVING max(k) > 5 "
            "ORDER BY max(k)",
            "beside a HAVING over a NATURAL JOIN",
        ),
        (
            "SELECT count(v) AS s FROM u NATURAL JOIN z GROUP BY k + 1 HAVING 1 + min(k) > 5 "
            "ORDER BY 1 + min(k)",
            "beside a HAVING over a NATURAL JOIN",
        ),
    ],
)
def test_text_spark_rejects_is_refused(query: str, says: str) -> None:
    """#4667: Spark rejects each when it parses or analyses the query (the golden
    files `literals`, `predicate-functions`, `cte`, `group-by-ordinal`,
    `column-resolution-aggregate`, `table-aliases`), where the shared rule reads it."""
    with pytest.raises(Unsupported, match=says) as e:
        lift_spark(query, SCHEMAS)
    assert "which Spark rejects" in str(e.value)


@pytest.mark.parametrize(
    "query",
    [
        "SELECT 1E308 AS d, -1E308 AS e",
        "SELECT 1234567890123456789012345678901234567.0 AS r",
        "SELECT a FROM t WHERE a IN (1, 2)",
        "WITH r1 AS (SELECT 1 AS x), r2 AS (SELECT * FROM r1) SELECT * FROM r2",
        # The golden file `cte-nested.sql.out` L232: t reads its own t2.
        "WITH t AS (WITH t2 AS (SELECT 1 AS x) SELECT * FROM t2), t2 AS (SELECT 2 AS x) "
        "SELECT * FROM t",
        "SELECT * FROM u GROUP BY k, v",
        "SELECT a AS l, l + 1 AS m FROM t",
        "SELECT * FROM u AS w(x, y)",
        # A name an input table has is the table, or its column: Spark resolves
        # it before a later CTE or a lateral alias.
        "WITH x AS (SELECT * FROM t), t AS (SELECT 1 AS a) SELECT * FROM x",
        "SELECT max(a) AS a, a * 2 AS m FROM t GROUP BY m",
        # Over a NATURAL JOIN: an output beside a HAVING, and any key without one.
        "SELECT count(v) AS s FROM u NATURAL JOIN z GROUP BY k HAVING count(v) > 5 ORDER BY s",
        "SELECT count(v) AS s FROM u NATURAL JOIN z GROUP BY k ORDER BY max(k)",
    ],
)
def test_text_spark_takes_beside_those_is_read(query: str) -> None:
    lift_spark(query, SCHEMAS)


def test_group_by_all_beside_a_column_named_all_is_refused() -> None:
    """#4667: Spark reads `GROUP BY all` as the column `all` where an input
    column or an output alias has that name, and rejects the query when another
    column is not grouped (the golden file `column-resolution-aggregate`, L59
    and L75); the lift refuses it. Without such a column it is GROUP BY ALL."""
    schemas = {
        "v1": ibis.schema({"a": "int32", "b": "int32"}),
        "v2": ibis.schema({"x": "int32", "all": "int32"}),
    }
    for query in (
        "SELECT x FROM v2 GROUP BY all",
        "SELECT a AS all, b FROM v1 GROUP BY all",
        # A column list names the CTE's columns.
        "WITH t(x, all) AS (SELECT a, b FROM v1) SELECT x FROM t GROUP BY ALL",
    ):
        with pytest.raises(Unsupported, match="is named all") as e:
            lift_spark(query, schemas)
        assert e.value.issue is None
    # Names the lift can't read wait on #3499, as the subquery itself does.
    with pytest.raises(Unsupported, match="can't read") as e:
        lift_spark("SELECT x FROM (SELECT * FROM v2) AS s GROUP BY ALL", schemas)
    assert e.value.issue == 3499
    assert lift_spark("SELECT a, sum(b) AS s FROM v1 GROUP BY ALL", schemas).plan
    assert lift_spark("SELECT a AS all, sum(b) AS s FROM v1 GROUP BY a", schemas).plan
    assert lift_spark("SELECT sum(1) AS s GROUP BY ALL", schemas).plan  # no input


def test_a_grouped_column_beside_a_having_over_a_natural_join_is_not_refused_as_spark_s():
    """Spark reads `ORDER BY k` of a grouped `k` (the golden file's L14 row
    agrees); the lift refuses `HAVING k` over the join's key for its own
    reason, not as SQL Spark rejects."""
    with pytest.raises(Unsupported) as e:
        lift_spark(
            "SELECT count(v) AS s FROM u NATURAL JOIN z GROUP BY k HAVING k > 5 ORDER BY k",
            SCHEMAS,
        )
    assert "NATURAL JOIN" not in str(e.value)


@pytest.mark.parametrize(
    "query",
    [
        "SELECT * FROM (SELECT a, count(*) OVER w AS n FROM t WINDOW w AS (PARTITION BY a)) x",
        "WITH x AS (SELECT a, count(*) OVER w AS n FROM t WINDOW w AS (PARTITION BY a))"
        " SELECT a, count(*) OVER w AS m FROM x WINDOW w AS (ORDER BY a)",
        "SELECT a, count(*) AS n FROM (SELECT a, row_number() OVER (ORDER BY a) AS r FROM t) x"
        " GROUP BY a ORDER BY count(*), a",
        "WITH x AS (SELECT a, max(c) OVER (PARTITION BY a) AS m FROM t)"
        " SELECT a, max(m) AS n FROM x GROUP BY a ORDER BY max(m), a",
    ],
)
def test_a_nested_querys_windows_are_its_own(spark, query: str) -> None:
    """The outer SELECT judged them by its own WINDOW and GROUP BY, and refused
    what Spark runs (#5431)."""
    assert sorted(_lean_rows(query, TABLES), key=str) == sorted(
        _spark_rows(spark, query, TABLES), key=str
    )


@pytest.mark.parametrize(
    ("query", "says"),
    [
        ("SELECT * EXCEPT (bb) FROM t", "did you mean 'b'"),
        ("SELECT t.* EXCEPT (v) FROM t JOIN u ON t.a = u.k", "no column v"),
        ("SELECT * EXCEPT (zz) FROM t JOIN u ON t.a = u.k", "no column zz"),
        ("WITH q AS (SELECT a FROM t) SELECT * EXCEPT (b) FROM q", "no column b"),
        ("SELECT * EXCEPT (b) FROM (SELECT * EXCEPT (b) FROM t) s", "no column b"),
        ("SELECT * EXCEPT (a, a) FROM t", "lists a twice"),
    ],
)
def test_a_name_except_does_not_find_is_refused(spark, query: str, says: str) -> None:
    """Spark rejects each, UNRESOLVED_COLUMN or EXCEPT_OVERLAPPING_COLUMNS; the
    lift left a misspelt column in the output (#5408)."""
    put_tables(TABLES, spark)
    with pytest.raises(Exception, match="UNRESOLVED_COLUMN|EXCEPT_OVERLAPPING_COLUMNS"):
        spark.sql(query).collect()
    with pytest.raises(Unsupported, match=says):
        lift_spark(query, SCHEMAS)


def test_an_order_by_takes_a_subquerys_aggregate_and_no_window(spark) -> None:
    """spark-window-analysis: Spark rejects a window function in an ORDER BY, and beside
    one in the SELECT the query's own aggregate; it runs a subquery's (#5437)."""
    head = "SELECT a, row_number() OVER (ORDER BY a) AS r FROM t GROUP BY a ORDER BY "
    query = head + "(SELECT count(*) FROM u), r"
    assert _lean_rows(query, TABLES) == _spark_rows(spark, query, TABLES)
    put_tables(TABLES, spark)
    for query, says in (
        (head + "count(*), a", "in the ORDER BY of a GROUP BY query"),
        (head + "rank() OVER (ORDER BY count(*)), a", "a window function in an ORDER BY"),
        (head + "first_value(a) IGNORE NULLS OVER (ORDER BY a)", "a window function in an"),
        ("SELECT a FROM t ORDER BY row_number() OVER (ORDER BY a, b, c)", "a window function in"),
        ("SELECT a FROM t UNION SELECT k FROM u ORDER BY max(a) OVER ()", "a window function in"),
    ):
        with pytest.raises(Exception, match="UNSUPPORTED_EXPR_FOR_OPERATOR"):
            spark.sql(query).collect()
        with pytest.raises(Unsupported, match=says):
            lift_spark(query, SCHEMAS)


#: A column without a type, Spark's void.
VOID = "(SELECT a, NULL AS n FROM t)"


@pytest.mark.parametrize(
    "query",
    [
        "SELECT a, {} AS n FROM t EXCEPT SELECT a, {} AS n FROM t",
        "SELECT a, {} AS n FROM t INTERSECT SELECT a, {} AS n FROM t",
        "SELECT x.a FROM (SELECT a, {} AS n FROM t) x"
        " JOIN (SELECT a, {} AS n FROM t) y ON x.a <=> y.a AND x.n <=> y.n",
        "SELECT a FROM (SELECT a, {} AS n FROM t) x"
        " WHERE EXISTS (SELECT 1 FROM (SELECT a, {} AS n FROM t) y WHERE x.n <=> y.n)",
        *(
            "SELECT x.a, y.a AS b FROM (SELECT a, {} AS n FROM t) x"
            f" JOIN (SELECT a, {{}} AS n FROM t) y ON {condition}"
            for condition in (
                "NOT (x.n IS DISTINCT FROM y.n)",
                "x.n = y.n OR (x.n IS NULL AND y.n IS NULL)",
                "(y.n IS NULL AND x.n IS NULL) OR NOT (y.n <> x.n)",
            )
        ),
    ],
)
def test_an_equality_of_two_untyped_null_columns_is_refused(spark, query: str) -> None:
    """spark-void-equality, SP-13: Spark matches none of their NULLs, and with a type on
    one side it gives SQL's rows, as the lift does."""
    typed = query.format("CAST(NULL AS INT)", "NULL")
    right = _spark_rows(spark, typed, TABLES)
    assert sorted(_lean_rows(typed, TABLES), key=str) == sorted(right, key=str)
    for null in ("NULL", "CASE WHEN a > 99 THEN NULL END"):
        bare = query.format(null, null)
        assert sorted(_spark_rows(spark, bare, TABLES), key=str) != sorted(right, key=str)
        with pytest.raises(Unsupported, match="CAST\\(NULL AS"):
            lift_spark(bare, SCHEMAS)


@pytest.mark.parametrize(
    "query",
    [
        f"SELECT * FROM {VOID} UNION SELECT * FROM {VOID}",
        f"SELECT n, count(*) AS c FROM {VOID} x GROUP BY n",
        f"SELECT a, n <=> NULL AS r FROM {VOID} x",
        f"SELECT count(*) AS c FROM {VOID} x JOIN {VOID} y ON x.n IS NULL AND y.n IS NULL",
    ],
)
def test_other_uses_of_an_untyped_null_column_are_sparks(spark, query: str) -> None:
    assert sorted(_lean_rows(query, TABLES), key=str) == sorted(
        _spark_rows(spark, query, TABLES), key=str
    )


@pytest.mark.parametrize("function", ["rank", "dense_rank", "percent_rank"])
def test_a_ranks_arguments_say_nothing(spark, function: str) -> None:
    """Spark takes them and ranks by the window's ORDER BY; 0.12.0 read them so."""
    for query in (
        f"SELECT a, {function}(c) OVER (ORDER BY a, b, c) AS r FROM t",
        # The aggregate groups the query: one row.
        f"SELECT {function}(count(*)) OVER (ORDER BY 1) AS r FROM t",
        f"SELECT a, {function}(max(c)) OVER (ORDER BY a) AS r FROM t GROUP BY a",
    ):
        assert sorted(_lean_rows(query, TABLES), key=str) == sorted(
            _spark_rows(spark, query, TABLES), key=str
        )
    with pytest.raises(Unsupported, match="zz"):
        lift_spark(f"SELECT {function}(zz) OVER (ORDER BY a) AS r FROM t", SCHEMAS)
    # Spark evaluates the argument, so a division in it can raise.
    for argument in ("ORDER BY c", "a / 0", "DISTINCT a"):
        with pytest.raises(Unsupported, match="its own ORDER BY"):
            lift_spark(f"SELECT {function}({argument}) OVER (ORDER BY a) AS r FROM t", SCHEMAS)


def test_a_timestamp_declared_by_its_name_is_in_microseconds() -> None:
    """`TIMESTAMP_NTZ` and `TIMESTAMP` say no precision, and a constant beside them has one."""
    schema = ibis.schema({"d": "date", "n": "timestamp", "z": "timestamp('UTC')"})
    query = (
        "SELECT coalesce(d, n) AS q FROM t WHERE z >= '2024-01-01 00:00:00Z' AND n > d"
        " AND n = CAST(d AS TIMESTAMP_NTZ) AND CAST(z AS TIMESTAMP_LTZ) = z"
    )
    assert lift_spark(query, {"t": schema}).schema["q"] == ibis.dtype("timestamp(6)")


@pytest.mark.parametrize("shape", [s for s in NAME_QUERIES if s not in {"exclude"}])
@pytest.mark.parametrize("name", ODD_NAMES)
def test_an_odd_name_is_only_a_name(name: str, shape: str) -> None:
    """SQLGlot parses the names of its schema, and read `$id` as `id` (#6359).
    The shapes left out are refused under any name."""
    assert_names_are_only_names(lambda q, s: lift_spark(q, s, "portable"), "spark", name, shape)


def test_a_full_join_reads_beside_an_unused_list_of_an_opaque_type() -> None:
    """#6911: the left side's opaque columns can't take the NULLs of an unmatched row."""
    tables = {
        "l": {"id": "int64", "bs": "array<binary>", "ms": "array<map<string, int64>>"},
        "b": {"id": "int64", "w": "int64"},
    }
    query = "SELECT {} FROM l FULL JOIN b ON l.id = b.id"
    report = sv.verify(query.format("l.id, b.w"), tables=tables, dialect="spark")
    assert report.verdict == sv.Verdict.PROVED
    with pytest.raises(
        Unsupported, match="l.bs gives array<binary>, which is not read in Spark SQL"
    ):
        sv.verify(query.format("l.bs, b.w"), tables=tables, dialect="spark")
