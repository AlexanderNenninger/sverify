"""`Store.where_refusal` of DuckDB (#5740): the lists of the function names that read
the clock or the zone, and the macros, are held against DuckDB's catalogue, so a new
DuckDB can't add a reading of the clock unseen."""

import duckdb

from sverify_duckdb.where import _CLOCK, _ZONE, _catalogue, _macro_words, where_refusal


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
    unseen: only macros, whose definitions the check doesn't read, have none."""
    con = duckdb.connect()
    unlisted = con.sql(
        "SELECT DISTINCT function_name FROM duckdb_functions() "
        "WHERE function_type IN ('scalar', 'aggregate', 'window') AND stability IS NULL"
    ).fetchall()
    assert not unlisted, unlisted


def test_every_macro_is_refused() -> None:
    """Called with no argument or with one `x`; a macro that can't be called so is
    refused all the same, as DuckDB can't bind it, which is a refusal of its own."""
    macros = sorted(n for n, (_, kinds) in _catalogue().items() if "macro" in kinds)
    assert macros
    accepted = [n for n in macros if where_refusal(f"{n}(x) > 1") is None]
    assert not accepted, accepted


def test_a_macro_that_takes_no_argument_is_refused_as_a_column() -> None:
    words = sorted(_macro_words())
    assert {"current_user", "session_user"} <= set(words)
    accepted = [w for w in words if where_refusal(f"{w} = 'a'") is None]
    assert not accepted, accepted
