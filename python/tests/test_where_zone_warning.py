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

SCRIPT = textwrap.dedent(
    """
    import datetime as d, json, sys, tempfile, warnings
    import deltalake, pyarrow as pa
    from sverify.io import DeltaSource
    U = d.timezone.utc
    t = pa.table({"id": [1, 2], "ts": pa.array([d.datetime(2026, 1, 1, tzinfo=U)] * 2,
                                                pa.timestamp("us", "UTC"))})
    p = tempfile.mkdtemp()
    deltalake.write_deltalake(p, t)
    out = {}
    for label, where in json.loads(sys.argv[1]).items():
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            DeltaSource(p, name=label, where=where).snapshot()
        out[label] = [str(w.message) for w in caught if "#5677" in str(w.message)]
    print(json.dumps(out))
    """
)
WHERES = {
    "naive": "ts >= '2026-01-01'",
    "offset": "ts >= TIMESTAMPTZ '2026-01-01 00:00:00+00'",
    "other": "id > 1",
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
    assert len(got["naive"]) == 1 and zone in got["naive"][0]
    assert "naive" in got["naive"][0] or "source 'naive'" in got["naive"][0]
    assert "such a filter is fine" in got["naive"][0]
    assert "does not repair rows" in got["naive"][0]
    assert got["offset"] == got["other"] == got["none"] == []


def test_a_utc_host_is_not_warned() -> None:
    assert all(not w for w in run("UTC").values())
