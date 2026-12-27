"""Lists, structs and UNNEST in DuckDB SQL through sverify's own lift
(`sverify.sql_lift`)."""

import json
from subprocess import CalledProcessError

import duckdb
import ibis
import pyarrow as pa
import pytest

from sverify.plan_json import Unsupported as Refused
from sverify_duckdb.sql import lift_duckdb as lift

pytestmark = pytest.mark.backend("duckdb")


def test_nested_values_have_no_order_yet():
    # DuckDB orders structs field by field; the model's order differs.
    schema = {"t": ibis.schema({"s": "struct<p: int64, q: int64>"})}
    with pytest.raises(Refused, match="ordering comparisons"):
        lift("SELECT a.s < b.s AS c FROM t AS a, t AS b", schema)


# #348: list literals, indexing and UNNEST in DuckDB's SQL. Lean's rows match
# DuckDB's (the eval check), and so do DuckDB's running the plan Lean writes (the
# round-trip check, #94).
LISTS = ibis.schema({"a": "int64", "l": "array<int64>"})
LIST_ROWS = [(1, [1, 2, 3]), (2, []), (3, None), (4, [5, None]), (None, [7])]
LIST_HAS_NULL = (
    "SELECT a, len(l) AS n, array_length(l) AS m, list_contains(l, 5) AS c,"
    " list_contains(l, a) AS ca, list_has(l, NULL) AS h, list_position(l, 2) AS p,"
    " list_position(l, NULL) AS pn, array_position(l, a + 1) AS pa FROM t"
)
LIST_QUERIES = [
    "SELECT [1, 2, 3] AS x",
    "SELECT [[1], [2, 3]] AS x",
    "SELECT [1, NULL] AS x",
    "SELECT [10, 20, 30][2] AS x",
    # list_extract's index is read as brackets read it: less 1, added back (#4598).
    "SELECT list_extract([10, 20, 30], 2) AS x, list_extract(l, -1) AS z FROM t",
    "SELECT a, l[1] AS f, l[-1] AS z, l[0] AS n, l[3] AS t3, l[-3] AS m FROM t",
    "SELECT a, UNNEST(l) AS e FROM t",
    "SELECT UNNEST([1, 2, 3]) AS e",
    "SELECT a, UNNEST(l) + 1 AS e FROM t WHERE a > 1",
    # The same UNNEST twice is one (DuckDB zips equal lists).
    "SELECT UNNEST(l) AS x, UNNEST(l) * 10 AS y FROM t",
    # #812: lengths, membership, positions, concatenation and lists of
    # computed elements, NULLs as DuckDB has them.
    LIST_HAS_NULL,
    "SELECT a, [a, 1] AS x, [a, NULL, a + 1] AS y, list_concat(l, [a]) AS z,"
    " list_concat(l, NULL) AS w, array_cat(NULL, l) AS v FROM t",
    "SELECT a FROM t WHERE list_contains(l, 2) OR len(l) > 1",
    # #327: append and prepend (a NULL list is empty, a NULL value an element),
    # the ends of a list, and flatten.
    "SELECT a, list_append(l, a) AS x, list_prepend(a, l) AS y, array_append(l, NULL) AS z,"
    " array_prepend(0, l) AS w FROM t",
    "SELECT a, list_first(l) AS f, list_last(l) AS z FROM t",
    # #5665: a list of only NULLs, and the empty list under a computed element, are written
    # back untyped; they take the type of what they are joined with.
    "SELECT a, list_append([CAST(NULL AS VARCHAR)], [NULL, 'mid'][2])[2] AS x FROM t",
    "SELECT a, list_prepend([NULL, 'mid'][2], [CAST(NULL AS VARCHAR)])[1] AS x FROM t",
    "SELECT a, CASE WHEN a > 1 THEN [CAST(NULL AS VARCHAR)] ELSE ['mid'] END AS x FROM t",
    "SELECT a, coalesce(CASE WHEN a > 1 THEN [CAST(NULL AS VARCHAR)] END, ['mid']) AS x FROM t",
    "SELECT a, list_append([[CAST(NULL AS VARCHAR)]], ['mid']) AS x FROM t",
    # #6391: a nested list had the type of its first element, so 1.5 came back as 2.
    "SELECT a, [[CAST(NULL AS DOUBLE)], [1.5::DOUBLE]] AS x FROM t",
    "SELECT a, [[[CAST(NULL AS DOUBLE)]], [[CAST(NULL AS DOUBLE)], [1.5::DOUBLE]]] AS x FROM t",
    "SELECT a, flatten([[CAST(NULL AS DATE)], [DATE '2024-01-02']])[2] = DATE '2024-01-02' AS x"
    " FROM t",
    "SELECT a, [[CAST(NULL AS VARCHAR)], ['mid']] AS x FROM t",
    "SELECT a, flatten([l, [a], l]) AS f, flatten([[a]]) AS g FROM t",
    # UNNEST in FROM, joined laterally (dbt-real): the select-list UNNEST, the
    # column named as DuckDB names it.
    "SELECT a, x FROM t, UNNEST(l) AS u(x)",
    "SELECT t.a, u.x + 1 AS y FROM t CROSS JOIN UNNEST(t.l) AS u(x) WHERE t.a > 1",
    "SELECT a, x FROM t, UNNEST([a, 10]) AS u(x)",
    # A bare alias names the column too, and `u` binds to it before the table.
    "SELECT a, u FROM t, UNNEST(l) AS u",
    "SELECT a, u + 1 AS v FROM t CROSS JOIN UNNEST(l) AS u WHERE u > 1",
    # A parenthesised index is 1-based too (#4351, L15).
    "SELECT a, list_extract(l, (1)) AS f FROM t",
    # A scalar subquery's UNNEST is its own, not the outer SELECT's (#4351, L12, L13).
    "SELECT a, (SELECT max(u) FROM (SELECT unnest([1, 2, 3]) AS u)) AS m FROM t",
    "SELECT a, (SELECT unnest([7, 8]) LIMIT 1) AS m FROM t",
    "SELECT unnest([a, a + 1]) AS u, (SELECT max(v) FROM (SELECT unnest([10, 20]) AS v)) AS m"
    " FROM t",
]


@pytest.mark.parametrize(
    ("dtype", "value"),
    [
        ("DOUBLE", "1.5::DOUBLE"),
        ("DATE", "DATE '2024-01-02'"),
        ("TIMESTAMP", "TIMESTAMP '2024-01-02 03:00:00'"),
    ],
)
@pytest.mark.parametrize(
    "form",
    [
        "[{null}, [{v}]]",
        "CASE WHEN a > 1 THEN {null} ELSE [{v}] END",
        "coalesce(CASE WHEN a > 1 THEN {null} END, [{v}])",
        "list_append([{null}], [{v}])",
        "coalesce({null}[1], {v})",
        "greatest({null}[1], {v})",
    ],
)
def test_a_list_of_nulls_has_the_type_of_what_it_stands_beside(form, dtype, value):
    """#5665, #6391: written back as a BIGINT's, it stands first here."""
    from sverify.engine import connect, put_table, run_plan, written_plan

    sql = f"SELECT a, {form.format(null=f'[CAST(NULL AS {dtype})]', v=value)} AS x FROM t"
    t = pa.table({"a": pa.array([1, 2], pa.int64())})
    con = connect()
    put_table(con, "t", t)
    plan = json.dumps(lift(sql, {"t": ibis.schema({"a": "int64"})}, "duckdb").plan)
    native = duckdb.connect()
    native.register("t", t)
    got = run_plan(con, written_plan(plan), "duckdb").to_pylist()
    want = native.sql(sql).to_arrow_table().to_pylist()
    assert sorted(map(repr, got)) == sorted(map(repr, want))


@pytest.mark.parametrize("sql", LIST_QUERIES)
def test_lists_lift_as_duckdb_reads_them(sql):
    from sverify._lean_eval import inline_tables, lean_values
    from sverify.engine import connect, put_table, run_plan, written_plan
    from sverify.testing import duckdb_sql

    con = connect()
    put_table(
        con,
        "t",
        pa.table(
            {
                "a": pa.array([r[0] for r in LIST_ROWS], pa.int64()),
                "l": pa.array([r[1] for r in LIST_ROWS], pa.list_(pa.int64())),
            }
        ),
    )
    plan = json.dumps(lift(sql, {"t": LISTS}, "duckdb").plan)
    lean = lean_values(json.dumps(inline_tables(json.loads(plan), {"t": LIST_ROWS})))
    want = [tuple(r.values()) for r in duckdb_sql(con, sql).to_pylist()]
    got = [tuple(r.values()) for r in run_plan(con, written_plan(plan), "duckdb").to_pylist()]
    if sql == LIST_HAS_NULL and duckdb.__version__ != "2.0.0":
        # DuckDB's own `list_has([], NULL)` is FALSE from 2.0.1, not NULL (D54's listed
        # exception); the written plan guards the needle and keeps the model's NULL.
        want = [(*r[:5], None if r[1] == 0 else r[5], *r[6:]) for r in want]
    assert sorted(map(repr, lean)) == sorted(map(repr, want))
    assert sorted(map(repr, got)) == sorted(map(repr, want))


@pytest.mark.parametrize(
    ("sql", "why"),
    [
        ("SELECT [] AS x", "empty list literal"),
        ("SELECT list_contains([1.5::DOUBLE], 1.5::DOUBLE) AS x", "list of float64"),
        ("SELECT list_contains(l, 'x') AS x FROM t", "list_contains of"),
        ("SELECT array_length(l, 1) AS x FROM t", "dimension"),
        ("SELECT ['nan'::DOUBLE] AS x", "DOUBLE constants"),
        ("SELECT l[1:2] AS x FROM t", "slices"),
        ("SELECT l[a] AS x FROM t", "constant index"),
        # A cast index was read one past the element (#4598); refused as l[CAST(…)] is.
        ("SELECT list_extract([10, 20], CAST(1 AS INT)) AS x", "constant index"),
        ("SELECT list_extract(l, a) AS x FROM t", "constant index"),
        ("SELECT [1, 2.5] AS x", "decimal"),
        ("SELECT UNNEST(l) AS x, UNNEST([1, 2]) AS y FROM t", "more than one UNNEST"),
        ("SELECT 'abc'[1] AS x", "indexing a string"),
        ("SELECT a, x FROM t, UNNEST(a) AS u(x)", "UNNEST of a int64"),
        ("SELECT a FROM t, UNNEST(l, l) AS u(x, y)", "one list"),
        # Without an alias DuckDB names the column `unnest`; SQLGlot resolves no such name.
        ("SELECT a, unnest FROM t, UNNEST(l)", "'unnest' could not be resolved"),
        ("SELECT t FROM t", "t is not supported yet"),
    ],
)
def test_list_refusals_say_why(sql, why):
    with pytest.raises(Refused, match=why):
        lift(sql, {"t": LISTS}, "duckdb")


@pytest.mark.parametrize(
    ("sql", "shown"),
    [
        ("SELECT [10, 20][CAST(1 AS INT)] AS x", "[10, 20][CAST(1 AS INT)]: "),
        ("SELECT list_extract([10, 20], CAST(1 AS INT)) AS x", "[10, 20][CAST(1 AS INT)]: "),
        ("SELECT list_extract(l, a) AS x FROM t", "t.l[t.a]: "),
        ("SELECT l[a] AS x FROM t", "t.l[t.a]: "),
        ("SELECT 'abc'[CAST(1 AS INT)] AS x", "'abc'[CAST(1 AS INT)]: "),
    ],
)
def test_a_refused_index_is_shown_as_written(sql, shown):
    """SQLGlot reads `l[k]` as `k + -1` (SG-16) and prints it back as `k + 0`;
    a refusal shows the index the query wrote (#4351)."""
    with pytest.raises(Refused) as e:
        lift(sql, {"t": LISTS}, "duckdb")
    assert str(e.value).startswith(shown), str(e.value)


def test_decimals_in_lists_and_structs_keep_their_scale():
    """Lean prints a decimal inside a list or struct with its scale; it
    printed the unscaled integer (`[10, 25]` for `[1.0, 2.5]`), which reached
    the replay's rows and counterexamples (#628)."""
    from decimal import Decimal

    from sverify._lean_eval import inline_tables, lean_values

    schemas = {
        "t": ibis.schema({"l": "array<decimal(4, 1)>", "s": "struct<a: string, b: decimal(9, 3)>"})
    }
    row = ([Decimal("1.0"), None, Decimal("-2.5")], {"a": "x", "b": Decimal("1.500")})
    plan = lift("SELECT l, s FROM t", schemas).plan
    got = lean_values(json.dumps(inline_tables(plan, {"t": [row]})))
    assert got == [([Decimal("1.0"), None, Decimal("-2.5")], ["x", Decimal("1.500")])]


#: The grid of `duckdb-list-contains-null`: DuckDB's `list_contains` of a NULL needle is NULL
#: at 2.0.0 and FALSE for an empty list from 2.0.1. The written plan gives the model's NULL.
CONTAINS_GRID = [
    (n, xs, x) for n, xs in enumerate([None, [], [1], [None], [1, None]]) for x in (None, 1, 2)
]


def test_list_contains_of_a_null_needle_is_null_at_every_list():
    from sverify._lean_eval import inline_tables, lean_values
    from sverify.engine import connect, put_table, run_plan, written_plan

    schema = {"n": "int64", "l": "array<int64>", "x": "int64"}
    con = connect()
    put_table(
        con,
        "g",
        pa.table(
            {
                "n": pa.array([r[0] for r in CONTAINS_GRID], pa.int64()),
                "l": pa.array([r[1] for r in CONTAINS_GRID], pa.list_(pa.int64())),
                "x": pa.array([r[2] for r in CONTAINS_GRID], pa.int64()),
            }
        ),
    )
    sql = "SELECT n, l, x, list_contains(l, x) AS c FROM g"
    plan = json.dumps(lift(sql, {"g": ibis.schema(schema)}, "duckdb").plan)
    lean = lean_values(json.dumps(inline_tables(json.loads(plan), {"g": CONTAINS_GRID})))
    got = [tuple(r.values()) for r in run_plan(con, written_plan(plan), "duckdb").to_pylist()]
    assert sorted(map(repr, got)) == sorted(map(repr, lean))
    assert all(c is None for *_, x, c in got if x is None)


@pytest.mark.parametrize("name", ["list_contains", "list_position"])
@pytest.mark.parametrize("double", ["l", "x", "both", "neither"])
def test_a_plan_that_searches_a_list_for_a_double_is_refused(name: str, double: str) -> None:
    """The front ends refuse the search, and the checker refuses it in a plan from elsewhere: which
    zero or NaN it finds is an option that these functions don't name (#5626)."""
    from sverify._lean_eval import inline_tables, lean_values

    schema = {"l": "array<int64>", "x": "int64"}
    sql = f"SELECT {name}(l, x) AS c, {name}(l, NULL) AS n FROM t"
    plan = lift(sql, {"t": ibis.schema(schema)}, "duckdb").plan
    rows = [([1, 2], 2)]
    if double == "neither":
        assert lean_values(json.dumps(inline_tables(plan, {"t": rows})))[0][0] in (True, 2)
        return
    [read] = _reads(plan)
    fp64 = {"fp64": {"nullability": "NULLABILITY_NULLABLE"}}
    types = read["baseSchema"]["struct"]["types"]
    if double != "x":
        types[0]["list"]["type"] = fp64
    if double != "l":
        types[1] = fp64
    with pytest.raises(CalledProcessError) as raised:
        lean_values(json.dumps(plan))
    assert f"{name} of a list or a value that may hold a double" in raised.value.stderr


def _reads(node: object) -> list[dict]:
    """The reads of a plan's JSON."""
    if isinstance(node, dict):
        found = [node["read"]] if "read" in node else []
        return found + [r for v in node.values() for r in _reads(v)]
    return [r for v in node for r in _reads(v)] if isinstance(node, list) else []
