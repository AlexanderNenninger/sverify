"""The shims of the translation from the reference to Polars (#444,
`sverify_polars.shims`).

Each shim is checked three ways on the edge cases of its Polars fact
(`engines/polars/facts/`): Polars's native expression differs from
the reference there (so the shim is needed), the shim gives the reference's
value, and a plan that uses it runs on Polars as `Rel.eval` (`substrait-check`)
evaluates it, oracle style.
"""

import ast
import json
import math
import random
from pathlib import Path

import ibis
import polars as pl
import pyarrow as pa
import pytest

import sverify as sv
from _repo import ROOT, needs_repo
from _zero import one_zero
from sverify._lean_eval import inline_tables, lean_rows, lean_values
from sverify.engine import (
    connect,
    engine_plan,
    run_plan,
    stated_plan,
    substrait_json,
    written_plan,
)
from sverify.errors import UnsupportedError
from sverify.ibis_substrait import to_substrait_json
from sverify_polars import engine as polars_engine
from sverify_polars import expr as polars_expr
from sverify_polars import lowering, shims

MIN, MAX = -(2**63), 2**63 - 1
INTS = ibis.schema({"g": "int64", "a": "int64", "b": "int64"})
FLOATS = ibis.schema({"g": "int64", "x": "float64"})


def rows_of(table) -> list[tuple]:
    return [tuple(r.values()) for r in table.to_pylist()]


def lean_and_polars(schema, rows, sql: str, doubles: bool = False) -> tuple[list, list]:
    """`Rel.eval`'s rows and Polars's for `sql` under the reference."""
    con = connect()
    con.create("r", schema, rows)
    plan = written_plan(substrait_json(con, sql, "portable"))
    inlined = json.dumps(inline_tables(json.loads(plan), {"r": rows}))
    lean = lean_values(inlined) if doubles else lean_rows(inlined)
    return lean, rows_of(run_plan(con, plan, "polars"))


def native(df: pl.DataFrame, *exprs: pl.Expr) -> list[tuple]:
    return df.select(e.alias(f"_{i}") for i, e in enumerate(exprs)).rows()


# --- The table -----------------------------------------------------------------


@needs_repo
def test_every_shim_and_guard_is_a_function_with_a_fact():
    options = (ROOT / "core" / "Sverify" / "Core" / "Options.lean").read_text()
    areas = (ROOT / "engines" / "areas.json").read_text()
    for s in shims.SHIMS:
        assert callable(getattr(shims, s.name)), s.name
        assert (ROOT / "engines/polars/facts" / f"{s.fact}.json").exists(), s.fact
        # An option of the catalogue, or a checklist item it does not have yet.
        assert f'id := "{s.option}"' in options or f'"id": "{s.option}"' in areas, s.option
    for g in shims.GUARDS:
        assert callable(getattr(shims, g.flag)), g.flag
        assert (ROOT / "engines/polars/facts" / f"{g.fact}.json").exists(), g.fact
        assert g.issue in polars_engine.ALL_GUARDS | {polars_engine.InfiniteResult.issue}
    assert len({s.name for s in shims.SHIMS}) == len(shims.SHIMS)


# --- Integer division and modulus: TRUNCATE ------------------------------------

#: polars-int-divide's and polars-int-modulus's cases: every sign pair, exact
#: and inexact, and `MIN % -1`.
DIVISIONS = [(-7, 2), (7, -2), (-7, -2), (7, 2), (1, -2), (-1, 2), (1, -7), (-6, 3), (MIN, -2),
             (MIN, 7), (MAX, -3), (0, -5)]  # fmt: skip


def test_polars_floors_and_the_lowering_truncates():
    """Polars's own `//` and `%` floor; the generated lowering's templates
    truncate (`sverify_polars.lowering`, #271)."""
    df = pl.DataFrame({"a": [a for a, _ in DIVISIONS], "b": [b for _, b in DIVISIONS]})
    a, b = pl.col("a"), pl.col("b")
    want = [_tdiv(a, b) for a, b in DIVISIONS]
    assert native(df, a // b, a % b) != want
    div, mod = polars_expr.lowered("idiv", a, b), polars_expr.lowered("imod", a, b)
    assert native(df, div.cast(pl.Int64), mod.cast(pl.Int64)) == want
    assert native(df, polars_expr.lowered("imod", pl.lit(MIN), pl.lit(-1))) == [(0,)]


def _tdiv(a: int, b: int) -> tuple[int, int]:
    q = abs(a) // abs(b) * (1 if (a < 0) == (b < 0) else -1)
    return q, a - b * q


def test_division_and_modulus_match_lean():
    rows = [(0, a, b) for a, b in DIVISIONS] + [(0, None, 2), (0, 3, None)]
    lean, polars = lean_and_polars(INTS, rows, "SELECT a // b AS q, a % b AS m FROM r")
    assert (
        lean
        == polars
        == [(None, None) if a is None or b is None else _tdiv(a, b) for _, a, b in rows]
    )


def test_division_guards():
    con = connect()
    con.create("r", INTS, [(0, MIN, -1)])
    plan = written_plan(substrait_json(con, "SELECT a // b AS q FROM r", "portable"))
    with pytest.raises(polars_engine.Overflow):
        run_plan(con, plan, "polars")
    con.create("r", INTS, [(0, 1, 0)])
    with pytest.raises(polars_engine.DivisionByZero):
        run_plan(con, plan, "polars")
    # Without the guards Polars's own value is left: a verified plan has none.
    assert polars_engine.run(plan, {"r": con._arrow["r"]}, guards=False)["q"].to_pylist() == [None]


# --- Integer arithmetic: native, with the overflow guard ------------------------


def test_integer_arithmetic_is_native_and_guarded():
    rows = [(0, MAX - 1, 1), (0, MIN, 0), (0, -(2**31), 2**31), (0, None, 5)]
    lean, polars = lean_and_polars(INTS, rows, "SELECT a + b, a - b, a * b FROM r")
    assert lean == polars
    con = connect()
    con.create("r", INTS, [(0, MAX, 1)])
    plan = written_plan(substrait_json(con, "SELECT a + b AS s FROM r", "portable"))
    with pytest.raises(polars_engine.IntegerOverflow):
        run_plan(con, plan, "polars")
    # Polars wraps (polars-int-arith): what the guard is for.
    out = polars_engine.run(plan, {"r": con._arrow["r"]}, guards=False)
    assert out["s"].to_pylist() == [MIN]


# --- SUM and AVG of integers -----------------------------------------------------

GROUPED = [(1, 2**62, 0), (1, 2**62, 0), (2, None, 0), (3, -7, 0), (3, 2, 0), (3, 2, 0),
           (4, -5, 0), (4, 2, 0), (5, MIN, 0), (5, MIN + 1, 0)]  # fmt: skip


def test_polars_sums_nothing_to_zero_and_averages_to_a_double():
    df = pl.DataFrame({"a": [None]}, schema={"a": pl.Int64})
    v = pl.col("a")
    assert native(df, v.sum(), v.mean()) == [(0, None)]
    # The exact sum is Polars's 0 too: the plan reads it as NULL (`Rel.aggShims`).
    assert native(df, shims.int_sum(v), shims.avg_int_declared(v)) == [(0, None)]
    df = pl.DataFrame({"a": [-7, 2, 2]})
    assert native(df, v.mean()) == [(-1.0,)]
    assert native(df, shims.avg_int_declared(v)) == [(-1,)]
    df = pl.DataFrame({"a": [2**62, 2**62, 1]})  # polars-avg-int: rounds above 2^53
    exact = (2**63 + 1) // 3
    assert native(df, v.mean()) != [(float(exact),)] or int(native(df, v.mean())[0][0]) != exact
    assert native(df, shims.avg_int_declared(v)) == [(exact,)]


@pytest.mark.parametrize("measure", ["SUM(a)", "CAST(floor(AVG(a)) AS BIGINT)", "COUNT(a)"])
def test_integer_sum_and_avg_match_lean(measure):
    # Groups 1 and 5 leave 64 bits when summed.
    rows = [r for r in GROUPED if r[0] not in (1, 5)] if measure == "SUM(a)" else GROUPED
    lean, polars = lean_and_polars(INTS, rows, f"SELECT g, {measure} AS m FROM r GROUP BY g")
    assert lean == polars


def test_the_plan_writes_the_empty_sum_shim_for_polars_only():
    """`engine_plan` writes Polars's `SUM`s through `Rel.aggShims`: each with
    its `COUNT` beside it, NULL where that is 0. Polars's writer reads every
    plan through it (`_translate`), so its entry points, the runners and the
    store's merge alike, give the reference's NULL; Polars's own `sum` gives
    0. DuckDB's plan is the plan with its sorts stated."""
    con = connect()
    con.create("r", INTS, [(2, None, 0)])
    plan = written_plan(substrait_json(con, "SELECT g, SUM(a) AS s FROM r GROUP BY g", "portable"))
    assert '"ifThen"' in engine_plan(plan, "polars")
    assert engine_plan(plan, "duckdb") == stated_plan(plan)
    tables = {"r": con._arrow["r"]}
    assert polars_engine.run(plan, tables)["s"].to_pylist() == [None]
    assert polars_engine.to_lazy(plan, tables).collect()["s"].to_list() == [None]
    assert pl.DataFrame({"a": [None]}, schema={"a": pl.Int64}).select(pl.col("a").sum()).item() == 0
    assert rows_of(run_plan(con, plan, "polars")) == [(2, None)]


def _measure_counts(node) -> list[int]:
    """The number of measures of each aggregate in a plan, then of its window
    functions, if it has any."""
    found, windows, stack = [], 0, [node]
    while stack:
        n = stack.pop()
        if isinstance(n, dict):
            if isinstance(n.get("aggregate"), dict) and "measures" in n["aggregate"]:
                found.append(len(n["aggregate"]["measures"]))
            windows += "windowFunction" in n
            stack.extend(n.values())
        elif isinstance(n, list):
            stack.extend(n)
    return found + ([windows] if windows else [])


@pytest.mark.parametrize(
    ("sql", "counts"),
    [
        ("SELECT g, SUM(a) AS s, MIN(a) AS m, COUNT(a) AS c FROM r GROUP BY g", [4]),
        ("SELECT g, ROW_NUMBER() OVER (ORDER BY g) AS n, "
         "SUM(a) OVER (ORDER BY g ROWS BETWEEN 1 PRECEDING AND 1 PRECEDING) AS s FROM r", [3]),
    ],
)  # fmt: skip
def test_only_shimmed_measures_get_a_count(sql, counts):
    """A `SUM` beside measures Polars computes as the reference does gets the
    one `COUNT` beside it, and they get none (`Rel.aggShims`, one kind per
    measure); Polars still gives the reference's rows."""
    rows = [(1, 5, 0), (2, None, 0), (2, None, 0), (3, 7, 0)]
    lean, polars = lean_and_polars(INTS, rows, sql)
    assert sorted(lean) == sorted(polars)
    con = connect()
    con.create("r", INTS, rows)
    plan = written_plan(substrait_json(con, sql, "portable"))
    assert _measure_counts(json.loads(engine_plan(plan, "polars"))) == counts


PICKS = ibis.table({"k": "int64", "x": "string", "o": "int64"}, name="t")
#: Group 1: NULLs before and after the first value in `o`'s order; 2: only NULLs.
PICK_ROWS = [(1, None, 1), (1, "b", 2), (1, None, 3), (1, "c", 4), (1, None, 5),
             (2, None, 1), (2, None, 2), (3, "p", 1)]  # fmt: skip


def test_first_and_last_skip_nulls_through_the_plan():
    """Polars's `first` and `last` keep a NULL (polars-first-last), so the
    checker writes each again with `AND NOT v IS NULL` in its filter
    (`AggShimKind.nulls`, D78), and Polars gives the reference's rows."""
    from sverify.engine import plan_json, put_table

    con = connect()
    cols = {c: [r[i] for r in PICK_ROWS] for i, c in enumerate("kxo")}
    put_table(con, "t", pa.table(cols))
    expr = PICKS.group_by("k").aggregate(
        f=PICKS.x.first(order_by=PICKS.o), l=PICKS.x.last(order_by=PICKS.o)
    )
    plan = written_plan(plan_json(con, expr))
    lean = lean_rows(json.dumps(inline_tables(json.loads(plan), {"t": PICK_ROWS})))
    got = rows_of(polars_engine.run(plan, {"t": con._arrow["t"]}))
    assert sorted(got) == sorted(lean)
    assert dict((r[0], r[1:]) for r in got)[2] == (None, None)
    # Each measure's block is its helper without NULLs alone: the guard never
    # reads the native measure, so the plan doesn't compute it (ruling 365).
    assert _measure_counts(json.loads(engine_plan(plan, "polars"))) == [2]
    # DuckDB's table keeps the NULL too, so its plan carries the shim as well.
    assert _measure_counts(json.loads(engine_plan(plan, "duckdb"))) == [2]


def test_a_window_sum_over_an_empty_frame_is_null_and_proved():
    """A window `SUM` over a frame that can hold no values: the checker writes
    its guard into the plan too (`shimWindow`), so the first row's empty frame
    and the second's frame of a NULL are NULL, as the reference gives, and
    the route cites `Rel.AllowedI.aggShims` for the windowed plan as well."""
    from sverify import report_json

    rows = [(1, 5, 0), (2, None, 0), (3, None, 0), (4, 7, 0)]
    frame = "OVER (ORDER BY g ROWS BETWEEN 1 PRECEDING AND 1 PRECEDING)"
    sql = f"SELECT g, SUM(a) {frame} AS s, AVG(a) {frame} AS m FROM r"
    lean, polars = lean_and_polars(INTS, rows, sql, doubles=True)
    assert sorted(lean) == sorted(polars)
    assert [r[1:] for r in sorted(polars)] == [(None, None), (5, 5.0), (None, None), (None, None)]
    con = connect()
    con.create("r", INTS, rows)
    plan = written_plan(substrait_json(con, sql, "portable"))
    assert '"ifThen"' in engine_plan(plan, "polars")
    route = report_json.route_json(sv.verify(sql, tables={"r": INTS}).route("polars"))
    assert "Rel.AllowedI.aggShims" in route["theorems"]


@pytest.mark.parametrize(
    "frame",
    ["ROWS BETWEEN 1 PRECEDING AND 1 PRECEDING", "ROWS BETWEEN 2 PRECEDING AND 1 PRECEDING"],
)
def test_an_empty_frame_sums_to_null_on_the_runner(frame):
    """Through Polars's runner (`run_plan`), whose plan `engine_plan` writes:
    a row whose frame holds no rows, or only NULLs, sums to NULL, as the
    reference gives (#2791's review). Polars refuses a `RANGE` frame with
    offsets over an integer (#2540); `test_time` has the time windows'."""
    rows = [(1, 5, 0), (2, None, 0), (4, 7, 0), (5, None, 0)]
    sql = f"SELECT g, SUM(a) OVER (ORDER BY g {frame}) AS s FROM r"
    lean, polars = lean_and_polars(INTS, rows, sql)
    assert sorted(lean) == sorted(polars)
    assert None in [s for _, s in polars]


def test_a_plan_without_an_aggregate_takes_no_checker_call(monkeypatch):
    import sverify.engine as se

    con = connect()
    con.create("r", INTS, [(1, 2, 3)])
    plan = written_plan(substrait_json(con, "SELECT a + b AS s FROM r", "portable"))
    monkeypatch.setattr(se, "run_checker", lambda *a: pytest.fail("checker called"))
    assert engine_plan(plan, "polars") == plan


@pytest.mark.parametrize("where", ["WHERE g > 9", "WHERE g = 2", ""])
def test_ungrouped_sum_of_nothing_is_null(where):
    rows = [r for r in GROUPED if r[0] in (2, 3, 4)]
    sql = f"SELECT SUM(a) AS s, CAST(floor(AVG(a)) AS BIGINT) AS m FROM r {where}"
    lean, polars = lean_and_polars(INTS, rows, sql)
    assert lean == polars
    if where:
        assert polars == [(None, None)]


def test_sum_overflow_is_guarded_with_or_without_the_other_guards():
    con = connect()
    con.create("r", INTS, GROUPED[:2])
    plan = written_plan(substrait_json(con, "SELECT g, SUM(a) AS s FROM r GROUP BY g", "portable"))
    for guards in (True, False, {"SUM overflow"}):
        with pytest.raises(polars_engine.SumOverflow, match="SUM leaves 64 bits"):
            polars_engine.run(plan, {"r": con._arrow["r"]}, guards=guards)
    # Not assumed: no check, and the sum outside 64 bits is NULL.
    out = polars_engine.run(plan, {"r": con._arrow["r"]}, guards=set())
    assert out["s"].to_pylist() == [None]


# --- Doubles ---------------------------------------------------------------------

#: Sums every order gives exactly: halves and small integers.
XS = [(1, 0.5), (1, -2.5), (1, 1.5), (2, None), (3, -0.0), (4, 2.5), (4, -2.5), (5, math.nan),
      (5, 1.0)]  # fmt: skip


@pytest.mark.parametrize("measure", ["SUM(x)", "AVG(x)"])
def test_float_sum_and_avg_match_lean(measure):
    sql = f"SELECT g, {measure} AS m FROM r GROUP BY g"
    lean, polars = lean_and_polars(FLOATS, XS, sql, doubles=True)
    assert [g for g, _ in polars] == [g for g, _ in lean]
    for (_, want), (_, got) in zip(lean, polars, strict=True):
        # Lean prints six decimals; `sum_order = ANY` allows Polars's order.
        assert (
            (want is None and got is None)
            or math.isclose(want, got, abs_tol=1e-6)
            or (math.isnan(want) and math.isnan(got))
        ), (lean, polars)
    # A zero sum is compared up to its class: its member is Polars's
    # (polars-sum-negative-zero, ruling 411).


#: #3029's window case and grouped sums of zeros, each under the tie-down the
#: report suggests (ruling 301), run by `polars_engine` in a process with four
#: threads (where #3029's fold gave -0.0) and small morsels. It prints how many
#: zeros it saw, and how many of them are negative.
_TIED_DOWN = """
import math
import ibis
from sverify.engine import connect, substrait_json, written_plan
from sverify_polars import engine as polars_engine
TIE = "CASE WHEN {c} = 0.0 THEN 0.0 WHEN isnan({c}) THEN CAST('NaN' AS DOUBLE) ELSE {c} END"
con = connect("duckdb")
rows = [(None, None, None, None)] * 5 + [(None, None, 0, -0.0)]
con.create("w", ibis.schema({"p": "int64", "k": "int64", "j": "int64", "v": "float64"}), rows)
# 300 rows: groups of two -0.0 and groups of one, between groups of 1.0.
rows = [(k, -0.0) for k in range(0, 150, 3) for _ in range(2)]
rows += [(k, -0.0) for k in range(1, 150, 3)] + [(k, 1.0) for k in range(2, 150, 3)]
con.create("r", ibis.schema({"g": "int64", "x": "float64"}), (rows * 2)[:300])
frame = "PARTITION BY p, j ROWS BETWEEN CURRENT ROW AND UNBOUNDED FOLLOWING"
queries = [f"SELECT {fn}(v) OVER ({frame}) AS s, 0.0 AS m FROM w" for fn in ("SUM", "AVG")]
queries += ["SELECT g, SUM(x) AS s, AVG(x) AS m FROM r GROUP BY g",
            "SELECT SUM(x) AS s, AVG(x) AS m FROM r WHERE x = 0.0"]
signs = []
for sql in queries:
    tied = f"SELECT {TIE.format(c='s')} AS s, {TIE.format(c='m')} AS m FROM ({sql}) AS q"
    plan = written_plan(substrait_json(con, tied, "portable"))
    out = polars_engine.run(plan, {"w": con._arrow["w"], "r": con._arrow["r"]})
    signs += [v for c in ("s", "m") for v in out[c].to_pylist() if v == 0.0]
print(len(signs), sum(math.copysign(1.0, v) < 0 for v in signs))
"""


def test_a_tied_down_double_sum_or_avg_reruns_exactly_on_four_threads():
    """Ruling 411 C2 (#3029): Polars's double `SUM` and `AVG` give Polars's own
    zero, which the exact level names open; under the tie-down the report
    suggests, every zero is `+0.0`, on the streaming engine with four threads,
    the thread count at which #3029's block fold gave `-0.0`: the window's
    folds, and the grouped and ungrouped aggregates. Polars reads
    `POLARS_MAX_THREADS` at import, so it runs in a process of its own."""
    zeros, negative = map(int, _small_streaming(_TIED_DOWN, POLARS_MAX_THREADS="4").split())
    assert zeros > 100 and negative == 0


@pytest.mark.parametrize(
    "sql",
    ["SELECT g, AVG(x) AS m FROM r GROUP BY g", "SELECT AVG(x) AS m FROM r WHERE g > 9"],
)
def test_an_avg_of_no_values_is_null(sql):
    """An all-NULL group and an empty input: `AVG` is NULL, as in Lean."""
    lean, polars = lean_and_polars(FLOATS, [(1, None), (1, None), (2, -0.0)], sql, doubles=True)
    assert polars == lean
    assert polars[0][-1] is None


def test_float_sum_of_nothing_is_null():
    lean, polars = lean_and_polars(
        FLOATS, XS, "SELECT SUM(x) AS s, AVG(x) AS m FROM r WHERE g > 9", doubles=True
    )
    assert lean == polars == [(None, None)]


def test_float_sum_of_both_infinities_is_guarded():
    con = connect()
    con.create("r", FLOATS, [(1, math.inf), (1, -math.inf)])
    plan = written_plan(substrait_json(con, "SELECT g, SUM(x) AS s FROM r GROUP BY g", "portable"))
    with pytest.raises(polars_engine.DomainError, match="would make a NaN"):
        polars_engine.run(plan, {"r": con._arrow["r"]})
    # polars-nonfinite-aggregates: NaN, where the reference raises.
    out = polars_engine.run(plan, {"r": con._arrow["r"]}, guards=False)
    assert math.isnan(out["s"].to_pylist()[0])


@pytest.mark.parametrize(
    "sql",
    ["SELECT x * 10.0 AS y FROM r", "SELECT g, SUM(x) AS y FROM r GROUP BY g",
     "SELECT g, AVG(x) AS y FROM r GROUP BY g"],
)  # fmt: skip
def test_overflow_to_infinity_is_checked_when_assumed(sql):
    """#575: the reference assumes finite doubles give finite results; the
    report lists it, and the run checks it on the data."""
    con = connect()
    con.create("r", FLOATS, [(1, 1e308), (1, 1e308)])
    plan = written_plan(substrait_json(con, sql, "portable"))
    tables = {"r": con._arrow["r"]}
    # Checked by the default guards, by name, and without guards, as a
    # `SUM`'s overflow is (`Issue.assumed`).
    for guards in (True, {"overflow to infinity"}, False):
        with pytest.raises(polars_engine.InfiniteResult):
            polars_engine.run(plan, tables, guards=guards)


def test_unknown_guards_are_refused():
    with pytest.raises(ValueError, match="unknown issues"):
        polars_engine.checks_of({"overflw"})


# --- ROUND: TIE_AWAY_FROM_ZERO ----------------------------------------------------

HALVES = [0.5, 1.5, 2.5, -0.5, -2.5, 0.49999999999999994, 4503599627370495.5]


def test_polars_rounds_halves_to_even_and_the_shim_away_from_zero():
    df = pl.DataFrame({"x": HALVES})
    x = pl.col("x")
    want = [(math.copysign(math.floor(abs(v) + 0.5), v) if abs(v) % 1 == 0.5 else round(v),)
            for v in HALVES]  # fmt: skip
    assert native(df, x.round(0)) != want
    assert native(df, shims.round_half_away(x)) == want


def test_round_matches_lean():
    rows = [(0, v) for v in HALVES] + [(0, None)]
    lean, polars = lean_and_polars(FLOATS, rows, "SELECT ROUND(x) AS y FROM r", doubles=True)
    assert lean == polars


# --- Sorts: NULL order and ties ---------------------------------------------------

SORTABLE = [(1, 2, 0), (1, None, 1), (2, 0, 2), (3, None, 3), (4, 2, 4), (5, 0, 5)]


@pytest.mark.parametrize(
    "direction", ["", "ASC NULLS FIRST", "ASC NULLS LAST", "DESC NULLS FIRST", "DESC NULLS LAST"]
)
def test_sort_null_order_and_ties_match_lean(direction):
    sql = f"SELECT g, a, b FROM r ORDER BY a {direction}"
    lean, polars = lean_and_polars(INTS, SORTABLE, sql)
    assert lean == polars
    # Ties (a = 2, a = 0) keep their input order.
    assert [g for g, a, _ in polars if a == 2] == [1, 4]


def test_polars_puts_nulls_first_and_the_shim_states_each_key():
    df = pl.DataFrame({"a": [2, None, 0]})
    assert df.sort("a", descending=True)["a"].to_list()[0] is None  # polars-null-order
    desc, last = shims.SORT_DIRECTIONS["SORT_DIRECTION_DESC_NULLS_LAST"]
    assert df.sort("a", descending=desc, nulls_last=last)["a"].to_list() == [2, 0, None]


def test_an_unspecified_direction_is_ascending_with_nulls_last():
    """D6/D8: `SORT_DIRECTION_UNSPECIFIED` (left out of protobuf's JSON) is
    the model's default `SortKey`. `stated_plan` writes it as the reference
    reads it (`Rel.writeSorts`, ruling 289 O1), so the plan with the stated
    direction is the oracle. The writer reads every plan through
    `engine_plan`, which states the keys, so an open key runs as stated."""
    con = connect()
    con.create("r", INTS, SORTABLE)
    plan = json.loads(
        written_plan(substrait_json(con, "SELECT g, a FROM r ORDER BY a", "portable"))
    )
    stated = rows_of(polars_engine.run(plan, {"r": con._arrow["r"]}))
    keys = [
        s
        for s in _find(plan, "sorts")
        for s in s
        if s["direction"] == "SORT_DIRECTION_ASC_NULLS_LAST"
    ]
    assert keys
    for unspecified in ("SORT_DIRECTION_UNSPECIFIED", None):
        for k in keys:
            if unspecified is None:
                k.pop("direction", None)
            else:
                k["direction"] = unspecified
        assert rows_of(polars_engine.run(plan, {"r": con._arrow["r"]})) == stated
        written = stated_plan(json.dumps(plan))
        assert rows_of(polars_engine.run(written, {"r": con._arrow["r"]})) == stated
    assert [a for _, a in stated][-2:] == [None, None]


def _find(node, key):
    if isinstance(node, dict):
        if key in node:
            yield node[key]
        for v in node.values():
            yield from _find(v, key)
    elif isinstance(node, list):
        for v in node:
            yield from _find(v, key)


def test_avg_of_integers_in_the_declared_type_matches_lean():
    """`AggFn.iavg`: an `AVG` of integers whose output type is an integer,
    which a producer states (no lift writes it from SQL)."""
    con = connect()
    con.create("r", INTS, GROUPED)
    plan = json.loads(
        written_plan(substrait_json(con, "SELECT g, AVG(a) AS m FROM r GROUP BY g", "portable"))
    )
    (measure,) = [m["measure"] for ms in _find(plan, "measures") for m in ms]
    arg = measure["arguments"][0]["value"]
    measure["arguments"][0]["value"] = arg["cast"]["input"]
    measure["outputType"] = {"i64": {"nullability": "NULLABILITY_NULLABLE"}}
    lean = lean_rows(json.dumps(inline_tables(plan, {"r": GROUPED})))
    polars = rows_of(polars_engine.run(plan, {"r": con._arrow["r"]}))
    assert lean == polars
    assert dict(polars)[3] == -1  # (-7 + 2 + 2) / 3, truncated toward zero
    assert dict(polars)[2] is None
    # Sums past 2⁶³, where Polars's own `sum` wraps (polars-sum-int): the exact
    # mean, and -(2⁶⁴ - 1) / 2 truncated toward zero (ruling 329, F4-3).
    assert dict(polars)[1] == 2**62
    assert dict(polars)[5] == MIN + 1


# --- Variances: one NaN or infinity ----------------------------------------------


@pytest.mark.parametrize("mode", ["streaming", "in-memory"])
@pytest.mark.parametrize("grouped", [True, False], ids=["grouped", "ungrouped"])
@pytest.mark.parametrize("x", [math.nan, math.inf, -math.inf], ids=["nan", "inf", "-inf"])
def test_polars_variance_of_one_nonfinite_value_is_nan(x, grouped, mode):
    """polars-var-pop-one-nan-2: `var(ddof=0)` and `std(ddof=0)` of one NaN or
    infinity are NaN, the reference's `varOf`, on both engines, grouped and
    ungrouped, the one-row streaming `group_by` of PL-14 included. Polars
    2.1.0 gave 0.0 there, which the guard `nan_through` covered until 2.2."""
    lf = pl.LazyFrame({"g": [1], "x": [x]}, schema={"g": pl.Int64, "x": pl.Float64})
    aggs = [pl.col("x").var(ddof=0).alias("v"), pl.col("x").std(ddof=0).alias("s")]
    q = lf.group_by("g").agg(aggs) if grouped else lf.select(aggs)
    out = q.collect(engine=mode)
    assert math.isnan(out["v"][0]) and math.isnan(out["s"][0]), out


# --- Strings: positions in characters, from 1 -----------------------------------

STRINGS = ibis.schema({"g": "int64", "s": "string", "t": "string"})
#: polars-strpos's and polars-substring's cases: multibyte characters, the
#: empty string and pattern, absent patterns, NULLs.
TEXTS = [(0, "héllo", "l"), (1, "日本語本", "本"), (2, "", ""), (3, "", "a"), (4, "abc", ""),
         (5, "abcabc", "bc"), (6, "abc", "z"), (7, None, "a"), (8, "a", None)]  # fmt: skip


def test_polars_finds_characters_from_zero_and_the_template_from_one():
    """`str.find` counts characters from 0, NULL where `t` is absent
    (polars-strpos-2); the generated table's template (`Polars.strposTemplate`,
    ruling 286) counts characters from 1, from the split, and never calls
    `str.find`."""
    df = pl.DataFrame({"s": [s for _, s, _ in TEXTS], "t": [t for _, _, t in TEXTS]})
    s, t = pl.col("s"), pl.col("t")
    want = [
        (None,) if a is None or b is None else (a.find(b) + 1,) for _, a, b in TEXTS
    ]  # `Text.strpos`, as Python's `find`
    found = [(None if p is None or p == 0 else p - 1,) for (p,) in want]
    assert native(df, s.str.find(t, literal=True)) == found
    out = lowering.render("Substrait.BinFn.strpos", [s, t])
    assert out is not None and "find" not in str(out)
    assert native(df, out) == want


def test_strpos_matches_lean():
    lean, polars = lean_and_polars(STRINGS, TEXTS, "SELECT g, strpos(s, t) AS p FROM r")
    assert lean == polars


@pytest.mark.parametrize("start", [-10, -4, -3, -1, 0, 1, 2, 5])
def test_substring_with_a_negative_start_matches_lean(start):
    sql = f"SELECT g, substring(s, {start}, 2) AS a, substring(s, {start}) AS b FROM r"
    lean, polars = lean_and_polars(STRINGS, TEXTS, sql)
    assert lean == polars


# --- Double group keys: one zero, one NaN ---------------------------------------


def test_double_group_keys_have_one_zero_and_one_nan():
    """B2: Polars groups `-0.0` with `0.0` but keeps the first zero it sees
    as the key (polars-zero-sign-streaming), a member of the class."""
    df = pl.DataFrame({"x": [-0.0, 0.0, math.nan, -math.nan]})
    keys = df.group_by("x", maintain_order=True).len()["x"].to_list()
    assert math.copysign(1.0, keys[0]) == -1.0
    rows = [(1, -0.0), (2, 0.0), (3, math.nan), (4, -math.nan), (5, None), (6, -0.0)]
    lean, polars = lean_and_polars(
        FLOATS, rows, "SELECT x, COUNT(*) AS n FROM r GROUP BY x", doubles=True
    )
    assert _same(lean, polars)
    assert [n for _, n in polars] == [3, 2, 1]


# --- Refused ---------------------------------------------------------------------


def test_md5_is_refused_on_polars_with_the_reason():
    """G1: no Polars expression computes `md5`; the engine support table
    (`EngineEntry.functions`) refuses it before the run, naming its fact."""
    con = connect()
    con.create("r", STRINGS, TEXTS)
    t = ibis.table(STRINGS, name="r")
    plan = written_plan(to_substrait_json(t.select(h=t.s.hexdigest("md5"))))
    with pytest.raises(UnsupportedError, match="polars-string-functions-missing.json"):
        run_plan(con, plan, "polars")


# --- The streaming engine ---------------------------------------------------------


#: Polars's streaming thresholds, shrunk so that a few thousand rows take the
#: paths millions of rows take: rows per morsel (default 100 000) and the
#: buffered bytes above which a sort partitions its input (32 MiB). Polars
#: reads them at start-up, so the tests that need them run in a subprocess.
SMALL_STREAMING = {
    "POLARS_IDEAL_MORSEL_SIZE": "64",
    "POLARS_SORT_PARTITION_THRESHOLD_BYTES": "1024",
}


def _small_streaming(code: str, **env: str) -> str:
    """Run `code` in a Python process with `SMALL_STREAMING` (and `env`) set;
    its standard output."""
    import os
    import subprocess
    import sys

    out = subprocess.run(
        [sys.executable, "-c", code],
        env={**os.environ, **SMALL_STREAMING, **env},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert out.returncode == 0, out.stderr
    return out.stdout


def test_collect_names_the_streaming_engine_and_its_optimizations(monkeypatch):
    """The translation's claim: every plan is collected on the streaming
    engine, without predicate pushdown or common-subexpression elimination."""
    seen = {}

    def collect(self, **kwargs):
        seen.update(kwargs)
        return pl.DataFrame()

    monkeypatch.setattr(pl.LazyFrame, "collect", collect)
    polars_engine.collect_streaming(pl.LazyFrame(), optimizations=polars_engine._OPTIMIZATIONS)
    assert seen["engine"] == "streaming"
    flags = polars_engine._OPTIMIZATIONS
    assert not flags.predicate_pushdown and not flags.comm_subexpr_elim


_BATCHES = """
import polars as pl
from sverify_polars import engine as polars_engine
calls = []
def f(s):
    calls.append(len(s))
    return s
lf = pl.LazyFrame({"x": range(300)}).select(
    pl.col("x").map_batches(f, return_dtype=pl.Int64, is_elementwise=True)
)
if CONFIG:
    pl.Config.set_engine_affinity("in-memory")
lf.collect(engine="in-memory"); a = len(calls); calls.clear()
polars_engine.collect(lf); print(a, len(calls))
"""


@pytest.mark.parametrize(
    "setting",
    [{}, {"POLARS_ENGINE_AFFINITY": "in-memory"}, {"POLARS_FORCE_STREAMING": "0"},
     {"POLARS_AUTO_STREAMING": "0"}, "config"],
)  # fmt: skip
def test_queries_stream_whatever_the_settings(setting):
    """Polars keeps an explicit `engine="streaming"` whatever `pl.Config` and
    the environment say: with 64-row morsels, 300 rows are one batch in
    memory and several streamed."""
    env = {} if setting == "config" else setting
    code = _BATCHES.replace("CONFIG", str(setting == "config"))
    in_memory, streamed = map(int, _small_streaming(code, **env).split())
    assert in_memory == 1 and streamed > 1


def test_fallback_nodes_are_found():
    """`fallback_nodes` reads the physical plan: a list per group runs on
    the in-memory engine, a sum per group streams."""
    lf = pl.LazyFrame({"g": [1, 2, 1], "x": [1.0, 2.0, 3.0]}).group_by("g", maintain_order=True)
    assert polars_engine.fallback_nodes(lf.agg(pl.col("x").sum())) == []
    (node,) = polars_engine.fallback_nodes(lf.agg(pl.col("x").implode()))
    assert node.startswith("in-memory-map: AGGREGATE")
    assert polars_engine.disallowed_fallbacks(lf.agg(pl.col("x").implode())) == []
    q = lf.agg(pl.col("x").median())
    assert polars_engine.disallowed_fallbacks(q) == polars_engine.fallback_nodes(q) != []


def test_the_streaming_check_fails_where_it_cannot_inspect_the_plan(monkeypatch):
    """#3735: `_suite._polars_plans_stream` wraps `collect`. Where inspecting
    the plan breaks (here `show_graph`), a plan that runs fails the test, and
    a plan that fails keeps its own error."""
    monkeypatch.setattr(pl.LazyFrame, "show_graph", _raise_runtime_error)
    with pytest.raises(AssertionError, match="not checked"):
        polars_engine.collect(pl.LazyFrame({"x": [42]}))
    with pytest.raises(pl.exceptions.ColumnNotFoundError):
        polars_engine.collect(pl.LazyFrame({"x": [42]}).select("y"))


def _raise_runtime_error(*args, **kwargs):
    raise RuntimeError("show_graph broke")


# --- CASE: Polars computes every branch -----------------------------------------

CASES = ibis.schema({"a": "int64", "b": "int64", "x": "float64", "s": "string"})
CASE_ROWS = [(10, 0, 0.0, "ab"), (MIN, -1, -1.0, None), (7, -2, math.nan, "日本"),
             (3, 2, 1e308, "")]  # fmt: skip


@pytest.mark.parametrize(
    "case",
    ["CASE WHEN b <> 0 THEN a % b END",
     "CASE WHEN b <> 0 AND NOT (a = -9223372036854775808 AND b = -1) THEN a // b END",
     "CASE WHEN a > -9223372036854775808 THEN -a END",
     "CASE WHEN a < 1000 AND a > -1000 THEN a * a END",
     "CASE WHEN x = x AND x < 1e18 AND x > -1e18 THEN CAST(floor(x) AS BIGINT) END",
     "CASE WHEN x > 0 THEN sqrt(x) END",
     "CASE WHEN b > 0 THEN pow(a, b) END",
     "CASE WHEN a < 100 THEN repeat(s, a) END",
     "CASE WHEN a > 0 THEN CAST(a AS INTEGER) END",
     # Polars's CSE may hoist a repeated subexpression out of its branch
     # (`csee.rs`); the translator's casts are masked inside the expression.
     "CASE WHEN x = x AND x < 1e18 AND x > -1e18"
     " THEN CAST(floor(x) AS BIGINT) + CAST(floor(x) AS BIGINT)"
     " WHEN x = x AND x < 1e17 THEN CAST(floor(x) AS BIGINT) END"],
)  # fmt: skip
def test_an_untaken_branch_neither_raises_nor_leaks(case):
    """Polars evaluates both sides of `when/then/otherwise` on every row. The
    translator gives an untaken branch safe arguments (a divisor of 1, a
    shift of 0) and masks its issues, as `Expr.issues` does, so a guarded
    `a // b`, overflow or cast raises nowhere and gives `Rel.eval`'s rows."""
    sql = f"SELECT {case} AS y FROM r"
    lean, polars = lean_and_polars(CASES, CASE_ROWS, sql, doubles="x" in case or "pow" in case)
    if "x" in case and "BIGINT" not in case:
        assert [y is None for (y,) in lean] == [y is None for (y,) in polars]
    else:
        assert lean == polars


@needs_repo
def test_every_shim_and_guard_is_a_lean_theorem():
    """#444: each shim and guard is proved once, as `Polars.<name>` in
    `engines/polars/Sverify/Polars/Shims.lean`, or as `Shim.<name>` in
    `engines/Sverify/Engines/Shims.lean` where another engine writes it the same way;
    the Polars rows of the option table name those theorems (a `run_cmd`
    there checks the rows' names)."""
    lean = "".join(
        p.read_text()
        for p in (
            ROOT / "engines" / "polars" / "Sverify" / "Polars" / "Shims.lean",
            ROOT / "engines" / "Sverify" / "Engines" / "Shims.lean",
        )
    )
    names = [s.name for s in shims.SHIMS] + [g.flag for g in shims.GUARDS]
    missing = [n for n in names if f"theorem {n} " not in lean]
    assert missing == []


# --- Native in place of numpy ------------------------------------------------------

POWERS = [(a, b) for a in (-3, -2, -1, 0, 1, 2, 3, 7, 2**31, -(2**31), MIN, MAX)
          for b in (0, 1, 2, 3, 31, 32, 62, 63, 64, 65, 127, 128, 200, MAX)]  # fmt: skip


def _pow(a: int, b: int) -> int | None:
    """`BinFn.ipow`, NULL where it leaves 64 bits."""
    if abs(a) <= 1:
        return a**b if a != -1 else (1 if b % 2 == 0 else -1)
    if b > 64:
        return None
    p = a**b
    return p if MIN <= p <= MAX else None


def test_integer_powers_are_native_and_exact():
    df = pl.DataFrame({"a": [a for a, _ in POWERS], "b": [b for _, b in POWERS]})
    got = df.select(polars_expr._ipow(pl.col("a"), pl.col("b")).alias("p"))["p"].to_list()
    assert got == [_pow(a, b) for a, b in POWERS]


def test_integer_powers_match_lean():
    from _pipelines import integer_powers

    rows = [(0, a, b) for a in (-3, -1, 0, 2, 3) for b in (0, 1, 2, 31, 39)]
    rows += [(1, a, b) for a in (-1, 0, 1) for b in (63, 64, 65, 200)]
    con = connect()
    con.create("r", INTS, rows)
    sql = "SELECT pow(a, b) AS p FROM r"
    plan = integer_powers(json.loads(substrait_json(con, sql, "portable")))
    plan = json.loads(written_plan(json.dumps(plan)))
    lean = lean_rows(json.dumps(inline_tables(plan, {"r": rows})))
    assert lean == rows_of(polars_engine.run(plan, {"r": con._arrow["r"]}))


#: Days from 0001-01-01 to 9999-12-31 at month ends and leap days.
DAYS = sorted({polars_expr.DAY_MIN, polars_expr.DAY_MAX, -1, 0, 59, 60, 11016, 11017, 18321,
               -719162 + 30, 2932896 - 30, *range(10950, 11400, 7)})  # fmt: skip


@pytest.mark.parametrize("months", [-13, -1, 1, 3, 12, 25])
def test_month_arithmetic_is_native_and_the_calendars(months):
    """`Time.addMonths` and `truncDay` as Polars integer expressions, against
    the same integer formulas in Python and Polars's own calendar."""
    df = pl.DataFrame({"d": DAYS + [None]})
    d = pl.col("d")
    out = df.select(
        a=polars_expr.add_months_days(months, d),
        m=polars_expr.trunc_days("month", d),
        q=polars_expr.trunc_days("quarter", d),
        y=polars_expr.trunc_days("year", d),
    )
    dates = df.select(d.cast(pl.Date))["d"]
    want_m = dates.dt.truncate("1mo").cast(pl.Int64).to_list()
    want_q = dates.dt.truncate("1q").cast(pl.Int64).to_list()
    want_y = dates.dt.truncate("1y").cast(pl.Int64).to_list()
    assert out["m"].to_list() == want_m
    assert out["q"].to_list() == want_q
    assert out["y"].to_list() == want_y
    shifted = df.select(d.cast(pl.Date).dt.offset_by(f"{months}mo").cast(pl.Int64))["d"]
    inside = [polars_expr.DAY_MIN <= x <= polars_expr.DAY_MAX if x is not None else True
              for x in shifted.to_list()]  # fmt: skip
    for got, want, ok in zip(out["a"].to_list(), shifted.to_list(), inside, strict=True):
        if ok:
            assert got == want


@pytest.mark.parametrize("mode", ["in-memory", "streaming"])
def test_double_division_is_exact_by_one_value(mode):
    """polars-exact-division: Polars multiplies many rows by the reciprocal of a divisor that it
    holds as one value (PL-3), and divides by `fdiv`'s. Many rows, since a frame shorter than the
    thread count divides exactly either way."""
    rng = random.Random(7)
    xs = [49.0, 0.0, -0.0, 1e-300, 1e308, 5e-324, math.inf, None]
    xs += [rng.uniform(-1e6, 1e6) for _ in range(20_000)]
    held = pl.DataFrame({"x": xs}).with_columns(w=pl.lit(49.0)).lazy()
    x, w = pl.col("x"), pl.col("w")
    divisors = {"literal": pl.lit(49.0), "constant": pl.lit(7.0) * pl.lit(7.0), "column": w}
    divisors["window"] = w.max().over(pl.lit(1))
    exact = held.select(**{k: polars_expr.fdiv(x, y) for k, y in divisors.items()})
    want = [None if v is None else v / 49.0 for v in xs]
    for name, got in exact.collect(engine=mode).to_dict(as_series=False).items():
        assert list(map(repr, got)) == list(map(repr, want)), name
    plain = held.select(q=x / pl.lit(49.0)).collect(engine=mode)["q"].to_list()
    assert plain != want


DIVIDES = (ast.Div, ast.FloorDiv, ast.Mod)
METHODS = ("truediv", "floordiv", "mod")


def test_the_writer_divides_doubles_in_one_function():
    """The checker takes a quotient on Polars as exact because `fdiv` writes each one (ruling 673,
    C3). The other `/` is `decimal_avg`'s estimate of a size, which no result reads. `//` and `%`
    divide integers alone (polars-exact-division)."""
    divides, others, methods = [], [], []
    for file in sorted(Path(polars_expr.__file__).parent.rglob("*.py")):
        tree = ast.parse(file.read_text())
        for f in ast.walk(tree):
            if isinstance(f, ast.FunctionDef):
                divides += [
                    f.name
                    for n in ast.walk(f)
                    if isinstance(n, (ast.BinOp, ast.AugAssign)) and isinstance(n.op, ast.Div)
                ]
        for n in ast.walk(tree):
            if isinstance(n, ast.AugAssign) and isinstance(n.op, DIVIDES):
                others.append(ast.unparse(n))
            if isinstance(n, ast.Attribute) and n.attr.strip("_").removeprefix("r") in METHODS:
                methods.append(ast.unparse(n))
    assert divides == ["decimal_avg", "fdiv"]
    assert (others, methods) == ([], [])


def test_a_quotient_past_the_largest_double_stops():
    """#5996: by the reciprocal the quotient is the largest double, and nothing stopped."""
    x = 49 * 2.0**1018
    assert x * (1.0 / 0.765625) == 1.7976931348623157e308 and math.isinf(x / 0.765625)
    con = connect()
    con.create("r", FLOATS, [(i, x) for i in range(5000)])
    plan = written_plan(substrait_json(con, "SELECT x / 0.765625 AS q FROM r", "portable"))
    with pytest.raises(polars_engine.InfiniteResult):
        run_plan(con, plan, "polars")


def test_a_subnormal_divisor_divides_as_ieee_does():
    """polars-exact-division: by the reciprocal, `1 / 1e-310`, the quotient would be infinite. One
    that is past the largest double still stops (ruling 673, C1)."""
    con = connect()
    con.create("r", FLOATS, [(0, 1e-300), (1, 0.0), (2, 5e-324)])
    plan = written_plan(substrait_json(con, "SELECT x / 1e-310 AS q FROM r", "portable"))
    got = sorted(run_plan(con, plan, "polars").column("q").to_pylist())
    assert got == [0.0, 5e-324 / 1e-310, 1e-300 / 1e-310] and math.isinf(1.0 / 1e-310)
    con.create("big", FLOATS, [(0, 1.0), (1, 2.0)])
    plan = written_plan(substrait_json(con, "SELECT x / 1e-310 AS q FROM big", "portable"))
    with pytest.raises(polars_engine.InfiniteResult):
        run_plan(con, plan, "polars")


def test_a_difference_of_zeros_is_a_zero():
    """polars-zero-sign-streaming: on a morsel of two rows or more, Polars
    computes `0.0 - x` as `-x`, a member of the class of IEEE's `0.0` (D47 rule 1)."""
    rows = [(0, 0.0), (1, 0.0), (2, 0.0)]
    con = connect()
    con.create("r", FLOATS, rows)
    plan = written_plan(substrait_json(con, "SELECT 0.0 - x AS a, x + 0.0 AS b FROM r", "portable"))
    out = polars_engine.run(plan, {"r": con._arrow["r"]})
    assert all(v == 0.0 for c in ("a", "b") for v in out[c].to_pylist())
    assert pl.LazyFrame({"x": [0.0] * 3}).select(pl.lit(0.0) - pl.col("x")).collect(
        engine="in-memory"
    ).row(0) == (-0.0,)


@pytest.mark.parametrize(
    "measure",
    ["COUNT(a)", "MIN(a)", "MAX(a)", "MIN(s)", "MAX(s)"],
)
def test_native_measures_match_lean(measure):
    schema = ibis.schema({"g": "int64", "a": "int64", "s": "string"})
    rows = [(1, None, None), (2, 5, "b"), (2, -3, "a"), (3, 7, "z"), (4, 1, "é"), (4, 1, "e"),
            (5, MIN, "日"), (5, MAX, "本")]  # fmt: skip
    lean, polars = lean_and_polars(schema, rows, f"SELECT g, {measure} AS m FROM r GROUP BY g")
    assert lean == polars


@pytest.mark.parametrize(
    "measure", ["VAR_SAMP(x)", "VAR_POP(x)", "STDDEV_SAMP(x)", "STDDEV_POP(x)"]
)
def test_native_variances_match_lean(measure):
    rows = [(1, None), (2, 1.0), (2, 3.0), (3, 2.0), (4, -0.0), (4, -0.0), (5, 0.5), (5, 1.5),
            (5, -2.5)]  # fmt: skip
    sql = f"SELECT g, {measure} AS m FROM r GROUP BY g"
    lean, polars = lean_and_polars(FLOATS, rows, sql, doubles=True)
    assert [g for g, _ in lean] == [g for g, _ in polars]
    for (_, want), (_, got) in zip(lean, polars, strict=True):
        assert (want is None and got is None) or math.isclose(want, got, abs_tol=1e-6)
    assert all(math.copysign(1.0, m) == 1.0 for _, m in polars if m == 0.0)


def test_variance_of_an_infinity_is_guarded():
    con = connect()
    con.create("r", FLOATS, [(1, math.inf), (1, 1.0)])
    plan = written_plan(
        substrait_json(con, "SELECT g, VAR_POP(x) AS v FROM r GROUP BY g", "portable")
    )
    with pytest.raises(polars_engine.DomainError, match="infinity"):
        polars_engine.run(plan, {"r": con._arrow["r"]})


def test_array_agg_of_nothing_is_null():
    schema = ibis.schema({"g": "int64", "a": "int64"})
    rows = [(1, None), (2, 5), (2, -3)]
    t = ibis.table(schema, name="r")
    plan = written_plan(to_substrait_json(t.group_by("g").agg(l=t.a.collect()).order_by("g")))
    con = connect()
    con.create("r", schema, rows)
    lean = lean_rows(json.dumps(inline_tables(json.loads(plan), {"r": rows})))
    polars = rows_of(polars_engine.run(plan, {"r": con._arrow["r"]}))
    assert lean == polars
    assert polars[0][1] is None


def test_greatest_and_least_of_doubles_put_nan_above_all():
    rows = [(0, math.nan), (1, 1.0), (2, None)]
    sql = "SELECT g, GREATEST(x, 2.0) AS a, LEAST(x, 2.0) AS b, LEAST(x, x) AS c FROM r"
    lean, polars = lean_and_polars(FLOATS, rows, sql, doubles=True)
    assert repr(lean) == repr(polars)


@pytest.mark.parametrize("op", ["bit_and", "bit_or", "bit_xor"])
def test_native_bit_aggregates_match_lean(op):
    schema = ibis.schema({"g": "int64", "a": "int64"})
    rows = [(1, None), (2, 5), (2, -3), (3, 7), (4, MIN), (4, MAX), (4, 6)]
    t = ibis.table(schema, name="r")
    expr = t.group_by("g").agg(m=getattr(t.a, op)()).order_by("g")
    plan = written_plan(to_substrait_json(expr))
    con = connect()
    con.create("r", schema, rows)
    lean = lean_rows(json.dumps(inline_tables(json.loads(plan), {"r": rows})))
    assert lean == rows_of(polars_engine.run(plan, {"r": con._arrow["r"]}))


def test_a_fractional_power_of_minus_infinity_is_refused():
    """Polars computes `x ** 0.5` as `sqrt(x)`: NaN for `-inf`, where IEEE's
    `pow` gives `+inf`. The reference refuses a negative base, `-inf`
    included, to a fractional power, so the guard does, on the streaming
    engine; `(-0.0) ** 0.5` is `-0.0` in Polars, `+0.0` as libm's `pow`, a member of the
    class (D47 rule 1)."""
    lf = pl.LazyFrame({"x": [-math.inf, -0.0, 4.0]})
    assert math.isnan(lf.select(pl.col("x").pow(0.5)).collect(engine="streaming").item(0, 0))
    con = connect()
    con.create("r", FLOATS, [(0, -math.inf), (1, 4.0)])
    plan = written_plan(substrait_json(con, "SELECT power(x, 0.5) AS p FROM r", "portable"))
    with pytest.raises(polars_engine.DomainError, match="NaN"):
        run_plan(con, plan, "polars")
    con.create("r", FLOATS, [(1, -0.0), (2, 4.0)])
    out = run_plan(con, plan, "polars")["p"].to_pylist()
    assert out == [0.0, 2.0]


# --- Streaming in a routed run ---------------------------------------------------


def test_a_routed_run_records_fallbacks_and_can_require_streaming():
    import sverify as sv
    from sverify.errors import RouteError

    t = ibis.table({"k": "int64", "i": "int64"}, name="t")
    con = sv.connect()
    con.put("t", pa.table({"k": [1, 1, 2], "i": [3, 4, 5]}))
    summed = sv.verify(t.group_by("k").aggregate(total=t.i.sum()))
    out = summed.run(con, "polars", route="auto", streaming="require")
    assert sorted(out.to_pylist(), key=lambda r: r["k"]) == [
        {"k": 1, "total": 7},
        {"k": 2, "total": 5},
    ]
    assert summed.routes["polars"].fallbacks == ()
    listed = sv.verify(t.group_by("k").aggregate(l=t.i.collect()))
    listed.run(con, "polars", route="auto")
    (node,) = listed.routes["polars"].fallbacks
    assert "implode" in node
    with pytest.raises(RouteError, match="in-memory engine"):
        listed.run(con, "polars", route="auto", streaming="require")
    with pytest.raises(RouteError, match="in-memory engine"):
        listed.run(con, "polars", streaming="require")


@pytest.mark.parametrize("kind", ["in-memory", "streaming"])
def test_a_guarded_cast_shared_by_two_branches_is_not_hoisted(kind):
    """PL-6 (polars-exec-cse-hoist): common-subexpression elimination moves a
    cast two `when/then` branches share onto every row, where it raises.
    sverify's plans run without it (`_OPTIMIZATIONS`)."""
    x = pl.col("x")
    lf = pl.LazyFrame({"x": ["1", "a"]}).select(
        pl.when(x == "1").then(x.cast(pl.Int64) + 1).alias("a"),
        pl.when(x == "1").then(x.cast(pl.Int64) + 2).alias("b"),
    )
    with pytest.raises(pl.exceptions.InvalidOperationError):
        lf.collect(engine=kind)
    assert lf.collect(engine=kind, optimizations=polars_engine._OPTIMIZATIONS).rows() == [
        (2, 3),
        (None, None),
    ]
    assert polars_engine.collect(lf).rows() == [(2, 3), (None, None)]


_TIES = """
import ibis, polars as pl, pyarrow as pa
from sverify_polars import engine as polars_engine
from sverify.engine import written_plan
from sverify.ibis_substrait import to_substrait_json
n = N
k = [(j * 7919) % 5 for j in range(n)]
tab = pa.table({"k": pa.array(k, pa.int64()), "i": pa.array(range(n), pa.int64())})
t = ibis.table({"k": "int64", "i": "int64"}, name="t")
out = pl.DataFrame(polars_engine.run(written_plan(to_substrait_json(t.order_by("k"))), {"t": tab}))
raw = pl.DataFrame(tab).lazy().sort("k").collect(engine="streaming")
def stable(df):
    steps = df.group_by("k").agg(pl.col("i").diff().drop_nulls().min().alias("d"))
    return steps.select((pl.col("d") > 0).all()).item()
print(out["k"].is_sorted(), stable(out), stable(raw))
"""


def test_ties_keep_their_order_in_a_partitioned_streaming_sort():
    """A streaming sort over its partition threshold does not keep ties in
    input order without `maintain_order`; the translation's `tie_order` shim
    writes it on every sort. With the thresholds shrunk, 3 000 rows take
    the path 4M rows take at the defaults."""
    assert _small_streaming(_TIES.replace("N", "3000")).split() == ["True", "True", "False"]


@pytest.mark.slow
def test_ties_keep_their_order_in_a_large_streaming_sort():
    """The same at Polars's default thresholds: 4M rows, above the 32 MiB a
    sort buffers before it partitions. Slow; for homelab and CI."""
    import os
    import subprocess
    import sys

    code = _TIES.replace("N", "4_000_000")
    env = {k: v for k, v in os.environ.items() if k not in SMALL_STREAMING}
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert out.stdout.split() == ["True", "True", "False"]


# --- MIN and MAX of doubles: nan_order = GREATEST, one zero (#697) -------------

#: polars-min-max-nan's and polars-min-max-zero's cases, a group each: NaN
#: among numbers, NaN alone, NaN with NULL, both zeros in either order, only
#: NULLs, infinities, one value.
EXTREMES = [(1, 1.0), (1, math.nan), (1, -1.0), (2, math.nan), (3, math.nan), (3, None),
            (4, 0.0), (4, -0.0), (5, -0.0), (5, 0.0), (6, None), (7, math.inf),
            (7, math.nan), (7, -math.inf), (8, -0.0), (9, 2.5)]  # fmt: skip


def _same(a: list, b: list) -> bool:
    """Equal rows, NaN equal to NaN and `-0.0` equal to `0.0`."""
    return one_zero(a) == one_zero(b)


def test_polars_skips_nan_and_keeps_either_zero_and_the_shim_makes_nan_greatest():
    x = pl.col("x")

    def both(values: list, shimmed: bool) -> tuple:
        lf = pl.LazyFrame({"x": values}, schema={"x": pl.Float64})
        lo, hi = x.min(), x.max()
        if shimmed:
            hi = shims.max_nan_greatest(hi, x.is_nan().any())
        return lf.select(lo.alias("lo"), hi.alias("hi")).collect(engine="streaming").row(0)

    assert both([1.0, math.nan, -1.0], False) == (-1.0, 1.0)
    lo, hi = both([1.0, math.nan, -1.0], True)
    assert lo == -1.0 and math.isnan(hi)
    # The zero Polars keeps is the platform's (polars-min-max-zero): `min` is
    # -0.0 on macOS arm64, and `max` too on Linux x86_64; which one `min` gives
    # on Linux depends on the runner's CPU, a member of the class either way (D47 rule 1).
    assert both([0.0, -0.0], False) == both([0.0, -0.0], True) == (0.0, 0.0)
    assert both([None, None], True) == (None, None)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT g, MIN(x) AS lo, MAX(x) AS hi FROM r GROUP BY g",
        "SELECT MIN(x) AS lo, MAX(x) AS hi FROM r",
        "SELECT MIN(x) AS lo, MAX(x) AS hi FROM r WHERE g > 99",
        "SELECT g, MIN(DISTINCT x) AS lo, MAX(DISTINCT x) AS hi FROM r GROUP BY g",
        "SELECT g, MIN(x) FILTER (WHERE g <> 1) AS lo, MAX(x) FILTER (WHERE g <> 7) AS hi "
        "FROM r GROUP BY g",
        "SELECT g, x, MIN(x) OVER (PARTITION BY g) AS lo, MAX(x) OVER (PARTITION BY g) AS hi "
        "FROM r",
    ],
)
def test_min_and_max_of_doubles_match_lean_and_duckdb(sql):
    lean, polars = lean_and_polars(FLOATS, EXTREMES, sql, doubles=True)
    con = connect()
    con.create("r", FLOATS, EXTREMES)
    plan = written_plan(substrait_json(con, sql, "portable"))
    duck = rows_of(run_plan(con, plan, "duckdb"))
    assert _same(sorted(lean, key=repr), sorted(polars, key=repr)), (lean, polars)
    assert _same(sorted(duck, key=repr), sorted(polars, key=repr)), (duck, polars)


def test_a_max_over_no_double_writes_no_nan_shim(monkeypatch: pytest.MonkeyPatch) -> None:
    """A `MIN` or `MAX` over values that are not doubles reads `nan_order`, which no
    NaN reaches (the basis "no double"). Polars's writer writes no `max_nan_greatest`
    for it, so the route's class leaves the row out and is exact, and the verdict
    names the absorbers' theorem (#4930, ruling 511 A3, A5, A9)."""
    from sverify import routes

    called: list[int] = []
    real = shims.max_nan_greatest
    monkeypatch.setattr(shims, "max_nan_greatest", lambda *a: called.append(1) or real(*a))
    con = sv.connect()
    con.put("t", pa.table({"g": [1, 1, 2], "d": [3, 1, 2], "s": ["b", "a", "c"]}))
    t = con.table("t")
    report = sv.verify(t.group_by("g").aggregate(lo=t.d.min(), hi=t.d.max(), w=t.s.max()))
    assert report.verdict == sv.Verdict.PROVED, str(report)
    report.run(con, "polars")
    assert not called, "the written plan holds max_nan_greatest"
    route = report.routes["polars"]
    assert route.cls == "exact", route
    assert not any("max_nan_greatest" in s for s in route.shims), route
    v = routes.verdict(report, "polars")
    assert v is not None
    assert "Rel.allowed_of_basisOn" in v["theorems"], v
    assert {"group": "agg.order", "option": "nan_order", "basis": "no double", "kept": None} in v[
        "unreached"
    ], v["unreached"]


def test_a_plan_with_no_dependency_is_proved() -> None:
    """A plan that reads no option asks nothing of the engine's profile (ruling 576 F)."""
    from sverify import routes

    con = sv.connect()
    con.put("t", pa.table({"g": [1, 2], "d": [3, 1]}))
    t = con.table("t")
    report = sv.verify(t.select("g", "d"))
    v = routes.verdict(report, "polars")
    assert v is not None
    assert (v["class"], v["evidence"], v["unreached"]) == ("exact", "proved", []), v


def test_min_and_max_of_doubles_run_on_polars_by_the_auto_route():
    """The API critique's feature table (#697): `MIN` and `MAX` of doubles
    run on Polars, by a shim, and agree with DuckDB."""
    con = sv.connect()
    rows = {"sensor": ["a", "a", "a", "b", "b", "c", "d"],
            "temp_c": [20.1, math.nan, 19.9, -0.0, 0.0, None, -3.0]}  # fmt: skip
    con.put("readings", pa.table(rows))
    r = con.table("readings")
    features = r.group_by("sensor").aggregate(lo=r.temp_c.min(), hi=r.temp_c.max())
    report = sv.verify(features.order_by("sensor"))
    assert report.verdict == sv.Verdict.PROVED, str(report)
    polars = report.run(con, "polars")
    duck = report.run(con, "duckdb")
    route = report.routes["polars"]
    assert not route.refused and route.cls == "shim", route
    assert any("max_nan_greatest" in s for s in route.shims), route
    got = list(zip(*(polars.column(c).to_pylist() for c in ("sensor", "lo", "hi")), strict=True))
    want = list(zip(*(duck.column(c).to_pylist() for c in ("sensor", "lo", "hi")), strict=True))
    assert _same(got, want), (got, want)
    # Group `b`'s zeros are either member of the class (D47 rule 1, as amended).
    assert _same(got, [("a", 19.9, math.nan), ("b", 0.0, 0.0), ("c", None, None),
                       ("d", -3.0, -3.0)])  # fmt: skip
