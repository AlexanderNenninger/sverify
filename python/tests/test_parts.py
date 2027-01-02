"""The parts form of a view's state, over every engine that has it (N14):
a merge writes the change as a part, what reads the table adds the parts up,
and every answer equals the Arrow store's."""

import contextlib
import gc
import os
import sys

import duckdb
import pyarrow as pa
import pytest

import sverify as sv
from _arrow_store import ArrowStore
from sverify._parts import MAX_PARTS, Expanded, PartsState
from sverify._state import Merger
from sverify._weighted import WEIGHT


@pytest.fixture(
    params=[
        pytest.param("polars", marks=pytest.mark.backend("polars")),
        pytest.param("spark", marks=pytest.mark.backend("spark")),
    ]
)
def store(request):
    module = pytest.importorskip(f"sverify_{request.param}.store")
    return getattr(module, f"{request.param.capitalize()}Store")()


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


def _merger(store):
    return Merger(sv.connect(None), weighted([]).schema, store)


def test_a_part_is_removed_with_its_last_handle(store):
    z = store.kept(weighted([(1, "a", 1.5, 1)]))
    path = z.parts[0].path
    other = PartsState(z.parts, z.schema, z.backend, consolidated=True)
    assert os.path.isdir(path)
    del z
    gc.collect()
    assert os.path.isdir(path)  # `other` holds it
    del other
    gc.collect()
    assert not os.path.exists(path)


CHANGES = [
    [(1, "a", 1.5, 1), (1, "a", 1.5, 1), (2, "b", 0.0, 1)],  # a row repeated
    [(2, "b", -0.0, -1), (3, None, None, 2)],  # 2 cancels to weight zero
    [(1, "a", 1.5, 1), (4, "c", float("nan"), 1)],  # a row repeated across parts
]


def test_merges_add_parts_and_every_answer_is_the_added_up_table(store):
    """A merge writes the change as a part and runs no plan; what reads the
    table adds the parts up, and equals the Arrow store's."""
    arrow = ArrowStore()
    merge = _merger(store)
    state, expected = store.kept(weighted([])), weighted([])
    for change in CHANGES:
        state = merge(state, weighted(change), keep=True)
        expected = _merger(arrow)(expected, weighted(change))
    assert len(state.parts) == 3 and not state.consolidated
    expanded = store.expanded(state)  # the parts' weights are mixed: computed when read
    assert isinstance(expanded, Expanded)
    assert bag(rows_of(expanded)) == bag(arrow.expanded(expected))
    assert not state.consolidated and len(state.parts) == 3
    assert store.has_negative(state) == arrow.has_negative(expected)
    assert bag(rows_of(store.negated(state))) == bag(arrow.negated(expected))
    assert bag(state.to_arrow()) == bag(expected)


def test_positive_parts_expand_without_being_added_up(store):
    arrow = ArrowStore()
    merge = _merger(store)
    state = store.kept(weighted([]))
    for change in ([(1, "a", 1.5, 2)], [(1, "a", 1.5, 1), (2, "b", 2.0, 1)]):
        state = merge(state, weighted(change), keep=True)
    expanded = store.expanded(state)
    assert not state.consolidated and len(state.parts) == 2
    assert not store.has_negative(state)
    both = weighted([(1, "a", 1.5, 3), (2, "b", 2.0, 1)])
    assert bag(rows_of(expanded)) == bag(arrow.expanded(both))


def test_key_filters_run_on_the_parts_and_keep_their_state(store):
    arrow = ArrowStore()
    merge = _merger(store)
    state, expected = store.kept(weighted([])), weighted([])
    for change in CHANGES:
        state = merge(state, weighted(change), keep=True)
        expected = _merger(arrow)(expected, weighted(change))
    keys = pa.table({"k": pa.array([1, 2], pa.int64()), "x": pa.array([1.5, 0.0])})
    kept = store.with_keys(state, ["k", "x"], keys)
    assert not kept.consolidated  # as added up as the parts it came from
    assert bag(kept.to_arrow()) == bag(arrow.with_keys(expected, ["k", "x"], keys))
    rest = store.without_keys(state, ["k", "x"], keys)
    assert bag(rest.to_arrow()) == bag(arrow.without_keys(expected, ["k", "x"], keys))


def test_helper_columns_take_names_apart_from_the_users(store):
    """#4321 (I22, J21, I45, J42): a user's columns named `__copy` and `__k0`
    survive the copies of a weighted row and a filter by key."""
    rows = pa.table(
        {
            "__copy": pa.array([7, 8], pa.int64()),
            "__k0": pa.array([1, 2], pa.int64()),
            WEIGHT: pa.array([2, 1], pa.int64()),
        }
    )
    state = store.kept(rows)
    state = Merger(sv.connect(None), rows.schema, store)(state, rows.slice(0, 1), keep=True)
    # weights 4 and 1: the copies are computed, not the parts' own files
    assert sorted(r["__copy"] for r in rows_of(store.expanded(state)).to_pylist()) == [
        7,
        7,
        7,
        7,
        8,
    ]
    keys = pa.table({"k": pa.array([2], pa.int64())})
    kept = store.with_keys(state, ["__k0"], keys)
    assert kept.to_arrow().select(["__copy", "__k0"]).to_pylist() == [{"__copy": 8, "__k0": 2}]


@pytest.mark.parametrize("name", [WEIGHT, "__Weight"])
def test_a_users_column_is_never_taken_for_the_weight(store, name):
    """#5822: the engine's own rows are refused as Arrow rows are."""
    held = store.expanded(store.kept(pa.table({"k": [1], WEIGHT: pa.array([1], pa.int64())})))
    named = pa.schema([(name, pa.int64())])
    rows = PartsState(held.parts, named, held.backend)
    for given in (rows, named.empty_table()):
        with pytest.raises(ValueError, match=f"column named '{name}', which sverify reserves"):
            store.weighted(given)


def test_a_helper_column_is_told_apart_from_a_user_column_in_another_case(store):
    """#4321: a user's `__COPY` survives the helper `__copy`. On Spark this
    rests on the store's session resolving columns case-sensitively."""
    rows = pa.table({"__COPY": pa.array([7, 8], pa.int64()), WEIGHT: pa.array([3, 1], pa.int64())})
    state = store.kept(rows)
    expanded = rows_of(store.expanded(state))
    assert expanded.column_names == ["__COPY"]
    assert sorted(expanded["__COPY"].to_pylist()) == [7, 7, 7, 8]


@pytest.mark.parametrize("key", ["count", "__n"])
def test_a_key_named_like_the_count_column_counts_its_duplicates(store, key):
    """#4321 (T10): Spark's `groupBy(...).count()` named its count `count`, so
    a key column of that name was ambiguous; the count takes a name of its own."""
    rows = pa.table({key: pa.array([1, 1, 2], pa.int64()), WEIGHT: pa.array([1, 1, 1], pa.int64())})
    state = store.kept(rows)
    assert store.duplicate_keys(state, [key]) == 1
    assert store.duplicate_key_rows(state, [key], None, 5).column(key).to_pylist() == [1, 1]


@pytest.mark.parametrize("name", ["state[1]*?", "k=9", "K="])
def test_a_state_reads_its_rows_whatever_its_locations_name(store, tmp_path, monkeypatch, name):
    """#4321 (I23): the run directory's own `[`, `*` and `?` are not a
    pattern; its parts are measured, merged and read with their rows. Nor is its `k=9` a
    partition, whose value DuckDB would read in the column `k` of every row (#7123)."""
    import sverify._parts as parts
    from sverify_duckdb.database import lazy as duckdb

    def attached(native):
        with duckdb.connect() as db:
            native.attach(db, "held")
            return sorted(r[0] for r in db.execute("SELECT k FROM held").fetchall())

    run = tmp_path / name
    run.mkdir()
    monkeypatch.setattr(parts, "_DIR", str(run))
    state = store.kept(weighted([(1, "a", 1.5, 1), (2, "b", 2.0, 1)]))
    assert [p.rows for p in state.parts] == [2]
    assert attached(state) == [1, 2]
    state = _merger(store)(state, weighted([(3, "c", 3.0, 2)]), keep=True)
    assert sorted(r["k"] for r in rows_of(store.expanded(state)).to_pylist()) == [1, 2, 3, 3]
    state = _merger(store)(state, weighted([(2, "b", 2.0, -1)]), keep=True)
    assert attached(store.expanded(state)) == [1, 3, 3]


def _hide_parts(monkeypatch, listing, times=None):
    """The driver's listing of a part's directory gives what `listing` does,
    `times` times (always, by default)."""
    real, hits = os.scandir, []

    def scandir(path="."):
        part = isinstance(path, str) and os.path.basename(path).startswith("part-")
        if not part or (times is not None and len(hits) == times):
            return real(path)
        hits.append(path)
        return listing()

    monkeypatch.setattr(os, "scandir", scandir)
    return hits


def _lists_nothing():
    return contextlib.nullcontext(iter(()))


def _refuses():
    raise PermissionError("the directory can't be read")


@pytest.mark.parametrize("listing", [_lists_nothing, _refuses])
def test_a_part_the_driver_cannot_list_once_is_measured(store, monkeypatch, listing):
    """#5803: an empty or failed listing says nothing about a part's rows, so
    the engine measures it and the merge keeps it."""
    base = store.kept(weighted([(1, "a", 1.5, 1), (2, "b", 2.0, 1)]))
    hits = _hide_parts(monkeypatch, listing, times=1)
    state = _merger(store)(base, weighted([(3, "c", 3.0, 2)]), keep=True)
    assert len(hits) == 1
    assert [(p.rows, p.low, p.high) for p in state.parts] == [(2, 1, 1), (1, 2, 2)]
    assert sorted(r["k"] for r in rows_of(store.expanded(state)).to_pylist()) == [1, 2, 3, 3]


@pytest.mark.parametrize("listing", [_lists_nothing, _refuses])
def test_a_part_the_driver_never_lists_is_no_empty_part(store, monkeypatch, listing):
    """#5803: Spark's executors may reach a part the driver doesn't see, and
    measure it; Polars runs in the driver, so there the merge stops."""
    base = store.kept(weighted([(1, "a", 1.5, 1), (2, "b", 2.0, 1)]))
    hits = _hide_parts(monkeypatch, listing)
    change = weighted([(3, "c", 3.0, 2)])
    if type(store).__name__ == "PolarsStore":
        with pytest.raises(OSError):
            _merger(store)(base, change, keep=True)
    else:
        state = _merger(store)(base, change, keep=True)
        assert [p.rows for p in state.parts] == [2, 1]
        assert bag(rows_of(state)) == bag(
            weighted([(1, "a", 1.5, 1), (2, "b", 2.0, 1), (3, "c", 3.0, 2)])
        )
    assert hits


def test_a_cluster_measures_its_parts_itself(store, monkeypatch):
    """#5803: a driver may see some of a part's files, so where the session
    shares no filesystem with it, the engine alone counts the rows. No
    cluster runs here: the session only says that it is one."""
    from sverify import _parts

    def unread(*_):
        raise AssertionError("the driver read a part's files")

    backend = type(store.default_backend())
    monkeypatch.setattr(backend, "kept_off_driver", lambda _: "a cluster")
    monkeypatch.setattr(_parts, "footers", unread)
    part = store.kept(weighted([(1, "a", 1.5, 1), (2, "b", 2.0, 3)])).parts[0]
    assert (part.rows, part.low, part.high) == (2, 1, 3)


@pytest.mark.parametrize(
    "engine",
    [pytest.param(e, marks=pytest.mark.backend(e)) for e in ("polars", "spark")],
)
@pytest.mark.parametrize("moves", ["before the first refresh", "after the first refresh"])
def test_a_job_that_changes_its_directory_keeps_its_rows(
    engine, moves, monkeypatch, tmp_path, fresh
):
    """#5832, #5803: Spark kept the directory it started in for a relative
    state location and Python looked below the new one, so a proved node
    stored no rows, or lost each later one."""
    pytest.importorskip("deltalake")
    from deltalake import DeltaTable

    from sverify.io import Changes, DeltaSink, StaticSource

    schema = pa.schema([("k", pa.int64()), ("v", pa.int64())])

    def table(*rows):
        return pa.Table.from_pylist([dict(zip(("k", "v"), r, strict=True)) for r in rows], schema)

    def stored():
        return sorted(tuple(r.values()) for r in DeltaTable(sink).to_pyarrow_table().to_pylist())

    @sv.transform()
    def joined(a, b):
        return a.join(b, "k").select("k", "v", w=b.v)

    if engine == "spark":  # Spark starts in the directory the tests run in
        from sverify_spark.engine import session

        session()
    for name in ("one", "two"):
        (tmp_path / name).mkdir()
    monkeypatch.setenv("SVERIFY_STATE_LOCATION", "state")
    monkeypatch.chdir(tmp_path / "one")
    a = StaticSource(table((1, 1), (2, 2)), name="a")
    b = StaticSource(table((1, 5), (2, 6), (3, 7)), name="b")
    sink = str(tmp_path / "sink")
    node = joined(a, b).write(DeltaSink(sink))
    if moves == "before the first refresh":
        monkeypatch.chdir(tmp_path / "two")
    node.refresh(engine=engine)
    assert stored() == [(1, 1, 5), (2, 2, 6)]
    if moves == "after the first refresh":
        monkeypatch.chdir(tmp_path / "two")
    a.apply(Changes(inserts=table((3, 3))))
    node.refresh(engine=engine)
    assert stored() == [(1, 1, 5), (2, 2, 6), (3, 3, 7)]


@pytest.mark.skipif(sys.platform == "win32", reason="no flock: nothing is locked")
def test_a_relative_state_location_is_the_directory_it_named_before(monkeypatch, tmp_path, fresh):
    """#5832: the location is absolute, and a run directory that a crashed
    process of an earlier release left there is still found and removed."""
    import socket

    host = socket.gethostname().replace("-", "_")
    left = tmp_path / "state" / f"run-{host}-1-old"
    left.mkdir(parents=True)
    (left / ".lock").touch()
    monkeypatch.setenv("SVERIFY_STATE_LOCATION", "state")
    monkeypatch.chdir(tmp_path)
    assert os.path.dirname(fresh.state_dir()) == os.path.realpath(tmp_path / "state")
    assert not left.exists()


def test_a_part_whose_files_are_gone_raises(store, monkeypatch):
    """#5803: a write leaves a file, so a directory with none is an error."""
    backend = store.default_backend()
    real = type(backend).write

    def losing(self, frame, schema, path, *, merged=False):
        real(self, frame, schema, path, merged=merged)
        for name in os.listdir(path):
            os.remove(os.path.join(path, name))

    monkeypatch.setattr(type(backend), "write", losing)
    with pytest.raises(Exception, match=r"(?i)no Parquet file|infer schema"):
        store.kept(weighted([(1, "a", 1.5, 1)]))


def _cut(file):
    open(file, "w", encoding="utf-8").close()
    os.remove(os.path.join(os.path.dirname(file), f".{os.path.basename(file)}.crc"))


def _hidden(file):
    os.chmod(file, 0)
    if os.access(file, os.R_OK):
        pytest.skip("this user reads every file")


@pytest.mark.backend("spark")
@pytest.mark.parametrize("off_driver", [None, "a cluster"], ids=["local", "a cluster"])
@pytest.mark.parametrize("damage", [_cut, os.remove, _hidden], ids=["cut", "gone", "unreadable"])
def test_a_part_with_a_damaged_file_raises(damage, off_driver, monkeypatch):
    """#5855: Spark leaves such a file out and counts the rows of the others, so the count
    is compared with the rows it wrote. It leaves an unreadable one out where the user has
    set `ignoreMissingFiles`."""
    from sverify._parts import part_files, write_part

    module = pytest.importorskip("sverify_spark.store")
    from sverify_spark.engine import setting

    backend = module.SparkStore().default_backend()
    monkeypatch.setattr(type(backend), "kept_off_driver", lambda _: off_driver)
    table = weighted([(i, "a", 1.5, 1) for i in range(1000)])
    frame = backend.frame(table).repartition(2)
    assert write_part(backend, frame, table.schema).rows == 1000
    real, left = type(backend).write, []

    def damaged(self, frame, schema, path, *, merged=False):
        written = real(self, frame, schema, path, merged=merged)
        files = part_files(path)
        assert len(files) == 2
        damage(files[1])  # Spark reads the columns from the first
        left.append(path)
        return written

    monkeypatch.setattr(type(backend), "write", damaged)
    with (
        setting(backend.spark, "spark.sql.files.ignoreMissingFiles", "true"),
        pytest.raises(OSError, match=r"has 5\d\d rows where the engine wrote 1000"),
    ):
        write_part(backend, frame, table.schema)
    assert not os.path.exists(left[0])


@pytest.mark.backend("spark")
def test_a_listing_that_misses_a_file_is_measured(monkeypatch):
    """#5855: the driver may list some of a part's files only, so where its count isn't
    what the engine wrote, the engine counts again."""
    from sverify import _parts

    store = pytest.importorskip("sverify_spark.store").SparkStore()
    monkeypatch.setattr(_parts, "footers", lambda *_: (1, 1, 1))
    part = store.kept(weighted([(1, "a", 1.5, 1), (2, "b", 2.0, 3)])).parts[0]
    assert (part.rows, part.low, part.high) == (2, 1, 3)


@pytest.mark.backend("spark")
def test_a_count_that_never_comes_raises(monkeypatch):
    """Spark's listener bus drops events when it is full: the refresh stops, and doesn't
    wait without end."""
    module = pytest.importorskip("sverify_spark.store")
    from pyspark.sql import Observation
    from pyspark.sql import functions as F

    count = Observation()
    spark = module.SparkStore().default_backend().spark
    spark.range(3).observe(count, F.count(F.lit(1)).alias("rows"))  # and no action
    monkeypatch.setattr(module, "_COUNT_WAIT", 0.05)
    with pytest.raises(OSError, match="did not say within"):
        module._rows_written(count)


def test_an_empty_part_has_a_file_and_no_rows(store):
    """The files say that a part is empty, never their absence (#5803)."""
    from sverify._parts import part_files, write_part

    backend = store.default_backend()
    schema = weighted([]).schema
    part = write_part(backend, backend.frame(schema.empty_table()), schema)
    assert part_files(part.path)
    assert (part.rows, part.low, part.high) == (0, None, None)
    base = store.kept(weighted([(1, "a", 1.5, 1)]))
    empty = PartsState((part,), schema, backend, consolidated=True)
    assert [p.rows for p in _merger(store)(base, empty, keep=True).parts] == [1]


def test_a_sinks_files_are_never_an_empty_listing(store, monkeypatch, tmp_path):
    """#5803: a sink commits the files it is given, so none is an error; a
    result with no rows is a file too."""
    backend = store.default_backend()
    schema = pa.schema([("k", pa.int64())])
    frame = backend.frame(schema.empty_table())
    assert len(backend.write_files(frame, schema, str(tmp_path / "out"))) == 1
    if type(store).__name__ == "SparkStore":  # Polars names its file itself
        _hide_parts(monkeypatch, _lists_nothing)
        with pytest.raises(FileNotFoundError, match="no Parquet file"):
            backend.write_files(frame, schema, str(tmp_path / "part-hidden"))


def test_parts_are_added_up_when_the_change_matches_the_base_or_there_are_many(store):
    merge = _merger(store)
    base = store.kept(weighted([(i, "a", 1.5, 1) for i in range(4)]))
    small = merge(base, weighted([(9, "a", 1.5, 1)]), keep=True)
    assert len(small.parts) == 2 and not small.consolidated
    big = merge(small, weighted([(i, "b", 1.5, 1) for i in range(3)]), keep=True)
    assert big.consolidated and len(big.parts) == 1  # 4 pending rows against 4 in the base
    state = store.kept(weighted([(0, "a", 1.5, 1)] * 1000))
    for i in range(MAX_PARTS - 1):
        state = merge(state, weighted([(i, "c", 1.5, 1)]), keep=True)
    assert not state.consolidated and len(state.parts) == MAX_PARTS
    state = merge(state, weighted([(99, "c", 1.5, 1)]), keep=True)
    assert state.consolidated


def test_a_write_that_fails_leaves_no_part_behind(store, monkeypatch, tmp_path):
    from sverify import _parts
    from sverify._parts import state_dir

    # A private state directory: the shared one belongs to the whole worker, and
    # other tests' parts come and go in it.
    monkeypatch.setattr(_parts, "_DIR", str(tmp_path))
    backend = store.default_backend()
    kept = store.kept(weighted([(1, "a", 1.5, 1)]))
    before = set(os.listdir(state_dir()))
    real = type(backend).write

    def failing(self, frame, schema, path, *, merged=False):
        real(self, frame, schema, path, merged=merged)  # the directory is there, then it fails
        raise RuntimeError("the disk is full")

    monkeypatch.setattr(type(backend), "write", failing)
    merge = _merger(store)
    with pytest.raises(RuntimeError, match="disk is full"):
        merge(kept, weighted([(2, "b", 2.0, 1)]), keep=True)
    gc.collect()
    assert set(os.listdir(state_dir())) == before


def test_row_matches_run_on_the_parts_without_the_drivers_duckdb(store, monkeypatch):
    """#3747: matching, weights, missing copies, duplicate keys and counts
    over a state's parts run on the engine's frames: the parts are never
    attached to the driver's DuckDB, and every answer is the Arrow store's."""
    arrow = ArrowStore()
    merge = _merger(store)
    state, expected = store.kept(weighted([])), weighted([])
    for change in CHANGES:
        state = merge(state, weighted(change), keep=True)
        expected = _merger(arrow)(expected, weighted(change))

    def refuse(*_a, **_k):
        raise AssertionError("a state's parts were attached to the driver's DuckDB")

    monkeypatch.setattr(PartsState, "attach", refuse)
    probe = weighted([(1, "a", 1.5, 1), (3, None, None, 1), (7, "z", 0.0, 1)])
    assert bag(store.matching(state, probe)) == bag(arrow.matching(expected, probe))
    assert store.weights_in(state, probe) == arrow.weights_in(expected, probe)
    plain = store.expanded(state)
    rows = arrow.expanded(expected)
    gone = weighted([(1, "a", 1.5, -4), (4, "c", float("nan"), -1), (8, "q", 1.0, -1)])
    assert bag(store.missing(plain, gone)) == bag(arrow.missing(rows, gone))
    assert store.row_count(plain) == arrow.row_count(rows)
    assert store.duplicate_keys(plain, ["k"]) == arrow.duplicate_keys(rows, ["k"])
    among = pa.table({"k": pa.array([1, 4], pa.int64())})
    assert store.duplicate_keys(plain, ["k"], among) == arrow.duplicate_keys(rows, ["k"], among)
    assert bag(store.duplicate_key_rows(plain, ["k"], None, 10)) == bag(
        arrow.duplicate_key_rows(rows, ["k"], None, 10)
    )
    assert bag(store.duplicate_key_rows(plain, ["k"], among, 10)) == bag(
        arrow.duplicate_key_rows(rows, ["k"], among, 10)
    )


def test_a_table_merged_alone_is_added_up_at_once(store):
    """#3757: a fresh table merged with nothing (a sealed input, ruling 324 J1)
    is one part with each row once, not marked added up before it is."""
    z = _merger(store)(weighted([(1, "a", 1.5, 1)] * 3), keep=True)
    assert z.consolidated and len(z.parts) == 1 and z.parts[0].rows == 1
    assert bag(rows_of(z)) == [(1, "a", 1.5, 3)]


def test_footers_find_the_weight_after_a_nested_column(tmp_path):
    """#3754: row groups hold leaves, so a struct before the weight shifts
    its position; the weight's statistics are found by its path."""
    import pyarrow.parquet as pq

    from sverify._parts import footers

    f = str(tmp_path / "p.parquet")
    pq.write_table(pa.table({"p": [{"a": 0, "b": 1}], WEIGHT: pa.array([3], pa.int64())}), f)
    assert footers([f], True) == (1, 3, 3)


@pytest.fixture
def fresh(monkeypatch, tmp_path):
    """`_parts`, as in a process that has no run directory yet."""
    from sverify import _parts

    monkeypatch.setenv("SVERIFY_STATE_LOCATION", str(tmp_path))
    monkeypatch.setattr(_parts, "_DIR", None)
    monkeypatch.setattr(_parts, "_HELD", None)
    return _parts


@pytest.mark.skipif(sys.platform == "win32", reason="no flock: nothing is locked")
def test_a_run_directory_whose_lock_failed_is_never_swept(monkeypatch, tmp_path, fresh):
    """Another process, whose locks work, would take it for a crashed one's (#5826)."""
    import errno
    import fcntl

    def fails(*_):
        raise OSError(errno.ENOLCK, "No locks available")

    with monkeypatch.context() as m:
        m.setattr(fcntl, "flock", fails)
        mine = fresh.state_dir()
    fresh._sweep(str(tmp_path), "run-")
    assert os.path.isdir(mine)
    monkeypatch.setattr(fresh, "_DIR", None)
    locked = fresh.state_dir()  # sweeps too, and finds its lock free
    assert os.path.isdir(mine) and os.path.basename(locked).startswith("run-")


@pytest.mark.skipif(sys.platform == "win32", reason="no flock: nothing is swept")
def test_a_crashed_process_run_directory_is_swept(tmp_path, fresh):
    """#3748: each process holds a lock in its run directory while it runs,
    and the next process removes a run directory whose lock no process
    holds: a crashed one's, never a live one's, whatever its process id."""
    import subprocess

    # A child that makes its run directory, prints it, then waits (live) or
    # exits at once without its exit handlers (a crash).
    child = (
        "import os, sys; from sverify import _parts; print(_parts.state_dir(), flush=True); "
        "sys.stdin.readline() if sys.argv[1] == 'live' else os._exit(0)"
    )
    env = {**os.environ, "SVERIFY_STATE_LOCATION": str(tmp_path)}

    def start(mode):
        proc = subprocess.Popen(
            [sys.executable, "-c", child, mode],
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        assert proc.stdout is not None
        return proc, proc.stdout.readline().strip()

    live, held = start("live")
    crashed, left = start("crash")
    crashed.wait()
    unlocked = tmp_path / "run-without-a-lock"
    unlocked.mkdir()
    elsewhere = tmp_path / "run-another_host-1-abc"  # another host's: never swept here
    elsewhere.mkdir()
    (elsewhere / ".lock").touch()
    try:
        assert os.path.isdir(left) and os.path.isdir(held)
        mine = fresh.state_dir()
        assert not os.path.exists(left)
        assert os.path.isdir(held) and unlocked.is_dir() and elsewhere.is_dir()
        assert os.path.dirname(mine) == str(tmp_path)
        assert os.path.basename(mine).startswith("run-")
        assert os.path.dirname(fresh.new_part_path()) == mine
    finally:
        live.communicate("\n")


@pytest.mark.skipif(not hasattr(os, "fork"), reason="no fork")
def test_a_forked_childs_exit_leaves_the_parents_state(tmp_path):
    """#4502 Z11: a forked child that exits runs the exit handlers and
    finalizers it inherited, which leave the parent's run directory and parts;
    the child's own state goes to a directory of its own."""
    import subprocess

    code = """
import os, sys
import pyarrow as pa, pyarrow.parquet as pq
from sverify import _parts

class Backend:
    def kept_off_driver(self):
        return None
    def remove(self, path):
        import shutil
        shutil.rmtree(path)

path = _parts.new_part_path()
os.mkdir(path)
pq.write_table(pa.table({"a": [1]}), os.path.join(path, "0.parquet"))
part = _parts.Part(path, pa.schema([("a", pa.int64())]), Backend())
pid = os.fork()
if pid == 0:
    assert _parts.state_dir() != os.path.dirname(path)
    sys.exit(0)
assert os.waitpid(pid, 0)[1] == 0
assert os.path.isfile(os.path.join(path, "0.parquet"))
"""
    env = {**os.environ, "SVERIFY_STATE_LOCATION": str(tmp_path)}
    done = subprocess.run(
        [sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60
    )
    assert done.returncode == 0, done.stderr
    assert not list(tmp_path.glob("*/part-*"))  # the parent's own exit removes it


@pytest.mark.skipif(sys.platform == "win32", reason="no flock: nothing is locked")
def test_threads_share_one_locked_run_directory(monkeypatch, fresh):
    """#4502 Z12: threads that initialise the run directory at once get one,
    and it stays locked: a second would replace the lock held on the first,
    which another process's sweep would then remove."""
    import threading
    import time

    real = fresh._run_dir

    def slow(parent, prefix):
        time.sleep(0.2)
        return real(parent, prefix)

    monkeypatch.setattr(fresh, "_run_dir", slow)
    got = []
    threads = [threading.Thread(target=lambda: got.append(fresh.state_dir())) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(got) == 2 and got[0] == got[1]
    assert fresh._locked(got[0]) is None


def test_a_delete_finds_its_rows_as_the_merge_plan_does(store):
    """#4125, ruling 453: a delete from a state of parts filters the state for
    the deleted rows and their complement, by the engine's own equality. That
    equality is the merge plan's, the one definition of row equality: a NULL
    equals a NULL, `-0.0` is `0.0`, NaN is one value, and a row held twice
    loses one copy. A delete that finds no row is refused."""
    from sverify.incremental import _delete

    nan = float("nan")
    arrow = ArrowStore()
    merge = _merger(store)
    held = [
        (1, None, 1.5, 1),
        (2, "b", -0.0, 1),
        (3, "c", 0.0, 1),
        (4, "d", nan, 1),
        (5, "e", 2.0, 2),
        (6, "f", None, 1),
    ]
    other = [(i, "o", 1.0, 1) for i in range(10, 20)]  # a base larger than the change
    state = merge(store.kept(weighted(held[:3] + other)), weighted(held[3:]), keep=True)
    assert len(state.parts) == 2  # the delete reads parts, not one added-up table
    expected = _merger(arrow)(weighted([]), weighted(held + other))
    gone = weighted(
        [
            (1, None, 1.5, -1),  # NULL equals NULL
            (2, "b", 0.0, -1),  # held as -0.0
            (3, "c", -0.0, -1),  # held as 0.0
            (4, "d", nan, -1),
            (5, "e", 2.0, -1),  # one of two copies
            (6, "f", None, -1),
        ]
    )
    new = _delete(store, state, merge, gone, "cannot delete")
    assert bag(rows_of(store.expanded(new))) == bag(arrow.expanded(_merger(arrow)(expected, gone)))
    assert bag(rows_of(store.expanded(new))) == bag(
        arrow.expanded(weighted([(5, "e", 2.0, 1), *other]))
    )
    with pytest.raises(ValueError, match="cannot delete: no such row"):
        _delete(store, state, merge, weighted([(5, "e", 2.0, -3)]), "cannot delete")
    with pytest.raises(ValueError, match="cannot delete: no such row"):
        _delete(store, state, merge, weighted([(7, "g", 0.0, -1)]), "cannot delete")


NAN = float("nan")
#: Rows whose equality is the merge plan's: a NULL, both zeros, NaN. Each is
#: deleted in the other representation (-0.0 for 0.0), as a change may hold it.
AWKWARD = [
    ((1, None, 1.5), (1, None, 1.5)),
    ((2, "b", -0.0), (2, "b", 0.0)),
    ((3, "c", 0.0), (3, "c", -0.0)),
    ((4, "d", NAN), (4, "d", NAN)),
    ((6, "f", None), (6, "f", None)),
]

#: Sequences of changes to a row held three times, as weights of the row
#: (ruling 459, T1): a delete then an insert of an equal row, two deletes of
#: one row, an insert then a delete, a delete of every copy.
SEQUENCES = {
    "delete then insert": [-1, 1],
    "two deletes": [-1, -1],
    "insert then delete": [1, -1],
    "every copy": [-3],
    "every copy, then back": [-1, -2, 2, -1],
}


def _change(store, merge, state, change):
    """`change` added to a source's state as a refresh adds it
    (`Pipeline._prepare`): a delete by `_delete`, else a merge."""
    from sverify.incremental import _delete, _deletes, _refuse_missing

    if _deletes(change):
        return _delete(store, state, merge, change, "cannot delete")
    new = merge(state, store.kept(change), keep=True)
    _refuse_missing(store, new, "cannot delete")
    return new


@pytest.mark.parametrize("sequence", SEQUENCES.values(), ids=SEQUENCES.keys())
def test_a_delete_stays_a_part_and_the_table_is_the_sum(store, sequence):
    """Ruling 459: a delete is a part of its own, checked against the parts
    before it, and nothing is added up. The table read from the parts is the
    sum's: the rows equal to a deleted one added up by the merge plan, the
    rest copied as they lie, by the plan's equality."""
    arrow = ArrowStore()
    merge, merge_arrow = _merger(store), _merger(arrow)
    other = [(i, "o", 1.0, 1) for i in range(10, 60)]  # a base larger than the changes
    base = [(*held, 3) for held, _ in AWKWARD]
    state = store.kept(weighted(base + other))
    expected = merge_arrow(weighted([]), weighted(base + other))
    for w in sequence:
        change = weighted([(*as_deleted, w) for _, as_deleted in AWKWARD])
        state = _change(store, merge, state, change)
        expected = merge_arrow(expected, change)
        assert not state.consolidated  # nothing added up
        assert not store.has_negative(state)
        assert not state.consolidated  # the marks answered
        assert bag(rows_of(store.expanded(state))) == bag(arrow.expanded(expected))
    assert len(state.parts) == 1 + len(sequence)
    db = duckdb.connect()  # DuckDB reads the table where it is written once
    drop = store.expanded(state).attach(db, "t")
    assert bag(db.sql("SELECT * FROM t").to_arrow_table()) == bag(arrow.expanded(expected))
    drop()
    with pytest.raises(ValueError, match="cannot delete: no such row"):
        _change(store, merge, state, weighted([(*AWKWARD[1][1], -4)]))


def test_rows_read_from_removed_parts_are_not_attached(store):
    """#4321: DuckDB attaches a state's rows only where it can read them; the
    rows of parts with a negative weight, computed from the parts, can be
    read only where the parts can."""
    import shutil

    from sverify._parts import Expanded

    state = store.kept(weighted([(1, "a", 1.0, 1)]))
    rows = Expanded(state, state.schema)
    assert rows.readable()
    shutil.rmtree(state.parts[0].path)
    assert not rows.readable()


def test_a_negative_part_without_its_mark_is_added_up(store):
    """Ruling 459, T3: the mark answers `has_negative` only. A negative part
    the store did not check is added up to answer, and the table read from
    a part wrongly marked raises, as one added up does."""
    merge = _merger(store)
    other = [(i, "o", 1.0, 1) for i in range(10, 20)]
    state = merge(store.kept(weighted(other)), weighted([(10, "o", 1.0, -1)]), keep=True)
    assert len(state.parts) == 2 and not state.parts[1].checked
    assert not store.has_negative(state)
    assert state.consolidated  # added up to answer
    wrong = merge(store.kept(weighted(other)), store.kept(weighted([(7, "g", 0.0, -1)])), keep=True)
    wrong.parts[1].checked = True
    assert not store.has_negative(wrong) and not wrong.consolidated
    with pytest.raises(ValueError, match="negative number of copies"):
        rows_of(store.expanded(wrong))
    db = duckdb.connect()  # DuckDB's view of the table raises when read, not when made
    store.expanded(wrong).attach(db, "t")
    with pytest.raises(duckdb.Error, match="negative number of copies"):
        db.sql("SELECT * FROM t").fetchall()


def test_a_delete_finds_nested_doubles_as_the_merge_plan_does(store):
    """Ruling 459, T2: a row holding doubles inside a list and a struct is
    deleted in the other sign of zero and of NaN, and the table, read from the
    parts and in DuckDB's view of them, is the sum's (fact
    `duckdb-nan-equality`)."""
    nan = float("nan")
    # Spark's store holds no struct column: there, the list alone.
    structs = type(store).__name__ != "SparkStore"
    fields = [("k", pa.int64()), ("l", pa.list_(pa.float64()))]
    fields += [("s", pa.struct([("f", pa.float64())]))] if structs else []
    schema = pa.schema([*fields, (WEIGHT, pa.int64())])

    def table(rows):
        columns = {"k": [r[0] for r in rows], "l": [r[1] for r in rows]}
        if structs:
            columns["s"] = [{"f": r[2]} for r in rows]
        return pa.table({**columns, WEIGHT: [r[3] for r in rows]}, schema=schema)

    arrow = ArrowStore()
    merge = Merger(sv.connect(None), schema, store)
    merge_arrow = Merger(sv.connect(None), schema, arrow)
    held = [(1, [1.0, -0.0], 0.0, 2), (2, [nan], -0.0, 1), (3, [0.0], nan, 1)]
    other = [(i, [float(i)], 1.0, 1) for i in range(10, 30)]
    state = store.kept(table(held + other))
    expected = merge_arrow(table([]), table(held + other))
    change = table([(1, [1.0, 0.0], -0.0, -1), (2, [-nan], 0.0, -1), (3, [-0.0], -nan, -1)])
    state = _change(store, merge, state, change)
    expected = merge_arrow(expected, change)
    assert len(state.parts) == 2 and not store.has_negative(state)
    out = store.expanded(state)
    assert bag(rows_of(out)) == bag(arrow.expanded(expected))
    db = duckdb.connect()
    out.attach(db, "t")
    assert bag(db.sql("SELECT * FROM t").to_arrow_table()) == bag(arrow.expanded(expected))
