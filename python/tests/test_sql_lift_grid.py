"""The SQL lift loses no clause: each clause stands in each place a query can stand, and
Lean's rows and column names for the lifted plan are DuckDB's own (#5329, #5331, the
nested QUALIFY).

The grid is `sql_lift_grid.json`: `clauses` (SQL over `t`, giving the columns `a` and `b`)
and `places` (a template around `{q}`), so a new clause or place is one line. A rewrite
that is right in the outermost SELECT can be wrong in a CTE or a derived table.

- Rows are compared as bags, and as lists in the place `top` of the clauses `ordered`
  lists: a lost final `ORDER BY` shows there, and the clause's order has no ties. Column
  names are compared exactly.
- `known` lists the cells where the lift still differs, by issue (`"clause/place"`, `*`
  matches any name). A listed cell that agrees fails too: delete its line.
- `unread` lists, by issue, the cells whose plan Lean's evaluator refuses (a projection with
  window functions and subqueries, #5360): nothing is compared there. A listed cell that is
  read now fails.
- `sql_lift_singles.json` is a second, short table beside the grid: `agree` lists single
  queries that must give DuckDB's rows and names (or be refused), and `known` lists the ones
  that still do not, with the issue or reason and exactly what the lift gives (`gives`: its
  names and rows, `raised` with the exception, or none where DuckDB rejects the text and the
  lift reads it). Another
  outcome of a listed query fails, so a fix on main shows up there.
- `sql_lift_grid_refusals.txt` pins what the lift refuses of the queries DuckDB runs, with
  its reason, under both semantics. A refusal is allowed, and a refusal with an odd reason
  was once the only sign of a lost QUALIFY, so a new or vanished one shows in that file's
  diff (`SVERIFY_UPDATE_SNAPSHOTS=1` rewrites it).
"""

import datetime
import fnmatch
import functools
import json
from collections.abc import Iterable
from decimal import Decimal
from pathlib import Path
from typing import cast

import duckdb
import ibis
import pyarrow as pa
import pytest

from sverify.plan_json import Unsupported
from sverify_duckdb.sql import lift_duckdb as lift

SINGLES = json.loads(Path(__file__).with_name("sql_lift_singles.json").read_text(encoding="utf-8"))
GRID = json.loads(Path(__file__).with_name("sql_lift_grid.json").read_text(encoding="utf-8"))
REFUSALS = Path(__file__).with_name("sql_lift_grid_refusals.txt")
SEMANTICS = ("duckdb", "portable")
INT = pa.int32()
TABLES = {
    "t": pa.table(
        {
            "a": pa.array([1, 2, 2, None, 5, 1], INT),
            "b": pa.array([10, 20, 30, 40, None, 10], INT),
            "s": ["x", "Y", "x", None, "z", "x"],
        }
    ),
    "u": pa.table(
        {
            "a": pa.array([1, 2, None, 9, 2], INT),
            "c": pa.array([100, 200, 300, 400, 250], INT),
        }
    ),
    "e": pa.table({"a": pa.array([], INT), "b": pa.array([], INT)}),
}
SCHEMAS = {name: ibis.Schema.from_pyarrow(t.schema) for name, t in TABLES.items()}
ROWS = {name: [tuple(r.values()) for r in t.to_pylist()] for name, t in TABLES.items()}
CELLS = [(c, p) for c in GRID["clauses"] for p in GRID["places"]]

pytestmark = pytest.mark.backend("duckdb")


def query(clause: str, place: str) -> str:
    return GRID["places"][place].format(q=GRID["clauses"][clause])


def known(clause: str, place: str, listing: dict = GRID) -> str | None:
    """The issue whose line of `listing["known"]` lists the cell."""
    cell = f"{clause}/{place}"
    return next(
        (i for i, pats in listing["known"].items() if any(fnmatch.fnmatch(cell, p) for p in pats)),
        None,
    )


def cell(v: object) -> str:
    """A value as both sides show it: Lean gives a date as days and a timestamp as microseconds
    since 1970, and prints a double to six digits after the point."""
    if isinstance(v, list | tuple):
        return "[" + ",".join(map(cell, v)) + "]"
    if v is None or isinstance(v, bool):
        return str(v)
    if isinstance(v, datetime.datetime):
        v = v.replace(tzinfo=v.tzinfo or datetime.UTC)
        epoch = datetime.datetime(1970, 1, 1, tzinfo=datetime.UTC)
        return str((v - epoch) // datetime.timedelta(microseconds=1))
    if isinstance(v, datetime.date):
        return str((v - datetime.date(1970, 1, 1)).days)
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float | Decimal):
        return str(int(v)) if v == v and abs(v) < 1e300 and v == int(v) else f"{float(v):.5g}"
    return str(v)


def rows_of(rows: list) -> list[str]:
    """The rows as text, in the order given."""
    return [cell(tuple(r)) for r in rows]


def one_line(text: object) -> str:
    return " ".join(str(text).split())


def connection() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("SET TimeZone = 'UTC'")
    for name, table in TABLES.items():
        con.register(name, table)
    return con


SHARED = connection()


@functools.cache
def on_duckdb(q: str) -> tuple[list[str], list[str]] | str:
    """DuckDB's column names and rows, in its order, for `q`, or its error as text. A PIVOT leaves
    types behind that a later query would see, so it gets a connection of its own."""
    con = connection() if "PIVOT" in q.upper() else SHARED
    try:
        res = con.execute(q)
        return [c[0] for c in res.description], rows_of(res.fetchall())
    except duckdb.Error as e:
        return one_line(e)


def outcome(sem: str, q: str, ordered: bool = False) -> tuple[str, object]:
    return compare(lift, on_duckdb(q), sem, q, ordered)


def compare(lift, want, sem: str, q: str, ordered: bool = False) -> tuple[str, object]:
    """How `lift`'s plan for `q` compares with the engine's own, `want` (names and rows, or
    its error as text): `same`; `refused` (the lift
    refuses a query DuckDB runs, with its reason); `both refuse`; `accepted` (the lift reads
    text DuckDB rejects, with DuckDB's error); `raised` (the lift fails with
    something other than a refusal); `unread` (Lean's evaluator refuses the plan, with its
    error); `differs` (the names and rows the lift gives, then DuckDB's)."""
    from sverify._lean_eval import lean_values, with_tables

    try:
        got = lift(q, SCHEMAS, sem)
    except Unsupported as e:
        return ("both refuse", None) if isinstance(want, str) else ("refused", one_line(e))
    except Exception as e:  # noqa: BLE001 - a raise that is no refusal is a finding
        return "raised", f"{type(e).__name__}: {one_line(e)[:200]}"
    if isinstance(want, str):
        return "accepted", want
    try:
        rows = rows_of(lean_values(json.dumps(with_tables(got.plan, ROWS))))
    except Exception as e:  # noqa: BLE001 - the evaluator's refusal is an outcome
        return "unread", one_line(getattr(e, "stderr", None) or e)
    names = [str(n) for n in cast(Iterable[str], got.schema.names)]
    if not ordered:
        rows, want = sorted(rows), (want[0], sorted(want[1]))
    if names == want[0] and rows == want[1]:
        return "same", None
    return "differs", ((names, rows), want)


def clause_problems(clause: str, run, listing: dict = GRID) -> tuple[list[str], list[str]]:
    """What is wrong with `clause` in each place (`run(query)` gives its outcome), and which
    lines of `listing`'s `known` and `unread` are stale."""
    wrong, stale_lines = [], []
    for place in GRID["places"]:
        name = f"{clause}/{place}"
        kind, detail = run(query(clause, place), place == "top" and clause in GRID["ordered"])
        listed = known(clause, place, listing)
        unread = next((i for i, cells in listing["unread"].items() if name in cells), None)
        if kind == "unread":
            if unread is None:
                wrong.append(f"{name}: Lean's evaluator refused the plan: {detail}")
        elif unread is not None:
            stale_lines.append(f"{name}: read now, delete it from `unread` ({unread})")
        if kind == "raised":
            wrong.append(f"{name}: the lift raised {detail}\n    {query(clause, place)}")
        elif kind in ("differs", "accepted") and listed is None:
            wrong.append(f"{name}: {kind} {detail}\n    {query(clause, place)}")
        elif kind not in ("differs", "accepted") and listed is not None:
            stale_lines.append(f"{name}: agrees now, delete it from `known` (#{listed})")
    return wrong, stale_lines


@pytest.mark.parametrize("sem", SEMANTICS)
@pytest.mark.parametrize("clause", GRID["clauses"])
def test_a_clause_keeps_its_rows_and_names_in_every_place(sem, clause):
    wrong, stale_lines = clause_problems(clause, lambda q, ordered: outcome(sem, q, ordered))
    assert not wrong, f"under {sem}:\n" + "\n".join(wrong)
    assert not stale_lines, f"under {sem}: {stale_lines}"


@pytest.mark.parametrize("sem", SEMANTICS)
def test_the_single_queries_give_what_the_table_says(sem):
    wrong = []
    for q in SINGLES["agree"]:
        kind, detail = outcome(sem, q)
        if kind not in ("same", "refused", "both refuse"):
            wrong.append(f"{kind} {detail}\n    {q}")
    for entry in SINGLES["known"]:
        kind, detail = outcome(sem, entry["sql"])
        gives = entry["gives"]
        if gives is None:
            ok = kind == "accepted"
        elif "raised" in gives:
            ok = kind == "raised" and str(detail).startswith(gives["raised"])
        else:
            ok = (
                kind == "differs"
                and isinstance(detail, tuple)
                and detail[0] == (gives["names"], gives["rows"])
            )
        if not ok:
            wrong.append(
                f"{entry['why']}: expected {gives}, got {kind} {detail}\n    {entry['sql']}"
            )
    assert not wrong, f"under {sem}:\n" + "\n".join(wrong)


def test_the_refusals_are_pinned(snapshot):
    lines = []
    for sem in SEMANTICS:
        queries = [(f"{c}/{p}", query(c, p)) for c, p in CELLS] + [
            ("single", q) for q in [*SINGLES["agree"], *(k["sql"] for k in SINGLES["known"])]
        ]
        for name, q in queries:
            if isinstance(on_duckdb(q), str):
                continue
            label = name if name != "single" else f"single {q}"
            try:
                lift(q, SCHEMAS, sem)
            except Unsupported as e:
                lines.append(f"{sem} {label}: {one_line(e)}\n")
            except Exception as e:  # noqa: BLE001 - shown with its type: it is no refusal
                lines.append(f"{sem} {label}: RAISED {type(e).__name__}: {one_line(e)[:200]}\n")
    snapshot(REFUSALS, "".join(lines))


def test_every_known_cell_names_a_cell_of_the_grid():
    cells = [f"{c}/{p}" for c, p in CELLS]
    assert {c for names in GRID["unread"].values() for c in names} <= set(cells)
    for issue, patterns in GRID["known"].items():
        for pattern in patterns:
            assert fnmatch.filter(cells, pattern), f"#{issue}: {pattern} matches no cell"
