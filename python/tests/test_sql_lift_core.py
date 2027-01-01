"""DuckDB SQL through sverify's own lift (`sverify.sql_lift`, #239):
`sv.sql(query, dialect="duckdb", semantics=...)`, its two profiles, its
refusals, and the eval and round-trip checks (`sverify_dev.lift`). This file: logic,
comparisons, arithmetic, numeric functions and NULLs, and `sv.sql` itself;
the other areas are in `test_sql_lift_<area>.py`."""

import json
import re
import subprocess
import sys
from typing import Any

import duckdb
import ibis
import ibis.expr.datatypes as dt
import numpy as np
import pyarrow as pa
import pytest

import sverify as sv
from _pipelines import arrow_table as table
from _pipelines import rows
from _sql_lift import CUSTOMER_ROWS, CUSTOMERS, ORDER_ROWS, ORDERS, SCHEMAS, TABLES
from sverify._lean_eval import lean_values
from sverify.engine import run_checker
from sverify.engines import UnsupportedError
from sverify.errors import VerificationError
from sverify.io import StaticSource
from sverify.plan_json import Unsupported as Refused
from sverify.sql_lift import DUCKDB, PORTABLE
from sverify.testing import LeanRaised
from sverify_dev import catalogue, slt
from sverify_dev.lift import check, duckdb_result, order_keys, same_rows, score
from sverify_duckdb.sql import lift_duckdb as lift

pytestmark = pytest.mark.backend("duckdb")

#: Queries of the subset, each through the eval and round-trip checks.
QUERIES = [
    "SELECT id, amount * 2 AS a2, qty + 1 AS q1, -amount AS neg FROM orders WHERE amount > 1",
    "SELECT id, amount / 2 AS half, amount // 2 AS q, amount % 3 AS m FROM orders",
    "SELECT id, amount / qty AS r, price / 2 AS p FROM orders",
    "SELECT id FROM orders WHERE price > 1.5 AND qty BETWEEN 2 AND 4 OR customer IS NULL",
    "SELECT id FROM orders WHERE NOT (customer IN ('ada', 'cy')) AND customer IS NOT NULL",
    # DuckDB's `if(c, a, b)` is a CASE with one branch (#328).
    "SELECT id, if(qty > 3, 'big', 'small') AS k, if(qty IS NULL, 0, price / qty) AS p FROM orders",
    "SELECT id, CASE WHEN qty > 3 THEN 'big' WHEN qty IS NULL THEN NULL ELSE 'small' END AS k,"
    " CASE qty WHEN 3 THEN 1.5 ELSE 2 END AS c, coalesce(qty, 0) AS z FROM orders",
    "SELECT id, cost * cost AS c2, cost + 1 AS c1, cost * 2 AS cd, cost > 3.5 AS big FROM orders",
    "SELECT 1 + 1 AS two, 7 // 2 AS q, 1 // 1 AS one",
    # A BETWEEN of a BETWEEN: the operand is bound once (#2338).
    "SELECT id, (((qty BETWEEN 1 AND 3)::INT BETWEEN 0 AND 1)::INT BETWEEN 0 AND 2) AS b,"
    " ((price + 1 BETWEEN 0 AND 5)::INT + qty BETWEEN 2 AND 6) AS c FROM orders",
    "SELECT (((1 BETWEEN 0 AND 2)::INT BETWEEN 0 AND 2)::INT BETWEEN 0 AND 2) AS nested",
    # IS [NOT] TRUE/FALSE, never NULL: COALESCE of the test (#177).
    "SELECT id, (qty > 2) IS TRUE AS t, (qty > 2) IS NOT TRUE AS nt,"
    " (price > 1.5) IS FALSE AS f, (price > 1.5) IS NOT FALSE AS nf FROM orders",
    # Numbers: DuckDB's `power` and elementary functions are of doubles; its
    # `greatest`/`least` leave NULLs out; `log(x)` is base 10.
    "SELECT id, power(amount, 2) AS p, amount ** 2 AS q, abs(qty) AS a, abs(price) AS af,"
    " sign(price) AS s, isnan(price) AS n FROM orders",
    "SELECT id, round(price) AS r, round(price, 1) AS r1, floor(price) AS f, ceil(price) AS c,"
    " floor(qty) AS fq, round(qty) AS rq FROM orders",
    "SELECT id, greatest(amount, qty, 4) AS g, least(amount, qty) AS l, nullif(amount, 0) AS z,"
    " qty IS DISTINCT FROM 3 AS d, qty IS NOT DISTINCT FROM NULL AS nn FROM orders",
    "SELECT id, sqrt(amount + 1) AS s, ln(amount + 1) AS l, log(amount + 1) AS lg,"
    " log2(amount + 1) AS l2, log(3, amount + 1) AS lb, exp(qty) AS e, sin(price) AS si"
    " FROM orders",
    # `radians` and `degrees` multiply by DuckDB's constants (#1938).
    "SELECT id, radians(price) AS r, degrees(price) AS d, radians(qty) AS rq FROM orders",
    # Integer `/` by zero is DuckDB's `±inf` (an integer zero has one sign); a double's
    # raises under every semantics (D76).
    "SELECT id, amount / 0 AS inf FROM orders",
    # The written plan's division of two double literals (#96, fixed with #335).
    "SELECT 7 / 2 AS h",
    # Nested double arithmetic: its operands are bound to columns first (#1952),
    # and under a CASE they are not.
    "SELECT id, price / NULLIF(qty, 0) / NULLIF(amount, 0) * price - price + qty AS x,"
    " CASE WHEN qty > 2 THEN price / qty / NULLIF(amount, 0) ELSE 0 END AS y FROM orders",
]


@pytest.mark.parametrize("query", QUERIES)
def test_eval_and_round_trip(query):
    # A: DuckDB on the SQL, and Lean on the lifted plan. C: DuckDB on the
    # plan Lean writes back.
    result = check(query, TABLES)
    assert result.ok, f"{result.stage}: {result.detail}"


@pytest.mark.parametrize("query", [q for q in QUERIES if isinstance(q, str)])
def test_the_reference_lift_is_checked_too(query):
    plan = json.dumps(lift(query, SCHEMAS, "portable").plan)
    code, out, err = run_checker((), plan)
    assert code == 0, err or out


def test_the_checks_compare_order_by_keys_in_order():
    # #3096: under an ORDER BY the checks compared bags, and missed a flipped
    # DESC or NULLS order. Rows that tie on the keys may still come either way.
    t = pa.table({"a": [1, 1, 2, None], "b": ["x", "y", "z", "w"]})
    query = "SELECT a, b FROM t ORDER BY a NULLS LAST"
    keys = order_keys(query, ["a", "b"])
    assert keys == [0]
    run = duckdb_result(query, {"t": t})
    tied = duckdb_result(query + ", b DESC", {"t": t})
    flipped = duckdb_result("SELECT a, b FROM t ORDER BY a DESC NULLS FIRST", {"t": t})
    fmt = slt.Formatter()
    assert same_rows(run, tied, keys, fmt)
    assert not same_rows(run, flipped, keys, fmt)
    assert same_rows(run, flipped, None, fmt)


#: A comparison with a dialect's name: `== "duckdb"`, `in ("spark", …)`, `.read != …`.
_DIALECT_BRANCH = re.compile(
    r"""(==|!=|\bin)\s*[\(\[{]?\s*["'](duckdb|spark|polars|snowflake)["']"""
    r"""|\.(read|title)\s*(==|!=)"""
)


def test_the_shared_lift_branches_on_no_dialect_name():
    """Every dialect fact the lift reads comes from its `Surface` and profiles
    (#866, ruling 288 F3): no line of the shared lift tests a dialect's name."""
    from pathlib import Path

    import sverify.sql_lift

    found = [
        f"{p.name}:{n}: {line.strip()}"
        for p in sorted(Path(sverify.sql_lift.__file__).parent.glob("*.py"))
        for n, line in enumerate(p.read_text().splitlines(), 1)
        if _DIALECT_BRANCH.search(line)
    ]
    assert not found, found


def test_the_profiles_differ_only_in_what_functions_do():
    fields = DUCKDB.__dataclass_fields__
    assert {f for f in fields if getattr(DUCKDB, f) != getattr(PORTABLE, f)} == {
        "name",
        "min_mod_neg_one",
        "domain_error",
        "log_zero",
        "corr_degenerate",
    }


def options(plan: dict, name: str) -> list[list[dict]]:
    """The options of each call of `name` in `plan`."""
    anchors = {
        e["extensionFunction"]["functionAnchor"]
        for e in plan["extensions"]
        if e["extensionFunction"]["name"] == name
    }
    found = []

    def walk(j):
        if isinstance(j, dict):
            f = j.get("scalarFunction")
            if f is not None and f["functionReference"] in anchors:
                found.append(f.get("options", []))
            for v in j.values():
                walk(v)
        elif isinstance(j, list):
            for v in j:
                walk(v)

    walk(plan)
    return found


def test_division_states_its_meaning():
    query = "SELECT amount / qty AS r, amount // qty AS q FROM orders"
    duck, ref = (lift(query, SCHEMAS, s).plan for s in ("duckdb", "portable"))
    zero = {"name": "on_division_by_zero"}
    # `/` of integers gives a double: by zero DuckDB gives NaN or ±inf, which the
    # lift writes as branches of its own (D76), so its division keeps the
    # default, an error, as the reference's proved template does.
    assert options(duck, "divide")[0] == []
    assert options(ref, "divide")[0] == []
    # `//` divides integers, and raises by zero in both.
    for plan in (duck, ref):
        assert {**zero, "preference": ["ERROR"]} in options(plan, "divide")[1]
    assert lift(query, SCHEMAS).schema == ibis.schema({"r": "float64", "q": "int64"})


def test_double_division_states_ieee_under_duckdb():
    """`/` of doubles states `on_division_by_zero = IEEE` under DuckDB's semantics,
    which raises at a zero divisor as `ERROR` does (D76, #2787); `∞ / ∞` stays
    DuckDB's NaN there."""
    query = "SELECT CAST(amount AS DOUBLE) / CAST(qty AS DOUBLE) AS r FROM orders"
    duck, ref = (lift(query, SCHEMAS, s).plan for s in ("duckdb", "portable"))
    zero = {"name": "on_division_by_zero"}
    assert options(duck, "divide") == [[{**zero, "preference": ["IEEE"]}]]
    assert options(ref, "divide") == [[]]


def test_nested_double_arithmetic_lifts_to_a_linear_plan():
    # Each double operation's template names its operands several times; the
    # lift binds a nested operand to a column, so every further division adds
    # the same size (#1952). Copied, the plan grew fourfold per division.
    def size(n: int) -> int:
        query = "SELECT " + " / ".join(f"c{i}" for i in range(n)) + " AS s FROM t"
        schema = ibis.schema({f"c{i}": "float64" for i in range(n)})
        return len(json.dumps(lift(query, {"t": schema}, "duckdb").plan))

    assert size(12) - size(11) <= 1.1 * (size(5) - size(4))


#: A BETWEEN whose operand or bound divides by `y`, written so that the lift
#: binds the division below the SELECT list (#2338) or leaves it in place, under
#: a `CASE` that every row takes.
BETWEEN_DIVISIONS = [
    "x BETWEEN 1 // y AND 2",
    "(1 // y) BETWEEN 0 AND 2",
    "((1 // y) BETWEEN 0 AND 2)::INT BETWEEN 0 AND 1",
    "CASE WHEN x IS NOT NULL THEN (1 // y) BETWEEN 0 AND 2 END",
]


def _duckdb_and_lean(query: str, rows: list[tuple]) -> tuple[list | None, list | None]:
    """The values of `query` over `t(x, y)` in DuckDB and in the Lean evaluator
    of the lifted plan; None where it raises."""
    table = pa.table({"x": [r[0] for r in rows], "y": [r[1] for r in rows]})
    try:
        expected: list | None = duckdb_result(query, {"t": table}).column("b").to_pylist()
    except duckdb.Error:
        expected = None
    plan = json.dumps(lift(query, {"t": ibis.Schema.from_pyarrow(table.schema)}).plan)
    inlined = json.dumps(slt._typed_inline(json.loads(plan), {"t": rows}))
    try:
        got: list | None = [r[0] for r in lean_values(inlined)]
    except LeanRaised:
        got = None
    return expected, got


@pytest.mark.parametrize("operand", BETWEEN_DIVISIONS)
def test_a_division_by_zero_in_a_between_raises_shared_or_in_place(operand):
    """A divisor of zero raises in DuckDB and in Lean whether the lift binds the
    division to a column or writes it in place; the other rows agree (#2338)."""
    query = f"SELECT {operand} AS b FROM t"
    zero = _duckdb_and_lean(query, [(1, 1), (5, 0)])
    assert zero == (None, None), query
    ok = _duckdb_and_lean(query, [(1, 1), (5, 2), (None, 1)])
    assert ok[0] is not None and ok[0] == ok[1], query


@pytest.mark.parametrize(
    "rows",
    [[(1, 0), (2, 0)], [(-1, 0), (-2, 0)], [(1, 0), (-1, 0), (None, 0)], [(-1, 1), (3, 1)]],
    ids=["lower passes", "lower is false", "mixed, with NULL", "no zero divisor"],
)
def test_a_division_by_zero_in_the_upper_bound_agrees_with_duckdb(rows):
    """The upper bound is lifted without sharing (#2339): it is not bound below
    the SELECT list, where it would be evaluated on rows the `AND` may not reach.
    DuckDB and Lean give the same answer on every row set. Both raise by a zero
    divisor even where the lower comparison is FALSE (neither short-circuits)."""
    query = "SELECT x BETWEEN 0 AND 1 // y AS b FROM t"
    duck, lean = _duckdb_and_lean(query, rows)
    assert duck == lean
    assert (duck is None) == any(y == 0 for _, y in rows)


def test_nested_double_arithmetic_checks_quickly():
    # The check end to end, in a subprocess with a timeout: six divisions took
    # 193 s before #1952, ten now take a few seconds.
    script = (
        "import ibis, sverify as sv\n"
        "cols = {f'c{i}': 'float64' for i in range(10)}\n"
        "sv.verify('SELECT ' + ' / '.join(cols) + ' AS s FROM t',"
        " tables={'t': ibis.table(cols, name='t')}, semantics='duckdb', on_inferred='warn')\n"
    )
    subprocess.run([sys.executable, "-c", script], check=True, timeout=120)


def _nested_between(depth: int) -> str:
    q = "qty"
    for _ in range(depth):
        q = f"({q} BETWEEN 0 AND 2)::INT"
    return f"SELECT {q} AS c FROM orders"


def test_nested_between_lifts_to_a_linear_plan():
    # A BETWEEN names its operand in both bounds; the lift binds it to a column
    # once, so every further level adds the same size (#2338). Copied, the plan
    # doubled per level, and 30 levels were about 2^24 times 6.
    def size(n: int) -> int:
        return len(json.dumps(lift(_nested_between(n), SCHEMAS).plan))

    assert size(12) - size(11) <= 1.1 * (size(5) - size(4))
    assert size(30) < 100_000


def test_nested_between_checks_quickly():
    # The check end to end, in a subprocess with a timeout: ten levels did not
    # finish in 100 s before #2338.
    script = (
        "import ibis, sverify as sv\n"
        "q = 'qty'\n"
        "for _ in range(12):\n"
        "    q = f'({q} BETWEEN 0 AND 2)::INT'\n"
        "sv.verify(f'SELECT {q} AS c FROM t', tables={'t': ibis.table({'qty': 'int32'}, name='t')},"
        " semantics='duckdb', on_inferred='warn')\n"
    )
    subprocess.run([sys.executable, "-c", script], check=True, timeout=120)


def test_constants_compared_with_a_narrow_column_take_its_type():
    """`v >= -127` on a TINYINT compares `v` itself, as DuckDB binds it, so
    a contract's precondition bounds the column (#616); a constant that does
    not fit casts the column."""
    plan = lift(
        "SELECT * FROM t WHERE v >= -127 AND v < 300", {"t": ibis.schema({"v": "int8"})}
    ).plan
    cond = plan["relations"][0]["root"]["input"]["filter"]["condition"]
    fits, wide = (
        a["value"]["scalarFunction"]["arguments"] for a in cond["scalarFunction"]["arguments"]
    )
    assert fits[0]["value"] == {
        "selection": {"directReference": {"structField": {"field": 0}}, "rootReference": {}}
    }
    assert fits[1]["value"] == {"literal": {"i8": -127}}
    assert "cast" in wide[0]["value"] and wide[1]["value"] == {"literal": {"i32": 300}}


def test_duckdb_types_literals_and_decimals_its_own_way():
    schema = lift(
        "SELECT 1 AS i, 3000000000 AS b, 1.5 AS d, 1e3 AS f, qty + 1 AS q,"
        " cost * cost AS c2, cost + cost AS c1 FROM orders",
        SCHEMAS,
    ).schema
    assert schema == ibis.schema(
        {
            "i": "int32",
            "b": "int64",
            "d": "decimal(2, 1)",
            "f": "float64",
            "q": "int32",
            # DuckDB: a product of two decimals of up to 18 digits has 18.
            "c2": "decimal(18, 4)",
            "c1": "decimal(16, 2)",
        }
    )


@pytest.mark.parametrize(
    ("query", "message"),
    [
        ("SELECT my_udf(id) FROM orders", "unknown function my_udf"),
        # #328: DuckDB 2.0 has no `iff`, and its `if` takes three arguments.
        ("SELECT iff(id > 1, 1, 0) FROM orders", "unknown function iff"),
        ("SELECT if(id > 1, 1) FROM orders", "takes three arguments"),
        # Literals SQLGlot reads otherwise.
        ("SELECT 1__2", "underscore not between two digits"),
        ("SELECT 1._5", "underscore not between two digits"),
        ("SELECT nope FROM orders", "cannot resolve"),
        ("SELECT 170141183460469231731687303715884105727 AS h", "HUGEINT"),
        ("SELEC id FROM orders", "cannot parse"),
        # `IN` over a map, not a list of values (#626): it was FALSE.
        ("SELECT 'my_key' IN map(['my_key'], ['my_value']) AS res", "a list or map"),
        # DuckDB's top-n `min(x, n)`, a list: SQLGlot 30.35 reads `n` as `count`.
        ("SELECT min(id, 2) FROM orders", "takes one argument"),
        ("SELECT max(id, 2) FROM orders", "takes one argument"),
    ],
)
def test_refusals_say_what(query, message):
    with pytest.raises(Refused, match=message):
        lift(query, SCHEMAS)


#: A table for the precedence of IS beside a comparison (SG-14).
_FLAGS = {
    "t": pa.table(
        {
            "a": pa.array([1, -7, None], pa.int64()),
            "b": pa.array([2, 2, 5], pa.int64()),
            "c": pa.array([True, False, None]),
        }
    )
}


#: The SG-14 conditions whose DuckDB reading compares an integer with a
#: boolean, `a IS DISTINCT FROM (b = false)`, with the comparison's name.
_INT_BESIDE_A_BOOLEAN = {
    "a IS DISTINCT FROM b = false": "equal",
    "a IS NOT DISTINCT FROM b < c": "lt",
}


@pytest.mark.parametrize(
    "condition",
    [
        "c = c IS NULL",
        "c <> c IS NOT NULL",
        "c = c IS TRUE",
        "c = c ISNULL",
        "c = c IS DISTINCT FROM c",
        "a IS DISTINCT FROM b = false",
        "a IS NOT DISTINCT FROM b < c",
        "c IS DISTINCT FROM a IN (1, 3)",
        "c IS DISTINCT FROM a BETWEEN 0 AND 2",
        "NOT c = c IS NULL",
        "c = NOT c IS NULL AND c = c IS NOT NULL",
        # A closed IS whose first value a comparison to its left takes: SQLGlot
        # binds `<` tighter than `<>`, `d <> ((c IS NULL) < c)` (review of #2666).
        "c <> c IS NULL < c",
        "c = c ISNULL < c",
        "NULL <> c NOTNULL < c",
        "NOT true <> NULL IS TRUE < false",
    ],
)
def test_is_beside_a_comparison_binds_as_duckdb_does(condition):
    """SQLGlot binds IS looser than a comparison, as DuckDB does (SG-14's IS
    half, fixed in 30.24 by tobymao/sqlglot#8676): `c = c IS NULL` is
    `(c = c) IS NULL`, and the lift means what DuckDB computes."""
    query = f"SELECT {condition} AS r FROM t"
    result = check(query, _FLAGS)
    if condition in _INT_BESIDE_A_BOOLEAN:
        # DuckDB's reading compares an integer with a boolean, which the lift
        # refuses however it is written.
        assert result.stage == "lift", result.detail
        op = _INT_BESIDE_A_BOOLEAN[condition]
        assert f"{op} of int64, boolean is not supported" in result.detail
    else:
        assert result.ok, result.detail


@pytest.mark.parametrize(
    "condition",
    [
        "(c = c) IS NULL",
        "c = (c IS NULL)",
        "(a IS DISTINCT FROM b) = c",
        "a IS NULL = c",
        "a + 1 IS NULL",
        "a IN (1, 3) IS NULL",
        "c IN (a IS NULL)",
        "a IS DISTINCT FROM b",
        # A prefix NOT: `c = NOT (c IS NULL)` to both (parser.test).
        "c = NOT c IS NULL",
        "c = NOT c IS DISTINCT FROM NULL",
        "c = NOT c IS NULL OR a IS NOT NULL",
        "false < NOT c IS NULL = c",
    ],
)
def test_is_written_in_parentheses_means_what_duckdb_computes(condition):
    """The forms SG-14's refusal keeps: parenthesised, or read alike by
    SQLGlot and DuckDB, through the eval and round-trip checks."""
    result = check(f"SELECT {condition} AS r FROM t", _FLAGS)
    assert result.ok, result.detail


@pytest.mark.parametrize("dialect", ["duckdb", "spark"])
@pytest.mark.parametrize(
    "text",
    [
        "NOT c IS NULL || 'x'",
        "NOT c IS NOT NULL || ''",
        "NOT a + 1 IS NULL || 'x'",
        "c AND NOT c IS NULL || 'x' = 'truex'",
        "CASE WHEN NOT c IS NULL || '' THEN 1 END",
    ],
)
def test_not_before_a_predicate_and_a_concatenation_is_refused(text, dialect):
    """`NOT` takes all of `c IS NULL || 'x'` in DuckDB, and SQLGlot gives it
    `c IS NULL` alone (SG-21, #6929)."""
    tables = {"t": ibis.table({"a": "int64", "c": "boolean"}, name="t")}
    with pytest.raises(UnsupportedError, match="takes the NOT with its first operand alone") as e:
        sv.sql(f"SELECT {text} AS r FROM t", dialect=dialect, tables=tables)
    form = "(NOT c IS NULL) || 'x'"  # the hint's
    assert form.replace("c", "b") in str(e.value)
    if dialect == "duckdb":  # Spark SQL's front end reads no strings yet (#3499)
        sv.sql(f"SELECT {form} AS r FROM t", dialect=dialect, tables=tables)


@pytest.mark.parametrize(
    "condition",
    [
        "(NOT c IS NULL) || 'x'",
        "'x' || (NOT c IS NULL)",
        "NOT c IS NULL AND a || 'x' = '1x'",
        "NOT (c IS NULL) = c",
        "c IS NOT NULL IS NULL",
    ],
)
def test_not_beside_a_concatenation_reads_with_parentheses(condition):
    result = check(f"SELECT {condition} AS r FROM t", _FLAGS)
    assert result.ok, result.detail


def _parenthesised(tree: Any) -> Any:
    """`tree` with every operand that is not a name or a literal in parentheses:
    SQLGlot's reading written so that DuckDB cannot read it otherwise."""
    import sqlglot.expressions as sge

    leaves = (sge.Column, sge.Literal, sge.Boolean, sge.Null, sge.Identifier)
    tree = tree.copy()
    for node in list(tree.walk()):
        if not isinstance(node, sge.Not | sge.Binary | sge.Predicate):
            continue
        for key, child in list(node.args.items()):
            if isinstance(child, sge.Expr) and not isinstance(child, leaves):
                node.set(key, sge.Paren(this=child))
    return tree


def test_what_the_lift_keeps_of_is_beside_a_comparison_reads_as_duckdb_does():
    """Random unparenthesised text of IS, comparisons, NOT, AND and OR over two
    booleans: whatever `parse` keeps, SQLGlot's reading of it, fully
    parenthesised, gives on DuckDB what the text gives, over all nine rows
    (SG-14; the review of #2666 found `c <> c IS NULL < c` this way)."""
    import random

    from sverify.sql_lift import parse, reading
    from sverify_duckdb.sql import DUCKDB_SQL

    atoms = ["c", "d", "NULL", "true", "false"]
    infix = ["=", "<>", "<", ">=", "IS DISTINCT FROM", "IS NOT DISTINCT FROM", "AND", "OR"]
    postfix = ["IS NULL", "IS NOT NULL", "IS TRUE", "IS NOT FALSE", "ISNULL", "NOTNULL"]
    con = duckdb.connect()
    con.execute(
        "CREATE TABLE t AS SELECT * FROM (VALUES (true, true), (true, false), (true, NULL),"
        " (false, true), (false, false), (false, NULL), (NULL, true), (NULL, false),"
        " (NULL, NULL)) v(c, d)"
    )
    schemas = {"t": ibis.schema({"c": "boolean", "d": "boolean"})}
    rng = random.Random(2663)
    kept = 0
    for _ in range(3000):
        words = []
        for _ in range(rng.randint(2, 4)):
            words += ["NOT"] * (rng.random() < 0.25) + [rng.choice(atoms)]
            while rng.random() < 0.35:
                words.append(rng.choice(postfix))
            words.append(rng.choice(infix))
        query = f"SELECT {' '.join(words[:-1])} AS r FROM t"
        try:
            want = con.sql(query + " ORDER BY rowid").fetchall()
        except duckdb.Error:
            continue  # DuckDB refuses it too: chained comparisons
        try:
            with reading(DUCKDB_SQL):
                tree = parse(query, schemas)
        except Refused:
            continue
        kept += 1
        written = _parenthesised(tree).sql("duckdb")
        assert con.sql(written + " ORDER BY rowid").fetchall() == want, (query, written)
    assert kept > 500


# --------------------------------------------------------------------------
# sv.sql(..., dialect="duckdb")


def sources():
    orders = StaticSource(table(ORDERS, ORDER_ROWS), version=1, name="orders")
    customers = StaticSource(table(CUSTOMERS, CUSTOMER_ROWS), version=1, name="customers")
    return orders, customers


@sv.transform(
    requires={"orders": ["amount >= 0", "qty > 0"]},
    ensures=["total >= 0", "n >= 1", sv.unique("customer")],
)
def per_customer(orders):
    return sv.sql(
        "SELECT customer, sum(amount) AS total, count(*) AS n, avg(qty) AS avg_qty"
        " FROM orders GROUP BY customer",
        dialect="duckdb",
        tables={"orders": orders},
    )


def test_a_duckdb_sql_node_is_proved_and_runs_on_duckdb():
    with_qty = [r for r in ORDER_ROWS if r[3] is not None]
    orders = StaticSource(table(ORDERS, with_qty), version=1, name="orders")
    node = per_customer(orders)
    node.refresh(engine="duckdb")
    assert (
        per_customer.report is not None
        and per_customer.report.verdict == sv.Verdict.PROVED_WITH_CHECKS
    )
    got = sorted(rows(node), key=repr)
    assert got == sorted([("ada", 5, 2, 3.5), ("cy", 9, 1, 2.0), (None, 2, 1, 7.0)], key=repr)


def test_a_duckdb_sql_step_chains():
    orders, customers = sources()
    step = sv.sql(
        "SELECT o.id, c.region FROM orders o JOIN customers c ON c.name = o.customer",
        dialect="duckdb",
        semantics="portable",
    )
    assert step.dialect == "duckdb" and step.semantics == "portable"
    node = orders.pipe(step, customers=customers)
    node.refresh(engine="duckdb")
    assert sorted(rows(node)) == [(1, "eu"), (2, "us"), (3, "eu")]


def test_an_unproved_ensures_names_the_condition():
    @sv.transform(ensures=["half > 0"])
    def halves(orders):
        return sv.sql(
            "SELECT amount / 2 AS half FROM orders", dialect="duckdb", tables={"orders": orders}
        )

    orders, _ = sources()
    with pytest.raises(VerificationError, match="half > 0"):
        halves(orders)


def test_the_semantics_changes_what_the_contract_can_prove():
    # DuckDB's `inf / inf` is NaN, so it is no error there: the lift's `CASE` gives
    # the NaN, and `verify` sees that it guards the division (#702). A double `/` by
    # a zero raises under both (D76). The reference raises on `inf / inf` too (#257),
    # which `verify` reports. An overflow to `±inf` is the reference's precondition
    # only (#575): DuckDB's semantics allows it.
    t = ibis.table({"a": "float64", "b": "float64"}, name="t")
    duck = sv.sql(
        "SELECT a / b AS ratio FROM t", dialect="duckdb", semantics="duckdb", tables={"t": t}
    )
    ref = sv.sql("SELECT a / b AS ratio FROM t", dialect="duckdb", tables={"t": t})
    assert {i.kind for i in sv.verify(duck, on_inferred="off").issues} == {"division by zero"}
    assert "domain error" in [i.kind for i in sv.verify(ref, on_inferred="off").issues]
    assert "overflow to infinity" in [i.kind for i in sv.verify(ref, on_inferred="off").issues]
    assert any("zero" in str(i) for i in sv.verify(ref, on_inferred="off").issues)


def test_sql_checks_dialect_and_semantics():
    t = ibis.table({"a": "int64"}, name="t")
    with pytest.raises(ValueError, match="dialect must be 'duckdb'"):
        sv.sql("SELECT a FROM t", dialect="postgres", tables={"t": t})
    with pytest.raises(ValueError, match="semantics must be"):
        sv.sql("SELECT a FROM t", dialect="duckdb", semantics="spark", tables={"t": t})  # type: ignore[call-overload]
    # 1.0 keeps no synonym (#2081): the refusal names the new name.
    with pytest.raises(ValueError, match="'reference' is called 'portable' since 1.0"):
        sv.sql("SELECT a FROM t", semantics="reference", tables={"t": t})  # type: ignore[call-overload]
    with pytest.raises(UnsupportedError, match="unknown function"):
        sv.sql("SELECT my_udf(a) FROM t", dialect="duckdb", tables={"t": t})


def test_sql_uses_the_portable_semantics_by_default():
    # #411: DuckDB's semantics is an explicit opt-in.
    t = ibis.table({"a": "int64"}, name="t")
    op: Any = sv.sql("SELECT a FROM t", tables={"t": t}).op()
    assert (op.dialect, op.semantics) == ("duckdb", "portable")
    assert sv.sql("SELECT a FROM t").semantics == "portable"


def test_verify_states_and_takes_its_semantics():
    # A SQL transformation and SQL conditions follow `verify(semantics=...)`.
    t = ibis.table({"a": "float64", "b": "float64"}, name="t")
    sql = "SELECT a / b AS ratio FROM t"
    ref = sv.verify(sql, tables={"t": t}, on_inferred="off")
    duck = sv.verify(sql, tables={"t": t}, semantics="duckdb", on_inferred="off")
    assert (ref.semantics, duck.semantics) == ("portable", "duckdb")
    assert "semantics: portable" in ref.details().splitlines()
    # A double `/` by a zero raises under both (D76).
    assert any("zero" in str(i) for i in ref.issues)
    assert any("zero" in str(i) for i in duck.issues)
    with pytest.raises(ValueError, match="semantics must be"):
        sv.verify(sql, tables={"t": t}, semantics="sparkk")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="'reference' is called 'portable' since 1.0"):
        sv.verify(sql, tables={"t": t}, semantics="reference")
    # Spark's profile reads Ibis transformations; SQL is DuckDB's.
    with pytest.raises(ValueError, match="semantics='spark' checks Ibis transformations"):
        sv.verify(sql, tables={"t": t}, semantics="spark")


def test_transform_takes_a_semantics():
    @sv.transform(ensures=["a IS NOT NULL OR a IS NULL"], semantics="duckdb")
    def same(t):
        return t.select("a")

    t = ibis.table({"a": "float64"}, name="t")
    assert same.semantics == "duckdb"
    same(t)
    assert same.report is not None and same.report.semantics == "duckdb"


@pytest.mark.skipif(
    not (catalogue.ROOT / "schemas.toml").is_file(),
    reason="catalogue/ of the repository is not here",
)
def test_benchmark_queries_through_the_lift():
    # The #229 score (`python -m sverify_dev.lift`), on SSB's four queries.
    results = score(["ssb"])
    assert len(results) == 4
    assert all(c.ok for c in results.values()), results


# --------------------------------------------------------------------------
# Numbers


def test_a_remainder_of_doubles_runs_with_the_reference_semantics():
    # `sverify_fmod` (#256): C's `fmod`, as DuckDB computes `%` of doubles.
    result = check("SELECT id, price % 2.0 AS m, -price % 4.0 AS n FROM orders", TABLES, "portable")
    assert result.ok, f"{result.stage}: {result.detail}"


@pytest.mark.parametrize(
    "query",
    [
        # NaN by zero and of an infinity, as DuckDB computes them.
        "SELECT id, price % 0 AS z, price % qty AS m, 7.5 % price AS r FROM orders",
        "SELECT id, (amount / 0) % 2 AS i, (amount / 0) / (amount / 0) AS n FROM orders",
        # `log` of 0 is -inf, of a negative NaN.
        "SELECT id, log(price) AS l, log(qty - 3) AS lq, sign(price) AS s, sign(qty) AS sq"
        " FROM orders",
        "SELECT id, greatest(price, -price, 0.5) AS g, least(amount, id) AS l FROM orders",
        # IEEE 754's NaN of `inf - inf`, `0 * inf` and `inf / inf`, where the reference
        # raises (a double `0 / 0` raises under every semantics, D76). The first is
        # `types/float/nan_arithmetic.test:90`.
        "SELECT 'inf'::DOUBLE - 'inf'::DOUBLE ",
        "SELECT 'inf'::DOUBLE - 'inf'::DOUBLE AS s, '-inf'::DOUBLE + 'inf'::DOUBLE AS a,"
        " 'inf'::DOUBLE * 0.0 AS m, 0.0 * '-inf'::DOUBLE AS n,"
        " 'inf'::DOUBLE / 'inf'::DOUBLE AS d",
        "SELECT id, amount / 0 - amount / 0 AS s, amount / 0 + -amount / 0 AS a,"
        " (amount / 0) * (price - price) AS m, amount / 0 + amount / 0 AS i FROM orders",
    ],
)
def test_the_generated_lift_is_duckdbs_with_nan_and_infinities(query):
    # With DuckDB's semantics, these come from Lean's generated lift table
    # (#268), which states NaN and ±inf exactly instead of refusing them.
    result = check(query, TABLES)
    assert result.ok, f"{result.stage}: {result.detail}"


def test_digit_separators_are_read_as_duckdb_reads_them():
    result = check("SELECT 1_000 AS a, 1_000.5 AS b, 2_5e1 AS c", {})
    assert result.ok, f"{result.stage}: {result.detail}"


def test_greatest_and_least_of_many_values_check_fast():
    # #340: GREATEST/LEAST were read as a conditional that copies its first
    # argument at each step, so checking 10 of them ran for minutes. As one
    # operation per pair, 30 check at once and agree with DuckDB.
    import time

    args = ", ".join(f"amount + {i}" for i in range(30))
    query = f"SELECT id, LEAST({args}) AS lo, GREATEST({args}, qty) AS hi FROM orders"
    start = time.monotonic()
    result = check(query, TABLES)
    assert result.ok, f"{result.stage}: {result.detail}"
    assert time.monotonic() - start < 30


def test_an_error_in_a_conjunct_that_is_never_true_may_raise():
    # DuckDB's `signed_cast_repro.test` (#317): the left conjunct overflows on
    # every row, the right one is never TRUE. `Rel.eval` gives NULL, its value
    # if nothing went wrong, and `verify` reports that the plan may raise; the
    # written plan raises, as DuckDB 2.0 does.
    import duckdb
    import pyarrow as pa

    from sverify.engine import connect, run_plan, substrait_json, written_plan

    query = (
        "SELECT 43 - MAX(ALL - 87 + col1) FROM tab2"
        " WHERE col1 * col1 * - CAST(- col2 AS SIGNED) * + - col0 * + - 77 * - col0 IS NOT NULL"
        " AND NOT + col0 BETWEEN 35 * - col2 AND NULL"
    )
    columns = {"col0": [64, 75, 46], "col1": [77, 67, 51], "col2": [40, 58, 23]}
    tab2 = pa.table({k: pa.array(v, pa.int32()) for k, v in columns.items()})
    schema = ibis.Schema.from_pyarrow(tab2.schema)
    for semantics in ("duckdb", "portable"):
        report = sv.verify(query, tables={"tab2": schema}, semantics=semantics, counterexamples=0)
        # The overflow is an issue, or a precondition that rules it out (an
        # INTEGER column's type bounds it, D46): `col1 < 1`, which the data breaks.
        inferred = [str(c) for c in report._inferred.get("tab2", [])]
        assert any("overflow" in str(i) for i in report.issues) or any(
            "col1" in c and "< 1" in c for c in inferred
        ), report
    con = connect()
    con._arrow["tab2"] = tab2
    with pytest.raises(Exception, match="out of range"):
        run_plan(con, written_plan(substrait_json(con, query, semantics="duckdb")))
    db = duckdb.connect()
    db.register("tab2", tab2)
    with pytest.raises(duckdb.OutOfRangeException):
        db.sql(query).fetchall()


DOUBLES = {"t": {"r": "DOUBLE", "p": "DOUBLE", "q": "BIGINT", "g": "BIGINT"}}


@pytest.mark.parametrize("op", ["+", "-", "*", "/"])
def test_duckdb_double_arithmetic_raises_nothing(op):
    """DuckDB gives NaN for `inf - inf`, `0 * inf` and `inf / inf`, and the
    lift writes that NaN as a `CASE` around the operation; `verify` sees
    that the `CASE` guards it (#702). The reference raises there."""
    sql = f"SELECT r {op} p AS y, q {op} p AS z FROM t"
    duck = sv.verify(sql, tables=DOUBLES, semantics="duckdb", counterexamples=0)
    ref = sv.verify(sql, tables=DOUBLES, counterexamples=0)
    assert duck.errors == []
    assert "domain error" in [i.kind for i in ref.errors]


def test_a_guard_on_both_sides_rules_out_the_nan():
    """A `CASE` whose condition is an `AND` leaves its `ELSE` branch with
    alternatives (#702): one side or the other is not TRUE."""
    guarded = "SELECT CASE WHEN r <> 0 AND p <> 0 THEN r * p END AS y FROM t"
    assert sv.verify(guarded, tables=DOUBLES, counterexamples=0).errors == []
    # Only `inf * 0` is ruled out; `0 * inf` still raises in the reference.
    half = (
        "SELECT CASE WHEN (r = 'inf'::DOUBLE OR r = '-inf'::DOUBLE) AND p = 0 THEN 0"
        " ELSE r * p END AS y FROM t"
    )
    assert [i.kind for i in sv.verify(half, tables=DOUBLES, counterexamples=0).errors] == [
        "domain error"
    ]


@pytest.mark.parametrize("expr", ["q * r", "r + p", "r / (p + 1)", "r * 0.125", "(r + p) / 2"])
def test_double_arithmetic_keeps_its_sign(expr):
    """Rounding keeps the sign (#441): a sum or product of non-negative
    doubles, and a quotient of one by a positive one, is at least 0."""
    report = sv.verify(
        f"SELECT {expr} AS y FROM t",
        tables=DOUBLES,
        semantics="duckdb",
        requires={"t": ["q >= 1 AND q <= 10", "r >= 0 AND r <= 10", "p >= 0 AND p <= 10"]},
        ensures=["y >= 0"],
        counterexamples=0,
    )
    assert report.verdict == sv.Verdict.PROVED, report


def test_a_sum_of_non_negative_products_is_non_negative():
    """A dbt `accepted_range(min_value: 0)` on revenue: `sum(qty * price)`
    of non-negative factors (#441, sverify-dbt's sample project)."""
    report = sv.verify(
        "SELECT g, sum(q * r) FILTER (WHERE p > 1) AS revenue FROM t GROUP BY g",
        tables=DOUBLES,
        semantics="duckdb",
        requires={"t": ["q >= 1 AND q <= 1000", "r >= 0 AND r <= 10000"]},
        ensures=["revenue IS NULL OR revenue >= 0"],
        counterexamples=0,
    )
    # Proved under the reference; DuckDB's own verdict, the report's (ruling 375),
    # leaves it open on the sum's order, which cannot make a sum of non-negative
    # doubles negative: a reads gap, owed as absorber work (ruling 375 A2).
    assert report.meaning is not None and report.meaning._portable, report
    assert report.ensures[0].reason == "profile_open", report


# -- an integer literal next to a narrow integer column (#1484) ----------------

_WIDTHS = {"int8": "TINYINT", "int16": "SMALLINT", "int32": "INTEGER", "int64": "BIGINT"}
# `nullif` is typed as its first argument, not by the literal (the next PR).
_LITERAL_QUERIES = [
    "v + {L}",
    "{L} - v",
    "v * {L}",
    "v % {L}",
    "v // {L}",
    "coalesce(v, {L})",
    "greatest(v, {L})",
    "CASE WHEN v > 0 THEN v ELSE {L} END",
]
_LITERALS = [127, 128, -128, -129, 32767, 32768, 2**31 - 1, 2**31]


def _narrow_table(width: str) -> pa.Table:
    t = getattr(pa, width)()
    info = np.iinfo(width)
    return pa.table({"v": pa.array([int(info.min), -1, 1, int(info.max)], t)})


def _duckdb_typeof(query: str, table: pa.Table) -> str:
    con = duckdb.connect()
    con.register("t", table)
    return str(con.execute(f"SELECT typeof(x) FROM ({query}) s LIMIT 1").fetchall()[0][0])


@pytest.mark.parametrize("width", _WIDTHS)
@pytest.mark.parametrize("template", _LITERAL_QUERIES)
@pytest.mark.parametrize("literal", _LITERALS)
def test_an_integer_literal_has_the_type_duckdb_gives_it(width, template, literal):
    """A literal that fits the column takes its type (`tinyint + 100` is a
    TINYINT), one that does not widens it; the lift types it the same
    (`duckdb-coerce-int-literal-width`)."""
    table = _narrow_table(width)
    query = f"SELECT {template.format(L=literal)} AS x FROM t"
    duck = _duckdb_typeof(query, table)
    lifted = lift(query, {"t": ibis.Schema.from_pyarrow(table.schema)})
    got = {"int8": "TINYINT", "int16": "SMALLINT", "int32": "INTEGER", "int64": "BIGINT"}[
        str(lifted.schema["x"])
    ]
    assert got == duck, query


@pytest.mark.slow
@pytest.mark.parametrize("width", ["int8", "int16", "int32"])
@pytest.mark.parametrize("template", ["v + {L}", "{L} - v", "v * {L}", "greatest(v, {L})"])
@pytest.mark.parametrize("literal", _LITERALS)
def test_an_integer_literal_raises_where_duckdb_does(width, template, literal):
    """The plan's value, or its raise, is DuckDB's: `tinyint + 100` overflows
    at 8 bits in both (the check evaluates the plan in Lean)."""
    table = _narrow_table(width)
    query = f"SELECT {template.format(L=literal)} AS x FROM t"
    try:
        expected: list | None = duckdb_result(query, {"t": table}).column("x").to_pylist()
    except duckdb.Error:
        expected = None
    plan = json.dumps(lift(query, {"t": ibis.Schema.from_pyarrow(table.schema)}).plan)
    rows = {"t": [(v,) for v in table.column("v").to_pylist()]}
    inlined = json.dumps(slt._typed_inline(json.loads(plan), rows))
    try:
        got: list | None = [r[0] for r in lean_values(inlined)]
    except LeanRaised:
        got = None
    assert got == expected, query


@pytest.mark.parametrize(
    ("query", "cast"),
    [
        ("SELECT [v, 100] AS x FROM t", "CAST(100 AS INTEGER)"),
        ("SELECT lag(v, 1, 100) OVER (ORDER BY v) AS x FROM t", "CAST(100 AS INTEGER)"),
    ],
)
def test_an_unprobed_context_refuses_a_literal_next_to_a_narrow_column(query, cast):
    with pytest.raises(UnsupportedError, match=re.escape(cast)):
        lift(query, {"t": ibis.schema({"v": "int8"})})


def test_a_folded_constant_is_not_a_literal():
    """`i8 + (50 + 50)` is an INTEGER and returns 200, as in DuckDB: only a
    literal node takes the column's type."""
    schema = {"t": ibis.schema({"v": "int8"})}
    assert lift("SELECT v + (50 + 50) AS x FROM t", schema).schema["x"] == dt.int32
    assert lift("SELECT v + CAST(100 AS INTEGER) AS x FROM t", schema).schema["x"] == dt.int32


@pytest.mark.parametrize("width", [64, 32])
def test_a_lens_remainder_lists_min_mod_neg_one(width):
    """DuckDB raises at `MIN % -1`, where the reference's 0 fits (#2058): under
    `semantics="duckdb"` the issue is listed, and a bound on either operand
    discharges it; under the reference there is none. A literal divisor
    needs no guard."""
    t = ibis.table({"a": f"int{width}", "b": f"int{width}"}, name="t")
    low = -(2 ** (width - 1))

    def verify(semantics, requires, sql="SELECT a % b AS m FROM t"):
        return sv.verify(
            sql,
            tables={"t": t},
            semantics=semantics,
            requires={"t": [requires]},
            on_inferred="off",
            counterexamples=0,
        )

    unbounded = verify("duckdb", "b <> 0")
    assert unbounded.verdict != sv.Verdict.PROVED
    assert any("MIN % -1" in str(i) for i in unbounded.issues)
    for bound in ("b > 0", f"b <> 0 AND a > {low + 1}"):
        assert verify("duckdb", bound).verdict == sv.Verdict.PROVED
    assert verify("portable", "b <> 0").verdict == sv.Verdict.PROVED
    assert (
        verify("duckdb", "a IS NOT NULL", "SELECT a % 7 AS m FROM t").verdict == sv.Verdict.PROVED
    )


def test_the_remainder_verdict_does_not_depend_on_the_engine():
    """An engine changes whether a plan is accepted, never what it means
    (#2058, ruling 206): the lens's `a % b` is one plan, whatever engine runs
    it. DuckDB, Polars and Spark list its guard and accept it; an engine that
    does not refuses it by naming the guard."""
    from sverify import _support
    from sverify.engine import connect, put_table, substrait_json, written_plan

    con = connect()
    put_table(con, "r", pa.table({"a": pa.array([1], pa.int64()), "b": pa.array([1], pa.int64())}))
    plan = json.loads(written_plan(substrait_json(con, "SELECT a % b AS m FROM r", "duckdb")))
    for engine in ("duckdb", "polars", "spark"):
        _support.check(plan, engine)
    with pytest.raises(ValueError, match="integer % under semantics="):
        _support.check(plan, "snowflake")


# #2799: a zero's sign where DuckDB types a literal as a DECIMAL, and a folded negation.
ZERO_SIGN_ROWS = [(1, 2.0), (2, -1.0), (3, 0.0)]
ZERO_SIGN_QUERIES = [
    # `-0.0` is a `DECIMAL(2,1)`, whose one zero casts to `+0.0` beside a DOUBLE.
    "SELECT k, CASE WHEN x > 0 THEN -0.0 ELSE x END AS v FROM r",
    "SELECT k, x * -0.0 AS v FROM r",
    "SELECT k, x + -0.0 AS v FROM r",
    "SELECT k, CAST(-0.0 AS DOUBLE) AS v FROM r",
    "SELECT k, CAST(CAST('-0.0' AS DECIMAL(4, 2)) AS DOUBLE) AS v FROM r",
    # `-0.0::DOUBLE` negates the DOUBLE `0.0`: IEEE's `-0.0`, folded or not.
    "SELECT k, -0.0::DOUBLE AS v FROM r",
    "SELECT k, -(0.0::DOUBLE) AS v FROM r",
    "SELECT k, -(-0.0::DOUBLE) AS v FROM r",
    "SELECT k, -0e0 AS v FROM r",
    "SELECT k, -x AS v FROM r",
]


def _signed(v: Any) -> Any:
    import math

    return (v, math.copysign(1.0, v)) if isinstance(v, float) and v == 0 else v


@pytest.mark.parametrize("query", ZERO_SIGN_QUERIES)
def test_a_zeros_sign_is_duckdbs(query):
    """The lift's `Rel.eval` gives DuckDB's zero, its sign included (#2799,
    duckdb-literal-sign)."""
    from sverify._lean_eval import inline_tables

    schema = {"r": ibis.schema({"k": "int64", "x": "float64"})}
    plan = lift(query, schema).plan
    model = sorted(
        (r[0], _signed(float(r[1])))
        for r in lean_values(json.dumps(inline_tables(plan, {"r": ZERO_SIGN_ROWS})))
    )
    con = duckdb.connect()
    con.execute("CREATE TABLE r (k BIGINT, x DOUBLE)")
    con.executemany("INSERT INTO r VALUES (?, ?)", ZERO_SIGN_ROWS)
    native = sorted((k, _signed(float(v))) for k, v in con.execute(query).fetchall())
    assert model == native, query


@pytest.mark.parametrize(
    "query",
    [
        # DuckDB names `i::BOOL` `CAST(i AS BOOLEAN)`: `ORDER BY i` is the column.
        "SELECT i::BOOL FROM t ORDER BY i",
        "SELECT i::VARCHAR FROM t ORDER BY i DESC NULLS FIRST",
        "SELECT i::BOOL, j FROM t ORDER BY i + j",
        # A written alias, and an ordinal, are the output column.
        "SELECT i::BOOL AS i FROM t ORDER BY i, j",
        "SELECT j AS i FROM t ORDER BY i",
        "SELECT i::VARCHAR FROM t ORDER BY 1",
    ],
)
def test_order_by_a_name_binds_as_duckdb_binds_it(query):
    """`qualify` aliases an expression by its column's name; DuckDB doesn't,
    so the rows come in DuckDB's order (duckdb-replay's `*_try_cast.test`)."""
    from sverify.engine import writer_plan, written_plan
    from sverify_duckdb import engine as duckdb_engine
    from sverify_duckdb.sql import lift_duckdb

    data = {"t": pa.table({"i": pa.array([-5, 9, 10, 0, None], pa.int32()), "j": [3, 2, 1, 0, 4]})}
    schemas = {"t": ibis.Schema.from_pyarrow(data["t"].schema)}
    plan = json.dumps(lift_duckdb(query, schemas, "duckdb").plan)
    got = duckdb_engine.run(writer_plan(written_plan(plan), "duckdb", stated=True), data)
    con = duckdb.connect()
    con.register("t", data["t"])
    want = con.execute(query).fetchall()
    assert [tuple(r.values()) for r in got.to_pylist()] == want


@pytest.mark.parametrize(
    ("query", "says"),
    [
        ("WITH c AS (SELECT 1 AS x), c AS (SELECT 2 AS x) SELECT * FROM c", "defines c twice"),
        ("SELECT id FROM orders ORDER BY 0", "ORDER BY 0 names no output column"),
        ("SELECT id FROM orders ORDER BY -1", "ORDER BY -1 names no output column"),
        ("SELECT id FROM orders ORDER BY 2", "ORDER BY 2 names no output column"),
    ],
)
@pytest.mark.parametrize("dialect", ["duckdb", "spark"])
def test_text_the_engines_reject_is_refused(query: str, says: str, dialect: str) -> None:
    """#4667: DuckDB rejects these (and Spark: DUPLICATED_CTE_NAMES,
    ORDER_BY_POS_OUT_OF_RANGE), where `qualify` would read them."""
    with pytest.raises(duckdb.Error):
        duckdb.connect().execute("CREATE TABLE orders (id BIGINT); " + query).fetchall()
    with pytest.raises(sv.errors.UnsupportedError, match=says) as e:
        sv.sql(query, dialect=dialect, tables={"orders": ibis.table({"id": "int64"}, "orders")})
    assert "which the engines reject" in str(e.value)


def test_an_ordinal_in_range_or_over_a_star_still_reads() -> None:
    orders = ibis.table({"id": "int64", "n": "int64"}, "orders")
    for query in (
        "SELECT id, n FROM orders ORDER BY 2",
        "SELECT * FROM orders ORDER BY 2",
    ):
        sv.sql(query, dialect="duckdb", tables={"orders": orders})
    # A struct's UNNEST is several columns (DuckDB's test_order_unnest.test L49):
    # the position isn't judged by the written select list.
    with pytest.raises(sv.errors.UnsupportedError) as e:
        sv.sql(
            "SELECT id, UNNEST([1]) AS u FROM orders ORDER BY 3",
            dialect="duckdb",
            tables={"orders": orders},
        )
    assert "which the engines reject" not in str(e.value)
