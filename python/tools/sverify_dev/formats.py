"""Fixtures of the formats a running pipeline reads (#734, #735, #736,
`docs/stability.md`): the sink's contract record, the Substrait export and
its contract, and the report as JSON, written by one version of sverify,
for the tests that read them with every later one (`tests/test_formats.py`).

Maintainer tooling (`sverify_dev`): not in the wheel, and not part of
sverify's API.

The script uses the public API only, so that it runs on a release installed
from PyPI as well as on this checkout:

    uv run python -m sverify_dev.formats tests/formats/<version>
    <venv with sverify==X>/bin/python tools/sverify_dev/formats.py tests/formats/X

It writes, under the directory it is given:

- `sink/delta/doubled/`: a Delta table a `DeltaSink` created and then merged a
  change into, with the contract in each commit;
- `sink/iceberg/doubled.metadata.json`: the table metadata of an `IcebergSink`'s
  table after the same two writes (the contract in the table properties,
  the plan, epoch and writer in each snapshot's summary);
- `sink/contract.json`: the last contract, as `Contract.to_json` wrote it;
- `substrait/<case>.json` (and `.bin` for one case): `Report.to_substrait`'s
  exports, where the version has it;
- `report/<case>.json`: `Report.to_json`'s documents, where the version has
  it: proved, not proved with a counterexample, with needs and assumptions,
  and after a run on DuckDB;
- `quarantine/doubled_quarantine/`: the quarantine table (#184) of a node
  over a source with rows that break its preconditions, and
  `quarantine/refresh.json`, that refresh's `Refresh.to_json`, where the
  version has `on_violation`;
- `restart/`: Delta source tables and the Delta sinks of the nodes in
  `RESTART`, for a later release to refresh: rollups that dropped final time
  buckets whose rows the source then deleted, and nodes without buckets; and
  those in `QUERIED`, whose query forgot rows they hold;
- `VERSION`: the version that wrote them.

The release skill (`.claude/skills/release-sverify/SKILL.md`) runs it for
each release.
"""

from __future__ import annotations

import importlib.metadata
import json
import os
import shutil
import sys
import tempfile
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import ibis
import pyarrow as pa
import pyarrow.compute as pc
from ibis import _

import sverify as sv
from sverify.io import StaticSource

ORDERS = pa.table(
    {
        "id": pa.array([1, 2, 3], pa.int64()),
        "amount": pa.array([5, 7, 0], pa.int64()),
        "region": pa.array(["eu", "us", "eu"], pa.string()),
    }
)


@sv.transform(
    requires={"orders": [_.id.notnull(), _.amount >= 0, _.amount < 1000, sv.unique("id")]},
    ensures=[_.id.notnull(), _.doubled >= 0, sv.unique("id")],
)
def doubled(orders):
    return orders.filter(orders.amount > 0).select("id", "region", doubled=_.amount * 2)


def _pretty(text: str) -> str:
    return json.dumps(json.loads(text), indent=2, sort_keys=True) + "\n"


def _write_sink(out: Path) -> None:
    """A Delta and an Iceberg sink, each created and then given a change."""
    from deltalake import DeltaTable

    from sverify.io import DeltaSink, IcebergSink

    sink = out / "sink"
    sink.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        from pyiceberg.catalog.sql import SqlCatalog

        cat = SqlCatalog("fixtures", uri=f"sqlite:///{tmp}/catalog.db", warehouse=f"file://{tmp}")
        cat.create_namespace("db")
        for make in (
            lambda: DeltaSink(str(sink / "delta" / "doubled")),
            lambda: IcebergSink(cat, "db.doubled"),
        ):
            src = StaticSource(ORDERS, version=1, name="orders")
            node = doubled(src).write(make())
            node.refresh(engine="duckdb")
            more = pa.table({"id": [4], "amount": [11], "region": ["us"]}).cast(ORDERS.schema)
            src.replace(pa.concat_tables([ORDERS, more]), version=2)
            node.refresh(engine="duckdb")
        table = cat.load_table("db.doubled")
        meta = Path(table.metadata_location.removeprefix("file://"))
        (sink / "iceberg").mkdir()
        shutil.copy(meta, sink / "iceberg" / "doubled.metadata.json")
        text = table.properties["sverify.contract"]
    (sink / "contract.json").write_text(_pretty(text))
    # The Delta log's commits must hold the record: under `sverify.contract`
    # from 1.0 on, under `sverify` before.
    history = list(DeltaTable(str(sink / "delta" / "doubled")).history())
    assert any("sverify.contract" in c or "sverify" in c for c in history), history


def _write_substrait(out: Path) -> None:
    """Exports of a few verified plans, where the version has `to_substrait`."""
    if not hasattr(sv.Report, "to_substrait"):
        return
    orders = ibis.table(
        {"id": "int64", "amount": "int64", "x": "float64", "region": "string"}, name="orders"
    )
    bounded = {"orders": [_.amount >= 0, _.amount < 1000, sv.unique("id")]}
    cases = {
        "row_and_table": sv.verify(
            orders.select("id", total=_.amount * 2),
            requires=bounded,
            ensures=[_.total >= 0, sv.unique("id")],
        ),
        "aggregate": sv.verify(
            orders.group_by("region").aggregate(n=_.count(), total=_.amount.sum()),
            requires={"orders": [_.amount >= 0, _.amount < 1000, sv.max_rows(1000)]},
            ensures=[_.n >= 1, _.total >= 0, sv.unique("region")],
        ),
        "double_shims": sv.verify(
            orders.filter(_.x == 1.5).select("id", "x"),
            requires={"orders": [_.id.notnull()]},
            ensures=[_.id.notnull()],
        ),
        "substrait_profile": sv.verify(
            # A comparison in the plan meets Substrait's NaN options, so
            # this plan has none (`tests/test_substrait_profile.py`).
            orders.select("id", n=_.region.length()),
            requires={"orders": [_.region.notnull()]},
            ensures=[_.n >= 0],
            semantics="substrait",
        ),
    }
    folder = out / "substrait"
    folder.mkdir(parents=True)
    for name, report in cases.items():
        assert report._proved, f"{name}: {report}"
        text = report.to_substrait()
        (folder / f"{name}.json").write_text(_pretty(text))
    (folder / "row_and_table.bin").write_bytes(cases["row_and_table"].to_substrait(format="binary"))


def _write_report(out: Path) -> None:
    """Reports as JSON, where the version has `Report.to_json`."""
    if not hasattr(sv.Report, "to_json"):
        return
    orders = ibis.table({"id": "int64", "qty": "int64", "total": "int64"}, name="orders")
    bounded = {"orders": [_.total >= 0, _.total < 1000, sv.unique("id")]}
    ran = sv.verify(orders.select("id", d=_.total * 2), requires=bounded)
    con = sv.connect("duckdb")
    con.put("orders", pa.table({"id": [1, 2], "qty": [1, 1], "total": [3, 4]}))
    ran.run(con)
    cases = {
        "proved": sv.verify(
            orders.select("id", d=_.total * 2),
            requires=bounded,
            ensures=[_.d >= 0, sv.unique("id")],
        ),
        "not_proved": sv.verify(
            orders.select("id", d=_.total - 5),
            requires={"orders": [_.total >= 0, _.total < 1000]},
            ensures=[_.d >= 0, sv.unique("id")],
        ),
        "needs": sv.verify(orders.select(r=_.total // _.qty), on_inferred="error"),
        "assumed": sv.verify(orders.aggregate(s=orders.total.sum())),
        "ran": ran,
    }
    folder = out / "report"
    folder.mkdir(parents=True)
    for name, report in cases.items():
        (folder / f"{name}.json").write_text(_pretty(report.to_json()))


def _write_quarantine(out: Path) -> None:
    """A node that sets rows aside, its quarantine table and its refresh
    report, where the version has `on_violation`."""
    from sverify.io import DeltaSink

    try:
        policy = sv.transform(on_violation="quarantine")  # type: ignore[call-arg]
    except TypeError:
        return
    del policy
    folder = out / "quarantine"
    folder.mkdir(parents=True)
    dirty = pa.table({"id": [4, 4, 5], "amount": [1, 2, -3], "region": ["us", "eu", "eu"]})
    rows = pa.concat_tables([ORDERS, dirty.cast(ORDERS.schema)])
    src = StaticSource(rows, version=1, name="orders", on_violation="quarantine")  # type: ignore[call-arg]
    node = doubled(src).write(DeltaSink(str(folder / "doubled")))
    report = node.refresh(engine="duckdb")
    (folder / "refresh.json").write_text(_pretty(report.to_json()))
    shutil.rmtree(folder / "doubled")


START = datetime(2026, 11, 3)


def samples(minutes: Iterable[int], load: bool = False) -> pa.Table:
    """One sample of host `a` at each of `minutes` after `START`, its time as
    `ts` and, as an instant, `at`; with `load`, a double too."""
    ts = pa.array([START + timedelta(minutes=m) for m in minutes], pa.timestamp("us"))
    rows = pa.table(
        {
            "host": ["a"] * len(ts),
            "ts": ts,
            "at": ts.cast(pa.timestamp("us", "UTC")),
            "cpu": [1] * len(ts),
        }
    )
    return rows.append_column("load", pa.array([1.0] * len(ts))) if load else rows


_SAMPLES = [
    sv.arrives_within("ts", timedelta(hours=2)),
    _.ts >= datetime(2000, 1, 1),
    _.ts < datetime(2100, 1, 1),
    _.cpu >= 0,
    _.cpu < 1000,
]


@sv.transform(requires={"samples": _SAMPLES})
def hourly(samples):
    return samples.group_by(["host", samples.ts.truncate("h").name("bucket")]).aggregate(
        n=samples.count(), cpu=samples.cpu.sum()
    )


@sv.transform(requires={"samples": _SAMPLES})
def hourly_abs(samples):
    return samples.group_by(["host", samples.ts.truncate("h").name("bucket")]).aggregate(
        n=samples.count(), far=samples.cpu.cast("float64").abs().max()
    )


# A filter on a double sum: 0.11 stored it without a margin check (#5207), and
# kept the first one's sums exactly only where pandas was installed.
_LOADS = [*_SAMPLES, _.load.between(0, 1000), sv.max_rows(1000)]


@sv.transform(requires={"samples": _LOADS})
def hourly_having(samples):
    load = samples.group_by(["host", samples.ts.truncate("h").name("bucket")]).aggregate(
        load=samples.load.sum()
    )
    return load.filter(load.load > 0.5)


@sv.transform(requires={"samples": _LOADS})
def hourly_having_beside(samples):
    load = samples.group_by(["host", samples.ts.truncate("h").name("bucket")]).aggregate(
        load=samples.load.sum(), values=samples.cpu.nunique()
    )
    return load.filter(load.load > 0.5)


# The next four dropped their final buckets under 0.11, and keep them since.
@sv.transform(requires={"samples": [*_SAMPLES, sv.max_rows(1000)]}, ensures=[sv.max_rows(1000)])
def hourly_capped(samples):  # a guarantee that rests on the whole source (#4305)
    return samples.group_by(["host", samples.ts.truncate("h").name("bucket")]).aggregate(
        n=samples.count()
    )


@sv.transform(requires={"samples": _SAMPLES}, ensures=[sv.max_rows(1000)], on_unproved="check")
def hourly_checked(samples):  # checked on the whole output (#4304)
    return samples.group_by(["host", samples.ts.truncate("h").name("bucket")]).aggregate(
        n=samples.count()
    )


@sv.transform(requires={"samples": _SAMPLES})
def hourly_of_all(samples):  # a metric that reads other groups (#4465)
    return samples.group_by(["host", samples.ts.truncate("h").name("bucket")]).aggregate(
        n=samples.count(), of=samples.view().cpu.max().as_scalar()
    )


@sv.transform(
    requires={
        "samples": [
            sv.arrives_within("at", timedelta(hours=2)),
            _.at >= datetime(2000, 1, 1, tzinfo=UTC),
            _.at < datetime(2100, 1, 1, tzinfo=UTC),
        ]
    }
)
def floored(samples):  # a cast that floors past a bucket's edge (#4475)
    seconds = samples.at.cast("timestamp(0)")
    return samples.group_by(
        ["host", seconds.bucket(ibis.interval(milliseconds=1500)).name("bucket")]
    ).aggregate(n=samples.count())


@sv.transform(requires={"samples": [_.cpu >= 0, _.cpu < 1000]})
def totals(samples):
    return samples.group_by("host").aggregate(n=samples.count(), cpu=samples.cpu.sum())


def by_hour(samples):
    return samples.group_by(["host", samples.ts.truncate("h").name("bucket")]).aggregate(
        n=samples.count(), cpu=samples.cpu.sum()
    )


#: One node with and without its `arrives_within`, which its user removed.
by_hour_late = sv.transform(requires={"samples": _SAMPLES})(by_hour)
by_hour_bare = sv.transform(requires={"samples": _SAMPLES[1:]})(by_hour)


@sv.transform(requires={"samples": _SAMPLES[1:]})
def by_day(samples):
    load = samples.cpu.cast("float64") / 3.0
    return samples.group_by(samples.ts.truncate("D").name("day")).aggregate(
        total=load.sum(), mean=load.mean(), hosts=samples.host.nunique()
    )


@sv.transform(requires={"samples": _SAMPLES[1:]})
def by_quarter(samples):
    quarter = samples.ts.bucket(ibis.interval(minutes=15)).name("quarter")
    return samples.group_by(["host", quarter]).aggregate(
        low=samples.cpu.min(), high=samples.cpu.max(), last=samples.ts.max()
    )


@sv.transform(requires={"samples": _SAMPLES[1:]})
def by_hour_busy(samples):
    busy = samples.filter(samples.cpu > 0)
    counts = busy.group_by(busy.ts.truncate("h").name("hour")).aggregate(n=busy.count())
    return counts.filter(counts.n > 1)


@sv.transform()
def prefixed(samples):  # `substr`, whose plan had another form in 0.11 (#4352)
    return samples.select("ts", "cpu", rack=samples.host.substr(0, 1))


@sv.transform(requires={"samples": _SAMPLES[1:]})
def recent(samples):  # a DATE less an INTERVAL, in SQL (#4334)
    return sv.sql(
        "SELECT host, ts, cpu FROM samples "
        "WHERE CAST(ts AS DATE) > CAST(ts AS DATE) - INTERVAL 7 DAY",
        tables={"samples": samples},
    )


#: Nodes that drop no bucket, whose plan a later release reads in another
#: form, with the same rows.
REREAD = {"prefixed": prefixed, "recent": recent}

#: Nodes by a time bucket that never had an `arrives_within`.
PLAIN = {
    "by_hour": by_hour_bare,
    "by_day": by_day,
    "by_quarter": by_quarter,
    "by_hour_busy": by_hour_busy,
}


#: The nodes of `restart/`, each over a source table of its own.
RESTART = {
    "hourly": hourly,
    "hourly_abs": hourly_abs,
    "hourly_capped": hourly_capped,
    "hourly_checked": hourly_checked,
    "hourly_having": hourly_having,
    "hourly_having_beside": hourly_having_beside,
    "hourly_of_all": hourly_of_all,
    "floored": floored,
    "totals": totals,
}

#: Those whose source has a double column.
LOADED = ("hourly_having", "hourly_having_beside")


def _write_back(out: Path) -> None:
    """`hourly` on a source whose newest sample, which made hours 0 to 5
    final, is deleted again, and then hours 1 to 5: its times fall back to
    hour 0, and only the sink shows that the others were final."""
    from deltalake import DeltaTable, write_deltalake

    from sverify.io import DeltaSink, DeltaSource

    folder = out / "restart" / "hourly_back"
    folder.mkdir(parents=True)
    source, feed = str(folder / "samples"), {"delta.enableChangeDataFeed": "true"}
    write_deltalake(source, samples(range(0, 360, 30)), configuration=feed)
    stored = hourly(DeltaSource(source)).write(DeltaSink(str(folder / "stored")))
    stored.refresh()
    write_deltalake(source, samples([485]), mode="append")
    stored.refresh()
    for hours in (8, 1):
        DeltaTable(source).delete(f"ts >= '{START + timedelta(hours=hours)}'")
        stored.refresh()


def query(ids: list[int]) -> Any:
    """A `from_query` source whose table now holds `ids`."""
    from sverify.io import from_query

    table = pa.table({"id": pa.array(ids, pa.int64())})

    def since(value: int | None) -> pa.Table:
        return table if value is None else table.filter(pc.field("id") > value)

    return from_query(since, cursor_on="id", name="events")


@sv.transform()
def ids(events):
    return events.select("id")


@sv.transform()
def parity(events):
    return events.group_by(odd=events.id % 2).aggregate(n=events.count())


#: The nodes over `query`: rows of their own, and an aggregate.
QUERIED = {"ids": ids, "parity": parity}


def _write_queried(out: Path) -> None:
    """Each node of `QUERIED` on a Delta table: a refresh over ids 1 to 3,
    then a restart that finds id 4. The query of `ids` has forgotten 1 and 2
    by then. That of `parity` still has them, since a count whose old rows are
    gone stops with `SinkKept` from 0.13 on (#5369)."""
    from sverify.io import DeltaSink

    for name, node in QUERIED.items():
        stored = out / "restart" / name / "stored"
        stored.parent.mkdir(parents=True)
        for held in ([1, 2, 3], [3, 4] if name == "ids" else [1, 2, 3, 4]):
            node(query(held)).write(DeltaSink(str(stored))).refresh()


@sv.transform()
def passed(stored):
    """The last step of a chain, over the hours that another node stored."""
    return stored.filter(stored.n > 0)


def chain(folder: Path, inner: str) -> Any:
    """`hourly` in the sink `inner`, and `passed` over it in `stored`."""
    from sverify.io import DeltaSink, DeltaSource

    hours = hourly(DeltaSource(str(folder / "samples"))).write(DeltaSink(str(folder / inner)))
    return passed(hours).write(DeltaSink(str(folder / "stored")))


def _write_chain(out: Path) -> None:
    """Two stored nodes, the second over the first. The source deletes its
    first two hours, which both sinks keep."""
    from deltalake import DeltaTable, write_deltalake

    folder = out / "restart" / "chain"
    folder.mkdir(parents=True)
    source, feed = str(folder / "samples"), {"delta.enableChangeDataFeed": "true"}
    write_deltalake(source, samples(range(0, 300, 30)), configuration=feed)
    stored = chain(folder, "inner")
    stored.refresh()
    write_deltalake(source, samples([305]), mode="append")
    stored.refresh()
    DeltaTable(source).delete(f"ts < '{START + timedelta(hours=2)}'")
    stored.refresh()


def _write_static(out: Path) -> None:
    """`parity` over a table in memory that changed twice: its third version."""
    from sverify.io import Changes, DeltaSink, StaticSource

    stored = out / "restart" / "static" / "stored"
    stored.parent.mkdir(parents=True)

    def ids_of(*values: int) -> pa.Table:
        return pa.table({"id": pa.array(values, pa.int64())})

    source = StaticSource(ids_of(1, 2), name="events")
    node = parity(source).write(DeltaSink(str(stored)))
    node.refresh()
    for value in (3, 4):
        source.apply(Changes(inserts=ids_of(value)))
        node.refresh()


def _write_restart(out: Path) -> None:
    """Each node of `RESTART` on a Delta table: a first refresh, one after a
    sample that makes the first hours final, and one after the source deletes
    the first two hours, which a sink of final buckets keeps."""
    from deltalake import DeltaTable, write_deltalake

    from sverify.io import DeltaSink, DeltaSource

    for name, node in RESTART.items():
        folder, load = out / "restart" / name, name in LOADED
        folder.mkdir(parents=True)
        source, feed = str(folder / "samples"), {"delta.enableChangeDataFeed": "true"}
        write_deltalake(source, samples(range(0, 300, 30), load), configuration=feed)
        stored = node(DeltaSource(source)).write(DeltaSink(str(folder / "stored")))
        stored.refresh()
        write_deltalake(source, samples([305], load), mode="append")
        stored.refresh()
        DeltaTable(source).delete(f"ts < '{START + timedelta(hours=2)}'")
        stored.refresh()


def _write_plain(out: Path) -> None:
    """Each node of `PLAIN` and `REREAD` on a Delta table that loses and gains samples; and
    `by_hour` in `stopped` and `stopped_half`, whose `arrives_within` its user
    removed after the source had expired two hours, or one and a half, that
    the sink still holds."""
    from deltalake import DeltaTable, write_deltalake

    from sverify.io import DeltaSink, DeltaSource

    expired = {"stopped": 120, "stopped_half": 90}
    for name, node in {**PLAIN, **REREAD, **dict.fromkeys(expired, by_hour_late)}.items():
        folder = out / "restart" / name
        folder.mkdir(parents=True)
        source, stored = str(folder / "samples"), str(folder / "stored")
        feed = {"delta.enableChangeDataFeed": "true"}
        write_deltalake(source, samples(range(0, 300, 10)), configuration=feed)
        node(DeltaSource(source)).write(DeltaSink(stored)).refresh()
        if name in expired:
            gone = f"ts < '{START + timedelta(minutes=expired[name])}'"
        else:
            gone = f"ts = '{START + timedelta(minutes=20)}'"
        DeltaTable(source).delete(gone)
        node(DeltaSource(source)).write(DeltaSink(stored)).refresh()
        write_deltalake(source, samples([305]), mode="append")
        after = by_hour_bare if name in expired else node
        after(DeltaSource(source)).write(DeltaSink(stored)).refresh()


def write(out: Path) -> None:
    """Write every fixture this version has under `out`, which must not exist."""
    if out.exists():
        raise SystemExit(f"{out} exists: fixtures of a version are written once")
    out.mkdir(parents=True)
    (out / "VERSION").write_text(importlib.metadata.version("sverify") + "\n")
    _write_sink(out)
    _write_substrait(out)
    _write_report(out)
    _write_quarantine(out)
    _write_restart(out)
    _write_chain(out)
    _write_static(out)
    _write_queried(out)
    _write_back(out)
    _write_plain(out)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: python -m sverify_dev.formats <directory>")
    os.environ.setdefault("SVERIFY_ENGINE", "duckdb")  # no default beside another engine
    write(Path(sys.argv[1]))
