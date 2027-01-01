"""A condition written as SQL is DuckDB's, and the proof reads it so. The caller's own backend of
another dialect would check a different condition, so it is refused there (#6983, ruling 686,
amendment L)."""

import pickle
from typing import Any

import ibis
import pytest

import sverify as sv
from sverify.conditions import InCalendar, Inferred
from sverify.errors import PreconditionError, UnsupportedError
from sverify.report import violating_rows, violations

REFUSED = "is DuckDB's SQL, which sqlite can read differently. Write it in Ibis"


def table(con, *rows):
    con.raw_sql("CREATE TABLE t (n INTEGER, d DATE)")
    for n, d in rows:
        con.con.execute("INSERT INTO t VALUES (?, ?)", [n, d])
    return con.table("t")


ROW = (3, "2024-01-01")
# The text, its Ibis form, and how many of the rows `ROW` break it.
TEXTS: dict[str, Any] = {
    "n/2 <= 1": (lambda t: t.n / 2 <= 1, 1),  # SQLite counted none
    "d >= date '2000-01-01'": (lambda t: t.d >= ibis.date("2000-01-01"), 0),
    "(n - 1)**2 = 4": (lambda t: (t.n - 1) ** 2 == 4, 0),
    "n::double > 1": (lambda t: t.n.cast("float64") > 1, 0),
    "greatest(n, 2) = 3": (lambda t: ibis.greatest(t.n, 2) == 3, 0),
    "n > 0": (lambda t: t.n > 0, 0),
}


@pytest.mark.parametrize("text", TEXTS)
def test_sqlite_refuses_the_text_and_checks_the_ibis_form(text):
    form, broken = TEXTS[text]
    t = table(ibis.sqlite.connect(), ROW)
    with pytest.raises(UnsupportedError, match=REFUSED):
        violations(t, text)
    assert violations(t, form) == broken


@pytest.mark.parametrize("text", TEXTS)
def test_the_callers_duckdb_checks_both(text):
    form, broken = TEXTS[text]
    t = table(ibis.duckdb.connect(), ROW)
    assert violations(t, text) == violations(t, form) == broken


@pytest.mark.parametrize("rows", [[], [(None, None)], [ROW]])
def test_the_text_decides_and_not_the_rows(rows):
    with pytest.raises(UnsupportedError, match=REFUSED):
        violations(table(ibis.sqlite.connect(), *rows), "n > 0")


def _small(**options):
    return sv.transform(ensures=[lambda t: t.n / 2 <= 1], **options)(lambda t: t.select("n"))


def test_a_transform_no_longer_takes_sqlites_word_for_it():
    """It was accepted with `n = 3`, and the proof assumed the condition."""
    with pytest.raises(UnsupportedError, match=REFUSED):
        _small(requires=["n/2 <= 1"])(table(ibis.sqlite.connect(), ROW))
    for make, condition in [
        (ibis.sqlite.connect, lambda t: t.n / 2 <= 1),
        (ibis.duckdb.connect, "n/2 <= 1"),
    ]:
        with pytest.raises(PreconditionError, match="1 row"):
            _small(requires=[condition])(table(make(), ROW))
        go = _small(requires=[condition])
        assert go(table(make(), (2, None))).execute()["n"].tolist() == [2]
        assert go.report and go.report.verdict == "proved"


def test_check_requires_false_sends_no_text():
    go = _small(requires=["n/2 <= 1"], check_requires=False)
    assert go(table(ibis.sqlite.connect(), (2, None))).execute()["n"].tolist() == [2]


def test_an_inferred_bound_has_its_ibis_form_there():
    bound = Inferred('"d" IS NULL OR "d" < DATE \'9999-01-01\'', "_.d < date(9999, 1, 1)")
    bound.column = "d"
    t = table(ibis.sqlite.connect(), (1, None), (2, "9999-12-31"), (3, "2024-01-01"))
    assert violations(t, bound) == 1
    rows = violating_rows(t, bound)
    assert rows is not None and rows["n"].to_pylist() == [2]


def test_the_calendars_range_keeps_its_text_and_has_an_ibis_form():
    lo, hi = "DATE '0001-01-01'", "DATE '9999-12-31'"
    cond = InCalendar('d"x', lo, hi)
    assert cond == f'"d""x" IS NULL OR "d""x" BETWEEN {lo} AND {hi}'
    again = pickle.loads(pickle.dumps(cond))
    assert (again, again.column, again.ends) == (cond, cond.column, cond.ends)
    for make in (ibis.sqlite.connect, ibis.duckdb.connect):
        t = table(make(), (1, None), (2, "9999-12-31"), (3, "0001-01-01"))
        assert violations(t, InCalendar("d", lo, hi)) == 0
        assert violations(t, InCalendar("d", lo, "DATE '2000-01-01'")) == 1
