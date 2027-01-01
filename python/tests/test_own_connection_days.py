"""DuckDB's `d + 1` is the next day. SQLite computes with the year, so a transform that counts days
so is refused on a connection of the caller's that gives another value (#7025)."""

from datetime import date
from typing import Any

import ibis
import pytest

import sverify as sv
from sverify.engine import _DAY_COUNTS, refuse_day_counts
from sverify.errors import UnsupportedError

pytest.importorskip("sqlglot")

ROWS = ["2024-01-01", "2024-01-03", "2024-01-04"]


def table(backend, *days):
    con = getattr(ibis, backend).connect()
    con.raw_sql("CREATE TABLE t (d DATE, e DATE, n INTEGER)")
    for d in days:
        con.con.execute("INSERT INTO t VALUES (?, '2024-01-01', 1)", [d])
    return con.table("t")


def step(query):
    return lambda t: sv.sql(query, tables={"t": t})


FRAME = "RANGE BETWEEN 1 PRECEDING AND CURRENT ROW"
# The way to count days, the body, and DuckDB's values of its one column.
COUNTS: dict[str, tuple[str, Any, list[Any]]] = {
    "plus": (
        "adds a number",
        step("SELECT d + 1 AS x FROM t"),
        [date(2024, 1, n) for n in (2, 4, 5)],
    ),
    "a number first": ("adds a number", step("SELECT n FROM t WHERE 1 + d > e"), [1, 1, 1]),
    "minus a number": ("adds a number", step("SELECT n FROM t WHERE d - 1 > e"), [1, 1]),
    "constants": ("adds a number", step("SELECT n FROM t WHERE d < DATE '2024-01-02' + 1"), [1]),
    "a date minus a date": ("subtracts a date", step("SELECT d - e AS x FROM t"), [0, 2, 3]),
    "in a CTE": (
        "subtracts a date",
        step("WITH a AS (SELECT d - e AS x FROM t) SELECT x FROM a"),
        [0, 2, 3],
    ),
    "a frame": (
        "has a RANGE frame",
        step(f"SELECT count(*) OVER (ORDER BY d {FRAME}) AS x FROM t"),
        [1, 1, 2],
    ),
    "a frame in Ibis": (
        "has a RANGE frame",
        lambda t: t.select(
            x=t.n.count().over(ibis.range_window(preceding=1, following=0, order_by=t.d))
        ),
        [1, 1, 2],
    ),
}


@pytest.mark.filterwarnings("ignore")
@pytest.mark.parametrize("check", [True, False])
@pytest.mark.parametrize("case", COUNTS)
def test_sqlite_is_refused_and_duckdb_counts_days(case, check):
    what, body, values = COUNTS[case]
    go = sv.transform(check_requires=check, on_inferred="warn")(body)
    for rows in ([], [None], ROWS):
        with pytest.raises(UnsupportedError, match=f"it {what}.*sqlite doesn't count days"):
            go(table("sqlite", *rows))
    found = go(table("duckdb", *ROWS)).to_pyarrow()
    assert sorted(found[found.column_names[0]].to_pylist()) == values


@pytest.mark.parametrize(
    ("query", "ensures", "broken"),
    [
        (
            "SELECT d FROM t WHERE d >= DATE '2023-12-31' + 1",
            lambda t: t.d >= ibis.date("2024-01-01"),
            "2023-06-01",
        ),
        (
            "SELECT DATE '2024-02-01' - DATE '2024-01-01' AS n FROM t",
            lambda t: t.n == 31,
            "2024-01-01",
        ),
    ],
)
def test_the_two_proved_steps_of_the_issue(query, ensures, broken):
    """Each was proved on SQLite and returned a row that breaks the condition."""
    go = sv.transform(ensures=[ensures])(step(query))
    with pytest.raises(UnsupportedError, match="sqlite doesn't count days"):
        go(table("sqlite", broken))
    out = go(table("duckdb", broken))
    assert go.report and go.report.verdict == "proved"
    assert out.filter(~ensures(out)).count().execute() == 0


def test_a_step_in_an_argument_is_refused():
    t = table("sqlite", *ROWS)
    argument = sv.sql("SELECT d - e AS x FROM t", tables={"t": t})
    go = sv.transform(requires=[lambda t: t.x >= 0])(lambda t: t.select("x"))
    with pytest.raises(UnsupportedError, match="sqlite doesn't count days"):
        go(argument)


@pytest.mark.parametrize(
    "query",
    [
        "SELECT date_diff('day', e, d) AS x FROM t",
        "SELECT n + 1 AS x FROM t WHERE d >= e",
        "SELECT count(*) OVER (ORDER BY d ROWS BETWEEN 1 PRECEDING AND CURRENT ROW) AS x FROM t",
        f"SELECT count(*) OVER (ORDER BY n {FRAME}) AS x FROM t",
    ],
)
def test_other_steps_run_on_sqlite_as_on_duckdb(query):
    go = sv.transform(requires=[lambda t: t.n.between(0, 9)])(step(query))
    found = [sorted(go(table(b, *ROWS)).to_pyarrow()["x"].to_pylist()) for b in BACKENDS]
    assert found[0] == found[1]


BACKENDS = ("sqlite", "duckdb")


@pytest.mark.parametrize("way", _DAY_COUNTS)
def test_the_backend_is_asked(way):
    refuse_day_counts("go", ibis.duckdb.connect(), [way])
    with pytest.raises(UnsupportedError, match="doesn't count days"):
        refuse_day_counts("go", ibis.sqlite.connect(), [way])


def test_a_backend_that_fails_is_refused():
    class Failing:
        name = "failing"

        def execute(self, _expr):
            raise RuntimeError("no such operator")

    with pytest.raises(UnsupportedError, match="failing doesn't count days"):
        refuse_day_counts("go", Failing(), ["minus"])
