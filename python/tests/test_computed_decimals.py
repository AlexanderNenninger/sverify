"""A refresh keeps the digits of a computed decimal (#5678, #5672). Ibis types a product with the
larger scale of its factors, and a table that a refresh held at that type rounded it."""

from __future__ import annotations

import importlib.util
import shutil
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import ibis
import pyarrow as pa
import pyarrow.compute as pc
import pytest
from ibis import _

import sverify as sv
from _engines import PROFILED
from sverify.io import DeltaSink, DeltaSource, StaticSource, from_query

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


#: The plan of each rounds the remainder at the first run already (#5715).
ROUNDED: dict[str, Callable[[Any], Any]] = {
    "a column first": lambda t: ibis.ifelse(t.r > D("0.06"), t.p, (t.p * t.r) % 5),
    "a constant first": lambda t: ibis.ifelse(t.r > D("0.06"), 1, (t.p * t.r) % 5) + t.p,
}


@pytest.mark.parametrize("name", ROUNDED)
def test_a_refresh_of_a_plan_that_rounds_gives_what_a_fresh_run_gives(
    name: str, tmp_path: Path
) -> None:
    """Such a node keeps no state, which would have more places than its plan. A refresh with
    one stopped. Polars refuses the plan."""

    def query(t: Any) -> Any:
        return t.group_by("k").agg(x=ROUNDED[name](t).sum())

    add(tmp_path / "in", FIRST)
    node(query, tmp_path / "in", tmp_path / "out").refresh(engine="duckdb")
    add(tmp_path / "in", LATER)
    node(query, tmp_path / "in", tmp_path / "out").refresh(engine="duckdb")
    node(query, tmp_path / "in", tmp_path / "fresh").refresh(engine="duckdb")
    assert stored(tmp_path / "out") == stored(tmp_path / "fresh")


#: Sums of a plain column, beside a value whose decimal places `exact` doesn't know.
BESIDE: dict[str, Callable[[Any], Any]] = {
    "in a filter": lambda t: t.filter((t.p * t.r) % 5 < 9).group_by("k").agg(x=_.p.sum()),
    "in a measure's filter": lambda t: t.group_by("k").agg(x=t.p.sum(where=(t.p * t.r) % 5 < 9)),
    "in a stored list": lambda t: t.group_by("k").agg(x=t.l[0].sum()),
}


@pytest.mark.polars_uninspectable  # "an expression too long"
@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("name", BESIDE)
def test_a_value_that_no_table_holds_costs_no_state(name: str, engine: str, tmp_path: Path) -> None:
    """Without a state, a restart over a source that dropped old rows stops with `SinkKept`."""
    held: list[dict[str, Any]] = []

    def add(i: int, p: str) -> None:
        held.append({"i": i, "k": i, "p": D(p), "r": D("1.25"), "l": [D(p)]})

    def run() -> None:
        schema = {"i": pa.int64(), "k": pa.int64(), "p": pa.decimal128(9, 2)}
        schema |= {"r": pa.decimal128(4, 2), "l": pa.list_(pa.decimal128(9, 2))}
        table = pa.Table.from_pylist(held, schema=pa.schema(schema.items()))
        source = from_query(
            lambda since: table if since is None else table.filter(pc.field("i") > since),
            cursor_on="i",
            name="t",
        )
        source.pipe(BESIDE[name]).write(DeltaSink(str(tmp_path / "x"))).refresh(engine=engine)

    add(1, "1.11")
    add(2, "2.22")
    run()
    held.pop(0)
    add(3, "3.33")
    run()
    add(4, "4.44")
    run()
    assert stored(tmp_path / "x") == [(k, D(f"{k}.{k}{k}")) for k in range(1, 5)]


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


REMAINDERS = Path(__file__).parent / "data" / "remainders"


@pytest.mark.polars_uninspectable  # "an expression too long"
@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("name", ["measures", "key", "distinct", "unused"])
def test_a_remainder_that_0_12_stored_goes_on(name: str, engine: str, tmp_path: Path) -> None:
    """Its source has forgotten group 0, and returns new rows of a kept and a new group. A
    node without a state would compute it again, and stop with `SinkKept`."""
    spec = importlib.util.spec_from_file_location("remainder_nodes", REMAINDERS / "nodes.py")
    assert spec is not None and spec.loader is not None
    nodes = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(nodes)
    root = tmp_path / "t"
    shutil.copytree(REMAINDERS / "tables", root)
    forgotten = [r for r in stored(root / name) if r not in fresh(nodes, name, range(2, 4))]
    assert forgotten
    for held in (range(2, 5), range(4, 7)):
        done = nodes.node(name, root, held).refresh(engine=engine)
        assert str(done.nodes[0].started).startswith("resumed")
    assert stored(root / name) == fresh(nodes, name, range(7))


def fresh(nodes: Any, name: str, ids: range) -> list[Any]:
    """The rows of the node `name` in one run over all of `ids`, by the types it states."""
    source = StaticSource(nodes.rows(ids), name="t")
    made = source.pipe(nodes.NODES[name])
    made.refresh(engine="duckdb")
    return sorted(tuple(r.values()) for r in made.to_arrow().to_pylist())
