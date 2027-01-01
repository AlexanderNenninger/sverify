"""A query that the caller's own connection computes is an input like a table: off DuckDB nothing
is proved from its plan, since SQLite goes on with NULL where the plan raises or gives infinity or
NaN (#6991, ruling 686 N)."""

import sqlite3

import ibis
import pytest

import sverify as sv
from sverify.errors import PreconditionError, UnsupportedError, VerificationError

DAY = ibis.interval(days=1)


def connect(make):
    con = make()
    con.raw_sql(
        "CREATE TABLE t (k INTEGER NOT NULL, y DATE NOT NULL, n INTEGER NOT NULL, "
        "f DOUBLE PRECISION NOT NULL, s TEXT NOT NULL)"
    )
    con.raw_sql(
        "INSERT INTO t VALUES (1, '9999-12-31', 0, -1.0, 'x'), (2, '2024-01-01', 2, 4.0, '7')"
    )
    return con.table("t")


def sqlite():
    return connect(ibis.sqlite.connect)


def duckdb():
    return connect(ibis.duckdb.connect)


@sv.transform(requires=[lambda t: t.z.notnull()], ensures=[lambda t: ~t.g])
def visible(t):
    return t.select("k", g=t.z.isnull())


@sv.transform(requires=[lambda t: ~t.g], ensures=[lambda t: ~t.g])
def hidden(t):
    return t.select("k", "g")


#: Each gives NULL on SQLite for the row 1. Ibis needs SQLite 3.46 to add an interval.
GIVES_NULL = {
    "division of integers": lambda t: 4 / t.n,
    "division of doubles": lambda t: t.f / t.n,
    "inf - inf": lambda t: (t.f * 1e308 * 1e10) - (t.f * 1e308 * 1e10),
    "exp": lambda t: (t.f * -1000).exp() - (t.f * -1000).exp(),
    "power": lambda t: t.f**0.5,
    "text to date": lambda t: t.s.cast("date"),
    "date": pytest.param(
        lambda t: t.y + DAY,
        marks=pytest.mark.skipif(sqlite3.sqlite_version_info < (3, 46), reason="old SQLite"),
    ),
}
CASES = [v if hasattr(v, "marks") else pytest.param(v, id=k) for k, v in GIVES_NULL.items()]


@pytest.mark.parametrize("compute", CASES)
def test_a_null_that_sqlite_computes_breaks_the_precondition(compute):
    """All but the date that is handed on were proved, and returned a row with `g`."""
    t = sqlite()
    # The other row's text, `7`, is a date in the year -4713 to SQLite.
    with pytest.raises((PreconditionError, UnsupportedError)):
        visible(t.select("k", z=compute(t)))
    with pytest.raises(PreconditionError, match="violate"):
        hidden(t.select("k", g=compute(t).isnull()))


@pytest.mark.parametrize("compute", CASES)
def test_rows_that_meet_the_precondition_run(compute):
    t = sqlite().filter(ibis._.k == 2)
    if compute is GIVES_NULL["inf - inf"]:
        t = t.mutate(f=ibis.literal(0.0))
    for z in (compute(t),):
        out = hidden(t.select("k", g=z.isnull()))
        assert out.to_pyarrow().to_pylist() == [{"k": 2, "g": False}]
        assert hidden.report and hidden.report.verdict == "proved"


def test_an_empty_argument_and_one_with_null_columns():
    t = sqlite()
    assert hidden(t.filter(t.k > 5).select("k", g=(4 / t.n).isnull())).count().execute() == 0
    with pytest.raises(PreconditionError):
        visible(t.select("k", z=ibis.null("int64")))


def test_the_precondition_is_checked_on_what_sqlite_casts():
    """SQLite casts `x` to 0, where the proof has an error."""
    t = sqlite()
    query = t.select("k", z=t.s.cast("int64"))

    def go(bound):
        return sv.transform(requires=[lambda t: t.z > bound], ensures=[lambda t: t.z > bound])(
            lambda t: t.select("z")
        )

    with pytest.raises(PreconditionError, match="1 row"):
        go(0)(query)
    assert sorted(go(-1)(query).to_pyarrow()["z"].to_pylist()) == [0, 7]


def test_never_null_has_to_be_required():
    keep = sv.transform(ensures=[lambda t: t.z.notnull()])(lambda t: t.select("z"))
    stated = sv.transform(requires=[lambda t: t.z.notnull()], ensures=[lambda t: t.z.notnull()])(
        lambda t: t.select("z")
    )
    for t in (sqlite(), duckdb()):
        query = t.select(z=t.k + 1)
        assert stated(query).count().execute() == 2
    assert keep(query).count().execute() == 2  # DuckDB's
    with pytest.raises(VerificationError, match="not proved"):
        keep(sqlite().select(z=ibis._.k + 1))


def test_another_transforms_result_is_checked_on_the_data_too():
    """The first transform's proof has the plan's reading too, so its guarantees don't count."""
    first = sv.transform(ensures=[lambda t: t.z > 0])(
        lambda t: t.filter(t.k > 0).select("k", z=t.k)
    )
    then = sv.transform(requires=[lambda t: t.z > 0], ensures=[lambda t: t.z > 0])(
        lambda t: t.select("z")
    )
    for t, how in ((sqlite(), "checked on data"), (duckdb(), None)):
        assert then(first(t)).count().execute() == 2
        assert then.report
        found = [d.source for d in then.report.preconditions]
        assert found == ([how] if how else [])


def test_an_unproved_result_passed_on_is_held_to_the_precondition():
    first = sv.transform(on_unproved="warn")(lambda t: t.select("k", g=(t.f**0.5).isnull()))
    with pytest.raises((PreconditionError, VerificationError)):
        hidden(first(sqlite()))


@pytest.mark.parametrize("make", [sqlite, duckdb])
def test_check_requires_false_assumes_the_precondition(make):
    t = make()
    go = sv.transform(requires=[lambda t: ~t.g], ensures=[lambda t: ~t.g], check_requires=False)(
        lambda t: t.select("g")
    )
    go(t.select(g=(4 / t.n).isnull()))
    assert go.report and go.report.verdict == "proved"


@pytest.mark.filterwarnings("ignore")
def test_an_inferred_bound_is_checked_on_the_query():
    add = sv.transform(on_inferred="warn")(lambda t: t.select(w=t.z * 4_000_000_000_000_000_000))
    t = sqlite()
    assert add(t.select(z=t.k)).count().execute() == 2
    with pytest.raises(PreconditionError):
        add(t.select(z=t.k + 1))


def test_duckdb_is_proved_from_the_query_as_before(monkeypatch):
    import sverify.contracts as contracts

    monkeypatch.setattr(contracts, "discharge", lambda *_a, **_k: pytest.fail("asked the data"))
    t = duckdb()
    assert hidden(t.select("k", g=(4 / t.n).isnull())).count().execute() == 2
