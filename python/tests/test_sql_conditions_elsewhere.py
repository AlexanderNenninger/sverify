"""A condition written as SQL is DuckDB's, and the proof reads it so. The caller's own backend of
another dialect would check a different condition, so it is refused there (#6983, ruling 686,
amendment L)."""

import pickle
from typing import Any

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from sverify.conditions import InCalendar, Inferred, NotNull
from sverify.errors import PostconditionError, PreconditionError, UnsupportedError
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


@pytest.mark.parametrize("name", ["n", 'a "b"'])
@pytest.mark.parametrize("backend", ["sqlite", "duckdb", "polars"])
def test_a_key_is_checked_on_every_backend(backend, name):
    """It stands for `unique` and a NOT NULL, whose text sverify writes and not the user."""
    pytest.importorskip(backend if backend != "sqlite" else "sqlite3")

    def made(*values):
        con = getattr(ibis, backend).connect()
        rows = pa.table({name: pa.array(values, pa.int64())})
        if backend == "polars":
            return con.create_table("t", rows)
        # Given the rows, Ibis drops a view without a name there, which fails.
        con.create_table("t", schema=ibis.schema({name: "int64"}))
        con.insert("t", rows)
        return con.table("t")

    takes = sv.transform(requires=[sv.key(name)])(lambda t: t.select(name))
    assert takes(made(1, 2)).count().execute() == 2
    assert takes(made()).count().execute() == 0
    gives = sv.transform(ensures=[sv.key(name)], on_unproved="check")(lambda t: t.select(name))
    assert gives(made(1, 2)).count().execute() == 2
    for broken in (made(1, None), made(1, 1)):
        with pytest.raises(PreconditionError, match="1 row"):
            takes(broken)
        with pytest.raises(PostconditionError):
            gives(broken)


def test_a_not_null_of_a_key_pickles():
    _unique, held = sv.key('a "b"').conditions
    again = pickle.loads(pickle.dumps(held))
    assert type(again) is NotNull and again == '"a ""b""" IS NOT NULL'
    assert again.column == 'a "b"'
