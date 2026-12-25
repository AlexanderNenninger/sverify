"""A stored mean of doubles differs from the one computed again in its last
digits, as the engine adds in an order of its own. That is no lost row (#5564);
a purged one still is."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import ibis
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import sverify as sv
from _engines import PROFILED
from sverify.io import DeltaSink, from_query
from sverify.nodes import AuditError, SinkKept

pytest.importorskip("deltalake")
from deltalake import DeltaTable  # noqa: E402


def beside_max(t: Any) -> Any:
    return t.group_by("g").aggregate(m=t.x.mean(), hi=t.x.max())


def windowed(t: Any) -> Any:
    return t.mutate(m=t.x.mean().over(group_by="g")).select("k", "m")


def alone(t: Any) -> Any:
    return t.group_by("g").aggregate(m=t.x.mean())


class Job:
    def __init__(self, tmp: Path, query: Any, engine: str) -> None:
        self.path, self.query, self.engine, self.held = tmp / "out", query, engine, range(1, 41)
        self.refresh()

    def refresh(self, **kw: Any) -> str:
        def rows(since: int | None) -> pa.Table:
            ks = [k for k in self.held if k > (since or 0)]
            return pa.table(
                {
                    "k": pa.array(ks, pa.int64()),
                    "g": pa.array(["a" if k % 2 else None for k in ks], pa.string()),
                    "x": pa.array([(-1) ** k * k / 7 for k in ks], pa.float64()),
                }
            )

        # A mean could be NaN over infinities, so the column needs a bound.
        made = sv.transform(requires={"t": [ibis._.x.between(-100, 100)]})(self.query)
        node = from_query(rows, cursor_on="k", name="t").pipe(made)
        done = node.write(DeltaSink(str(self.path))).refresh(engine=self.engine, **kw)
        return str(done.nodes[0].started)

    def rows(self) -> list[dict[str, Any]]:
        table = pa.table(DeltaTable(str(self.path)).to_pyarrow_table())
        return table.sort_by(table.column_names[0]).to_pylist()


def repeated(t: Any) -> Any:
    return t.mutate(m=t.x.mean().over(group_by="g")).select("m")


def moved(job: Job, by: float, column: str = "m") -> None:
    """The table as an engine that adds in another order would have stored it:
    each double of `column` moved, by an ulp if `by` is 0."""
    for entry in (job.path / "_delta_log").glob("*.json"):
        actions = [json.loads(line) for line in entry.read_text().splitlines()]
        for add in (a["add"] for a in actions if "add" in a):
            file = job.path / add["path"]
            table = pq.ParquetFile(file).read()
            i = table.column_names.index(column)
            values = [
                None if m is None else math.nextafter(m, math.inf) if by == 0 else m * (1 + by)
                for m in table.column(i).to_pylist()
            ]
            field = table.schema.field(i)
            pq.write_table(table.set_column(i, field, pa.array(values, field.type)), file)
            add["size"] = file.stat().st_size
            add.pop("stats", None)  # they name the old values
        entry.write_text("\n".join(map(json.dumps, actions)) + "\n")


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("query", [beside_max, windowed], ids=lambda q: q.__name__)
@pytest.mark.parametrize("audit", [False, True], ids=["refresh", "audit"])
def test_a_last_digit_stops_nothing(tmp_path: Path, engine: str, query: Any, audit: bool) -> None:
    job = Job(tmp_path, query, engine)
    moved(job, 0)
    job.held = range(1, 42)
    assert job.refresh(audit=audit).startswith("resumed")
    odd = [-k / 7 for k in range(1, 42, 2)]
    means = {r["m"] for r in job.rows() if (r["g"] == "a" if "g" in r else r["k"] % 2)}
    assert all(math.isclose(m, math.fsum(odd) / len(odd), rel_tol=1e-12) for m in means)


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("query", [beside_max, windowed, alone], ids=lambda q: q.__name__)
def test_a_purged_row_still_stops_it(tmp_path: Path, engine: str, query: Any) -> None:
    job = Job(tmp_path, query, engine)
    before = job.rows()
    job.held = range(3, 42)
    with pytest.raises(SinkKept):
        job.refresh()
    assert job.rows() == before


def test_a_changed_mean_still_stops_it(tmp_path: Path) -> None:
    job = Job(tmp_path, beside_max, "duckdb")
    moved(job, 1e-6)
    job.held = range(1, 42)
    with pytest.raises(SinkKept, match="added the doubles of m in another order"):
        job.refresh()
    with pytest.raises(AuditError, match="added the doubles of m in another order"):
        job.refresh(audit=True)


def test_a_changed_max_stops_it(tmp_path: Path) -> None:
    """A `max` adds nothing up, so its last digit is no rounding."""
    job = Job(tmp_path, beside_max, "duckdb")
    moved(job, 0, "hi")
    job.held = range(1, 42)
    with pytest.raises(SinkKept) as e:
        job.refresh()
    assert "another order" not in str(e.value)


def test_rows_with_nothing_to_tell_them_apart(tmp_path: Path) -> None:
    """A documented limit: the two groups' means are the node's only column, so
    no stored row has one computed row to pair with."""
    job = Job(tmp_path, repeated, "duckdb")
    moved(job, 0)
    job.held = range(1, 42)
    with pytest.raises(SinkKept):
        job.refresh()


def test_an_exact_mean_is_compared_exactly(tmp_path: Path) -> None:
    """Alone, a mean is kept from an exact state per group, whose bits are fixed."""
    job = Job(tmp_path, alone, "duckdb")
    moved(job, 0)
    job.held = range(1, 42)
    with pytest.raises(SinkKept):
        job.refresh()
