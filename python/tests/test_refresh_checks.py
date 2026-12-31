"""Checks that a refresh makes of its own: on a view that reads another view (#5869), on
infinities in a sum (#5874), and how far an audit lets a rounded sum be off (#5830)."""

from __future__ import annotations

import math
from typing import Any

import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _engines import DUCKDB_POLARS, PROFILED
from sverify import incremental
from sverify._unsupported import CheckFired
from sverify.engine import connect, put_table
from sverify.errors import AuditError
from sverify.incremental import Pipeline
from sverify.io import Changes, StaticSource

pytest.importorskip("deltalake")
from deltalake import DeltaTable  # noqa: E402

from sverify.io import DeltaSink  # noqa: E402

ROW = pa.schema([("k", pa.int64()), ("x", pa.float64())])


def table(*rows: tuple[Any, Any]) -> pa.Table:
    return pa.Table.from_pylist([dict(zip(ROW.names, r, strict=True)) for r in rows], ROW)


FINITE = _.x.abs() <= 1.7e308


@sv.transform(requires={"t": [FINITE]}, ensures=[FINITE])
def upper(t):
    return t.select("k", "x")


@sv.transform(requires={"u": [FINITE]})
def tenfold(u):
    """`x * 10` may overflow, also in a row that the filter drops."""
    return u.select("k", y=_.x * 10.0).filter(_.k > 0)


@pytest.mark.parametrize("engine", DUCKDB_POLARS)  # `connect` knows these two
def test_a_view_of_a_view_checks_what_its_proof_assumes(engine):
    con = connect(engine)
    put_table(con, "t", table((1, 5.0), (-1, 1.0)))
    pipe = Pipeline(con)
    above = pipe.view("u", upper(con.table("t")))
    view = pipe.view("v", tenfold(above.table))
    assert view.assumed
    with pytest.raises(CheckFired, match="infinity"):
        pipe.apply({"t": Changes(inserts=[(-1, 1e308), (1, 6.0)])})
    assert view.rows() == [(1, 50.0)]
    pipe.apply({"t": Changes(inserts=[(1, 6.0), (-2, 1.0)])})
    assert sorted(view.rows()) == [(1, 50.0), (1, 60.0)]


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("measure", ["sum", "mean"])
def test_opposite_infinities_in_a_group_hold_the_node(tmp_path, engine, measure):
    """It raised `ValueError`, so the job stopped instead of holding the node."""
    out = str(tmp_path / "out")

    @sv.transform(on_unproved="warn")
    def total(t):
        return t.group_by("k").aggregate(s=getattr(t.x, measure)())

    src = StaticSource(table((1, math.inf), (2, 1.0)), name="t")
    node = src.pipe(total).write(DeltaSink(out))

    def rows() -> list[tuple[Any, ...]]:
        return sorted(tuple(r.values()) for r in DeltaTable(out).to_pyarrow_table().to_pylist())

    node.refresh(engine=engine)
    src.apply(Changes(inserts=table((1, -math.inf), (2, 1.0))))
    assert node.refresh(engine=engine).outcome == "held"
    assert rows() == [(1, math.inf), (2, 1.0)]
    src.apply(Changes(deletes=table((1, -math.inf))))
    assert node.refresh(engine=engine).outcome == "ok"
    assert rows() == [(1, math.inf), (2, 2.0 if measure == "sum" else 1.0)]


@pytest.mark.parametrize("engine", PROFILED)
def test_an_audit_allows_for_the_rounding_of_the_new_rows(engine):
    """The largest double was that of the rows before the batch: 1e30, deleted by it,
    let any difference below 1e18 pass."""
    rows = [(i % 300, 0.1 * i) for i in range(1, 3001)]
    src = StaticSource(table(*rows, (7, 1e30)), name="t")

    @sv.transform(requires={"t": [_.x.between(-1e200, 1e200)]})
    def beside(t):
        return t.mutate(s=t.x.sum().over(group_by="k"))

    node = src.pipe(beside)
    node.refresh(engine=engine)
    assert node._stage is not None
    view = node._stage.view
    state = incremental.arrow_of(view.state)
    at = state.schema.get_field_index("s")
    pairs = zip(state.column("k").to_pylist(), state.column("s").to_pylist(), strict=True)
    wrong = pa.array([s + 1000.0 if k == 9 else s for k, s in pairs], pa.float64())
    stored = state.set_column(at, state.schema.field(at), wrong)
    view.state = view._merge(stored, keep=view.store.keep)
    src.apply(Changes(deletes=table((7, 1e30))))
    with pytest.raises(AuditError, match="differs from its recomputation"):
        node.refresh(engine=engine, audit=True)
