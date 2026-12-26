"""A source's `where` is a fact about the row alone (#5740): a source tests
each row once, as it arrives, so a condition that reads the clock, a random
value, another row or another query would lose rows under a proved node."""

from __future__ import annotations

from pathlib import Path

import pyarrow as pa
import pytest

from sverify.io import DeltaSource

pytest.importorskip("deltalake")
from deltalake import write_deltalake  # noqa: E402

BAD = [
    "ts <= now()",
    "ts > now() - INTERVAL 7 DAY",
    "ts <= current_timestamp",
    "ts <= current_date",
    "random() < 0.5",
    "x = (SELECT max(x) FROM t)",
    "x IN (SELECT y FROM u)",
    "x > avg(x) OVER ()",
    "my_udf(x) > 1",
    "uuid() = 'a'",
]
GOOD = ["x > 1", "year(ts) = 2024 AND x IN (1, 2)", "coalesce(x, 0) > 1", "name LIKE 'a%'"]


@pytest.fixture
def path(tmp_path: Path) -> str:
    write_deltalake(str(tmp_path / "t"), pa.table({"x": [1, 2]}))
    return str(tmp_path / "t")


@pytest.mark.parametrize("where", BAD)
def test_a_where_that_is_not_a_fact_about_the_row_is_refused(path: str, where: str) -> None:
    with pytest.raises(ValueError, match="where of source"):
        DeltaSource(path, name="t", where=where)


@pytest.mark.parametrize("where", GOOD)
def test_a_row_local_where_is_accepted(path: str, where: str) -> None:
    DeltaSource(path, name="t", where=where)


@pytest.mark.parametrize(
    "where", ["ts <= current_date", "ts <= current_timestamp", "ts <= localtimestamp"]
)
def test_the_spellings_without_brackets_are_refused(path: str, where: str) -> None:
    with pytest.raises(ValueError, match="where of source"):
        DeltaSource(path, name="t", where=where)


def test_the_clock_and_zone_lists_are_duckdbs_stable_within_a_query() -> None:
    """A new DuckDB can't add a function that reads the clock unseen (#5740):
    the functions it counts as stable within a query are the named ones."""
    from sverify.io._common import _CLOCK, _ZONE, _catalogue

    pytest.importorskip("duckdb")
    within = {n for n, (st, _) in _catalogue().items() if "CONSISTENT_WITHIN_QUERY" in st}
    volatile = {n for n, (st, _) in _catalogue().items() if "VOLATILE" in st}
    assert within - volatile == _CLOCK | _ZONE - volatile, (
        sorted(within - volatile - _CLOCK - _ZONE),
        sorted((_CLOCK | _ZONE) - within),
    )
    assert _CLOCK.isdisjoint(_ZONE)


def test_the_messages_name_the_reading(path: str) -> None:
    with pytest.raises(ValueError, match="reads now, the clock") as e:
        DeltaSource(path, name="t", where="ts > now() - INTERVAL 7 DAY")
    assert "rebuilt when the condition moves there" in str(e.value)
    with pytest.raises(ValueError, match="does not list as a function"):
        DeltaSource(path, name="t", where="my_udf(x) > 1")
    with pytest.raises(ValueError, match="not a function of the row"):
        DeltaSource(path, name="t", where="random() < 0.5")
    with pytest.raises(ValueError, match="reads a query"):
        DeltaSource(path, name="t", where="x = (SELECT max(x) FROM t)")
