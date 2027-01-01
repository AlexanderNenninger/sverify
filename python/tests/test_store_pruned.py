"""#1329, reduction 2: a sealed source keeps only the columns its views and
conditions read (`substrait-check --reads`, `Rel.zeval_prune`); the others are
NULL in the store, and the view is the one over the whole rows."""

import json
from types import SimpleNamespace
from typing import Any

import ibis
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from ibis import _

import sverify as sv
from _engines import PROFILED
from sverify import incremental
from sverify._state import arrow_of
from sverify._weighted import WEIGHT
from sverify.errors import PreconditionError
from sverify.incremental import Snapshot, SourceBatch
from sverify.io import Batch, Changes, Source, StaticSource, from_files, from_frame

ORDERS = pa.table(
    {
        "id": pa.array([1, 2, 3, 4], pa.int64()),
        "customer": pa.array([10, 10, 20, 30], pa.int64()),
        "amount": pa.array([5, 6, 7, 8], pa.int64()),
        "note": pa.array(["a", "b", "c", "d"]),
    }
)
CUSTOMERS = pa.table(
    {
        "customer": pa.array([10, 20, 30], pa.int64()),
        "city": pa.array(["x", "y", "z"]),
        "phone": pa.array(["1", "2", "3"]),
        "email": pa.array(["a@x", "b@y", "c@z"]),
    }
)


@sv.transform(requires={"customers": [sv.unique("customer")]})
def orders_by_city(orders, customers):
    return orders.join(customers, "customer").select("id", "city", "amount")


def _rows(t: pa.Table) -> list[tuple]:
    return sorted(tuple(r.values()) for r in t.select(["id", "city", "amount"]).to_pylist())


class _Copied(StaticSource):
    """A source the pipeline keeps a store copy of (ruling 333, S4): no
    `_vouches`, as a `VersionedSource` that is not an `sverify.io.Source`."""

    _vouches = None


def _on(engine: str) -> Any:
    """What `refresh` takes for the engine."""
    pytest.importorskip(f"sverify_{engine}")
    if engine != "spark":
        return engine
    from spark_session import session

    return session()  # skips without pyspark or a JVM


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_a_join_keeps_only_the_columns_it_reads(engine):
    """A source the pipeline copies keeps a pruned, consolidated copy (ruling
    327, P4); the view is the one over the whole rows."""
    if engine != "duckdb":
        pytest.importorskip(f"sverify_{engine}")
    orders = _Copied(ORDERS, name="orders")
    customers = _Copied(CUSTOMERS, name="customers")
    node = orders_by_city(orders, customers)
    node.refresh(engine=engine)
    assert node._stage is not None
    pipe = node._stage.pipe
    assert pipe.kept["orders"] == {"id", "customer", "amount"}
    assert pipe.kept["customers"] == {"customer", "city"}
    stored = arrow_of(pipe.inputs["orders"][0])
    # DuckDB's store drops the column; Parquet parts hold it NULL (`Store.prune`).
    assert "note" not in stored.schema.names or stored.column("note").null_count == len(stored)
    assert pipe.con.schema("orders").names == ORDERS.schema.names
    new = pa.table(
        {
            "id": pa.array([5], pa.int64()),
            "customer": pa.array([20], pa.int64()),
            "amount": pa.array([9], pa.int64()),
            "note": pa.array(["e"]),
        }
    )
    orders.replace(pa.concat_tables([ORDERS.slice(1), new]), 1)
    node.refresh(engine=engine)
    want = {(2, "x", 6), (3, "y", 7), (4, "z", 8), (5, "y", 9)}
    assert set(_rows(arrow_of(node._stage.view.state))) == want


@sv.transform(requires={"customers": [sv.unique("customer"), _.phone.notnull()]})
def orders_by_city_with_phones(orders, customers):
    return orders.join(customers, "customer").select("id", "city", "amount")


def test_a_condition_keeps_the_column_it_reads():
    """A `requires` on a column no view reads keeps that column (`_kept_columns`),
    so a batch that breaks it is caught after the first refresh."""
    orders = _Copied(ORDERS, name="orders")
    customers = _Copied(CUSTOMERS, name="customers")
    node = orders_by_city_with_phones(orders, customers)
    node.refresh()
    assert node._stage is not None
    assert node._stage.pipe.kept["customers"] == {"customer", "city", "phone"}
    bad = pa.table(
        {
            "customer": pa.array([40], pa.int64()),
            "city": pa.array(["w"]),
            "phone": pa.array([None], pa.string()),
            "email": pa.array(["d@w"]),
        }
    )
    customers.apply(Changes(inserts=bad))
    with pytest.raises(PreconditionError, match="phone"):
        node.refresh()


#: Steps for which the checker names no columns.
WHOLE = {
    "left": "SELECT w.k, v.k AS n FROM w LEFT JOIN w v ON w.k = v.g",
    "window": "SELECT k, row_number() OVER (PARTITION BY g ORDER BY k) AS n FROM w",
    "in": "SELECT k FROM w WHERE k IN (SELECT g FROM w)",
}


def _with_a_struct(ks: list[int], x: int = 1) -> pa.Table:
    struct = pa.array([{"x": x} if k % 2 else None for k in ks], pa.struct([("x", pa.int64())]))
    gs = pa.array([k % 3 for k in ks], pa.int64())
    return pa.table({"k": pa.array(ks, pa.int64()), "g": gs, "c": struct})


class _Told(_Copied):
    """Its next change deletes `told`, whatever its table lost."""

    told: pa.Table | None = None

    def changes(self, since, until=None):
        batch = super().changes(since, until)
        if self.told is None:
            return batch
        return SourceBatch.from_changes(batch.start, batch.end, deletes=self.told, assumes="told")


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("step", WHOLE)
def test_a_step_that_reads_whole_rows_keeps_what_its_plan_names(step, engine):
    """The plan leaves out a struct that the query doesn't mention, and so does the store, on
    every engine (#6568, ruling 656). A delete finds its row by the columns kept."""
    on = _on(engine)

    def rows(node):
        return sorted(map(str, arrow_of(node._stage.view.state).to_pylist()))

    def job(source):
        node = source.pipe(sv.sql(WHOLE[step], name="w"))
        node.refresh(engine=on)
        return node

    src = _Told(_with_a_struct([1, 2, 3, 4, 5]), name="w")
    node = job(src)
    assert node._stage.pipe.kept["w"] == {"k", "g"}
    for change in (
        Changes(inserts=_with_a_struct([6, 7])),
        Changes(deletes=_with_a_struct([2, 3])),
    ):
        src.apply(change)
        node.refresh(engine=on, audit=True)
        assert rows(node) == rows(job(_Copied(src.table, name="w")))
    src.apply(Changes(deletes=_with_a_struct([7])))
    src.told = _with_a_struct([9])
    with pytest.raises(ValueError, match="no such row"):
        node.refresh(engine=on)
    src.told = _with_a_struct([7], x=2)  # wrong only where no view reads
    node.refresh(engine=on)
    assert rows(node) == rows(job(_Copied(src.table, name="w")))


#: A view for each way that a batch reaches one (`IncrementalView`), over a table of
#: `(k, g, v, note)`, and the columns that the checker names for it (#6584).
WAYS: dict[str, tuple[Any, set[str]]] = {
    "state": (
        lambda w: w.group_by("g").aggregate(n=w.count(), s=w.v.sum(where=w.k > 1)),
        {"k", "g", "v"},
    ),
    "min and max": (
        lambda w: w.group_by("g").aggregate(low=w.v.min(), high=w.v.max()),
        {"g", "v"},
    ),
    "touched groups": (lambda w: w.group_by("g").aggregate(n=w.v.nunique()), {"g", "v"}),
    "distinct": (lambda w: w.select("g").distinct(), {"g"}),
    "recomputed total": (lambda w: w.aggregate(n=w.count(), s=w.v.sum()), {"v"}),
    "semi": (
        lambda w: w.filter(w.k > 1).semi_join(w.view(), [("k", "g")]).select("v"),
        {"k", "g", "v"},
    ),
    "anti": (lambda w: w.anti_join(w.view(), [("k", "g")]).select("v"), {"k", "g", "v"}),
    "recomputed": (sv.sql("SELECT g, sum(v) AS s FROM w GROUP BY g", name="w"), {"g", "v"}),
    "recomputed distinct": (sv.sql("SELECT DISTINCT g FROM w", name="w"), {"g"}),
}


def _noted(*rows: tuple[int, int, int, str]) -> pa.Table:
    schema = pa.schema([*((c, pa.int64()) for c in "kgv"), ("note", pa.string())])
    return pa.Table.from_pylist([dict(zip(schema.names, r, strict=True)) for r in rows], schema)


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("way", WAYS)
def test_a_view_reads_one_masked_table(way, engine, tmp_path, monkeypatch):
    """Rows that differ only in a column no view reads are inserted and deleted in later batches,
    also after a restart, and the view stays the one over the whole rows. A batch reaches the
    rules with that column NULL, as the store's copy has it (#6584, F658 amendment A)."""
    pytest.importorskip("deltalake")
    from sverify.io import DeltaSink

    on = _on(engine)
    step, reads = WAYS[way]
    load, seen = incremental._load_delta_table, []

    def loaded(con: Any, t: str, change: pa.Table | None) -> None:
        if t == "w" and change is not None:
            seen.append(change)
        load(con, t, change)

    monkeypatch.setattr(incremental, "_load_delta_table", loaded)
    src = _Copied(_noted((1, 2, 5, "a"), (1, 2, 5, "b"), (2, 1, 7, "c"), (4, 4, 1, "d")), name="w")

    def job() -> Any:
        return src.pipe(step).write(DeltaSink(str(tmp_path / "o"), name="o"))

    def check(node: Any) -> None:
        node.refresh(engine=on, audit=True)
        assert node._stage.pipe.kept["w"] == reads
        whole = StaticSource(src.table, name="w").pipe(step)
        whole.refresh(engine=on)
        assert sorted(map(str, node.to_arrow().to_pylist())) == sorted(
            map(str, whole.to_arrow().to_pylist())
        )

    node = job()
    check(node)
    # Each batch, and whether the job starts again after it.
    batches = [
        (Changes(inserts=_noted((1, 2, 5, "c"), (3, 1, 9, "x"), (3, 1, 9, "y"))), False),
        (Changes(deletes=_noted((1, 2, 5, "b"), (3, 1, 9, "x"))), True),
        (Changes(deletes=_noted((1, 2, 5, "a"), (4, 4, 1, "d"))), False),
        # No change of what the view reads.
        (Changes(inserts=_noted((3, 1, 9, "z")), deletes=_noted((3, 1, 9, "y"))), False),
        (Changes(deletes=_noted((1, 2, 5, "c"), (3, 1, 9, "z"))), True),
        (Changes(inserts=_noted((4, 4, 1, "d"), (4, 4, 1, "e"))), False),
    ]
    for change, restart in batches:
        src.apply(change)
        check(node)
        if restart:
            node = job()
    assert seen or way.startswith("recomputed")
    for batch in seen:
        assert batch.schema.names == [*"kgv", "note", WEIGHT]
        assert batch.column("note").null_count == batch.num_rows


#: Views that leave out `p`, over `w` with `p = x * 10.0`, which each report assumes is finite.
UNREAD_PRODUCTS: dict[str, Any] = {
    "select": lambda w: w.select("g"),
    "aggregate": lambda w: w.group_by("g").aggregate(n=w.count()),
    "distinct": lambda w: w.select("g").distinct(),
    "semi": lambda w: w.semi_join(w.view(), [("g", "k")]).select("g"),
    "two steps": lambda w: (
        w.group_by("g", "k").aggregate(n=w.count()).group_by("g").aggregate(n=_.n.max())
    ),
}


@pytest.mark.parametrize("engine", PROFILED)
def test_a_count_of_a_column_without_nulls_goes_on_over_the_pruned_copy(engine):
    """Whether or not the store keeps `v`, which the plan may count as rows, the count is right."""
    on = _on(engine)
    schema = pa.schema([pa.field("g", pa.int64(), False), pa.field("v", pa.int64(), False)])
    rows = pa.table({"g": [1, 1, 2], "v": [3, 4, 5]}).cast(schema)
    src = _Copied(rows.append_column("note", pa.array(["a", "b", "c"])), name="w")
    node = src.pipe(lambda w: w.group_by("g").aggregate(n=w.v.count()))
    node.refresh(engine=on)
    assert node._stage is not None and "note" not in node._stage.pipe.kept["w"]
    src.apply(Changes(inserts=src.table.slice(2), deletes=src.table.slice(0, 1)))
    node.refresh(engine=on, audit=True)
    assert sorted(map(tuple, (r.values() for r in node.to_arrow().to_pylist()))) == [(1, 1), (2, 2)]


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("form", UNREAD_PRODUCTS)
def test_an_assumed_check_sees_the_column_it_reads(form, engine, tmp_path):
    """The view doesn't read `x`, but the check that `x * 10.0` stays finite does: the store and
    the batch keep it, so a refresh, a restart and a first build all hold (#6969)."""
    pytest.importorskip("deltalake")
    from sverify.io import DeltaSink

    on, step = _on(engine), UNREAD_PRODUCTS[form]

    def rows(*xs: float) -> pa.Table:
        ids = pa.array([1] * len(xs), pa.int64())
        notes = pa.array(["a"] * len(xs))
        return pa.table({"k": ids, "g": ids, "x": pa.array(xs, pa.float64()), "note": notes})

    def job(src: Any, path: str) -> Any:
        made = sv.transform(requires={"w": [_.g.notnull()]})(lambda w: step(w.mutate(p=w.x * 10.0)))
        return made(src).write(DeltaSink(str(tmp_path / path), name="o"))

    src = _Copied(rows(1.0, 2.0), name="w")
    node = job(src, "o")
    node.refresh(engine=on)
    kept = node._stage.pipe.kept["w"]
    assert "x" in kept and "note" not in kept
    src.apply(Changes(inserts=rows(1e308)))
    for late in (node, job(src, "o"), job(src, "new")):  # a refresh, a restart, a first build
        assert "held: a run-time check fired: overflow to infinity" in str(late.refresh(engine=on))
    src.apply(Changes(deletes=rows(1e308)))
    node = job(src, "o")
    node.refresh(engine=on)
    assert node.to_arrow().num_rows == (2 if form in ("select", "semi") else 1)


def _nested_first(ks: list[int], nulls: bool = False) -> pa.Table:
    w = _with_a_struct(ks).select(["c", "k", "g"])
    return w.set_column(0, "c", pa.nulls(len(ks), w.schema.field("c").type)) if nulls else w


def _unread(form: str, src: Any) -> Any:
    """A node that reads no column of `src`."""
    if form == "sql":
        return src.pipe(sv.sql("SELECT 1 AS one FROM w", name="w"))
    if form == "input":
        node = sv.transform()(lambda t, w: sv.sql("SELECT k FROM t", tables={"t": t}))
        return node(StaticSource(pa.table({"k": [1, 2]}), name="t"), src)
    requires = {"w": [sv.max_rows(9)]} if form == "max_rows" else {}
    return sv.transform(requires=requires)(lambda w: w.select(one=ibis.literal(1)))(src)


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("nulls", [False, True])
@pytest.mark.parametrize("form", ["sql", "ibis", "input", "max_rows"])
def test_a_source_of_which_nothing_is_read_keeps_one_column(form, nulls, engine, tmp_path):
    """The first that isn't nested, which every engine holds and which carries the count of
    the rows (#6568, ruling 656 A)."""
    pytest.importorskip("deltalake")
    from sverify.io import DeltaSink

    on = _on(engine)
    src = _Told(_nested_first([1, 2, 2], nulls), name="w")

    def job() -> Any:
        return _unread(form, src).write(DeltaSink(str(tmp_path / "o"), name="o"))

    def check(node: Any, n: int) -> None:
        node.refresh(engine=on, audit=True)
        assert node._stage.pipe.kept["w"] == {"k"}
        assert node.to_arrow().num_rows == (2 if form == "input" else n)

    node = job()
    check(node, 3)
    src.apply(Changes(inserts=_nested_first([6, 7], nulls)))
    check(node, 5)
    src.apply(Changes(deletes=_nested_first([2, 6], nulls)))
    check(node, 3)
    node = job()  # a restart
    src.apply(Changes(inserts=_nested_first([8], nulls)))
    check(node, 4)
    src.apply(Changes(deletes=_nested_first([8], nulls)))
    src.told = _nested_first([9], nulls)
    with pytest.raises(ValueError, match="no such row"):
        node.refresh(engine=on)


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_what_an_unread_source_keeps_beside_a_rule(engine):
    """A condition's column, every column for a quarantine, and every column where each is
    nested, which Spark refuses by name (`test_spark_unread_columns.py`)."""
    on = _on(engine)

    def kept(rows: pa.Table, **rules: Any) -> Any:
        node = sv.transform(**rules)(lambda w: w.select(one=ibis.literal(1)))(
            _Copied(rows, name="w")
        )
        node.refresh(engine=on)
        assert node._stage is not None and node.to_arrow().num_rows == rows.num_rows
        return node._stage.pipe.kept.get("w")

    rows = _nested_first([1, 2])
    assert kept(rows, requires={"w": [_.g >= 0]}) == {"g"}
    assert kept(rows, requires={"w": [_.g >= 0]}, on_violation="quarantine") is None
    node = _unread("input", _Copied(rows.select(["c"]), name="w"))
    node.refresh(engine=on)
    assert "w" not in node._stage.pipe.kept


def test_a_distinct_over_whole_rows_keeps_every_column():
    """Its plan names the struct. DuckDB and Spark run no plan that does (#94)."""
    src = _Copied(_with_a_struct([1, 2, 2]), name="w")
    node = src.pipe(sv.sql("SELECT DISTINCT * FROM w", name="w"))
    node.refresh(engine=_on("polars"))
    assert node._stage is not None and not node._stage.pipe.kept
    assert len(arrow_of(node._stage.view.state)) == 2


@pytest.mark.parametrize("answer", [(0, '{"t": "all"}', ""), (2, "", "refused")])
def test_where_the_checker_names_no_columns_the_plan_s_reads_do(answer, monkeypatch):
    """Their union, where they name different ones."""

    def view(*reads: list[str]) -> Any:
        named = [{"namedTable": {"names": ["t"]}, "baseSchema": {"names": r}} for r in reads]
        plan = json.dumps({"reads": named})
        return SimpleNamespace(plan=plan, assumed=[], _build_only=[], margins=[])

    monkeypatch.setattr(incremental, "run_checker", lambda *_: answer)
    names = ["a", "b", "c", "d"]
    for reads, want in (
        ([["a", "c"], ["a", "c"]], {"a", "c"}),
        ([["a", "c"], ["b", "c"]], {"a", "b", "c"}),
        ([], set(names)),
    ):
        assert set(incremental._reads(view(*reads), "t", names)) == want


def test_a_view_added_later_that_reads_a_dropped_column_is_refused():
    """`Pipeline._covers`: the store keeps only what the views before it read."""
    rates = pa.array([0.5] * 4, pa.float64())
    orders = _Copied(ORDERS.append_column("rate", rates), name="orders")
    customers = _Copied(CUSTOMERS, name="customers")
    node = orders_by_city(orders, customers)
    node.refresh()
    assert node._stage is not None
    pipe = node._stage.pipe
    assert "note" not in pipe.kept["orders"]
    late = pipe.con.table("orders").select("id", "note")
    with pytest.raises(ValueError, match="note"):
        pipe.view("late", late)
    # Its precondition and its assumed check read the column too, and would see NULL (#6969).
    for requires, step in (
        ([_.rate.isnull() | (_.rate > 1)], lambda orders: orders.select("id")),
        ([], lambda orders: orders.mutate(p=orders.rate * 10.0).select("id")),
    ):
        made = sv.transform(requires={"orders": requires})(step)
        with pytest.raises(ValueError, match="reads rate of 'orders'"):
            pipe.view("late", made(pipe.con.table("orders")))


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_a_replaced_source_is_diffed_on_its_kept_columns(engine):
    """A `replace` makes the refresh diff the new table against the store, which
    DuckDB holds without the columns it does not keep: the change has every
    column of the table, those as NULL (`Pipeline._diff`)."""
    if engine != "duckdb":
        pytest.importorskip(f"sverify_{engine}")
    orders = _Copied(ORDERS, name="orders")
    node = orders_by_city(orders, _Copied(CUSTOMERS, name="customers"))
    node.refresh(engine=engine)
    orders.replace(ORDERS.slice(1), 1)
    node.refresh(engine=engine)
    assert node._stage is not None
    want = {(2, "x", 6), (3, "y", 7), (4, "z", 8)}
    assert set(_rows(arrow_of(node._stage.view.state))) == want


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_a_static_source_is_read_in_place(engine):
    """Ruling 328, P2: the pipeline keeps no copy of a `StaticSource`; it reads the
    source's table at the version it consumed, which `apply` checked."""
    if engine != "duckdb":
        pytest.importorskip(f"sverify_{engine}")
    orders = StaticSource(ORDERS, name="orders")
    customers = StaticSource(CUSTOMERS, name="customers")
    node = orders_by_city(orders, customers)
    node.refresh(engine=engine)
    assert node._stage is not None
    pipe = node._stage.pipe
    assert not pipe.inputs
    assert pipe.con.get("orders") is orders.table
    orders.apply(Changes(deletes=ORDERS.slice(0, 1)))
    node.refresh(engine=engine)
    assert pipe.con.get("orders") is orders.table
    want = {(2, "x", 6), (3, "y", 7), (4, "z", 8)}
    assert set(_rows(arrow_of(node._stage.view.state))) == want


def test_a_replaced_static_source_is_diffed_against_the_version_held():
    """Ruling 328, P3: after `replace`, the refresh diffs the new table against
    the version the pipeline read in place, and keeps no copy."""
    orders = StaticSource(ORDERS, name="orders")
    customers = StaticSource(CUSTOMERS, name="customers")
    node = orders_by_city(orders, customers)
    node.refresh()
    assert node._stage is not None
    orders.replace(ORDERS.slice(1), 5)
    report = str(node.refresh())
    assert "reads orders in place at v5, diffed against v0 held in place" in report
    assert not node._stage.pipe.inputs
    want = {(2, "x", 6), (3, "y", 7), (4, "z", 8)}
    assert set(_rows(arrow_of(node._stage.view.state))) == want


class _Changes(Source):
    """A source whose reads are change batches: each `read` returns the next."""

    def __init__(self, batches: list[Batch]):
        super().__init__("orders")
        self.batches = batches

    def read(self, since):
        i = 0 if since is None else since
        return self.batches[i] if i < len(self.batches) else None


def _in_place(node, src, t: str = "orders") -> None:
    """The pipeline holds no copy of `t` and reads the source's table at exactly
    the version it consumed (ruling 333, S1), even after the source reads on."""
    assert node._stage is not None
    pipe = node._stage.pipe
    assert t not in pipe.inputs
    held = pipe.con.get(t)
    assert held is src.snapshot(pipe.versions[t]).table
    src.latest()  # the source reads on; the pipeline's table stays the one consumed
    assert pipe.con.get(t) is held


def test_a_snapshot_source_is_read_in_place():
    frames = [ORDERS]
    orders = from_frame(lambda: frames[-1], name="orders")
    node = orders_by_city(orders, StaticSource(CUSTOMERS, name="customers"))
    node.refresh()
    frames.append(ORDERS.slice(1))
    report = str(node.refresh())
    assert "reads orders in place at v2, its deletes found against the table it holds" in report
    frames.append(ORDERS.slice(2))
    _in_place(node, orders)
    want = {(2, "x", 6), (3, "y", 7), (4, "z", 8)}
    assert set(_rows(arrow_of(node._stage.view.state))) == want


def _no_rows() -> pa.Table:
    return ORDERS.slice(0, 0)


def test_a_change_source_is_read_in_place():
    orders = _Changes(
        [
            Batch(table=ORDERS, cursor=1, kind="changes"),
            Batch(table=_no_rows(), cursor=2, kind="changes", deletes=ORDERS.slice(0, 1)),
        ]
    )
    node = orders_by_city(orders, StaticSource(CUSTOMERS, name="customers"))
    node.refresh()
    node.refresh()
    orders.batches.append(
        Batch(table=_no_rows(), cursor=3, kind="changes", deletes=ORDERS.slice(1, 1))
    )
    _in_place(node, orders)
    want = {(2, "x", 6), (3, "y", 7), (4, "z", 8)}
    assert set(_rows(arrow_of(node._stage.view.state))) == want


def test_a_delete_the_source_never_held_does_not_reach_the_pipeline():
    """Ruling 333, S2: the source checks a change's deletes against its table
    (`Source._changed`), so the refresh fails and the view keeps its rows."""
    gone = ORDERS.slice(0, 1).set_column(0, "id", pa.array([99], pa.int64()))
    orders = _Changes([Batch(table=ORDERS, cursor=1, kind="changes")])
    node = orders_by_city(orders, StaticSource(CUSTOMERS, name="customers"))
    node.refresh()
    orders.batches.append(Batch(table=_no_rows(), cursor=2, kind="changes", deletes=gone))
    with pytest.raises(ValueError, match="99"):
        node.refresh()
    assert node._stage is not None
    assert len(_rows(arrow_of(node._stage.view.state))) == 4


def test_an_append_source_is_read_in_place(tmp_path):
    pq.write_table(ORDERS.slice(0, 2), tmp_path / "a.parquet")
    orders = from_files(str(tmp_path), name="orders")
    node = orders_by_city(orders, StaticSource(CUSTOMERS, name="customers"))
    node.refresh()
    pq.write_table(ORDERS.slice(2), tmp_path / "b.parquet")
    report = str(node.refresh())
    assert "files are only added" in report and "reads orders in place at v2" in report
    _in_place(node, orders)
    assert len(_rows(arrow_of(node._stage.view.state))) == 4


def test_a_snapshot_fallback_is_read_in_place():
    """Ruling 333, S1 and ruling 328, P3: once the source's log has dropped the
    batches since the version the pipeline holds, the refresh diffs the source's
    table against that version, read in place."""
    frames = [ORDERS]
    orders = from_frame(lambda: frames[-1], name="orders")
    node = orders_by_city(orders, StaticSource(CUSTOMERS, name="customers"))
    node.refresh()
    assert orders._state is not None
    orders._state.log.keep = 1
    for f in (ORDERS.slice(1), ORDERS.slice(2)):
        frames.append(f)
        orders.latest()
    (stage,) = node.refresh().nodes
    assert stage.report is not None
    s = next(s for s in stage.report.sources if s.table == "orders")
    assert s.mode == "recomputed" and "diffed against v1 held in place" in str(s)
    _in_place(node, orders)
    assert set(_rows(arrow_of(node._stage.view.state))) == {(3, "y", 7), (4, "z", 8)}


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_a_pruned_copy_adds_up_rows_equal_on_the_kept_columns(engine):
    """#3757: rows of a pruned copy equal on the kept columns are one row at
    seal (ruling 324, J1), on every store."""
    if engine != "duckdb":
        pytest.importorskip(f"sverify_{engine}")
    src = _Copied(pa.table({"x": [1, 1, 1], "y": ["a", "b", "c"]}), name="src")

    @sv.transform()
    def xs(src):
        return src.select("x")

    node = xs(src)
    node.refresh(engine=engine)
    pipe = node._stage.pipe
    assert pipe.kept["src"] == {"x"}
    stored = arrow_of(pipe.inputs["src"][0])
    assert stored.num_rows == 1 and stored.column(WEIGHT).to_pylist() == [3]
    view = arrow_of(node._stage.view.state)
    assert sum(view.column(WEIGHT).to_pylist()) == 3 and set(view.column("x").to_pylist()) == {1}


def test_a_failed_replan_takes_back_the_rows_a_copied_input_took():
    """#3749: a batch with a schema change commits the inputs, then plans the
    views again; when that fails, a copy updated in place goes back with its
    version, so the retry applies the batch once."""
    src = _Copied(pa.table({"x": pa.array([1], pa.int64())}), name="src")
    aux = StaticSource(pa.table({"x": pa.array([3], pa.int64())}), name="aux")

    @sv.transform()
    def both(src, aux):
        return src.union(aux, distinct=False)

    node = both(src, aux)
    node.refresh()
    src.apply(Changes(inserts=pa.table({"x": pa.array([2], pa.int64())})))
    aux.replace(pa.table({"z": pa.array([3], pa.int64())}), 1)
    with pytest.raises(Exception):  # noqa: B017 - the replan's own error
        node.refresh()
    assert node.versions["src"] == 0
    aux.replace(pa.table({"x": pa.array([4], pa.int64())}), 2)
    node.refresh()
    assert sorted(node.to_arrow().column("x").to_pylist()) == [1, 2, 4]


class _Narrowed:
    """A source of the user's own: empty at version 0, one row of a narrower
    type at version 1, and a `digest` that can fail."""

    def __init__(self, name: str, row: int) -> None:
        self.name, self.version, self.fails = name, 0, False
        new = pa.table({"x": pa.array([row], pa.int32())})
        self.tables = [pa.table({"x": pa.array([], pa.int64())}), new]

    @property
    def digest(self) -> None:
        if self.fails:
            self.fails = False
            raise OSError("no answer")

    def schema(self) -> pa.Schema:
        return self.tables[self.version].schema

    def latest(self) -> int:
        return self.version

    def snapshot(self, version: int | None = None) -> Snapshot:
        at = self.version if version is None else version
        return Snapshot(version=at, table=self.tables[at], facts=[])

    def changes(self, since: int, until: int | None = None) -> SourceBatch:
        end = self.version if until is None else until
        if since == end:
            return SourceBatch.unchanged(since)
        new = self.tables[end]
        return SourceBatch.from_changes(since, end, inserts=new, assumes="x", schema=new.schema)


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("failing", ["a", "b"])
def test_a_digest_that_raises_after_a_replan_changes_nothing(engine, failing):
    """#5696, G15: the sources' versions and digests are recorded with the views
    planned again, so a digest that raises takes all of it back, and the retry
    adds each source's rows once."""
    if engine != "duckdb":
        pytest.importorskip(f"sverify_{engine}")
    a, b = _Narrowed("a", 1), _Narrowed("b", 2)

    @sv.transform()
    def both(a, b):
        return a.union(b, distinct=False)

    node = both(a, b)
    node.refresh(engine=engine)
    a.version = b.version = 1
    {"a": a, "b": b}[failing].fails = True
    with pytest.raises(OSError, match="no answer"):
        node.refresh(engine=engine)
    assert node.versions == {"a": 0, "b": 0} and not node.to_arrow().num_rows
    node.refresh(engine=engine)
    assert node.versions == {"a": 1, "b": 1}
    assert sorted(node.to_arrow().column("x").to_pylist()) == [1, 2]
