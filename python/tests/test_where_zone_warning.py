"""A source's `where` on a zoned column, read where the process's zone is not UTC, is warned of
once (#5677); a UTC host, a bound with an offset and a source without a `where` are not."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap

import pytest

pytest.importorskip("deltalake")
pytest.importorskip("pyiceberg")

SCRIPT = textwrap.dedent(
    """
    import datetime as d, json, sys, tempfile, warnings
    import deltalake, pyarrow as pa
    from pyiceberg.catalog.sql import SqlCatalog
    from sverify.io import DeltaSource, IcebergSource
    U = d.timezone.utc
    t = pa.table({"id": [1, 2], "ts": pa.array([d.datetime(2026, 1, 1, tzinfo=U)] * 2,
                                                pa.timestamp("us", "UTC"))})
    p = tempfile.mkdtemp()
    deltalake.write_deltalake(p, t, configuration={"delta.enableChangeDataFeed": "true"})
    deltalake.write_deltalake(p, t, mode="append")
    root = tempfile.mkdtemp()
    cat = SqlCatalog("c", uri=f"sqlite:///{root}/c.db", warehouse=f"file://{root}")
    cat.create_namespace("db")
    table = cat.create_table("db.t", schema=t.schema)
    table.append(t)
    table.append(t)
    reads = {
        "snapshot": lambda n, w: DeltaSource(p, name=n, where=w).snapshot(),
        "feed": lambda n, w: DeltaSource(p, name=n, where=w).changes(0),
        "iceberg": lambda n, w: IcebergSource(cat, "db.t", name=n, where=w).snapshot(),
        "iceberg native": lambda n, w: IcebergSource(cat, "db.t", name=n, where=w)._native(),
        "iceberg feed": lambda n, w: IcebergSource(cat, "db.t", name=n, where=w).changes(0),
    }
    out = {}
    for label, where in json.loads(sys.argv[1]).items():
        for kind, read in reads.items():
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                read(f"{label} {kind}", where)
            out[f"{label} {kind}"] = [str(w.message) for w in caught if "#5677" in str(w.message)]
    print(json.dumps(out))
    """
)
WHERES = {
    "naive": "ts >= '2026-01-01'",
    "offset": "ts >= TIMESTAMPTZ '2026-01-01 00:00:00+00'",
    "other": "id > 1",
    "upper": "TS >= '2026-01-01'",
    "and offset": "id > 0 AND ts >= TIMESTAMPTZ '2026-01-01 00:00:00+00'",
    "null test": "ts IS NOT NULL",
    "function": "hour(ts) < 6 AND ts >= TIMESTAMPTZ '2026-01-01 00:00:00+00'",
    "none": None,
}


def run(zone: str) -> dict[str, list[str]]:
    done = subprocess.run(
        [sys.executable, "-c", SCRIPT, json.dumps(WHERES)],
        env={**os.environ, "TZ": zone},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-800:]
    return json.loads(done.stdout.splitlines()[-1])


@pytest.mark.parametrize("zone", ["America/New_York", "Europe/Berlin"])
def test_a_naive_bound_is_warned_of_off_utc(zone: str) -> None:
    got = run(zone)
    for kind in ("snapshot", "feed", "iceberg", "iceberg native", "iceberg feed"):
        (text,) = got[f"naive {kind}"]
        assert zone in text and f"source 'naive {kind}'" in text
        assert "such a filter is fine" in text and "does not repair rows" in text
    for label in ("upper", "function"):
        for kind in ("snapshot", "feed", "iceberg", "iceberg native", "iceberg feed"):
            assert len(got[f"{label} {kind}"]) == 1, (label, kind)
    quiet = [k for k in got if k.split()[0] in {"offset", "other", "none", "null", "and"}]
    assert quiet and all(not got[k] for k in quiet)


def test_a_utc_host_is_not_warned() -> None:
    assert all(not w for w in run("UTC").values())
