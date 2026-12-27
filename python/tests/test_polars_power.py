"""A stored node on Polars whose query raises to an exponent that is a column is refused (#6045):
Polars gives one row other last digits than many, so a refresh couldn't take a stored row back."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from sverify.errors import UnsupportedError
from sverify.nodes import Node

pytest.importorskip("deltalake")
from deltalake import DeltaTable, write_deltalake  # noqa: E402

from sverify.io import DeltaSink, DeltaSource  # noqa: E402

N = 200
RANGE = {"t": [ibis._.x >= 1.0, ibis._.x <= 1000.0, ibis._.y >= 1.0, ibis._.y <= 4.0]}


@sv.transform(requires=RANGE)
def by_column(t: Any) -> Any:
    return t.select("i", q=t.x**t.y)


@sv.transform(requires=RANGE)
def by_integer_column(t: Any) -> Any:
    return t.select("i", q=t.x ** t.y.cast("int64"))


@sv.transform(requires=RANGE)
def by_constant_column(t: Any) -> Any:
    return t.mutate(z=3.0).mutate(q=lambda s: s.x**s.z).select("i", "q")


@sv.transform(requires=RANGE)
def by_constant(t: Any) -> Any:
    return t.select("i", q=t.x**3.0)


@sv.transform(requires=RANGE)
def by_negated_constant(t: Any) -> Any:
    three: Any = ibis.literal(3).cast("float64")
    return t.select("i", q=t.x**-three)


@sv.transform(
    requires={**RANGE, "t": [*RANGE["t"], ibis._.x**ibis._.y <= 1e4]}, on_violation="quarantine"
)
def aside(t: Any) -> Any:
    return t.select("i", "x")


@sv.transform(requires={**RANGE, "t": [*RANGE["t"], ibis._.x**ibis._.y <= 1e12]})
def checked(t: Any) -> Any:
    return t.select("i", "x")


def node(tmp_path: Path, made: Any) -> Node:
    table = pa.table(
        {
            "i": pa.array(range(N), pa.int64()),
            "x": [1.0 + i / 7.0 for i in range(N)],
            "y": [3.0] * N,
        }
    )
    source = str(tmp_path / "in")
    write_deltalake(source, table, configuration={"delta.enableChangeDataFeed": "true"})
    return DeltaSource(source, name="t").pipe(made).write(DeltaSink(str(tmp_path / "out")))


@pytest.mark.parametrize("made", [by_column, by_integer_column, by_constant_column, aside])
@pytest.mark.backend("polars")
def test_an_exponent_that_is_a_column_is_refused(tmp_path: Path, made: Any) -> None:
    """Before the sink has a row; `aside` has it in the condition that sets rows aside."""
    n = node(tmp_path, made)
    with pytest.raises(UnsupportedError, match="can't be maintained.*x \\*\\* 3.0, or refresh"):
        n.refresh(engine="polars")
    assert not DeltaTable.is_deltatable(str(tmp_path / "out"))


@pytest.mark.parametrize("made", [by_constant, by_negated_constant, checked])
@pytest.mark.backend("polars")
def test_a_constant_exponent_is_maintained(tmp_path: Path, made: Any) -> None:
    """So is a column in a condition that only stops the refresh: it changes no stored row."""
    n = node(tmp_path, made)
    n.refresh(engine="polars")
    for start in (0, N // 2):
        DeltaTable(str(tmp_path / "in")).update(
            updates={"x": "x + 0.5"}, predicate=f"i = {start} OR i = {start + 7}"
        )
        n.refresh(engine="polars")
    assert DeltaTable(str(tmp_path / "out")).to_pyarrow_table().num_rows == N


@pytest.mark.backend("polars")
def test_a_query_that_is_not_stored_runs() -> None:
    t = pa.table({"i": pa.array([1, 2], pa.int64()), "x": [2.0, 3.0], "y": [3.0, 2.0]})
    con = sv.connect("polars")
    con.put("t", t)
    x = ibis.table({"i": "int64", "x": "float64", "y": "float64"}, name="t")
    out = sv.verify(x.select("i", q=x.x**x.y), requires=RANGE).run(con, "polars")
    assert pa.table(out).column("q").to_pylist() == [8.0, 9.0]


def test_a_store_refuses_no_plan_by_default() -> None:
    """As a plugin written before the method, and DuckDB, whose rows have the same bits."""
    from sverify._store import store_for

    assert type(store_for("duckdb")).refuse_plan({}) is None
