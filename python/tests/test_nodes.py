"""Nodes: transforms composed over sources, fused unless `.write` stores a
result, refreshed upstream first with each stored node written once."""

import contextlib
import copy
import threading

import pyarrow as pa
import pytest
from deltalake import DeltaTable, write_deltalake
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from ibis import _

import sverify as sv
from _pipelines import (
    ORDERS,
    arrow_table,
    doubled,
    make_orders,
    orders_table,
    paid,
    recomputed,
    rows,
    spy_on,
)
from sverify import incremental, nodes
from sverify.conditions import label, range_conditions
from sverify.contracts import _NO_OVERFLOW
from sverify.engines import ENGINES
from sverify.engines.plan import delta_plans
from sverify.errors import (
    CompositionError,
    PostconditionError,
    PreconditionError,
    VerificationError,
)
from sverify.io import Changes, DeltaSink, DeltaSource, StaticSource, sink_from
from sverify.report import violations

#: What a step hands on of `doubled` beside its `ensures` (`Provenance.ranges`).
FITS = [label(c) for c in range_conditions({"doubled": _NO_OVERFLOW})]

SETTINGS = settings(max_examples=20, deadline=None, suppress_health_check=[HealthCheck.too_slow])


@sv.transform(requires={"t": [_.amount.notnull()]}, ensures=[_.amount.notnull()])
def big(t):
    return t.filter(t.amount > 5)


def versions(uri):
    return DeltaTable(uri).version()


# -- building nodes -----------------------------------------------------------


def test_a_transform_on_a_source_builds_a_node(tmp_path):
    orders = make_orders(tmp_path / "orders", [(1, "ada", 5)])
    node = doubled(paid(orders))
    assert isinstance(node, sv.Node)
    assert node.name == "doubled"
    assert list(node.schema) == ["id", "customer", "doubled"]
    # Plain Ibis tables still give Ibis expressions.
    con = sv.connect()
    con.create("orders", ORDERS, [(1, "ada", 5)])
    assert not isinstance(doubled(paid(con.table("orders"))), sv.Node)


def test_a_broken_link_raises_when_the_node_is_built(tmp_path):
    orders = make_orders(tmp_path / "orders", [(1, "ada", 5)])

    @sv.transform(requires={"t": [_.amount > 100]})
    def huge(t):
        return t

    with pytest.raises(CompositionError, match="huge needs"):
        huge(paid(orders))
    # Through a stored node too: what it guarantees is what its stage proved.
    with pytest.raises(CompositionError, match="huge needs"):
        huge(paid(orders).write(DeltaSink(str(tmp_path / "paid"))))


def test_an_unproved_postcondition_raises_when_the_node_is_built(tmp_path):
    orders = make_orders(tmp_path / "orders", [(1, "ada", 5)])

    @sv.transform(ensures=[_.amount > 0])
    def positive(t):
        return t

    with pytest.raises(VerificationError):
        positive(orders)


def test_a_node_and_an_ibis_table_do_not_mix(tmp_path):
    orders = make_orders(tmp_path / "orders", [(1, "ada", 5)])

    @sv.transform()
    def both(a, b):
        return a.union(b)

    con = sv.connect()
    con.create("orders", ORDERS, [])
    with pytest.raises(TypeError, match="StaticSource"):
        both(orders, con.table("orders"))


def test_two_tables_of_one_name_are_refused(tmp_path):
    a = make_orders(tmp_path / "a" / "orders", [(1, "ada", 5)])
    b = make_orders(tmp_path / "b" / "orders", [(2, "bob", 7)])

    @sv.transform()
    def both(x, y):
        return x.union(y)

    with pytest.raises(ValueError, match="two tables named 'orders'"):
        both(a, b)
    renamed = DeltaSource(b.uri, name="orders_b")
    assert both(a, renamed).refresh() is not None


def test_the_plan_is_the_one_the_stage_runs(tmp_path):
    node = doubled(paid(make_orders(tmp_path / "orders", [(1, "ada", 5)])))
    plan = node.internal_plan
    node.refresh()
    assert node._stage is not None and node._stage.view.plan == plan
    assert delta_plans(plan) == node._stage.view.deltas


def test_results_need_a_refresh(tmp_path):
    node = paid(make_orders(tmp_path / "orders", [(1, "ada", 5)]))
    with pytest.raises(RuntimeError, match="call refresh"):
        node.to_arrow()
    assert "not refreshed yet" in str(node.status())


# -- fusing and storing -------------------------------------------------------


def test_transforms_without_a_write_fuse_into_one_plan(tmp_path):
    orders = make_orders(tmp_path / "orders", [(1, "ada", 5), (2, "bob", 7)])
    node = doubled(paid(orders))
    report = node.refresh()
    # One stage: one view over the source, nothing stored in between.
    assert [s.node for s in report.nodes] == ["doubled"]
    assert node._stage is not None
    assert list(node._stage.pipe.views) == ["doubled"]
    assert list(node._stage.pipe.sources) == ["orders"]
    assert rows(node) == [(1, "ada", 10), (2, "bob", 14)]
    assert node.versions == {"orders": 1}


def test_write_ends_a_stage_and_the_next_reads_it_as_a_source(tmp_path):
    orders = make_orders(tmp_path / "orders", [(1, "ada", 5), (2, "bob", 7)])
    p = paid(orders).write(DeltaSink(str(tmp_path / "paid")))
    d = doubled(p).write(DeltaSink(str(tmp_path / "doubled")))
    report = d.refresh()
    assert [s.node for s in report.nodes] == ["paid", "doubled"]
    assert [w.mode for w in report.writes] == ["created", "created"]
    # The second stage reads the stored table, not the orders.
    assert d._stage is not None
    assert list(d._stage.pipe.sources) == ["paid"]
    assert d.versions == {"paid": versions(tmp_path / "paid")}
    assert rows(d) == [(1, "ada", 10), (2, "bob", 14)]
    stored = sorted(
        tuple(r.values()) for r in DeltaTable(tmp_path / "doubled").to_pyarrow_table().to_pylist()
    )
    assert stored == rows(d)
    # A change flows through both stages, each through the files it added.
    write_deltalake(orders.uri, orders_table([(3, "cy", 1)]), mode="append")
    report = d.refresh()
    assert [w.mode for w in report.writes] == ["merge", "merge"]
    assert "Δ = snapshot v" in str(report["doubled"])
    assert rows(d) == [(1, "ada", 10), (2, "bob", 14), (3, "cy", 2)]


def test_each_stored_node_is_written_exactly_once(tmp_path):
    orders = make_orders(tmp_path / "orders", [(1, "ada", 5)])
    p = paid(orders).write(DeltaSink(str(tmp_path / "paid")))
    d = doubled(p).write(DeltaSink(str(tmp_path / "doubled")))
    d.refresh()
    before = versions(tmp_path / "paid"), versions(tmp_path / "doubled")
    # Nothing new: both writes are skipped and no commit is made.
    report = d.refresh()
    assert [w.mode for w in report.writes] == ["skipped", "skipped"]
    assert (versions(tmp_path / "paid"), versions(tmp_path / "doubled")) == before


def test_a_shared_stored_node_is_refreshed_once(tmp_path):
    orders = make_orders(tmp_path / "orders", [(1, "ada", 5), (2, "bob", 7)])
    p = paid(orders).write(DeltaSink(str(tmp_path / "paid")))
    a = doubled(p)
    b = big(p).write(DeltaSink(str(tmp_path / "big")))
    report = sv.group(a, b).refresh()
    assert [s.node for s in report.nodes] == ["paid", "doubled", "big"]
    assert [w.contract.node for w in report.writes] == ["paid", "big"]
    write_deltalake(orders.uri, orders_table([(3, "cy", 9)]), mode="append")
    report = sv.group(a, b).refresh()
    assert [s.node for s in report.nodes] == ["paid", "doubled", "big"]
    assert report["paid"].write is not None and report["paid"].write.mode == "merge"
    assert rows(a) == [(1, "ada", 10), (2, "bob", 14), (3, "cy", 18)]
    assert rows(b) == [(2, "bob", 7), (3, "cy", 9)]
    assert a.versions == b.versions
    status = str(sv.group(a, b).status())
    assert "doubled: paid@v" in status and "stored in" in status


def test_a_group_reads_every_source_at_one_version(tmp_path, monkeypatch):
    orders = make_orders(tmp_path / "orders", [(1, "ada", 5)])
    a, b = paid(orders), big(orders)
    real = nodes._Stage.build

    def build_then_change(*args, **kwargs):
        stage = real(*args, **kwargs)
        if versions(orders.uri) == 1:  # another writer, between the two nodes
            write_deltalake(orders.uri, orders_table([(2, "bob", 7)]), mode="append")
        return stage

    monkeypatch.setattr(nodes._Stage, "build", build_then_change)
    sv.group(a, b).refresh()
    assert a.versions == b.versions == {"orders": 1}
    assert rows(b) == []
    monkeypatch.undo()
    sv.group(a, b).refresh()
    assert a.versions == b.versions == {"orders": 2}
    assert rows(b) == [(2, "bob", 7)]


def test_a_restarted_job_resumes_from_its_stored_nodes(tmp_path):
    def job():
        orders = DeltaSource(str(tmp_path / "orders"))
        p = paid(orders).write(DeltaSink(str(tmp_path / "paid")))
        return doubled(p).write(DeltaSink(str(tmp_path / "doubled")))

    make_orders(tmp_path / "orders", [(1, "ada", 5)])
    job().refresh()
    write_deltalake(tmp_path / "orders", orders_table([(2, "bob", 7)]), mode="append")
    # A new process: both stages start from what their sinks stored, and
    # bring it up to date with one MERGE each.
    d = job()
    report = d.refresh()
    assert report["paid"].started is not None
    assert report["paid"].started.startswith("resumed from")
    assert report["paid"].report is not None
    assert report["paid"].report.sources[0].mode == "snapshot_diff"
    assert [w.mode for w in report.writes] == ["merge", "merge"]
    assert rows(d) == [(1, "ada", 10), (2, "bob", 14)]


def test_preconditions_on_sources_are_checked_at_refresh(tmp_path):
    orders = make_orders(tmp_path / "orders", [(1, "ada", 5)])
    node = paid(orders)
    node.refresh()
    write_deltalake(orders.uri, orders_table([(1, "eve", 3)]), mode="append")
    with pytest.raises(PreconditionError, match="unique"):
        node.refresh()
    assert rows(node) == [(1, "ada", 5)]


def test_a_static_source_feeds_its_changes():
    src = StaticSource(orders_table([(1, "ada", 5)]), version=1, name="orders")
    node = doubled(paid(src))
    node.refresh()
    src.apply(Changes(inserts=[(2, "bob", 7)], deletes=[(1, "ada", 5)]))
    report = node.refresh()
    [s] = report["doubled"].report.sources  # type: ignore[union-attr]
    assert (s.start, s.end, s.mode, s.inserts, s.deletes) == (1, 2, "change_feed", 1, 1)
    assert "Δ as applied to orders v1→v2" in s.detail
    assert rows(node) == [(2, "bob", 14)]


@pytest.mark.parametrize("second", ["apply", "replace"])
def test_a_static_source_keeps_the_rows_of_two_threads(monkeypatch, second):
    """#5699: two writers at once each work on the table the other left. Both
    wait for the other where the new table is computed, which only an unlocked
    source lets them reach together."""
    src = StaticSource(orders_table([(1, "ada", 5)]), version=1, name="orders")
    node = paid(src)
    node.refresh()
    both = threading.Barrier(2, timeout=0.5)

    def together(real):
        def waiting(*args, **kwargs):
            out = real(*args, **kwargs)
            with contextlib.suppress(threading.BrokenBarrierError):
                both.wait()
            return out

        return waiting

    monkeypatch.setattr(incremental, "_apply_change", together(incremental._apply_change))
    monkeypatch.setattr(incremental, "table_digest", together(incremental.table_digest))
    errors: list[Exception] = []

    def run(write):
        try:
            write()
        except Exception as e:
            errors.append(e)

    def swap():
        src.replace(orders_table([(3, "cy", 9)]), 5)

    def insert():
        src.apply(Changes(inserts=[(2, "bob", 7)]))

    other = swap if second == "replace" else lambda: src.apply(Changes(inserts=[(3, "cy", 9)]))
    threads = [threading.Thread(target=run, args=(w,)) for w in (insert, other)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    node.refresh()
    held = sorted(tuple(r.values()) for r in src.table.to_pylist())
    if second == "apply":
        assert held == [(1, "ada", 5), (2, "bob", 7), (3, "cy", 9)] and src.version == 3
    else:
        assert (src.version, held) in [(5, [(3, "cy", 9)]), (6, [(2, "bob", 7), (3, "cy", 9)])]
    assert src.digest == incremental.table_digest(src.table)
    assert rows(node) == held


def test_a_copied_static_source_changes_alone():
    src = StaticSource(orders_table([(1, "ada", 5)]), name="orders")
    twin = copy.deepcopy(src)
    twin.apply(Changes(inserts=[(2, "bob", 7)]))
    assert (src.version, src.table.num_rows) == (0, 1)
    assert (twin.version, twin.table.num_rows) == (1, 2)


# -- refresh reports (#378) ------------------------------------------------------


def test_a_refresh_summarizes_each_node_in_one_line(tmp_path):
    orders = make_orders(tmp_path / "orders", [(1, "ada", 5)])
    stored = paid(orders).write(DeltaSink(str(tmp_path / "paid")))
    first = stored.refresh()
    # The first refresh is notable, and its summary is one line too (#1997):
    # how the state started leads it; `str()` keeps the full entry.
    assert first.notable
    [line] = first.summary().splitlines()
    assert line.startswith("paid: computed, requires ") and line.endswith(": +1 −0")
    assert str(first).count("\n") > 1
    write_deltalake(str(tmp_path / "orders"), orders_table([(2, "bob", 7)]), mode="append")
    batch = stored.refresh()
    assert not batch.notable
    assert batch.summary() == (
        "paid: changes from orders v1→v2 (snapshot diff), requires checked on 1 row(s) "
        "(3 proved from metadata), merge v3: +1 −0"
    )
    assert str(batch).count("\n") > 1  # the full report is still there
    assert stored.refresh().summary() == "paid: orders v2 unchanged, already committed"


def test_a_recompute_or_a_schema_change_leads_the_summary_line():
    src = StaticSource(orders_table([(1, "ada", 5)]), version=1, name="orders")
    node = big(src)
    node.refresh()
    src.replace(orders_table([(1, "ada", 9)]), version=2)  # no change feed
    result = node.refresh()
    assert result["big"].notable == ["orders recomputed"]
    [line] = result.summary().splitlines()
    assert line.startswith("big: orders recomputed, ")
    wider = pa.schema([*ORDERS, pa.field("note", pa.string())])
    src.replace(pa.table({**orders_table([(1, "ada", 9)]).to_pydict(), "note": ["x"]}, wider), 3)
    result = node.refresh()
    assert any("schema: added note" in n for n in result["big"].notable)
    [line] = result.summary().splitlines()
    assert "schema: added note" in line


# -- engines and results ------------------------------------------------------


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_the_engine_is_chosen_at_refresh(tmp_path, engine, monkeypatch):
    orders = make_orders(tmp_path / "orders", [(1, "ada", 5), (2, "bob", 7)])
    node = doubled(paid(orders))
    used = spy_on(
        monkeypatch,
        "sverify.incremental._run",
        lambda con, plan, eng=None, **_: eng or con.engine,
    )
    node.refresh(engine=engine)
    write_deltalake(orders.uri, orders_table([(3, "cy", 1)]), mode="append")
    node.refresh(engine=engine)
    assert used and set(used) == {engine}
    assert rows(node) == [(1, "ada", 10), (2, "bob", 14), (3, "cy", 2)]
    # The same node, another engine.
    used.clear()
    write_deltalake(orders.uri, orders_table([(4, "dan", 2)]), mode="append")
    other = "polars" if engine != "polars" else "duckdb"
    node.refresh(engine=other)
    assert set(used) == {other}
    assert rows(node)[-1] == (4, "dan", 4)


@pytest.mark.slow
def test_a_spark_session_as_the_engine(tmp_path):
    from spark_session import session

    orders = make_orders(tmp_path / "orders", [(1, "ada", 5), (2, "bob", 7)])
    node = doubled(paid(orders))
    node.refresh(engine=session())
    write_deltalake(orders.uri, orders_table([(3, "cy", 1)]), mode="append")
    node.refresh(engine=session())
    assert node._stage is not None and node._stage.view.engine is session()
    assert rows(node) == [(1, "ada", 10), (2, "bob", 14), (3, "cy", 2)]


@pytest.mark.slow
@pytest.mark.parametrize(
    ("first", "second"),
    [("polars", "spark"), ("spark", "polars"), ("duckdb", "spark"), ("spark", "duckdb")],
)
def test_a_node_moves_between_spark_and_another_engine(tmp_path, first, second):
    """#4319: a live node refreshed on one engine and then on Spark, or the
    reverse, reads the state the first one keeps, and its rows are the
    recomputed ones, inserts and deletes both."""
    from spark_session import session

    def engine(name):
        return session() if name == "spark" else name

    orders = make_orders(tmp_path / "orders", [(1, "ada", 5), (2, "bob", 7)])
    node = doubled(paid(orders))
    node.refresh(engine=engine(first))
    write_deltalake(orders.uri, orders_table([(3, "cy", 1)]), mode="append")
    node.refresh(engine=engine(second))
    assert rows(node) == [(1, "ada", 10), (2, "bob", 14), (3, "cy", 2)]
    DeltaTable(orders.uri).delete("id = 1")
    node.refresh(engine=engine(second))
    assert rows(node) == [(2, "bob", 14), (3, "cy", 2)]
    write_deltalake(orders.uri, orders_table([(4, "dan", 2)]), mode="append")
    node.refresh(engine=engine(first))
    assert rows(node) == [(2, "bob", 14), (3, "cy", 2), (4, "dan", 4)]


def test_results_come_out_as_arrow_polars_pandas_and_ibis(tmp_path):
    node = doubled(paid(make_orders(tmp_path / "orders", [(1, "ada", 5), (2, "bob", 7)])))
    node.refresh()
    assert node.to_arrow().num_rows == 2
    assert sorted(node.to_polars()["doubled"].to_list()) == [10, 14]
    assert sorted(node.to_pandas()["doubled"]) == [10, 14]
    assert node.table.filter(_.doubled > 12).to_pandas()["customer"].tolist() == ["bob"]


# -- contracts across refreshes -------------------------------------------------


def static_orders(rows):
    return StaticSource(orders_table(rows), version=1, name="orders")


def ensures_hold(node, transform):
    for c in transform.ensures:
        assert violations(node.table, c) == 0, label(c)


def test_the_first_refresh_checks_the_preconditions_on_the_sources():
    node = doubled(paid(static_orders([(1, "ada", 5), (2, "bob", 0)])))
    report = node.refresh()
    assert {p.condition for p in report["doubled"].preconditions} == {
        "(_.amount >= 0)",
        "(_.amount < 1000000000)",
        "_.id.notnull()",
        "unique(id)",
    }
    assert rows(node) == [(1, "ada", 10), (2, "bob", 0)]
    node = doubled(paid(static_orders([(1, "ada", 5), (1, "bob", 7)])))
    with pytest.raises(PreconditionError, match=r"unique\(id\)"):
        node.refresh()


@pytest.mark.parametrize(
    ("batch", "error"),
    [
        (Changes(inserts=[(3, "cy", -1)]), r"inserted row\(s\) of orders violate"),
        (Changes(inserts=[(2, "cy", 1)]), r"inserted key\(s\) of orders violate unique"),
        (Changes(inserts=[(3, "cy", 1), (3, "dan", 2)]), "unique"),
    ],
)
def test_a_batch_violating_a_precondition_changes_nothing(batch, error):
    src = static_orders([(1, "ada", 5), (2, "bob", 7)])
    node = doubled(paid(src))
    node.refresh()
    src.apply(batch)
    with pytest.raises(PreconditionError, match=error):
        node.refresh()
    assert rows(node) == [(1, "ada", 10), (2, "bob", 14)]
    assert node.versions == {"orders": 1}


def test_deleting_a_key_frees_it_for_the_same_batch():
    src = static_orders([(1, "ada", 5), (2, "bob", 7)])
    node = doubled(paid(src))
    node.refresh()
    src.apply(Changes(inserts=[(2, "cy", 1)], deletes=[(2, "bob", 7)]))
    node.refresh(audit=True)
    assert rows(node) == recomputed(node, src) == [(1, "ada", 10), (2, "cy", 2)]


# -- runtime-checked postconditions (#373) -------------------------------------


@sv.transform(ensures=[_.amount < 100, sv.unique("customer")], on_unproved="check")
def capped(t):
    return t.select(t.id, t.customer, t.amount)


def test_unproved_postconditions_of_a_node_are_checked_at_refresh(tmp_path):
    src = static_orders([(1, "ada", 5), (2, "bob", 7)])
    node = capped(src)  # no VerificationError: checked at refresh instead
    report = capped.report
    assert report is not None and report.verdict == sv.Verdict.UNPROVED
    assert [c.checked for c in report.ensures] == [True, True]
    assert "NOT proved: it may be FALSE or NULL on some rows" in report.details()
    assert "; checked on the output data" in report.details()
    stored = node.write(DeltaSink(str(tmp_path / "capped")))
    first = stored.refresh()["capped"]
    assert {p.condition for p in first.postconditions} == {"(_.amount < 100)", "unique(customer)"}
    src.apply(Changes(inserts=[(3, "cy", 9)]))
    batch = stored.refresh()["capped"]
    assert {p.condition for p in batch.report.postconditions} == {
        "(_.amount < 100)",
        "unique(customer)",
    }
    assert "ensures capped: (_.amount < 100) (checked on data)" in str(batch)
    assert batch.summary().endswith("2 ensures checked on data, merge v2: +1 −0")


@pytest.mark.parametrize(
    ("batch", "error"),
    [
        (Changes(inserts=[(3, "cy", 500)]), r"1 inserted row\(s\) of capped violate \(_.amount"),
        (Changes(inserts=[(3, "ada", 1)]), r"1 row\(s\) of capped violate unique\(customer\)"),
    ],
)
def test_a_batch_violating_a_checked_postcondition_writes_nothing(tmp_path, batch, error):
    src = static_orders([(1, "ada", 5), (2, "bob", 7)])
    stored = capped(src).write(DeltaSink(str(tmp_path / "capped")))
    stored.refresh()
    version = versions(tmp_path / "capped")
    src.apply(batch)
    with pytest.raises(PostconditionError, match=error):
        stored.refresh()
    assert versions(tmp_path / "capped") == version
    assert rows(stored) == [(1, "ada", 5), (2, "bob", 7)]
    assert stored.versions == {"orders": 1}


def test_the_first_refresh_checks_postconditions_on_the_full_result(tmp_path):
    stored = capped(static_orders([(1, "ada", 500)])).write(DeltaSink(str(tmp_path / "c")))
    with pytest.raises(PostconditionError, match=r"1 row\(s\) of c violate"):
        stored.refresh()
    assert not (tmp_path / "c").exists()


def test_a_checked_node_is_stored_before_another_transform_reads_it(tmp_path):
    def small(t):
        return t.filter(t.amount < 10)

    src = static_orders([(1, "ada", 5)])
    with pytest.raises(ValueError, match="store it first"):
        capped(src).pipe(small)
    stored = capped(src).write(DeltaSink(str(tmp_path / "capped")))
    out = stored.pipe(small)
    out.refresh()
    assert rows(out) == [(1, "ada", 5)]
    # Downstream may not assume what was only checked.
    with pytest.raises(CompositionError, match="capped only guarantees nothing"):
        stored.pipe(big)


def test_runtime_postconditions_on_bound_tables_are_checked_in_a_view():
    """An eager result checked on its data when built is checked again on
    every batch of a view of it."""
    con = sv.connect()
    con.create("orders", ORDERS, [(1, "ada", 5)])
    pipe = sv.incremental.Pipeline(con)
    view = pipe.view("capped", capped(con.table("orders")))
    assert view.checked
    with pytest.raises(PostconditionError):
        view.apply({"orders": Changes(inserts=[(2, "bob", 500)])})
    assert view.rows() == [(1, "ada", 5)]


def test_batches_are_checked_without_reading_the_tables(monkeypatch):
    src = static_orders([(1, "ada", 5), (2, "bob", 7)])
    node = doubled(paid(src))
    node.refresh()
    checked = spy_on(
        monkeypatch, "sverify.contracts.checked_counts", lambda t, *a: t.to_pyarrow().num_rows
    )
    src.apply(Changes(inserts=[(3, "cy", 1)]))
    node.refresh()
    # The preconditions are checked on the inserted row, bound under the
    # request's name for the table (ruling 482, amendment P, U1), none on
    # the tables.
    assert set(checked) == {1}


names = st.sampled_from(["ada", "bob", None])


@st.composite
def keyed_batch(draw, src):
    """Inserts and deletes that keep `id` a key and `amount` non-negative."""
    current = [tuple(r.values()) for r in src.table.to_pylist()]
    deletes = draw(st.lists(st.sampled_from(current), unique=True, max_size=2)) if current else []
    kept = {r[0] for r in current} - {r[0] for r in deletes}
    fresh = st.integers(0, 8).filter(lambda i: i not in kept)
    ids = draw(st.lists(fresh, unique=True, max_size=3))
    amounts = st.integers(0, 30)
    return Changes(inserts=[(i, draw(names), draw(amounts)) for i in ids], deletes=deletes)


@pytest.mark.parametrize("engine", ENGINES)
@SETTINGS
@given(data=st.data())
def test_guarantees_hold_in_every_state(engine, data):
    src = static_orders([])
    node = doubled(paid(src))
    node.refresh(engine=engine)
    for _step in range(data.draw(st.integers(1, 4))):
        src.apply(data.draw(keyed_batch(src)))
        node.refresh(engine=engine)
        assert rows(node) == recomputed(node, src)
        ensures_hold(node, doubled)


# -- jobs of stored nodes over stored nodes ---------------------------------------

CUSTOMERS = pa.schema([pa.field("name", pa.string()), pa.field("city", pa.string())])


@sv.transform(requires={"t": [_.doubled >= 0, sv.unique("id")]}, ensures=[_.big.notnull()])
def flagged(t):
    return t.select(t.id, t.customer, big=t.doubled > 20)


def cities(flags, customers):
    return flags.join(customers, flags.customer == customers.name).select("id", "big", "city")


def located(base, customers):
    # A left join has no delta rule: recomputed and diffed, and its change
    # still flows on.
    return base.left_join(customers, base.customer == customers.name).select(
        "id", "doubled", "city"
    )


def job(orders, customers):
    """base, by_city, located and rich: nodes over stored nodes in memory."""
    base = doubled(paid(orders)).write(sink_from(lambda t: None, name="base"))
    by_city = flagged(base).pipe(cities, customers=customers)
    loc = base.pipe(located, customers=customers).write(sink_from(lambda t: None, name="located"))
    rich = loc.pipe(lambda t: t.filter(t.doubled > 10))
    return base, by_city, loc, rich


def test_nodes_read_stored_nodes_and_contracts_connect():
    customers = StaticSource(arrow_table(CUSTOMERS, [("ada", "Rome")]), name="customers")
    base, by_city, loc, rich = job(static_orders([(1, "ada", 15), (2, "bob", 3)]), customers)
    # `flagged`'s precondition on `base` was proved from `doubled`'s contract.
    assert flagged.report is not None
    assert flagged.report.requires == {
        "doubled": [
            "(_.doubled >= 0)",
            "_.doubled.notnull()",
            "unique(id)",
            *FITS,
        ]
    }
    jobs = sv.group(base, by_city, loc, rich)
    jobs.refresh()
    assert [s.node for s in jobs.status().nodes if s.recomputed] == ["located"]
    assert rows(by_city) == [(1, True, "Rome")]
    assert rows(rich) == [(1, 30, "Rome")]


customers_row = st.tuples(names, st.sampled_from(["Paris", "Rome", None]))


@pytest.mark.slow
@pytest.mark.parametrize("engine", ENGINES)
@SETTINGS
@given(data=st.data())
def test_a_job_of_stored_nodes_matches_recompute(engine, data):
    orders = static_orders([])
    customers = StaticSource(
        arrow_table(CUSTOMERS, data.draw(st.lists(customers_row, max_size=3))), name="customers"
    )
    nodes_ = job(orders, customers)
    sv.group(*nodes_).refresh(engine=engine)
    for _step in range(data.draw(st.integers(1, 4))):
        current = [tuple(r.values()) for r in customers.table.to_pylist()]
        deletes = data.draw(st.lists(st.sampled_from(current), max_size=1)) if current else []
        orders.apply(data.draw(keyed_batch(orders)))
        customers.apply(
            Changes(inserts=data.draw(st.lists(customers_row, max_size=2)), deletes=deletes)
        )
        sv.group(*nodes_).refresh(engine=engine)
        fresh = job(
            StaticSource(orders.table, name="orders"),
            StaticSource(customers.table, name="customers"),
        )
        sv.group(*fresh).refresh(engine=engine)
        for node, want in zip(nodes_, fresh, strict=True):
            assert rows(node) == rows(want), node.name
        ensures_hold(nodes_[0], doubled)
        ensures_hold(nodes_[1], flagged)


def test_a_reader_of_a_context_node_sees_each_runs_binding():
    """#4301: the stored node is rewritten under each run's binding at the
    same epoch; the node reading it in this process gets each rewrite."""
    import ibis

    src = StaticSource(pa.table({"id": pa.array([1], pa.int64())}), name="t")
    got: list = []
    stamped = src.pipe(lambda t: t.mutate(at=ibis.now())).write(
        sink_from(lambda t: got.append(t.column("at")[0].as_py()), name="stamped")
    )
    reader = stamped.pipe(lambda s: s.select("at"))
    jobs = sv.group(stamped, reader)
    jobs.refresh()
    jobs.refresh()
    assert len(got) == 2 and got[1] > got[0]
    assert rows(reader) == [(got[1],)]


def test_checked_postconditions_run_on_the_transforms_check_engine(tmp_path, monkeypatch):
    """#4502 Z30: `check_engine` names where the data checks run, also those of
    a refresh; they ran on the pipeline's engine."""
    from sverify import incremental

    seen: list[str | None] = []
    real = incremental.violations

    def spy(table, cond, engine=None, *args, **kwargs):
        seen.append(engine)
        return real(table, cond, engine, *args, **kwargs)

    monkeypatch.setattr(incremental, "violations", spy)

    @sv.transform(ensures=[_.amount < 100], on_unproved="check", check_engine="polars")
    def capped_on_polars(t):
        return t.select(t.id, t.customer, t.amount)

    src = static_orders([(1, "ada", 5)])
    stored = capped_on_polars(src).write(DeltaSink(str(tmp_path / "p")))
    stored.refresh()
    assert seen and set(seen) == {"polars"}


def test_a_nodes_internal_plan_reads_the_clock_as_the_verifier_does():
    """#4502 Z27: `internal_plan` refused `ibis.now()`, which the verifier reads as
    a column of the run's context."""
    import ibis

    src = StaticSource(pa.table({"id": pa.array([1], pa.int64())}), name="t")
    node = src.pipe(lambda t: t.mutate(at=ibis.now()))
    assert "sverify_context" in node.internal_plan


def test_a_name_shared_by_two_nodes_of_a_refresh_is_not_looked_up_silently():
    """#4502 Z46: `refresh["keep"]` returned the first of two nodes of that name."""

    @sv.transform(requires={"t": [_.id > 0]}, ensures=[_.id > 0])
    def keep(t):
        return t.select(t.id)

    def source(name):
        return StaticSource(pa.table({"id": pa.array([1], pa.int64())}), name=name)

    done = sv.group(keep(source("a")), keep(source("b"))).refresh()
    assert [s.node for s in done.nodes] == ["keep", "keep"]
    with pytest.raises(KeyError, match="names 2 nodes"):
        done["keep"]
    with pytest.raises(KeyError, match="nothing"):
        done["nothing"]
