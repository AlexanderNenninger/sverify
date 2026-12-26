"""`SparkStore` does what the tests' reference store (`_arrow_store.ArrowStore`)
does: each store operation over generated weighted tables gives the same rows."""

import pyarrow as pa
import pyarrow.compute as pc
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from _arrow_store import ArrowStore
from sverify._weighted import WEIGHT

pytestmark = pytest.mark.backend("spark")

spark_store = pytest.importorskip("sverify_spark.store")

ROWS = st.lists(
    st.tuples(
        st.integers(0, 4),
        st.sampled_from(["a", "b", None]),
        st.sampled_from([0.0, -0.0, 1.5, float("nan"), None]),
        st.integers(-2, 3),
    ),
    max_size=10,
)


def weighted(rows) -> pa.Table:
    return pa.table(
        {
            "k": pa.array([r[0] for r in rows], pa.int64()),
            "s": pa.array([r[1] for r in rows], pa.string()),
            "x": pa.array([r[2] for r in rows], pa.float64()),
            WEIGHT: pa.array([r[3] for r in rows], pa.int64()),
        }
    )


def rows_of(z) -> pa.Table:
    """A handle's rows (a lazy one is computed first)."""
    return z.to_arrow() if hasattr(z, "to_arrow") else z.backend.arrow(z.frame, z.schema)


def bag(t: pa.Table):
    def norm(v):
        return "nan" if isinstance(v, float) and v != v else (0.0 if v == 0 else v)

    return sorted((tuple(norm(v) for v in r.values()) for r in t.to_pylist()), key=repr)


@settings(max_examples=8, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(rows=ROWS)
def test_the_operations_agree_with_the_arrow_store(rows):
    arrow, store = ArrowStore(), spark_store.SparkStore()
    z = weighted(rows)
    kept = store.kept(z)
    assert bag(kept.to_arrow()) == bag(z)
    assert store.has_negative(kept) == arrow.has_negative(z)
    assert bag(rows_of(store.negated(kept))) == bag(arrow.negated(z))
    pos = z.filter(pc.call_function("greater", [z[WEIGHT], 0]))
    assert bag(rows_of(store.expanded(store.kept(pos)))) == bag(arrow.expanded(pos))
    keys = pa.table({"k": pa.array([1, 2], pa.int64()), "x": pa.array([0.0, float("nan")])})
    assert bag(rows_of(store.with_keys(kept, ["k", "x"], keys))) == bag(
        arrow.with_keys(z, ["k", "x"], keys)
    )
    assert bag(rows_of(store.without_keys(kept, ["k", "x"], keys))) == bag(
        arrow.without_keys(z, ["k", "x"], keys)
    )


def _merger(store):
    import sverify as sv
    from sverify._state import Merger

    con = sv.connect(None)
    return Merger(con, weighted([]).schema, store)


def test_a_weight_sum_past_64_bits_raises_with_ansi_on_or_off():
    """The plan's own guard raises the overflow, whatever the session's ANSI
    mode: a session with `spark.sql.ansi.enabled` off does not wrap the sum."""
    from sverify_spark import engine

    spark = engine.session()
    big = 2**62
    a = weighted([(1, "a", 1.5, big)])
    b = weighted([(1, "a", 1.5, big), (2, "a", 1.5, 1)])
    merge = _merger(spark_store.SparkStore())
    for ansi in ("true", "false"):
        spark.conf.set("spark.sql.ansi.enabled", ansi)
        try:
            with pytest.raises(Exception, match="integer overflow in SUM"):
                merge(a, b)
            assert bag(merge(a, weighted([(2, "a", 1.5, 1)]))) == bag(
                weighted([(1, "a", 1.5, big), (2, "a", 1.5, 1)])
            )
        finally:
            spark.conf.set("spark.sql.ansi.enabled", "true")


def test_an_overflow_comes_with_the_read_that_adds_the_parts_up():
    from sverify_spark import engine

    spark = engine.session()
    store = spark_store.SparkStore()
    merge = _merger(store)
    big = 2**62
    for ansi in ("true", "false"):
        spark.conf.set("spark.sql.ansi.enabled", ansi)
        try:
            state = merge(store.kept(weighted([])), weighted([(1, "a", 1.5, big)]), keep=True)
            state = merge(state, weighted([(1, "a", 1.5, big)]), keep=True)
            assert not state.consolidated  # the refresh did not raise
            with pytest.raises(Exception, match="integer overflow in SUM"):
                state.to_arrow()
        finally:
            spark.conf.set("spark.sql.ansi.enabled", "true")


def _merger_for(store):
    import sverify as sv
    from sverify._state import Merger

    return Merger(sv.connect(None), weighted([]).schema, store)


def test_merging_changes_leaves_no_temporary_view_in_the_session():
    """The rows of a change go to Spark as a frame that no view names: the JVM
    keeps a view's rows for the life of the session, and a long-running
    pipeline's driver ran out of heap."""
    from sverify_spark import engine

    spark = engine.session()

    def temporary() -> list[str]:
        return [t.name for t in spark.catalog.listTables() if t.name.startswith("__sverify_tmp")]

    store = spark_store.SparkStore()
    merge = _merger_for(store)
    state = store.kept(weighted([]))
    for i in range(6):
        state = merge(state, weighted([(i, "a", 1.5, 1)]), keep=True)
    assert state.to_arrow().num_rows == 6
    assert temporary() == []


def test_parts_read_together_whichever_frames_they_came_from(tmp_path):
    """The frame of an Iceberg scan carries the table's field ids, one made
    from Arrow has none, and Spark refuses to read their parts as one if the
    ids are written along (#5732)."""
    from pyspark.sql import functions as F

    from sverify_spark.engine import session

    backend = spark_store.SparkBackend(session())
    table = pa.table({"x": pa.array([1], pa.int64())})
    plain = backend.frame(table)
    scanned = plain.select(F.col("x").alias("x", metadata={"parquet.field.id": 1}))
    paths = [f"{tmp_path}/{n}" for n in ("scanned", "plain")]
    for frame, path in zip((scanned, plain), paths, strict=True):
        backend.write(frame, table.schema, path)
        assert "parquet.field.id" not in str(backend.spark.read.parquet(path).schema.json())
    assert [r.x for r in backend.spark.read.parquet(*paths).collect()] == [1, 1]
