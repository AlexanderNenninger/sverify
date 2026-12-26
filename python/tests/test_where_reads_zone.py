"""Which `where` of a source may read the session's time zone (#5677, ruling 581 D): only one
that is recognised whole, by its own tokens, is cleared. Every cleared form keeps the same rows
in DuckDB with the session in any zone; everything else, including each form that reads a zone,
is a yes."""

from __future__ import annotations

import datetime as d
from typing import Any

import pyarrow as pa
import pytest

from sverify.incremental import _where_reads_zone

duckdb = pytest.importorskip("duckdb")

SCHEMA = pa.schema(
    [
        ("n", pa.timestamp("us")),
        ("dt", pa.date32()),
        ("tm", pa.time64("us")),
        ("txt", pa.string()),
        ("i", pa.int64()),
        ("ts_off", pa.string()),
        ("d_txt", pa.string()),
        ("t_off", pa.string()),
        ("country", pa.string()),
        ("z", pa.timestamp("us", "UTC")),
        ("st", pa.struct([("a", pa.timestamp("us", "UTC"))])),
    ]
)
TABLE = pa.table(
    {
        "n": [
            d.datetime(2025, 12, 31, 23, 30),
            d.datetime(2026, 1, 1, 0, 30),
            d.datetime(2026, 1, 2),
        ],
        "dt": [d.date(2025, 12, 31), d.date(2026, 1, 1), d.date(2026, 1, 2)],
        "tm": [d.time(9), d.time(10), d.time(11)],
        "txt": ["a", "b", None],
        "i": [1, 2, 3],
        # A column's text can carry an offset as a literal can.
        "ts_off": ["2026-01-01 00:00:00+05", "2025-12-31 23:00:00-08:00", "2026-01-01T12:00:00Z"],
        "d_txt": ["2026-01-01", "2025-12-31", "2026-01-02"],
        "t_off": ["09:30:00+05", "10:00:00-08", "10:30:00Z"],
        "country": ["DE", "FR", "DE"],
        "z": pa.array([d.datetime(2026, 1, 1, tzinfo=d.UTC)] * 3, pa.timestamp("us", "UTC")),
        "st": [{"a": None}] * 3,
    },
    schema=SCHEMA,
)
ZONES = ["UTC", "America/New_York", "Pacific/Kiritimati", "Asia/Kolkata"]

#: Forms that cannot read the zone, over columns without one: string literals with and
#: without an offset against an unzoned timestamp, a date and a time included.
CLEARED = [
    "country = 'DE'",
    "i > 1 AND NOT i = 3",
    "n >= '2026-01-01'",
    "n >= '2026-01-01 00:00:00+05'",
    "n BETWEEN '2026-01-01' AND '2026-02-01'",
    "dt >= '2026-01-01'",
    "dt IN ('2026-01-01', '2026-01-02')",
    "tm > '10:00:00'",
    "tm < '10:00:00+05'",
    "txt LIKE 'a%' OR txt IS NULL",
    "i IN (1, 2, 3)",
    "i + 1 > 2 * 3 - 1 / 2",
    "(i > 1)",
    "n IS NOT NULL",
    "\"txt\" = 'x'",
    "n >= '2026-01-01T00:00:00Z'",
    "n < '2026-01-01 00:00:00-08:00'",
    "country = 'it''s'",
    # Two columns of different types: a text with or without an offset against an unzoned
    # timestamp, a date and a time (DuckDB raises a binder error, in every zone), and a date
    # against an unzoned timestamp.
    "ts_off >= n",
    "n >= ts_off",
    "d_txt <= dt",
    "t_off < tm",
    "tm > t_off",
    "dt <= n",
    "dt = n",
]
#: Forms that read the zone, and every form the whitelist doesn't know.
YES = [
    "z >= '2026-01-01'",
    "st IS NULL",
    "CAST(i AS TIMESTAMPTZ) > now()",
    "to_timestamp(i) > n",
    "strptime(txt, '%z') > n",
    "transaction_timestamp() > n",
    "n > localtimestamp",
    "tm > localtime",
    "n > TIMESTAMP '2026-01-01'",
    "n > TIMESTAMPTZ '2026-01-01'",
    "n > '2026-01-01'::TIMESTAMPTZ",
    "year(n) = 2026",
    "n > now() - INTERVAL 1 DAY",
    "i IN (SELECT 1)",
    "unknown_col = 1",
    "i = 1,",
    "i IN (1",
    "n > current_timestamp",
    "n > today()",
    "CAST(txt AS TIMETZ) > '10:00'",
    "i = 1 ; drop",
]


class _Source:
    def __init__(self, where: str | None, schema: Any = SCHEMA) -> None:
        self._given, self._schema = where, schema

    @property
    def schema(self) -> pa.Schema:
        if isinstance(self._schema, Exception):
            raise self._schema
        return self._schema


@pytest.mark.parametrize("where", CLEARED)
def test_a_cleared_where_keeps_its_rows_in_every_zone(where: str) -> None:
    assert not _where_reads_zone(_Source(where))
    con = duckdb.connect()
    con.register("t", TABLE)
    rows = []
    for zone in ZONES:
        con.execute(f"SET TimeZone = '{zone}'")
        try:
            rows.append(con.sql(f"SELECT i FROM t WHERE {where}").fetchall())
        except duckdb.BinderException as e:
            # DuckDB casts no text column to a time type implicitly: the same error everywhere.
            rows.append(str(e))
    assert all(r == rows[0] for r in rows), rows


@pytest.mark.parametrize("where", YES)
def test_a_where_that_may_read_a_zone_is_a_yes(where: str) -> None:
    assert _where_reads_zone(_Source(where))


def test_no_where_and_an_unreadable_schema() -> None:
    assert not _where_reads_zone(_Source(None))
    assert _where_reads_zone(_Source("i > 1", OSError("gone")))
