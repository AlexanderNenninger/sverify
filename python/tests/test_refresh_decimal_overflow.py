"""A decimal SUM whose batch passes 38 digits: a limit of the state per
group (#4739, ruling 487 amendment A).

Where a view's decimal SUM state is already DECIMAL(38, s), a batch whose
product with a weight, or whose sum of terms, passes 38 digits stops the
refresh though the group's sum may fit. There is no wider type to compute
in. Nothing is committed on any engine; Polars holds on a fired check, while
DuckDB and Spark stop with their own error. These tests pin that.
"""

from decimal import Decimal

import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _engines import PROFILED
from sverify._fired import fired_check
from sverify.io import from_frame

HALF = Decimal(10) ** 37 * 5
"""Half of 10^38: two of them, or one of weight 2, leave 38 digits."""

#: Where a batch past 38 digits stops on each engine at 38 digits: DuckDB in
#: `contrib`'s product, Spark in the whole-input check of the assumed
#: preconditions, whose decimal SUM overflows on a partial sum.
ENGINE_ERROR = {"duckdb", "spark"}


@sv.transform(requires={"samples": [_.x.notnull(), _.x.between(-HALF, HALF)]})
def dec_sums(samples):
    return samples.group_by("g").aggregate(s=samples.x.sum())


def _decs(xs, p=38):
    return pa.table({"g": [1] * len(xs), "x": pa.array(xs, pa.decimal128(p, 0))})


@pytest.mark.parametrize("engine", PROFILED)
def test_a_decimal_batch_past_38_digits_commits_nothing(engine):
    """A group at -5·10^37 and a batch of two equal rows of 5·10^37: one entry
    of weight 2, whose product is 10^38. The group's sum, 5·10^37, fits; the
    batch commits nothing on every engine."""
    source = {"t": _decs([-HALF])}
    node = dec_sums(from_frame(lambda: source["t"], name="samples"))
    assert node.refresh(engine=engine).outcome != "held"
    view = node._stage.view
    before, versions = view.rows(), dict(view.versions)
    source["t"] = _decs([-HALF, HALF, HALF])
    if engine in ENGINE_ERROR:
        with pytest.raises(Exception) as raised:
            node.refresh(engine=engine)
        assert fired_check(raised.value) is None, raised.value
    else:
        r = node.refresh(engine=engine)
        assert r.outcome == "held", str(r)
        assert r.nodes[0].held.startswith("a run-time check fired"), r.nodes[0].held
    assert view.rows() == before and view.versions == versions


@pytest.mark.parametrize("engine", PROFILED)
def test_a_decimal_batch_with_headroom_commits(engine):
    """At DECIMAL(28, 0) the state has 10 digits of headroom: the same batch,
    scaled to 28 digits, commits the group's sum."""
    half = Decimal(10) ** 27 * 5
    source = {"t": _decs([-half], 28)}
    node = dec_sums(from_frame(lambda: source["t"], name="samples"))
    assert node.refresh(engine=engine).outcome != "held"
    source["t"] = _decs([-half, half, half], 28)
    assert node.refresh(engine=engine).outcome != "held"
    assert node._stage.view.rows() == [(1, half)]
