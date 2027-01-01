"""Ibis's Polars backend runs no SQL. On such a connection of the caller's, a condition that
sverify states itself runs in its Ibis form, and one the caller wrote as SQL is refused (#7031)."""

import pickle
from datetime import date
from typing import Any

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from sverify.conditions import InCalendar, Inferred, NotNull
from sverify.errors import PostconditionError, PreconditionError, UnsupportedError
from sverify.report import violating_rows, violations

NAMES = ["n", 'a "b"']
BACKENDS = ["duckdb", "polars"]


def _table(backend: str, rows: pa.Table) -> Any:
    pytest.importorskip(backend)
    con = getattr(ibis, backend).connect()
    if backend == "polars":
        return con.create_table("t", rows)
    # Given the rows, Ibis drops a view without a name there, which fails.
    con.create_table("t", schema=ibis.Schema.from_pyarrow(rows.schema))
    con.insert("t", rows)
    return con.table("t")


def _ints(backend: str, name: str, *values: int | None) -> Any:
    return _table(backend, pa.table({name: pa.array(values, pa.int64())}))


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("backend", BACKENDS)
def test_a_key_is_checked_in_requires_and_ensures(backend: str, name: str) -> None:
    takes = sv.transform(requires=[sv.key(name)])(lambda t: t.select(name))
    gives = sv.transform(ensures=[sv.key(name)], on_unproved="check")(lambda t: t.select(name))
    for go in (takes, gives):
        assert go(_ints(backend, name, 1, 2)).count().execute() == 2
        assert go(_ints(backend, name)).count().execute() == 0
    for broken in ((1, None), (1, 1)):
        with pytest.raises(PreconditionError, match="1 row"):
            takes(_ints(backend, name, *broken))
        with pytest.raises(PostconditionError):
            gives(_ints(backend, name, *broken))


@pytest.mark.parametrize("values", [(), (None,), (1, 2)])
def test_sql_of_the_callers_is_refused_on_polars_and_runs_on_duckdb(values) -> None:
    with pytest.raises(UnsupportedError, match="'n > 1' is SQL.*Write it in Ibis"):
        violations(_ints("polars", "n", *values), "n > 1")
    broken = sum(v is None or v <= 1 for v in values)
    assert violations(_ints("duckdb", "n", *values), "n > 1") == broken
    for backend in BACKENDS:
        assert violations(_ints(backend, "n", *values), lambda t: t.n > 1) == broken


def test_a_transform_names_the_condition_it_refuses() -> None:
    go = sv.transform(requires=["n > 1"])(lambda t: t.select("n"))
    with pytest.raises(UnsupportedError, match="Write it in Ibis"):
        go(_ints("polars", "n", 2))


@pytest.mark.parametrize("backend", BACKENDS)
def test_a_bound_sverify_infers_is_checked(backend: str) -> None:
    bound = Inferred('"n" IS NULL OR "n" < 9000000000000000000', "_.n < 9 * 10**18")
    bound.column = "n"
    assert violations(_ints(backend, "n", 1, None), bound) == 0
    assert violations(_ints(backend, "n", 1, None, 2**63 - 1), bound) == 1


@pytest.mark.parametrize("backend", BACKENDS)
def test_the_range_of_a_date_and_its_rows(backend: str) -> None:
    days = [None, date(1, 1, 1), date(9999, 12, 31)]
    t = _table(backend, pa.table({'d"x': pa.array(days, pa.date32())}))
    lo, hi = "DATE '0001-01-01'", "DATE '9999-12-31'"
    assert violations(t, InCalendar('d"x', lo, hi)) == 0
    short = InCalendar('d"x', lo, "DATE '2000-01-01'")
    assert violations(t, short) == 1
    rows = violating_rows(t, short)
    assert rows is not None and rows.column(0).to_pylist() == days[2:]


def test_the_conditions_keep_their_text_and_pickle() -> None:
    _unique, held = sv.key('a "b"').conditions
    ranged = InCalendar('d"x', "DATE '0001-01-01'", "DATE '9999-12-31'")
    assert held == '"a ""b""" IS NOT NULL'
    assert ranged == (
        '"d""x" IS NULL OR "d""x" BETWEEN DATE \'0001-01-01\' AND DATE \'9999-12-31\''
    )
    for cond, kind in ((held, NotNull), (ranged, InCalendar)):
        again = pickle.loads(pickle.dumps(cond))
        assert type(again) is kind and not isinstance(again, Inferred)
        assert (again, vars(again)) == (cond, vars(cond))
