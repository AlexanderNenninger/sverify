"""Coverage cases: dates and times."""

from __future__ import annotations

import datetime as dt

import ibis
from ibis import _

from sverify_dev.coverage_cases._common import (
    DAY0,
    Case,
    R,
    V,
    X,
    case,
    sql_view,
    t,
)

CASES: list[Case] = [
    case("time", "timestamp + interval", V, lambda: t.select(x=t.ts + ibis.interval(hours=1))),
    case(
        "time",
        "compare with literal",
        V,
        lambda: t.filter(t.ts > ibis.timestamp("2024-01-01 00:00:00")),
    ),
    case("time", "year", V, lambda: t.select(x=t.ts.year())),
    case("time", "date", V, lambda: t.select(x=t.ts.date())),
    case("time", "truncate", V, lambda: t.select(x=t.ts.truncate("h"))),
    case("time", "date + days", V, lambda: t.select(x=t.ts.date() + ibis.interval(days=3))),
    case("time", "date - months", V, lambda: t.select(x=t.ts.date() - ibis.interval(months=1))),
    case("time", "date + years", V, lambda: t.select(x=t.ts.date() + ibis.interval(years=1))),
    case(
        "time",
        "date - column days",
        V,
        lambda: t.select(x=t.ts.date() - t.qty.as_interval("D")),
    ),
    case("time", "timestamp + months", V, lambda: t.select(x=t.ts + ibis.interval(months=13))),
    case(
        "time",
        "constant interval arithmetic",
        V,
        lambda: t.select(x=t.ts + (ibis.interval(days=1) + ibis.interval(hours=2))),
    ),
    case(
        "time",
        "date - date",  # IB-15
        V,
        lambda: t.filter(t.ts.date() - DAY0 > ibis.interval(days=3)),
    ),
    case("time", "date delta", V, lambda: t.select(x=t.ts.date().delta(DAY0, unit="day"))),
    case("time", "date parts", V, lambda: t.select(y=t.ts.date().year(), m=t.ts.date().month())),
    case("time", "date truncate", V, lambda: t.select(x=t.ts.date().truncate("M"))),
    case("time", "day_of_week", V, lambda: t.select(x=t.ts.day_of_week.index())),
    case("time", "day_of_week name", V, lambda: t.select(x=t.ts.date().day_of_week.full_name())),
    case("time", "iso_year", V, lambda: t.select(x=t.ts.iso_year())),
    case("time", "epoch_seconds", V, lambda: t.select(x=t.ts.epoch_seconds())),
    case(
        "time",
        "millisecond, microsecond",
        V,
        lambda: t.select(x=t.ts.millisecond(), y=t.ts.microsecond()),
    ),
    case(
        "time",
        "timestamp + column interval",
        V,
        lambda: t.select(x=t.ts + t.qty.as_interval("h")),
    ),
    case(
        "time",
        "date + column months",
        V,
        lambda: t.select(x=t.ts.date() + t.qty.as_interval("M")),
    ),
    case(
        "time",
        "timestamp delta",
        V,
        lambda: t.select(x=t.ts.delta(t.ts - ibis.interval(days=1), unit="hour")),
    ),
    case("time", "bucket", V, lambda: t.select(x=t.ts.bucket(minutes=15))),
    case(
        "time",
        "group_by_dynamic (no overlap)",
        V,
        lambda: t.mutate(b=t.ts.bucket(minutes=15)).group_by("b").aggregate(n=_.count()),
    ),
    case(
        "time",
        "rolling sum by time",
        V,
        lambda: t.mutate(
            s=t.qty.sum().over(
                ibis.range_window(
                    order_by="ts",
                    preceding=ibis.interval(days=7) - ibis.interval(microseconds=1),
                    following=0,
                )
            )
        ),
    ),
    case(
        "time",
        "offset_by months and days",
        V,
        lambda: t.select(x=t.ts + ibis.interval(months=1) + ibis.interval(days=2)),
    ),
    case(
        "time",
        "month end",
        V,
        lambda: t.select(
            x=t.ts.date().truncate("M") + ibis.interval(months=1) - ibis.interval(days=1)
        ),
    ),
    case(
        "time",
        "group_by_dynamic (overlapping)",
        R,
        lambda: t.mutate(
            start=ibis.range(
                t.ts.bucket(minutes=15) - ibis.interval(minutes=15), t.ts, ibis.interval(minutes=15)
            ).unnest()
        ),
    ),
    case("time", "time of day", V, lambda: t.select(x=t.ts.time())),
    case("time", "time parts", V, lambda: t.select(h=t.ts.time().hour(), m=t.ts.time().minute())),
    case("time", "compare times", V, lambda: t.filter(t.ts.time() > dt.time(9, 30))),
    case("time", "strftime", V, lambda: t.select(x=t.ts.strftime("%Y-%m-%d %H:%M:%S"))),
    case("time", "strftime of a date", V, lambda: t.select(x=t.ts.date().strftime("%Y-%m"))),
    case("time", "timestamp from unix", V, lambda: t.select(x=t.qty.as_timestamp("ms"))),
    case(
        "time", "date from constants", V, lambda: t.select(x=t.ts.date() < ibis.date(2024, 2, 29))
    ),
    case(
        "time",
        "timestamp from constants",
        V,
        lambda: t.filter(t.ts < ibis.timestamp(2024, 1, 2, 3, 4, 5)),
    ),
    case("time", "date from columns", V, lambda: t.select(x=ibis.date(2024, t.qty.clip(1, 12), 1))),
    case("time", "string to timestamp", R, lambda: t.select(x=t.name.as_timestamp("%Y-%m-%d"))),
    case("time", "time + interval", V, lambda: t.select(x=t.ts.time() + ibis.interval(hours=1))),
    case("time", "time truncate", V, lambda: t.select(x=t.ts.time().truncate("h"))),
    case("time", "strftime other directives", R, lambda: t.select(x=t.ts.strftime("%A"))),
    case(
        "time",
        "between_time",
        X,
        lambda: t.filter(t.ts.time().between(dt.time(9), dt.time(17))),
    ),
    # DuckDB SQL's TIMESTAMP - TIMESTAMP, an interval from columns (#342):
    # sessionization's gap, and the difference added back to a timestamp.
    case(
        "time",
        "sql timestamp gap",
        V,
        lambda: sql_view(
            t,
            "SELECT id, ts - lag(ts) OVER (ORDER BY ts, id) > INTERVAL 30 MINUTE AS gap FROM v",
        ),
    ),
    case(
        "time",
        "sql timestamp - timestamp",
        V,
        lambda: sql_view(
            t,
            "SELECT id, ts + (ts - TIMESTAMP '2024-01-01') AS x FROM v"
            " WHERE ts - TIMESTAMP '2024-01-01' > INTERVAL '5 minutes'",
        ),
    ),
]

#: A date from columns or by months of a column: the writers' guards are too
#: big for Snowflake, Spark and Polars (#2849).
DATE_GUARDS = {"polars": "outgrows memory", "snowflake": "208 MB", "spark": "heap"}
REFUSED: dict[str, dict[str, str]] = {
    "timestamp + column interval": {"snowflake": "see the open coverage issues"},
    "strftime of a date": {"snowflake": "see the open coverage issues"},
    "time + interval": {"snowflake": "see the open coverage issues"},
    "time truncate": {"snowflake": "see the open coverage issues"},
    "date + column months": DATE_GUARDS,
    "date from columns": DATE_GUARDS,
}


NO_DUCKDB_SQL = {
    # Ibis's `execute` gives the integer it declares, the frontend's; only the
    # raw SQL, which the oracle runs, is a double.
    "epoch_seconds": "test_epoch_seconds_agrees_under_ibis_execute: the raw SQL keeps the fraction",
    "date - date": "D74 row 6: Ibis's DuckDB SQL compares a day count with an interval",
    "time truncate": "D74 row 5: Ibis's DuckDB SQL is date_trunc of a TIME, which DuckDB lacks",
}
