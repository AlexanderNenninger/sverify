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
]
GOOD = ["x > 1", "year(ts) = 2024 AND x IN (1, 2)", "coalesce(x, 0) > 1", "name LIKE 'a%'"]


@pytest.fixture
def path(tmp_path: Path) -> str:
    write_deltalake(str(tmp_path / "t"), pa.table({"x": [1, 2]}))
    return str(tmp_path / "t")


@pytest.mark.parametrize("where", BAD)
def test_a_where_that_is_not_a_fact_about_the_row_is_refused(path: str, where: str) -> None:
    with pytest.raises(ValueError, match="not a fact about the row"):
        DeltaSource(path, name="t", where=where)


@pytest.mark.parametrize("where", GOOD)
def test_a_row_local_where_is_accepted(path: str, where: str) -> None:
    DeltaSource(path, name="t", where=where)


@pytest.mark.parametrize(
    "where", ["ts <= current_date", "ts <= current_timestamp", "ts <= localtimestamp"]
)
def test_the_spellings_without_brackets_are_refused(path: str, where: str) -> None:
    with pytest.raises(ValueError, match="not a fact about the row"):
        DeltaSource(path, name="t", where=where)


def test_a_function_sverify_does_not_know_is_let_through(path: str) -> None:
    """The engine refuses an unknown name where it reads the rows."""
    DeltaSource(path, name="t", where="my_udf(x) > 1")


def test_the_list_covers_duckdb_volatile_and_clock_functions() -> None:
    """A new DuckDB can't add a function that is refused nowhere (#5740)."""
    import re

    import sqlglot as sg

    from sverify._plugins import SQL_DIALECT
    from sverify.io._common import _VARYING

    duckdb = pytest.importorskip("duckdb")
    clock = re.compile(r"now|today|current|localtime|transaction_timestamp")
    rows = duckdb.connect().sql("SELECT DISTINCT function_name, stability FROM duckdb_functions()")
    missing = []
    for name, stability in rows.fetchall():
        volatile = stability == "VOLATILE"
        if not (volatile or (stability == "CONSISTENT_WITHIN_QUERY" and clock.search(name))):
            continue
        if not name.isidentifier():
            continue
        key = sg.parse_one(f"{name}()", read=SQL_DIALECT).key
        if name not in _VARYING and key not in _VARYING:
            missing.append(name)
    assert not missing, f"not in _VARYING: {missing}"
