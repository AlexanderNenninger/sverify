"""Ibis drops a cast to the type it states for a product of two decimals (IB-28, #5686).

It states the wider factor's type, so a rounding to that type is gone before sverify sees the
expression. `docs/portable-semantics.md` (The Ibis frontend) documents it with the way around.
"""

from decimal import Decimal as D

import ibis
import ibis.expr.operations as ops
import pyarrow as pa
import pytest

import sverify as sv

FEES = pa.table(
    {
        "a": pa.array([D("1.15"), D("1.15"), D("1.16"), D("-1.15"), None], pa.decimal128(9, 2)),
        "b": pa.array([D("1.15")] * 5, pa.decimal128(4, 2)),
    }
)
t = ibis.table({"a": "decimal(9, 2)", "b": "decimal(4, 2)"}, name="t")
CENTS = "decimal(9, 2)"
fee = t.a * t.b
#: Nine whole digits, and one more for the rounding: Ibis keeps the cast, and it always fits.
rounded = fee.cast("decimal(12, 2)")


def by_ibis(expr) -> list:
    """The rows of Ibis's own SQL on DuckDB, without the rounding `execute` adds."""
    con = ibis.duckdb.connect()
    con.con.register("t", FEES)
    return [v for (v,) in con.con.sql(ibis.to_sql(expr, dialect="duckdb")).fetchall()]


def by_sverify(expr, engine: str) -> list:
    if engine != "duckdb":
        pytest.importorskip("pyspark" if engine == "spark" else engine)
    con = sv.connect()
    con.put("t", FEES)
    return sv.verify(expr, on_inferred="ignore").run(con, engine).column("x").to_pylist()


def test_ibis_drops_the_cast():
    """If this fails, Ibis keeps the cast (ibis-project/ibis#12209): take the row out of
    `docs/portable-semantics.md`, close IB-28, and look at D74's row on a decimal `mean` again."""
    assert isinstance(fee.cast(CENTS).op(), ops.Multiply)
    assert isinstance(t.a.mean().cast(CENTS).op(), ops.Mean)


def test_the_report_shows_the_products_places():
    dropped = sv.verify(t.select(x=fee.cast(CENTS)))
    assert dropped.output["x"].scale == 4
    kept = sv.verify(t.select(x=rounded))
    assert kept.verdict == "proved" and kept.output["x"].scale == 2


@pytest.mark.parametrize(
    "engine",
    ["duckdb", pytest.param("polars", marks=pytest.mark.polars_uninspectable), "spark"],
)
def test_a_cast_to_a_wider_type_keeps_the_rounding(engine):
    dropped, kept = t.select(x=fee.cast(CENTS)), t.select(x=rounded)
    exact = [D("1.3225"), D("1.3225"), D("1.3340"), D("-1.3225"), None]
    cents = [D("1.32"), D("1.32"), D("1.33"), D("-1.32"), None]
    assert by_ibis(dropped) == by_sverify(dropped, engine) == exact
    assert by_ibis(kept) == by_sverify(kept, engine) == cents
    total = t.aggregate(x=rounded.sum())
    assert by_ibis(total) == by_sverify(total, engine) == [D("2.65")]
