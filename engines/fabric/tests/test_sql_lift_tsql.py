"""T-SQL through sverify's lift (#3016 slices 1 to 3b, `sverify_fabric.sql`), ruling
F370 and F371: each construct the lift reads rests on a Fabric fact that a
Warehouse run confirmed (C1, C3), and the lift reads under the reference
only (C4). Each translation is tested here by the reference's own values; the
differential test against the Warehouse runs in the private evidence
repository (F371's amendment)."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

import ibis
import pyarrow as pa
import pytest

from _repo import needs_repo
from _sql_lift import ODD_NAMES, assert_names_are_only_names
from sverify import sql as sv_sql
from sverify._lean_eval import lean_values, with_tables
from sverify._plugins import sql_front_end
from sverify.plan_json import Unsupported
from sverify.testing import LeanRaised
from sverify_fabric import PLUGIN
from sverify_fabric.preamble import script
from sverify_fabric.sql import ASSUMES, RULES, lift_tsql, tsql

MIN = -(2**31)

TABLES = {
    "t": pa.table(
        {
            "a": pa.array([1, -7, None, MIN, 7], pa.int32()),
            "b": pa.array([3, 2, 5, -1, None], pa.int64()),
            "c": pa.array([-1, 1, None, -1, 2], pa.int32()),
            "s": pa.array(["x", "x  ", "", None, " x"], pa.string()),
            "u": pa.array(["x ", "x", "  ", None, "x"], pa.string()),
            "p": pa.array([True, False, None, True, False], pa.bool_()),
        }
    ),
    "v": pa.table(
        {
            "k": pa.array([1, 1, None, 3], pa.int64()),
            "w": pa.array([10, 11, 12, None], pa.int32()),
            "n": pa.array(["x", "x ", None, "y"], pa.string()),
        }
    ),  # The target an `IF object_id(…)` preamble guards (ruling 396).
    "s.h": pa.table({"Epoch": pa.array([3, None], pa.int32())}),
}
SCHEMAS = {n: ibis.Schema.from_pyarrow(t.schema) for n, t in TABLES.items()}

#: An item with the incremental preamble (ruling 396), over `t` and its
#: target `s.h`.
GUARDED = """
declare @held {declare};
if object_id(N'[s].[h]') is not null
begin
    set @held = (select {value} from [s].[h]);
end;
select a from t where a > @held;
"""

#: A query of each construct in `RULES` (its node class first in the key), with
#: the rows the reference's evaluation of the lifted plan gives.
QUERIES: dict[str, tuple[str, list[tuple]]] = {
    # fabric-kleene: WHERE keeps the TRUE rows; AND, OR and NOT are Kleene's.
    "Where": ("SELECT a FROM t WHERE a IS NULL OR NOT (a > 0)", [(-7,), (None,), (MIN,)]),
    "And": ("SELECT a FROM t WHERE a > 0 AND b > 0", [(1,)]),
    "Or": ("SELECT a FROM t WHERE a > 5 OR b > 4", [(None,), (7,)]),
    "Not": ("SELECT a FROM t WHERE NOT (b < 3)", [(1,), (None,)]),
    "Is": ("SELECT a FROM t WHERE b IS NOT NULL AND s IS NULL", [(MIN,)]),
    "Null": ("SELECT a FROM t WHERE b = NULL OR NOT (b <> NULL)", []),
    "LT": ("SELECT a FROM t WHERE a < b", [(1,), (-7,), (MIN,)]),
    "LTE": ("SELECT a FROM t WHERE a <= c", [(-7,), (MIN,)]),
    "GT": ("SELECT b FROM t WHERE b > a", [(3,), (2,), (-1,)]),
    "GTE": ("SELECT a FROM t WHERE c >= a", [(-7,), (MIN,)]),
    # fabric-string-pad: `rtrim(x, ' ')` (F370 K1) trims trailing spaces only.
    "EQ strings": ("SELECT a FROM t WHERE s = u", [(1,), (-7,), (None,)]),
    "NEQ strings": ("SELECT a FROM t WHERE s <> 'x'", [(None,), (7,)]),
    # fabric-kleene: integers of two widths compare by value.
    "EQ integers": ("SELECT b FROM t WHERE a = 1 OR c = 2", [(3,), (None,)]),
    "NEQ integers": ("SELECT b FROM t WHERE a <> b", [(3,), (2,), (-1,)]),
    # fabric-bit: `b = 1` is `b`, `b = 0` is NOT `b`, a NULL bit neither.
    "EQ bit 0": ("SELECT a FROM t WHERE p = 0", [(-7,), (7,)]),
    "EQ bit 1": ("SELECT a FROM t WHERE (1) = p", [(1,), (MIN,)]),
    "NEQ bit 1": ("SELECT a FROM t WHERE p <> 1", [(-7,), (7,)]),
    "NEQ bit 0": ("SELECT a FROM t WHERE p <> 0", [(1,), (MIN,)]),
    "EQ bit bit": ("SELECT a FROM t WHERE p = p", [(1,), (-7,), (MIN,), (7,)]),
    # fabric-int-arith: int and bigint; a literal is an int.
    "Literal": ("SELECT 1 AS i, 'z' AS z, a FROM t WHERE a = 7", [(1, "z", 7)]),
    "Add": ("SELECT a + 1 AS r, a + b AS w FROM t WHERE a > -100", [(2, 4), (-6, -5), (8, None)]),
    "Sub": ("SELECT a - c AS r FROM t WHERE a > -100", [(2,), (-8,), (5,)]),
    "Mul": (
        "SELECT a * 2 AS r, b * a AS w FROM t WHERE a > -100",
        [(2, 3), (-14, -14), (14, None)],
    ),
    "Neg": ("SELECT -b AS r FROM t WHERE b > 0", [(-3,), (-2,), (-5,)]),
    # fabric-int-divide: truncates toward zero; an int and a bigint divide as
    # bigints, so `MIN / -1` fits there.
    "Div": (
        "SELECT a / b AS r, c / 2 AS q FROM t WHERE b <> 0",
        [(0, 0), (-3, 0), (None, None), (2**31, 0)],
    ),
    # fabric-int-modulus: the reference's truncating `modulus`.
    "Mod": ("SELECT a % 3 AS r, -7 % b AS s FROM t WHERE a > -100 AND b > 0", [(1, -1), (-1, -1)]),
    # fabric-joins, in the reference: a NULL key joins nothing, LEFT JOIN pads
    # with NULL, and an `int` key meets a `bigint` one by value.
    "Join left": (
        "SELECT t.a, v.w FROM t LEFT JOIN v ON v.k = t.a",
        [(1, 10), (1, 11), (-7, None), (None, None), (MIN, None), (7, None)],
    ),
    "Join left outer and": (
        "SELECT t.a, v.w FROM t LEFT OUTER JOIN v ON v.k = t.a AND v.w > 10",
        [(1, 11), (-7, None), (None, None), (MIN, None), (7, None)],
    ),
    "Join inner": ("SELECT t.a, v.w FROM t JOIN v ON v.k = t.a", [(1, 10), (1, 11)]),
    # fabric-string-pad: string keys by `rtrim` (F370 K1).
    "Join strings": (
        "SELECT t.a, v.w FROM t INNER JOIN v ON t.s = v.n",
        [(1, 10), (1, 11), (-7, 10), (-7, 11)],
    ),
    # fabric-min-max: NULLs skipped; NULL over no rows.
    "Max": ("SELECT MAX(a) AS m, MAX(w) AS n FROM t JOIN v ON v.k = t.a", [(1, 11)]),
    "Min": ("SELECT MIN(b) AS m FROM t", [(-1,)]),
    "Max empty": ("SELECT MAX(w) AS m FROM v WHERE w > 100", [(None,)]),
    # fabric-coalesce-type: the first non-NULL argument, at the widest type.
    "Coalesce": ("SELECT COALESCE(c, b, -1) AS r FROM t", [(-1,), (1,), (5,), (-1,), (2,)]),
    "Coalesce of MAX": ("SELECT COALESCE(MAX(w), -1) AS m FROM v WHERE w > 100", [(-1,)]),
    # fabric-scalar-subquery: its one value, NULL over no rows.
    "Subquery": (
        "SELECT a FROM t WHERE b > (SELECT COALESCE(MAX(w), -1) FROM v WHERE w > 100)",
        [(1,), (-7,), (None,)],
    ),
    "Subquery select": (
        "SELECT a, (SELECT MAX(k) FROM v) AS m FROM t WHERE a > 0",
        [(1, 3), (7, 3)],
    ),
    "Subquery empty": ("SELECT a FROM t WHERE b > (SELECT MAX(w) FROM v WHERE w > 100)", []),
    # fabric-case: the first WHEN that is TRUE, else the ELSE or NULL; a branch
    # not taken is not evaluated, and the result takes the widest type.
    "Case searched": (
        "SELECT CASE WHEN a > 1 THEN 'big' WHEN a IS NULL THEN 'null' ELSE 'small' END AS r FROM t",
        [("small",), ("small",), ("null",), ("small",), ("big",)],
    ),
    "Case without ELSE": ("SELECT CASE WHEN a > 1 THEN 1 END AS r FROM t", [(None,)] * 4 + [(1,)]),
    # A simple CASE is `=`: strings by their padded key, and NULL matches nothing.
    "Case simple": (
        "SELECT CASE s WHEN 'x' THEN 1 WHEN NULL THEN 2 ELSE 0 END AS r FROM t",
        [(1,), (1,), (0,), (0,), (0,)],
    ),
    # Each simple CASE is the searched one, the nested one too (#4351, L59).
    "Case simple nested": (
        "SELECT CASE c WHEN -1 THEN CASE a WHEN 1 THEN 10 ELSE 20 END ELSE 30 END AS r FROM t",
        [(10,), (30,), (30,), (20,), (30,)],
    ),
    "Case widens": (
        "SELECT CASE WHEN a > 0 THEN a ELSE b END + 2147483647 AS r FROM t WHERE a > 0",
        [(2**31,), (2**31 + 6,)],
    ),
    "Case lazy": (
        "SELECT CASE WHEN c = 1 THEN -1 ELSE b / (c - 1) END AS r FROM t",
        [(-1,), (-1,), (None,), (0,), (None,)],
    ),
    # fabric-case: a WHEN that is UNKNOWN is not taken.
    "If unknown": (
        "SELECT CASE WHEN a = NULL THEN 1 WHEN NOT (a > 1) THEN 2 ELSE 3 END AS r FROM t",
        [(2,), (2,), (3,), (2,), (3,)],
    ),
    # fabric-cte: a CTE reads as its query, once or more, and later CTEs read
    # earlier ones.
    "With": ("WITH w AS (SELECT a FROM t WHERE a > 0) SELECT a FROM w", [(1,), (7,)]),
    "CTE twice": (
        "WITH w(x) AS (SELECT k FROM v WHERE k IS NOT NULL) "
        "SELECT l.x AS lo, h.x AS hi FROM w l JOIN w h ON l.x < h.x",
        [(1, 3), (1, 3)],
    ),
    "CTE chained": (
        "WITH w AS (SELECT a FROM t WHERE a > 0), z AS (SELECT a * 2 AS d FROM w) SELECT d FROM z",
        [(2,), (14,)],
    ),
    # fabric-union-all: every row of both, at the columns' widest type; padded
    # strings stay apart.
    "Union all": (
        "SELECT a FROM t WHERE a > 0 UNION ALL SELECT b FROM t WHERE b > 2",
        [(1,), (7,), (3,), (5,)],
    ),
    "Union all strings": (
        "SELECT n FROM v UNION ALL SELECT s FROM t WHERE a = 1",
        [("x",), ("x ",), (None,), ("y",), ("x",)],
    ),
    # fabric-object-id-guard: the preamble reads as its SET (ruling 396), so
    # `@held` is the target's high-water mark, 3.
    "IfBlock": (
        GUARDED.format(declare="int = -1", value="COALESCE(MAX([Epoch]), -1)"),
        [(7,)],
    ),
}

#: Queries the reference's evaluation of the lifted plan raises on.
RAISES = {
    "overflow": "SELECT a * 2 AS r FROM t",
    "negation of MIN": "SELECT -a AS r FROM t",
    "zero modulus": "SELECT a % 0 AS r FROM t",
    "zero divisor": "SELECT a / 0 AS r FROM t",
    "MIN / -1": "SELECT a / c AS r FROM t",
    # The branch taken raises (fabric-case): `-MIN`.
    "CASE": "SELECT CASE WHEN a < 0 THEN -a ELSE 0 END AS r FROM t",
    # Where the reference's remainder is 0: the raise is the lift's (F371 M1).
    "MIN % -1": "SELECT a % c AS r FROM t",
    # The reference evaluates every argument of COALESCE (D19), so a later
    # argument that overflows raises, whatever the earlier ones give.
    "COALESCE of a raising argument": "SELECT COALESCE(a, a + 2147483647) AS r FROM t",
}


def _rows(query: str) -> list[tuple]:
    rows = {n: [tuple(r.values()) for r in t.to_pylist()] for n, t in TABLES.items()}
    plan = lift_tsql(query, SCHEMAS).plan
    return lean_values(json.dumps(with_tables(plan, rows)))


@pytest.mark.parametrize("key", list(QUERIES))
def test_the_lifted_plan_gives_the_reference_s_value(key: str) -> None:
    """C1: each translation gives the reference's value of the lifted plan."""
    query, want = QUERIES[key]
    assert sorted(_rows(query), key=repr) == sorted(want, key=repr)


@pytest.mark.parametrize("key", list(RAISES))
def test_the_lifted_plan_raises_where_the_reference_does(key: str) -> None:
    """The reference's evaluation of the lifted plan raises."""
    with pytest.raises(LeanRaised):
        _rows(RAISES[key])


def test_min_mod_minus_one_is_guarded_in_the_plan() -> None:
    """F371 M1: the raise at `MIN % -1` is written into the plan, and left out
    for a positive literal divisor."""
    guarded = json.dumps(lift_tsql("SELECT a % c AS r FROM t", SCHEMAS).plan)
    assert "sverify_raise" in guarded
    plain = json.dumps(lift_tsql("SELECT a % 3 AS r FROM t", SCHEMAS).plan)
    assert "sverify_raise" not in plain


FACTS = Path(__file__).resolve().parents[1] / "facts"


@needs_repo
def test_every_construct_rests_on_a_confirmed_fabric_fact() -> None:
    """C1 and C3: `RULES` names a Fabric fact for each construct, and the fact
    carries a confirmation from a run on a Warehouse."""
    for construct, fact in RULES.items():
        data = json.loads((FACTS / f"{fact}.json").read_text(encoding="utf-8"))
        confirmed = [
            p
            for p in data["provenance"]
            if p["method"] == "probe" and p["checked_by"] == "probe on Fabric, recorded privately"
        ]
        assert confirmed, (construct, fact)


def test_every_construct_has_its_query() -> None:
    assert set(RULES) <= {k.split()[0] for k in QUERIES}


# Weaverstack's example project (weaverstack@86d6beb): its two Warehouse items.
EXAMPLE = {
    "Reporting.OrderSummary": ibis.schema(
        {
            "Customer id": "string",
            "Customer name": "string",
            "Order count": "int64",
            "Total amount": "decimal(18, 2)",
        }
    ),
    "Reporting.CustomerRevenue": ibis.schema(
        {"Customer id": "string", "Customer name": "string", "Customer key": "int64"}
    ),
}
CUSTOMER_REVENUE = """
select s.[Customer id]
     , s.[Customer name]
     , s.[Order count]
     , s.[Total amount]
  from [Reporting].[OrderSummary] s
"""
CUSTOMER_REVENUE_PRESENT = """
select [Customer id]
     , [Customer name]
     , [Customer key]
  from [Reporting].[CustomerRevenue]
 where [Customer name] is null
    or [Customer key] is null;
"""
# The stress estate's slice-1 shape (`examples/stress/generate.py --objects 300`):
# 39 of its 157 Warehouse items, a `bit` filter or none.
STRESS = """
select p.[Id]
     , p.[Epoch]
     , p.[IsDeleted]
     , p.[Code]
     , p.[Amount]
     , p.[EventDate]
from [CoreMarketing].[Budget0089] as p
where p.[IsDeleted] = 0;
"""
STRESS_SCHEMA = {
    "CoreMarketing.Budget0089": ibis.schema(
        {
            "Id": "int64",
            "Epoch": "int32",
            "IsDeleted": "boolean",
            "Code": "string",
            "Amount": "decimal(18, 2)",
            "EventDate": "date",
        }
    )
}


# The stress estate's slice-2a shape: 12 of its 157 Warehouse items, a LEFT
# JOIN of a `bigint` key to an `int` column (`CoreBilling.Claim0122`, its
# columns cut to four).
STRESS_JOIN = """
select p.[Id]
     , p.[Epoch]
     , p.[Category]
     , d.[Code] as [CategoryCode]
from [CoreBilling].[Supplier0092] as p
left join [CorePayroll].[Invoice0113] as d on d.[Id] = p.[Category];
"""
STRESS_JOIN_SCHEMA = {
    "CoreBilling.Supplier0092": ibis.schema({"Id": "int64", "Epoch": "int32", "Category": "int32"}),
    "CorePayroll.Invoice0113": ibis.schema({"Id": "int64", "Code": "string"}),
}


def test_the_stress_join_lifts_and_pads() -> None:
    """The LEFT JOIN items lift, and the reference pads an unmatched or NULL
    category."""
    lifted = lift_tsql(STRESS_JOIN, STRESS_JOIN_SCHEMA)
    assert list(lifted.schema) == ["Id", "Epoch", "Category", "CategoryCode"]
    rows = {
        "CoreBilling.Supplier0092": [(1, 5, 7), (2, 6, None), (3, 7, 8)],
        "CorePayroll.Invoice0113": [(7, "a"), (9, "b")],
    }
    got = lean_values(json.dumps(with_tables(lifted.plan, rows)))
    assert sorted(got, key=repr) == [(1, 5, 7, "a"), (2, 6, None, None), (3, 7, 8, None)]


# A preamble item itself (`CoreProduct.Payment0100`, its columns cut to three):
# the target's high-water mark, then the source's rows past it.
STRESS_PREAMBLE = """
declare @held int = -1;
if object_id(N'[CoreProduct].[Payment0100]') is not null
begin
    set @held = (select coalesce(max([Epoch]), -1) from [CoreProduct].[Payment0100]);
end;

select p.[Id]
     , p.[Epoch]
     , p.[IsDeleted]
from [CurProduct].[Shipment0019] as p
where p.[Epoch] > @held;
"""
STRESS_PREAMBLE_SCHEMA = {
    n: ibis.schema({"Id": "int64", "Epoch": "int32", "IsDeleted": "boolean"})
    for n in ("CurProduct.Shipment0019", "CoreProduct.Payment0100")
}
PREAMBLE_SOURCE = [(1, 3, False), (2, 5, True), (3, None, False), (4, -1, False)]


def _preamble_rows(query: str, target: list[tuple]) -> list[tuple]:
    plan = lift_tsql(query, STRESS_PREAMBLE_SCHEMA).plan
    rows = {"CurProduct.Shipment0019": PREAMBLE_SOURCE, "CoreProduct.Payment0100": target}
    return sorted(lean_values(json.dumps(with_tables(plan, rows))), key=repr)


def test_the_preamble_item_lifts_with_held_as_the_set_s_subquery() -> None:
    """Ruling 396 G6: the estate's preamble shape lifts, and `@held` reads the
    SET's scalar subquery over the target."""
    lifted = lift_tsql(STRESS_PREAMBLE, STRESS_PREAMBLE_SCHEMA)
    assert list(lifted.schema) == ["Id", "Epoch", "IsDeleted"]
    assert "CoreProduct.Payment0100" in json.dumps(lifted.plan)
    assert _preamble_rows(STRESS_PREAMBLE, [(9, 4, False)]) == [(2, 5, True)]


def test_at_an_empty_target_the_preamble_is_the_declared_value() -> None:
    """Ruling 396 G6: with the target empty, the lifted item gives the rows of
    the same item with the IF block deleted, `@held` at its declared -1."""
    deleted = """
select p.[Id], p.[Epoch], p.[IsDeleted]
from [CurProduct].[Shipment0019] as p
where p.[Epoch] > -1;
"""
    assert _preamble_rows(STRESS_PREAMBLE, []) == _preamble_rows(deleted, [])


def test_a_declare_without_a_value_meets_max_over_no_rows() -> None:
    """G2: `DECLARE @held int` (NULL) beside `MAX(…)` (NULL over no rows)."""
    query = STRESS_PREAMBLE.replace("int = -1", "int").replace(
        "coalesce(max([Epoch]), -1)", "max([Epoch])"
    )
    assert _preamble_rows(query, []) == []
    assert _preamble_rows(query, [(9, 3, False)]) == [(2, 5, True)]


@pytest.mark.parametrize(
    ("old", "new", "names"),
    [
        # G1: the shape.
        ("is not null", "is null", "IS NOT NULL"),
        ("end;", "end else set @held = 5;", "one SELECT"),
        ("end;", "set @held = 1;\nend;", "one SELECT"),
        ("N'[CoreProduct].[Payment0100]'", "N'[Payment0100]'", "schema and name"),
        (
            "N'[CoreProduct].[Payment0100]')",
            "N'[CoreProduct].[Payment0100]', N'U')",
            "IS NOT NULL",
        ),
        (
            "from [CoreProduct].[Payment0100])",
            "from [CurProduct].[Shipment0019])",
            "alone",
        ),
        ("int = -1", "varchar(5) = 'a'", "int or bigint"),
        (
            "from [CoreProduct].[Payment0100])",
            "from [CoreProduct].[Payment0100] where [Epoch] > 0)",
            "no WHERE",
        ),
        # G2: the value at an empty target.
        ("int = -1", "int = 0", "@held is 0 where CoreProduct.Payment0100 is absent, and -1"),
        ("coalesce(max([Epoch]), -1)", "max([Epoch]) + 1", "MAX([Epoch]) + 1"),
        # A1a: one row, every column inside MAX or MIN.
        ("coalesce(max([Epoch]), -1)", "coalesce(-1, [Epoch])", "A1a"),
        ("coalesce(max([Epoch]), -1)", "-1", "A1a"),
        # A1c: the SET's type is the variable's: a bigint into an int.
        ("max([Epoch])", "max([Id])", "is bigint, and @held is int"),
        # A column the target lacks.
        ("max([Epoch])", "max([Y])", "[Y] is not a column of CoreProduct.Payment0100"),
    ],
)
def test_a_preamble_outside_ruling_396_is_refused(old: str, new: str, names: str) -> None:
    query = STRESS_PREAMBLE.replace(old, new)
    assert query != STRESS_PREAMBLE
    with pytest.raises(Unsupported, match=re.escape(names)):
        lift_tsql(query, STRESS_PREAMBLE_SCHEMA)


def test_a_preamble_target_missing_from_the_catalog_is_refused() -> None:
    """G4: the target's schema types the SET; a missing one is never read as an
    absent table."""
    schemas = {"CurProduct.Shipment0019": STRESS_PREAMBLE_SCHEMA["CurProduct.Shipment0019"]}
    with pytest.raises(Unsupported, match="CoreProduct.Payment0100, which the IF guards"):
        lift_tsql(STRESS_PREAMBLE, schemas)


@pytest.mark.parametrize(
    ("query", "opens"),
    [
        ("declare @held int = -1;", True),
        ("  IF object_id(N'[S].[T]') is not null select 1;", True),
        ("-- a note\n/* and a block */\n\tdeclare @held int = -1;", True),
        ("/*x*/--y\n/**/declare @held int = -1;", True),
        ("select 1", False),
        ("-- declare", False),
        ("/* declare", False),
        ("/* a */ ; /* b */ if 1 = 1 select 1;", False),
        ("", False),
    ],
)
def test_a_preamble_opens_with_declare_or_if(query: str, opens: bool) -> None:
    """The opening word is read past whitespace and comments, never from inside
    a comment."""
    assert (script(query) is not None) is opens


@pytest.mark.parametrize(
    "query",
    [" " * 50_000 + ";", "/*" + "*//*" * 10_000, "--" * 50_000 + ";"],
    ids=["spaces", "comments", "dashes"],
)
def test_a_long_opening_is_read_in_linear_time(query: str) -> None:
    """Code-scanning alerts #2 and #3: these shapes backtracked exponentially
    in the opening's old pattern."""
    start = time.perf_counter()
    assert script(query) is None
    assert time.perf_counter() - start < 1


@pytest.mark.parametrize(
    ("query", "schemas", "columns"),
    [
        (
            CUSTOMER_REVENUE,
            EXAMPLE,
            ["Customer id", "Customer name", "Order count", "Total amount"],
        ),
        (CUSTOMER_REVENUE_PRESENT, EXAMPLE, ["Customer id", "Customer name", "Customer key"]),
        (STRESS, STRESS_SCHEMA, ["Id", "Epoch", "IsDeleted", "Code", "Amount", "EventDate"]),
    ],
)
def test_the_census_items_lift(query: str, schemas: dict, columns: list[str]) -> None:
    """Both of the example's T-SQL items and the stress estate's slice-1 shape
    lift, keeping their bracketed names and types."""
    lifted = lift_tsql(query, schemas)
    assert list(lifted.schema) == columns
    for c in columns:
        source = next(s[c] for s in schemas.values() if c in s)
        assert lifted.schema[c] == source


def test_the_example_assumption_finds_the_rows_without_a_name_or_key() -> None:
    rows = {
        "Reporting.CustomerRevenue": [("c1", "Ann", 1), ("c2", None, 2), ("c3", "Bo", None)],
        "Reporting.OrderSummary": [],
    }
    plan = lift_tsql(CUSTOMER_REVENUE_PRESENT, EXAMPLE).plan
    got = lean_values(json.dumps(with_tables(plan, rows)))
    assert sorted(got, key=repr) == [("c2", None, 2), ("c3", "Bo", None)]


@pytest.mark.parametrize(
    "query",
    [
        # Names: the Warehouse resolves them by their case; a third part names
        # another database (F370).
        "SELECT A FROM t",
        "SELECT a FROM T",
        "SELECT x.a FROM other.dbo.t x",
        # String order and LIKE (fabric-string-pad, F371 O4 and O6), COLLATE
        # (fabric-collation-default), N'' literals.
        "SELECT a FROM t WHERE s < 'y'",
        "SELECT a FROM t WHERE s LIKE 'x%'",
        "SELECT a FROM t WHERE s = 'x' COLLATE Latin1_General_100_CI_AS",
        "SELECT a FROM t WHERE s = N'x'",
        # A bit beside anything but 0 or 1, or in arithmetic (fabric-bit).
        "SELECT a FROM t WHERE p = 2",
        "SELECT a FROM t WHERE p = a",
        "SELECT a FROM t WHERE p",
        # A condition as a value: T-SQL has none.
        "SELECT a < b AS r FROM t",
        "SELECT a FROM t WHERE (a = b) = (b = c)",
        # `/` of anything but integers (fabric-int-divide).
        "SELECT a / 2.0 AS r FROM t",
        "SELECT s / 2 AS r FROM t",
        # `+` of strings, and a literal past int, which T-SQL types as a decimal.
        "SELECT s + u AS r FROM t",
        "SELECT 3000000000 AS r FROM t",
        # T-SQL reads 2147483648 as a decimal before the minus (#4351, L21).
        "SELECT -2147483648 / 7 AS r FROM t",
        # An output alias in WHERE, which T-SQL does not bind (#4351, L43).
        "SELECT a + 1 AS z FROM t WHERE z > 0",
        # Joins other than [INNER] JOIN and LEFT [OUTER] JOIN with an ON
        # (fabric-joins).
        "SELECT t.a FROM t RIGHT JOIN v ON v.k = t.a",
        "SELECT t.a FROM t FULL OUTER JOIN v ON v.k = t.a",
        "SELECT t.a FROM t CROSS JOIN v",
        "SELECT t.a FROM t, v",
        "SELECT t.a FROM t CROSS APPLY (SELECT 1 AS x) z",
        # Derived tables: fabric-scalar-subquery covers a subquery as a value.
        "SELECT z.a FROM (SELECT a FROM t) AS z",
        "SELECT t.a, z.w FROM t LEFT JOIN (SELECT k, w FROM v) z ON z.k = t.a",
        # MIN and MAX of strings wait for string order; COALESCE of strings.
        "SELECT MAX(s) AS m FROM t",
        "SELECT COALESCE(s, 'x') AS r FROM t",
        # Later slices: keys, aggregates, CAST, TOP.
        "SELECT a, COUNT(*) AS n FROM t GROUP BY a",
        "SELECT SUM(a) AS n FROM t",
        "SELECT DISTINCT a FROM t",
        # CASE of a string and an integer, a value as a WHEN, a condition as a THEN.
        "SELECT CASE WHEN a > 0 THEN 1 ELSE 'x' END AS r FROM t",
        "SELECT CASE WHEN a THEN 1 END AS r FROM t",
        "SELECT CASE WHEN a > 0 THEN a > 1 END AS r FROM t",
        # UNION, whose keys compare padded strings, EXCEPT, INTERSECT, a
        # recursive CTE.
        "SELECT a FROM t UNION SELECT a FROM t",
        "SELECT a FROM t EXCEPT SELECT a FROM t",
        "SELECT a FROM t INTERSECT SELECT a FROM t",
        "WITH w AS (SELECT a FROM t UNION ALL SELECT a + 1 FROM w WHERE a < 3) SELECT a FROM w",
        "SELECT CAST(a AS bigint) AS r FROM t",
        "SELECT TOP 1 a FROM t ORDER BY a",
        "SELECT ISNULL(a, 0) AS r FROM t",
        "SELECT CONCAT(s, u) AS r FROM t",
        # A variable outside the preamble ruling 396 reads.
        "DECLARE @x int = 1; SELECT a FROM t WHERE a > @x",
        # T-SQL has no pipe syntax, and SQLGlot reorders its steps (SG-19).
        "DECLARE @x int = 1; SELECT a FROM t |> LIMIT 1 |> WHERE a > 1",
        # The second of two strings is an alias in T-SQL, and SQLGlot joins them (SG-22).
        "SELECT 'a' 'b' FROM t",
        "SELECT 'a'\n'b' FROM t",
        "DECLARE @x int = 1; SELECT 'a' 'b' FROM t",
        # T-SQL's WHERE reads no output alias, and `a` is both sides' (#4599).
        "SELECT a AS z FROM t WHERE z > 0",
        "SELECT l.a AS a FROM t l JOIN t r ON l.a = r.a WHERE a > 0",
    ],
)
def test_refused(query: str) -> None:
    with pytest.raises(Unsupported):
        lift_tsql(query, SCHEMAS)


def test_division_of_a_smallint_is_refused() -> None:
    """fabric-int-divide covers `int` and `bigint`; no probe pins `smallint` or
    `tinyint`, as operand or result."""
    schemas = {"q": ibis.schema({"h": "int16", "i": "int32"})}
    for query in ("SELECT h / i AS r FROM q", "SELECT i / h AS r FROM q"):
        with pytest.raises(Unsupported, match="int and bigint"):
            lift_tsql(query, schemas)


def test_concat_names_the_8000_byte_cut() -> None:
    """The Warehouse cuts the result of CONCAT and of `+` on strings at 8,000
    bytes where no argument is a varchar(max) (fabric-concat-null), and the
    lift's strings carry no length."""
    for query in ("SELECT CONCAT(s, 'x') AS r FROM t", "SELECT s + u AS r FROM t"):
        with pytest.raises(Unsupported, match="8,000 bytes"):
            lift_tsql(query, SCHEMAS)


def test_a_construct_without_a_fact_names_the_epic() -> None:
    with pytest.raises(Unsupported, match="3016"):
        lift_tsql("SELECT a FROM t ORDER BY a", SCHEMAS)


def test_the_reading_is_the_reference_s_only() -> None:
    """C4: the Warehouse has no Lean profile, so `semantics="fabric"` is
    refused, here and through `sverify.sql`."""
    with pytest.raises(ValueError, match="portable"):
        lift_tsql("SELECT a FROM t", SCHEMAS, "fabric")
    with pytest.raises(ValueError, match="no checker profile"):
        sv_sql("SELECT a FROM t", dialect="tsql", semantics="fabric")


def test_the_plugin_reads_tsql() -> None:
    """The plugin `fabric` brings the `tsql` front end and no profile, and a
    report names the collation the reading assumes."""
    plugin, front = sql_front_end("tsql")
    assert plugin is PLUGIN and plugin.engine == "fabric" and plugin.profile is None
    assert front.lift is lift_tsql and "Latin1_General_100_BIN2_UTF8" in ASSUMES
    assert tsql().issue == 3016


@pytest.mark.parametrize(
    "shape", ["star", "column", "where", "on", "cte columns", "swapped", "table", "table star"]
)
@pytest.mark.parametrize("name", ODD_NAMES)
def test_an_odd_name_is_only_a_name(name: str, shape: str) -> None:
    """SQLGlot parses the names of its schema, and read `$id` as `id` (#6359).
    The shapes left out are refused under any name."""
    assert_names_are_only_names(lambda q, s: lift_tsql(q, s, "portable"), "tsql", name, shape)
