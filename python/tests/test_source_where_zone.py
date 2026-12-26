"""A source's `where` is read with the session's time zone UTC on every path, whatever
the host's zone is (ruling 581, #5677): Delta's and Iceberg's rows, and DuckDB's own read
of a scan, give the same rows with the process's zone UTC, New York or Berlin."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap

import pytest

pytest.importorskip("deltalake")
pytest.importorskip("pyiceberg")

ZONES = ["UTC", "America/New_York", "Europe/Berlin"]
#: Row 2 lies 30 minutes after midnight UTC on 2026-01-01, row 5 30 minutes before it, row 3 a day
#: later: in New York and Berlin the bound without an offset falls elsewhere.
WHERES = [
    "ts >= '2026-01-01'",
    "ts < '2026-01-01'",
    "CAST(ts AS DATE) = '2026-01-01'",
    "year(ts) = 2026",
]

SCRIPT = textwrap.dedent(
    """
    import datetime as d, json, sys, tempfile, warnings
    warnings.filterwarnings("ignore")
    import deltalake, pyarrow as pa
    from pyiceberg.catalog.sql import SqlCatalog
    from sverify.io import DeltaSource, IcebergSource
    from sverify.io._common import filter_rows

    U = d.timezone.utc
    ts = [d.datetime(2025, 12, 31, 12, tzinfo=U), d.datetime(2026, 1, 1, 0, 30, tzinfo=U),
          d.datetime(2026, 1, 2, tzinfo=U), d.datetime(2025, 12, 31, 23, 30, tzinfo=U)]
    t = pa.table({"id": [1, 2, 3, 5], "ts": pa.array(ts, pa.timestamp("us", "UTC"))})
    delta = tempfile.mkdtemp()
    deltalake.write_deltalake(delta, t)
    root = tempfile.mkdtemp()
    cat = SqlCatalog("c", uri=f"sqlite:///{root}/c.db", warehouse=f"file://{root}")
    cat.create_namespace("db")
    cat.create_table("db.t", schema=t.schema).append(t)
    out = {}
    for where in json.loads(sys.argv[1]):
        out[where] = {
            "filter": sorted(filter_rows(t, where)["id"].to_pylist()),
            "delta": sorted(DeltaSource(delta, where=where).snapshot().table["id"].to_pylist()),
            "iceberg": sorted(
                IcebergSource(cat, "db.t", where=where).snapshot().table["id"].to_pylist()
            ),
        }
    print(json.dumps(out))
    """
)


def _read(zone: str) -> dict[str, dict[str, list[int]]]:
    done = subprocess.run(
        [sys.executable, "-c", SCRIPT, json.dumps(WHERES)],
        env={**os.environ, "TZ": zone},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-800:]
    return json.loads(done.stdout.splitlines()[-1])


def test_a_where_reads_the_same_rows_in_every_zone() -> None:
    utc = _read("UTC")
    # The bound without an offset is read in UTC: rows 2 and 3 are on or after midnight.
    assert utc["ts >= '2026-01-01'"] == {"filter": [2, 3], "delta": [2, 3], "iceberg": [2, 3]}
    for zone in ZONES[1:]:
        assert _read(zone) == utc, zone


NODE = textwrap.dedent(
    """
    import datetime as d, json, sys, tempfile, warnings
    warnings.filterwarnings("ignore")
    import deltalake, pyarrow as pa
    import sverify as sv
    from sverify.io import DeltaSink, DeltaSource

    U = d.timezone.utc
    ts = [d.datetime(2025, 12, 31, 12, tzinfo=U), d.datetime(2026, 1, 1, 0, 30, tzinfo=U),
          d.datetime(2026, 1, 2, tzinfo=U), d.datetime(2025, 12, 31, 23, 30, tzinfo=U)]
    t = pa.table({"id": [1, 2, 3, 5], "ts": pa.array(ts, pa.timestamp("us", "UTC"))})
    src, out = tempfile.mkdtemp(), tempfile.mkdtemp() + "/o"
    deltalake.write_deltalake(src, t)

    @sv.transform()
    def ids(t):
        return t.select("id", "ts")

    node = ids(DeltaSource(src, where="ts >= '2026-01-01'")).write(DeltaSink(out))
    with warnings.catch_warnings(record=True) as seen:
        warnings.simplefilter("always")
        node.refresh(engine=sys.argv[1])
    print(json.dumps({
        "ids": sorted(deltalake.DeltaTable(out).to_pyarrow_table()["id"].to_pylist()),
        "warned": [str(w.message)[:80] for w in seen if "where" in str(w.message)],
    }))
    """
)


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_a_node_over_a_where_keeps_utcs_rows_on_a_host_outside_utc(engine: str) -> None:
    """The issue's example through a refresh: the first refresh of a node over a Delta source
    with `where="ts >= '2026-01-01'"` stores the rows from midnight UTC in New York, and says
    nothing about the host's zone (Polars lost row 2 before, from the first refresh)."""
    pytest.importorskip(engine)
    done = subprocess.run(
        [sys.executable, "-c", NODE, engine],
        env={**os.environ, "TZ": "America/New_York"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-800:]
    assert json.loads(done.stdout.splitlines()[-1]) == {"ids": [2, 3], "warned": []}
