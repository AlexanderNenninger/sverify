"""`Store.where_refusal` of DuckDB (#5740): the lists of the function names that read
the clock or the zone, and the macros, are held against DuckDB's catalogue, so a new
DuckDB can't add a reading of the clock unseen."""

import duckdb

from sverify_duckdb.where import (
    _CLOCK,
    _ZONE,
    _catalogue,
    _macro_words,
    _macros,
    where_refusal,
)


def test_the_clock_and_zone_lists_are_duckdbs_stable_within_a_query() -> None:
    within = {n for n, (st, _) in _catalogue().items() if "CONSISTENT_WITHIN_QUERY" in st}
    volatile = {n for n, (st, _) in _catalogue().items() if "VOLATILE" in st}
    assert within - volatile == _CLOCK | _ZONE - volatile, (
        sorted(within - volatile - _CLOCK - _ZONE),
        sorted((_CLOCK | _ZONE) - within),
    )
    assert _CLOCK.isdisjoint(_ZONE)


def test_a_scalar_function_always_has_a_stability() -> None:
    """A scalar, an aggregate or a window function without one would pass the check
    unseen: only macros, which the check reads by their definitions, have none."""
    con = duckdb.connect()
    unlisted = con.sql(
        "SELECT DISTINCT function_name FROM duckdb_functions() "
        "WHERE function_type IN ('scalar', 'aggregate', 'window') AND stability IS NULL"
    ).fetchall()
    assert not unlisted, unlisted


def test_a_macro_is_read_by_its_definition() -> None:
    """A macro passes where its definition, and the macros it calls, are facts about its
    arguments: `ago` reads the clock, `geomean` an aggregate."""
    for refused in ("ago(INTERVAL 7 DAY) > ts", "geomean(x) > 1", "wavg(x, x) > 1"):
        assert where_refusal(refused) is not None, refused
    for accepted in ("nullif(a, b) > 1", "split_part(s, ',', 1) = 'a'", "list_sum(l) > 1"):
        assert where_refusal(accepted) is None, accepted


def test_no_macro_that_reads_the_clock_or_other_rows_is_accepted() -> None:
    """Every macro is called as `name(x)`; the ones whose definitions read the clock, the
    connection, a query, an aggregate or a table are refused."""
    reading = {"ago", "current_query", "pg_sleep", "geomean", "wavg", "current_catalog"}
    accepted = {
        n for n in _macros() if n not in {"nullif"} and where_refusal(f"{n}(x) > 1") is None
    }
    assert not accepted & reading, sorted(accepted & reading)
    assert len(accepted) > len(_macros()) // 2


def test_a_macro_without_an_argument_is_read_as_a_column() -> None:
    """DuckDB reads `current_user` as the macro where no column has the name."""
    assert {"current_user", "current_catalog", "pg_postmaster_start_time"} <= _macro_words()
    assert where_refusal("current_user = 'duckdb'") is None
    for refused in (
        "current_catalog = 'a'",
        "pg_postmaster_start_time > ts",
        "current_query = 'a'",
    ):
        assert where_refusal(refused) is not None, refused


def test_age_with_one_argument_reads_the_clock() -> None:
    """`age(ts)` subtracts from the current date, though the catalogue lists it as
    stable within a query; with two arguments it is a fact about the row."""
    assert where_refusal("age(ts) > INTERVAL 1 DAY")
    assert where_refusal("age(tz) > INTERVAL 1 DAY")
    assert where_refusal("ts.age() > INTERVAL 1 DAY")
    assert where_refusal("age(ts, ts2) > INTERVAL 1 DAY") is None
