"""A query that uses none of its table's columns keeps the table's rows (#6605).

The plan leaves out a struct, map or binary column that nothing mentions. A plan that
then reads no column has a relation without columns, and a Polars frame without columns
has no rows: a count gave 0."""

import ibis
import polars as pl
import pyarrow as pa
import pytest

import sverify as sv
from sverify import incremental
from sverify._state import arrow_of
from sverify.io import Changes, DeltaSink, DeltaSource, StaticSource
from sverify_polars import engine
from sverify_polars.engine import rows_only

INT = pa.int64()
COLUMNS = {
    "struct": lambda ids: pa.array([{"p": i} for i in ids], pa.struct([("p", INT)])),
    "map": lambda ids: pa.array([[(i, i)] for i in ids], pa.map_(INT, INT)),
    "binary": lambda ids: pa.array([str(i).encode() for i in ids], pa.binary()),
}


def _one(t, k=1):
    return t.select(k=ibis.literal(k))


#: Each query, and its rows over a table of `n` rows.
QUERIES = {
    "count": (lambda t: t.aggregate(n=t.count()), lambda n: [(n,)]),
    "constant": (_one, lambda n: [(1,)] * n),
    "limit": (lambda t: t.limit(2).aggregate(n=ibis._.count()), lambda n: [(min(n, 2),)]),
    "filter": (
        lambda t: t.filter(ibis.literal(True)).aggregate(n=ibis._.count()),
        lambda n: [(n,)],
    ),
    "none kept": (
        lambda t: t.filter(ibis.literal(False)).aggregate(n=ibis._.count()),
        lambda n: [(0,)],
    ),
    "group": (
        lambda t: _one(t).group_by("k").aggregate(n=ibis._.count()),
        lambda n: [(1, n)] if n else [],
    ),
    "distinct": (lambda t: _one(t).distinct(), lambda n: [(1,)] if n else []),
    "union": (lambda t: _one(t).union(_one(t, 2)), lambda n: [(1,)] * n + [(2,)] * n),
    "cross": (
        lambda t: t.cross_join(t.view()).aggregate(n=ibis._.count()),
        lambda n: [(n * n,)],
    ),
    "cross three": (
        lambda t: (
            _one(t)
            .cross_join(t.view().select(b=ibis.literal(1)))
            .cross_join(t.view().select(c=ibis.literal(1)))
            .aggregate(n=ibis._.count())
        ),
        lambda n: [(n**3,)],
    ),
    "row number": (
        lambda t: t.select(k=ibis.row_number().over(ibis.window())),
        lambda n: [(i,) for i in range(n)],
    ),
}


def _rows(kind: str, ids: list[int]) -> pa.Table:
    return pa.table({"v": COLUMNS[kind](ids)})


def _got(node) -> list[tuple]:
    return sorted(tuple(r.values()) for r in arrow_of(node.to_arrow()).to_pylist())


@pytest.mark.parametrize("kind", COLUMNS)
@pytest.mark.parametrize("query", QUERIES)
def test_the_rows_are_kept(query: str, kind: str) -> None:
    f, want = QUERIES[query]
    for n in (3, 1, 0):
        node = sv.transform()(f)(StaticSource(_rows(kind, list(range(n))), name="t"))
        node.refresh(engine="polars")
        assert _got(node) == sorted(want(n)), n


class _Copied(StaticSource):
    """A source whose rows the pipeline keeps in the engine's store."""

    _vouches = None


@pytest.mark.parametrize("source", [StaticSource, _Copied])
@pytest.mark.parametrize("kind", COLUMNS)
@pytest.mark.parametrize("query", ["count", "constant", "limit", "union"])
def test_a_refresh_counts_the_change(query: str, kind: str, source) -> None:
    f, want = QUERIES[query]
    src = source(_rows(kind, [1, 2, 3]), name="t")
    node = sv.transform()(f)(src)
    node.refresh(engine="polars")
    for inserts, deletes, n in (([4, 5], [], 5), ([], [1], 4), ([6], [2, 3], 3)):
        src.apply(Changes(inserts=_rows(kind, inserts), deletes=_rows(kind, deletes)))
        node.refresh(engine="polars")
        assert _got(node) == sorted(want(n))


@pytest.mark.parametrize("kind", COLUMNS)
def test_a_delta_table_is_counted(tmp_path, kind: str) -> None:
    deltalake = pytest.importorskip("deltalake")
    path = str(tmp_path / "t")
    deltalake.write_deltalake(path, _rows(kind, [1, 2, 3]))
    f, _ = QUERIES["count"]
    node = sv.transform()(f)(DeltaSource(path, name="t")).write(DeltaSink(str(tmp_path / "o")))
    for n in (3, 5):
        node.refresh(engine="polars")
        assert _got(node) == [(n,)]
        assert deltalake.DeltaTable(str(tmp_path / "o")).to_pyarrow_table().to_pydict() == {
            "n": [n]
        }
        deltalake.write_deltalake(path, _rows(kind, [4, 5]), mode="append")


def test_a_sink_that_lost_its_rows_is_computed_again_once(tmp_path, monkeypatch) -> None:
    """`#6605` of `MEANING_CHANGES`: the plan is the same, and its result isn't."""
    deltalake = pytest.importorskip("deltalake")
    out = str(tmp_path / "o")
    f, _ = QUERIES["count"]

    def refreshed() -> tuple[int, str]:
        node = sv.transform()(f)(StaticSource(_rows("struct", [1, 2, 3]), name="t"))
        (done,) = node.write(DeltaSink(out, name="o")).refresh(engine="polars").nodes
        (row,) = deltalake.DeltaTable(out).to_pyarrow_table().to_pylist()
        return row["n"], str(done.started)

    with monkeypatch.context() as earlier:
        changes = incremental.MEANING_CHANGES
        earlier.setattr(incremental, "MEANING_CHANGES", changes[: changes.index("#6605")])
        earlier.setattr(engine, "rows_only", lambda src: pl.LazyFrame({engine._ROWS: []}))
        assert refreshed()[0] == 0
    n, started = refreshed()
    assert n == 3 and "sverify changed what" in started and "(#6605)" in started
    n, started = refreshed()
    assert n == 3 and started.startswith("resumed")


@pytest.mark.parametrize("crossed", [False, True], ids=["constant", "cross join"])
def test_a_sink_short_of_rows_is_computed_again_over_a_change_feed(
    tmp_path, monkeypatch, crossed: bool
) -> None:
    """A row per source row: the feed alone would add the new rows and leave the lost ones out."""
    deltalake = pytest.importorskip("deltalake")
    path, out = str(tmp_path / "t"), str(tmp_path / "o")
    feed = {"delta.enableChangeDataFeed": "true"}
    deltalake.write_deltalake(path, _rows("map", [1, 2]), configuration=feed)
    other = StaticSource(pa.table({"a": [7, 8]}), name="u")
    f = (lambda t, u: _one(t).cross_join(u)) if crossed else (lambda t, u: _one(t))

    def refreshed() -> tuple[int, str]:
        node = sv.transform()(f)(DeltaSource(path, name="t"), other)
        (done,) = node.write(DeltaSink(out, name="o")).refresh(engine="polars").nodes
        return deltalake.DeltaTable(out).to_pyarrow_table().num_rows, str(done.started)

    per_row = 2 if crossed else 1
    with monkeypatch.context() as earlier:
        changes = incremental.MEANING_CHANGES
        earlier.setattr(incremental, "MEANING_CHANGES", changes[: changes.index("#6605")])
        earlier.setattr(engine, "rows_only", lambda src: pl.LazyFrame({engine._ROWS: []}))
        assert refreshed()[0] == 0
    deltalake.write_deltalake(path, _rows("map", [3]), mode="append")
    n, started = refreshed()
    assert n == 3 * per_row and "(#6605)" in started
    deltalake.write_deltalake(path, _rows("map", [4]), mode="append")
    n, started = refreshed()
    assert n == 4 * per_row and started.startswith("resumed")


def test_a_scan_reads_no_column_for_its_rows(tmp_path) -> None:
    """The row counts are in the files' footers, and a column of the name is no other."""
    pl.DataFrame({"a": [1, 2, 3], "__SV_ROWS": [7, 7, 7], "__sv_rows": [9, 9, 9]}).write_parquet(
        tmp_path / "f.parquet"
    )
    lf = rows_only(pl.scan_parquet(tmp_path / "f.parquet"))
    assert lf.collect().to_dict(as_series=False) == {"__sv_rows": [0, 1, 2]}
    assert "PROJECT 0/3" in lf.explain(), lf.explain()
