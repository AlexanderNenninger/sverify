"""A refresh keeps the digits of a computed decimal (#5678, #5672). Ibis types a product with the
larger scale of its factors, and a table that a refresh held at that type rounded it."""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _engines import PROFILED
from sverify.io import DeltaSink, DeltaSource

pytest.importorskip("deltalake")
from deltalake import DeltaTable, write_deltalake  # noqa: E402

D = Decimal
FIRST = [(1, "1.11", "0.15"), (2, "4.25", "0.05"), (2, "8.01", "0.07")]
LATER = [(1, "9.99", "0.33"), (3, "7.77", "0.05"), (1, "0.01", "0.07")]


def products(t: Any) -> Any:
    return t.select("k", z=t.p * t.r)


def per_group(t: Any, **measures: Any) -> Any:
    return t.mutate(z=t.p * t.r).group_by("k").agg(**measures)


def with_later(t: Any, how: str) -> Any:
    return getattr(products(t), how)(t.view().filter(_.p > 9).select("k"), "k").mutate(y=_.z + 1)


#: Each keeps a state per group or key, and holds or reads a product in it.
QUERIES: dict[str, Callable[[Any], Any]] = {
    "sum": lambda t: per_group(t, x=_.z.sum()),
    "sum of a case": lambda t: t.group_by("k").agg(x=(t.r > D("0.06")).ifelse(t.p * t.r, 0).sum()),
    # The model gives a remainder the places of the product, and Ibis those of one factor.
    "sum of a remainder": lambda t: t.select("k", z=(t.p * t.r) % 5).group_by("k").agg(x=_.z.sum()),
    "mean of a remainder": lambda t: (
        t.select("k", z=(t.p * t.r) % 5).group_by("k").agg(x=_.z.mean())
    ),
    # Ibis gives it the column's type, with fewer places than the constant. It isn't proved.
    "sum of a constant's remainder": lambda t: (
        t.select("k", z=D("1.2555") % (t.p + 1)).group_by("k").agg(x=_.z.sum())
    ),
    # A plan once cast the column to the remainder's type in Ibis, and the sum rounded.
    "sum of a remainder or a column": lambda t: (
        t.select("k", z=(t.r > D("0.06")).ifelse(t.p, (t.p * t.r) % 5))
        .group_by("k")
        .agg(x=_.z.sum())
    ),
    # Ibis's type has the places here and too few whole digits.
    "above a remainder's maximum": lambda t: (
        t.select("k", z=(t.w * t.r) % 900).group_by("k").agg(x=_.z.max()).mutate(y=_.x + 1)
    ),
    # Ibis leaves a cast to its own type of the product out (#5686).
    "sum under a cast that Ibis drops": lambda t: t.group_by("k").agg(
        x=(t.p * t.r).cast("decimal(9,2)").sum()
    ),
    "having": lambda t: per_group(t, x=_.z.sum()).filter(_.x > D("3.4615")),
    "above a maximum": lambda t: per_group(t, x=_.z.max()).mutate(y=_.x + 1),
    "above a minimum": lambda t: per_group(t, x=_.z.min(where=_.r > 0)).mutate(y=_.x * 2),
    # Ibis refuses `x - y` at the types that the two sums have in the plan.
    "above two sums": lambda t: per_group(t, x=_.p.sum(), y=_.z.sum()).mutate(d=_.x - _.y),
    "key": lambda t: t.group_by(z=t.p * t.r).agg(n=t.count()).mutate(y=_.z + 1),
    "key of a remainder": lambda t: (
        t.group_by(z=(t.p * t.r) % 5).agg(n=t.count()).mutate(y=_.z + 1)
    ),
    "key of a column": lambda t: products(t).group_by(y=_.z + 1).agg(n=_.k.sum()),
    "distinct": lambda t: products(t).distinct().mutate(y=_.z + 1),
    "semi join": lambda t: with_later(t, "semi_join"),
    "anti join": lambda t: with_later(t, "anti_join"),
}


def add(path: Path, rows: list[tuple[int, str, str]]) -> None:
    table = pa.table(
        {
            "k": pa.array([k for k, _p, _r in rows], pa.int64()),
            "p": pa.array([D(p) for _k, p, _r in rows], pa.decimal128(9, 2)),
            "r": pa.array([D(r) for _k, _p, r in rows], pa.decimal128(4, 2)),
            "w": pa.array([D(1000 * k) for k, _p, _r in rows], pa.decimal128(4, 0)),
        }
    )
    feed = {"delta.enableChangeDataFeed": "true"}
    write_deltalake(path, table, mode="append", configuration=feed)


def node(query: Callable[[Any], Any], source: Path, sink: Path) -> Any:
    bounds = [_.p.between(0, 1000), _.r.between(0, 1), _.w.between(0, 9000)]
    bounds += [_[c].notnull() for c in ("p", "r", "w")]
    proof: Any = "warn" if query is QUERIES["sum of a constant's remainder"] else "error"
    made = sv.transform(requires={"t": [*bounds, sv.max_rows(100)]}, on_unproved=proof)(query)
    return made(DeltaSource(str(source), name="t")).write(DeltaSink(str(sink)))


def stored(path: Path) -> list[tuple[Any, ...]]:
    return sorted(tuple(r.values()) for r in DeltaTable(path).to_pyarrow_table().to_pylist())


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("name", QUERIES)
def test_a_refresh_keeps_the_digits(name: str, engine: str, tmp_path: Path) -> None:
    add(tmp_path / "in", FIRST)
    node(QUERIES[name], tmp_path / "in", tmp_path / "out").refresh(engine=engine)
    add(tmp_path / "in", LATER)
    done = node(QUERIES[name], tmp_path / "in", tmp_path / "out").refresh(engine=engine)
    assert str(done.nodes[0].started).startswith("resumed")
    node(QUERIES[name], tmp_path / "in", tmp_path / "fresh").refresh(engine=engine)
    assert stored(tmp_path / "out") == stored(tmp_path / "fresh")
    types = [DeltaTable(tmp_path / p).schema().to_json() for p in ("out", "fresh")]
    assert types[0] == types[1]


@pytest.mark.parametrize("engine", PROFILED)
def test_a_first_run_keeps_the_places_of_a_remainder_beside_a_column(
    engine: str, tmp_path: Path
) -> None:
    add(tmp_path / "in", FIRST)
    name = "sum of a remainder or a column"
    node(QUERIES[name], tmp_path / "in", tmp_path / "out").refresh(engine=engine)
    # 1.11 and 8.01 as they are, and 4.25 * 0.05 = 0.2125, which was stored as 0.21.
    assert stored(tmp_path / "out") == [(1, D("1.11")), (2, D("8.2225"))]


@pytest.mark.parametrize("engine", PROFILED)
def test_the_refreshed_sums_are_the_exact_ones(engine: str, tmp_path: Path) -> None:
    add(tmp_path / "in", FIRST)
    node(QUERIES["sum"], tmp_path / "in", tmp_path / "out").refresh(engine=engine)
    add(tmp_path / "in", LATER)
    node(QUERIES["sum"], tmp_path / "in", tmp_path / "out").refresh(engine=engine)
    want: dict[int, Decimal] = {}
    for k, p, r in FIRST + LATER:
        want[k] = want.get(k, D(0)) + D(p) * D(r)
    assert stored(tmp_path / "out") == sorted(want.items())
