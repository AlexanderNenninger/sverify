"""Pruning data files by their statistics (#81): string bounds cut to
prefixes, NaN in double bounds, and `IcebergSource(where=...)`.

The criterion is proved in `analysis/Sverify/Analysis/Pruning.lean`; `str_may_true`
mirrors `StrStats.mayTrue`."""

import math
import shutil
import warnings
from datetime import datetime

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.dataset as ds
import pyarrow.parquet as pq
import pytest
import sqlglot as sg
from deltalake import DeltaTable, convert_to_deltalake, write_deltalake
from hypothesis import given
from hypothesis import strategies as st
from ibis import _
from pyiceberg.catalog.sql import SqlCatalog

import sverify as sv
from _pipelines import rows
from sverify import contracts
from sverify.contracts import Fact, discharge
from sverify.engines import ENGINES
from sverify.errors import PreconditionError
from sverify.incremental import arrow_rows
from sverify.io import DeltaSink, DeltaSource, IcebergSource, _common
from sverify.io._common import (
    ColumnStats,
    contradiction,
    not_null_columns,
    prune,
    str_may_true,
)
from sverify.io.iceberg import _live_files

# -- The string criterion -------------------------------------------------------


def may(where: str, lo: str | None, hi: str | None) -> bool:
    return str_may_true(sg.parse_one(where, read="duckdb"), {"s": (lo, hi)})


def test_string_bounds_as_lean_checks_them():
    # The `#guard`s of `analysis/Sverify/Analysis/Pruning.lean`.
    assert may("s >= 'apple'", None, "app")
    assert not may("s >= 'apq'", None, "app")
    assert not may("s = 'b'", "c", "d")
    assert not may("s < 'c'", "c", "d")
    assert may("s <= 'c'", "c", "d")
    # Literals on the left, AND, OR, IN, and what the criterion leaves alone.
    assert not may("'c' > s", "c", "d")
    assert not may("s >= 'c' AND s = 'b'", "c", "d")
    assert may("s = 'b' OR s = 'cc'", "c", "d")
    assert not may("s IN ('a', 'b')", "c", "d")
    assert may("s IN ('a', 'c')", "c", "d")
    assert may("upper(s) = 'B'", "c", "d")
    assert may("t = 'b'", "c", "d")


def truncated_hi(m: str, n: int, increment: bool) -> str:
    """A maximum as writers keep it: `m` cut to `n` characters, and, as
    Iceberg does, with the last character incremented."""
    if len(m) <= n:
        return m
    if not increment:
        return m[:n]
    p = m[:n]
    while p and ord(p[-1]) == 0x10FFFF:
        p = p[:-1]
    return p[:-1] + chr(ord(p[-1]) + 1) if p else m


ALPHABET = st.sampled_from(["a", "b", "c", "é", "z", "\U0001f600"])
STRINGS = st.lists(ALPHABET, max_size=6).map("".join)


@given(
    values=st.lists(STRINGS, min_size=1, max_size=5),
    k=STRINGS,
    n=st.integers(0, 4),
    increment=st.booleans(),
    op=st.sampled_from(["=", "<", "<=", ">", ">="]),
    flip=st.booleans(),
)
def test_truncated_bounds_never_skip_a_match(values, k, n, increment, op, flip):
    """`strPrune_sound` on samples: whenever a value makes the comparison
    TRUE, the bounds a writer keeps (prefixes) allow it."""
    lo, hi = min(values)[:n], truncated_hi(max(values), n, increment)
    lit = "'" + k.replace("'", "''") + "'"
    swapped = {"<": ">", "<=": ">=", ">": "<", ">=": "<=", "=": "="}
    where = f"{lit} {swapped[op]} s" if flip else f"s {op} {lit}"
    holds = {
        "=": str.__eq__,
        "<": str.__lt__,
        "<=": str.__le__,
        ">": str.__gt__,
        ">=": str.__ge__,
    }[op]
    if any(holds(v, k) for v in values):
        assert may(where, lo, hi)


# -- Delta ----------------------------------------------------------------------


def _converted(path, *files):
    """A folder of Parquet files with fixed names, converted to a new Delta table."""
    shutil.rmtree(path, ignore_errors=True)
    path.mkdir()
    for i, xs in enumerate(files):
        pq.write_table(pa.table({"x": pa.array(xs, pa.int64())}), path / f"part-{i}.parquet")
    convert_to_deltalake(str(path))


def test_a_file_of_a_recreated_table_is_judged_by_its_own_statistics(tmp_path):
    """#5730: the new table's file has the path of one that was skipped."""
    path = tmp_path / "t"
    src = DeltaSource(str(path), where="x > 10")
    _converted(path, [1, 2], [30])
    assert sorted(arrow_rows(src.snapshot().table)) == [(30,)] and len(src.skipped) == 1
    _converted(path, [20, 40], [3])
    assert sorted(arrow_rows(src.snapshot().table)) == [(20,), (40,)] and len(src.skipped) == 1


def test_the_same_statistics_are_proved_about_once(tmp_path, monkeypatch):
    path = tmp_path / "t"
    _converted(path, [1, 2], [30])
    src = DeltaSource(str(path), where="x > 10")
    seen = []
    monkeypatch.setattr(
        _common, "prune", lambda files, *a, **k: seen.append(set(files)) or prune(files, *a, **k)
    )
    src.snapshot()
    src.snapshot()
    assert seen == [{"part-0.parquet", "part-1.parquet"}]
    write_deltalake(path, pa.table({"x": [50]}), mode="append")
    src.snapshot()
    assert len(seen) == 2 and len(seen[1]) == 1


def test_a_filtered_node_reads_a_recreated_table(tmp_path):
    """#5730, by the predicate the node's own filter implies."""

    @sv.transform()
    def big(t):
        return t.filter(t.x > 10)

    path, out = tmp_path / "t", tmp_path / "out"
    _converted(path, [1, 2])
    node = big(DeltaSource(str(path))).write(DeltaSink(str(out)))
    node.refresh()
    _converted(path, [20, 30])
    node.refresh()
    assert sorted(arrow_rows(DeltaTable(str(out)).to_pyarrow_table())) == [(20,), (30,)]


def test_delta_string_bounds_skip_files(tmp_path):
    path = tmp_path / "people"
    write_deltalake(path, pa.table({"id": [1, 2], "name": ["ada", "bob"]}))
    write_deltalake(path, pa.table({"id": [3, 4], "name": ["cy", "dan"]}), mode="append")
    src = DeltaSource(str(path), where="name >= 'c'")
    snap = src.snapshot()
    assert len(src.skipped) == 1
    assert sorted(arrow_rows(snap.table)) == [(3, "cy"), (4, "dan")]


def test_delta_nan_keeps_a_file_whose_maximum_is_below(tmp_path):
    # NaN > 100 is TRUE, and writers leave NaN out of the maximum: a file
    # with maximum 1.0 may still hold a row that passes.
    path = tmp_path / "readings"
    write_deltalake(path, pa.table({"x": [1.0, math.nan]}))
    write_deltalake(path, pa.table({"x": [-5.0, 0.5]}), mode="append")
    src = DeltaSource(str(path), where="x > 100")
    snap = src.snapshot()
    assert src.skipped == []  # Delta counts no NaN: no maximum is used
    [(x,)] = arrow_rows(snap.table)
    assert math.isnan(x)


# -- Iceberg --------------------------------------------------------------------


@pytest.fixture
def catalog(tmp_path):
    warnings.filterwarnings("ignore", module="pyiceberg")
    cat = SqlCatalog("test", uri=f"sqlite:///{tmp_path}/catalog.db", warehouse=f"file://{tmp_path}")
    cat.create_namespace("db")
    return cat


ORDERS = pa.schema([pa.field("id", pa.int64()), pa.field("amount", pa.int64())])


def orders(rs):
    return pa.Table.from_pylist([{"id": i, "amount": a} for i, a in rs], schema=ORDERS)


def test_iceberg_where_skips_files_the_reader_would_scan(catalog):
    t = catalog.create_table("db.orders", schema=ORDERS)
    t.append(orders([(1, 5), (2, 50)]))
    t.append(orders([(3, 60), (4, 80)]))
    src = IcebergSource(catalog, "db.orders", where="amount * 2 > 100")
    snap = src.snapshot()
    # Lean proves amount * 2 > 100 is not TRUE in the file with amounts in [5, 50].
    assert len(src.skipped) == 1
    assert sorted(arrow_rows(snap.table)) == [(3, 60), (4, 80)]
    assert ("amount * 2 > 100", "source filter") in [(f.condition, f.source) for f in snap.facts]
    # pyarrow's statistics pushdown keeps both files for this filter.
    files = [
        e["data_file"]["file_path"].removeprefix("file://")
        for e in _live_files(t, t.current_snapshot())
    ]
    dataset = ds.dataset(files, format="parquet")
    expr = pc.field("amount") * 2 > 100
    assert len([f for f in dataset.get_fragments() if f.subset(filter=expr).row_groups]) == 2
    # DuckDB reads only the files kept.
    native = src._native()
    assert native is not None and len(native.scan.files) == 1
    assert sorted(arrow_rows(native.scan.to_arrow())) == [(3, 60), (4, 80)]
    # As a node's source: an appended file of small amounts is not read, and
    # the change is filtered.
    node = src.pipe(lambda o: o.select(o.id, o.amount))
    node.refresh()
    t = catalog.load_table("db.orders")
    t.append(orders([(5, 10), (6, 20)]))
    t.append(orders([(7, 10), (8, 70)]))
    node.refresh(audit=True)
    assert rows(node) == [(3, 60), (4, 80), (8, 70)]


def test_iceberg_truncated_string_bounds(catalog):
    schema = pa.schema([pa.field("id", pa.int64()), pa.field("name", pa.string())])
    t = catalog.create_table("db.people", schema=schema)
    long = "x" * 20
    t.append(pa.table({"id": [1, 2], "name": ["a" + long, "b" + long]}, schema=schema))
    t.append(pa.table({"id": [3, 4], "name": ["c" + long, "d" + long]}, schema=schema))
    # pyiceberg keeps 16 characters of each bound.
    bounds = [
        e["readable_metrics"]["name"]["upper_bound"] for e in _live_files(t, t.current_snapshot())
    ]
    assert all(len(b) <= 16 for b in bounds)
    src = IcebergSource(catalog, "db.people", where=f"name = 'd{long}'")
    snap = src.snapshot()
    assert len(src.skipped) == 1
    assert arrow_rows(snap.table) == [(4, "d" + long)]
    # Above the first file's names, but within its maximum cut to 16
    # characters: the file is read.
    src = IcebergSource(catalog, "db.people", where=f"name >= 'b{long}z'")
    assert sorted(arrow_rows(src.snapshot().table)) == [(3, "c" + long), (4, "d" + long)]
    assert src.skipped == []


def test_iceberg_nan_is_never_pruned(catalog):
    schema = pa.schema([pa.field("x", pa.float64())])
    t = catalog.create_table("db.readings", schema=schema)
    t.append(pa.table({"x": [1.0, math.nan]}, schema=schema))
    t.append(pa.table({"x": [200.0, 300.0]}, schema=schema))
    src = IcebergSource(catalog, "db.readings", where="x > 100")
    got = sorted(arrow_rows(src.snapshot().table), key=lambda r: (math.isnan(r[0]), r[0]))
    assert got[:2] == [(200.0,), (300.0,)] and math.isnan(got[2][0])


# -- Implied predicates -----------------------------------------------------------

T0 = datetime(2025, 6, 1)
T1 = datetime(2026, 3, 1)


@sv.transform(requires={"customers": [_.since >= datetime(2026, 1, 1)]})
def since_joining(orders, customers):
    joined = orders.join(customers, orders.cid == customers.cid)
    return joined.filter(orders.ts >= customers.since).select(orders.id, orders.amount)


def lake(tmp_path):
    orders, customers = tmp_path / "orders", tmp_path / "customers"
    order_rows = pa.schema(
        [
            ("id", pa.int64()),
            ("cid", pa.int64()),
            ("ts", pa.timestamp("us")),
            ("amount", pa.int64()),
        ]
    )

    def order(rs):
        return pa.Table.from_pylist(
            [dict(zip(order_rows.names, r, strict=True)) for r in rs], schema=order_rows
        )

    write_deltalake(
        orders,
        order([(1, 1, T0, 10), (2, 2, T0, 20)]),
        configuration={"delta.enableChangeDataFeed": "true"},
    )
    write_deltalake(orders, order([(3, 1, T1, 30), (4, 2, T1, 40)]), mode="append")
    write_deltalake(
        customers,
        pa.table({"cid": [1, 2], "since": [datetime(2026, 2, 1), datetime(2026, 4, 1)]}),
    )
    return orders, customers, order


def test_a_predicate_the_view_implies_prunes_files(tmp_path):
    orders_path, customers_path, order = lake(tmp_path)
    node = since_joining(DeltaSource(str(orders_path)), DeltaSource(str(customers_path)))
    node.refresh(audit=True)
    # The query states no condition on orders.ts alone, so a reader's
    # pushdown has nothing to prune with. With `since >= 2026-01-01` on
    # every customer, only orders from 2026 on can join: Lean derives it
    # (`Rel.need_eval`) and the source skips the file of 2025 orders.
    src = node._stage.pipe.sources["orders"]
    assert src.implied == "(\"ts\" >= TIMESTAMP '2026-01-01 00:00:00.000000')"
    assert len(src.skipped) == 1
    assert rows(node) == [(3, 30)]
    # Changes are filtered the same way, and the result stays that of the
    # whole table.
    write_deltalake(
        orders_path, order([(5, 1, T0, 50), (6, 2, datetime(2026, 5, 1), 60)]), mode="append"
    )
    node.refresh(audit=True)
    assert rows(node) == [(3, 30), (6, 60)]


Y2026 = datetime(2026, 1, 1)
CDF = {"delta.enableChangeDataFeed": "true"}


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("bad", [(-9, T1, 1), (9, T0, 5)], ids=["amount", "time"])
def test_a_batch_raises_on_a_row_the_query_drops(tmp_path, engine, bad):
    """#5898: the running job took such a row, and the next restart raised."""
    path, sink = str(tmp_path / "t"), str(tmp_path / "s")
    schema = pa.schema([("id", pa.int64()), ("ts", pa.timestamp("us")), ("amount", pa.int64())])

    def table(*rs):
        return pa.table([pa.array(c, f.type) for c, f in zip(zip(*rs), schema)], schema)  # noqa: B905

    write_deltalake(path, table((1, T1, 10)), configuration=CDF)

    @sv.transform(requires={"t": [_.id >= 0, _.ts >= Y2026]})
    def kept(t):
        return t.filter((t.amount >= 3) & (t.ts >= Y2026)).select("id", "amount")

    node = kept(DeltaSource(path, name="t")).write(DeltaSink(sink))
    node.refresh(engine=engine)
    write_deltalake(path, table(bad), mode="append")
    for job in (node, node, kept(DeltaSource(path, name="t")).write(DeltaSink(sink))):
        with pytest.raises(PreconditionError, match="violate"):
            job.refresh(engine=engine)
    assert rows(node) == [(1, 10)]


@pytest.mark.parametrize("engine", ENGINES)
def test_two_tables_do_not_hide_each_others_bad_rows(tmp_path, engine):
    """#5898: each table's filter rested on the other's precondition, and the row that two bad
    rows join to was missing without an error."""
    o, c = str(tmp_path / "o"), str(tmp_path / "c")

    def write(ts, **kw):
        at = pa.array([ts], pa.timestamp("us"))
        write_deltalake(o, pa.table({"id": [1], "ts": at}), **kw)
        write_deltalake(c, pa.table({"cid": [1], "since": at}), **kw)

    write(T1, configuration=CDF)

    @sv.transform(requires={"o": [_.ts >= Y2026], "c": [_.since >= Y2026]})
    def matched(o, c):
        return o.join(c, o.ts == c.since).select("id", "cid")

    def job():
        sources = DeltaSource(o, name="o"), DeltaSource(c, name="c")
        return matched(*sources).write(DeltaSink(str(tmp_path / "s")))

    running = job()
    running.refresh(engine=engine)
    write(T0, mode="append")
    for node in (running, job()):
        with pytest.raises(PreconditionError, match="violate"):
            node.refresh(engine=engine)


def test_a_source_filter_that_proves_the_preconditions_keeps_the_view_filter(tmp_path):
    """It holds on every row that is read, so no row is read to check them. A NOT NULL can be
    dropped later, so it proves none, with another fact beside it or not."""
    path = str(tmp_path / "t")
    schema = pa.schema([pa.field("id", pa.int64()), pa.field("n", pa.int64(), nullable=False)])
    write_deltalake(path, pa.table([[1, 2], [0, 0]], schema=schema))
    write_deltalake(path, pa.table([[30, 40], [0, 0]], schema=schema), mode="append")

    def filtered(cond, **kw):
        body = sv.transform(requires={"t": [cond]})(lambda t: t.filter(t.id >= 10))
        node = body(DeltaSource(path, name="t", **kw))
        node.refresh(audit=True)
        assert rows(node) == [(30, 0), (40, 0)]
        return node._stage.pipe.sources["t"]

    assert len(filtered(_.id >= 0, where="id >= 1").skipped) == 1
    assert filtered(_.id < 100, where="id >= 1").implied is None
    assert filtered(_.n.notnull(), where="id >= 1").implied is None
    assert filtered(_.n.notnull()).implied is None


def test_no_implied_predicate_through_a_left_join(tmp_path):
    orders_path, customers_path, _order = lake(tmp_path)

    @sv.transform(requires={"customers": [_.since >= datetime(2026, 1, 1)]})
    def kept(orders, customers):
        joined = orders.left_join(customers, orders.cid == customers.cid)
        return joined.select(orders.id, customers.since)

    node = kept(DeltaSource(str(orders_path)), DeltaSource(str(customers_path)))
    node.refresh()
    assert node._stage.pipe.sources["orders"].implied is None
    assert len(rows(node)) == 4


def test_an_iceberg_source_reads_what_the_view_implies(catalog):
    t = catalog.create_table("db.orders", schema=ORDERS)
    t.append(orders([(1, 5), (2, 6)]))
    t.append(orders([(3, 60), (4, 80)]))
    limits = catalog.create_table("db.limits", schema=pa.schema([("id", pa.int64())]))
    limits.append(pa.table({"id": [3, 4]}))

    @sv.transform(requires={"limits": [_.id >= 3]})
    def matched(o, limits):
        return o.join(limits, o.id == limits.id).select(o.id, o.amount)

    node = matched(IcebergSource(catalog, "db.orders"), IcebergSource(catalog, "db.limits"))
    node.refresh(audit=True)
    src = node._stage.pipe.sources["orders"]
    assert src.implied == '("id" >= 3)'
    assert len(src.skipped) == 1
    assert rows(node) == [(3, 60), (4, 80)]


@pytest.mark.parametrize(
    ("condition", "cols"),
    [
        ("amount >= 0", {"amount"}),
        ("refunded <= amount AND currency IN ('EUR', 'USD')", {"refunded", "amount", "currency"}),
        ("x IS NOT NULL", {"x"}),
        ("x IS NULL OR x > 0", set()),
        ("coalesce(x, 0) >= 0", set()),
        ("lo + 1 <= hi", {"lo", "hi"}),
        ("not a condition (", set()),
    ],
)
def test_the_columns_a_check_reads_as_not_null(condition, cols):
    """A row whose CHECK is NULL breaks it: Delta's protocol asks the
    expression to return `true` for each row (ruling 380, T4)."""
    assert not_null_columns(condition) == cols


def test_metadata_contradicting_itself_discharges_nothing():
    """A NOT NULL reading beside a positive NULL count is a contradiction;
    a bound below a CHECK's is not (ruling 380, T2)."""
    schema = pa.schema([pa.field("id", pa.int64(), nullable=False), pa.field("amount", pa.int64())])
    clean = [{"id": ColumnStats(1, 3, 0, 3), "amount": ColumnStats(-5, 9, 0, 3)}]
    check = [Fact("amount >= 0", "Delta constraint")]
    assert contradiction(check, clean, schema, "file stats @v1") is None
    nulls = [{"id": ColumnStats(1, 3, 0, 3), "amount": ColumnStats(1, 9, 1, 3)}]
    assert contradiction([], nulls, schema, "file stats @v1") is None
    assert contradiction(check, nulls, schema, "file stats @v1") == (
        "metadata contradicts itself: amount NOT NULL (Delta constraint) with 1 NULL(s) "
        "counted (file stats @v1)"
    )
    required = [{"id": ColumnStats(1, 3, 2, 3)}]
    assert "id NOT NULL (schema)" in (contradiction([], required, schema, "s") or "")


def test_a_contradiction_leaves_every_precondition_to_the_data():
    con = sv.connect()
    con.put("t", pa.table({"amount": [1, None]}))
    t = con.table("t")
    facts = [Fact("TRUE", "file stats @v1", contradiction="metadata contradicts itself: …")]
    with pytest.raises(sv.errors.PreconditionError, match="metadata contradicts itself"):
        discharge(t, "t", [_.amount.notnull()], None, facts, "row(s) of t")
    con.put("u", pa.table({"amount": [1, 2]}))
    [d] = discharge(con.table("u"), "u", [_.amount >= 0], None, facts, "row(s) of u")
    assert d.source.startswith("checked on data; metadata contradicts itself") and not d.trusted


def test_a_source_filter_proves_untrusted_and_metadata_trusted():
    """The source's own `where` holds by construction: what it proves is not
    `trusted`, and the audit does not check it again; what the writers'
    metadata proves is (ruling 380, T1)."""
    con = sv.connect()
    con.put("t", pa.table({"amount": [1, 2], "fee": [0, 1]}))
    facts = [
        Fact("amount > 0", "source filter", trusted=False),
        Fact("fee >= 0", "Delta constraint"),
    ]
    found = discharge(con.table("t"), "t", [_.amount > 0, _.fee >= 0], None, facts, "rows")
    assert {(d.source, d.trusted) for d in found} == {
        ("source filter", False),
        ("Delta constraint", True),
    }
    assert str(found[0]).endswith("(source filter)") or str(found[1]).endswith("(source filter)")


def test_an_unreadable_check_drops_alone(monkeypatch):
    """A CHECK the checker cannot read proves nothing, and the others still
    prove theirs. It is read once per schema, and a precondition left to the
    data lists it (ruling 380, T5)."""
    monkeypatch.setattr(contracts, "_unread", {})
    con = sv.connect()
    con.put("t", pa.table({"a": [1, 2], "c": ["1234", "5678"], "b": [0, 1]}))
    t = con.table("t")
    # `translate` is not modelled (a regular expression is read since #4351 L62).
    unread = "translate(c, '0', '1') <> c"
    facts = [Fact("a >= 0", "Delta constraint"), Fact(unread, "Delta constraint")]
    calls = []
    verify = contracts.verify
    monkeypatch.setattr(contracts, "verify", lambda *a, **k: calls.append(1) or verify(*a, **k))
    a, b = discharge(t, "t", [_.a >= 0, _.b >= 0], None, facts, "rows")
    assert (a.source, a.trusted) == ("Delta constraint", True)
    assert b.source == f"checked on data; unread: {unread} (Delta constraint)"
    assert list(contracts._told()[1]) == [(str(t.schema()), unread)]
    # The schema stage, then the constraints: read, then again without it.
    assert len(calls) == 3
    calls.clear()
    discharge(t, "t", [_.a > -1], None, facts, "rows")
    # The unread fact is not tried again: one call per stage.
    assert len(calls) == 2


def test_no_implied_predicate_on_a_source_whose_conditions_read_it_whole(tmp_path):
    """#4296: `unique("id")` with quarantine decides on every row of orders; a
    2025 order the implied predicate would skip still clashes with a 2026
    order of the same id, so both are set aside."""
    orders_path, customers_path, order = lake(tmp_path)
    write_deltalake(orders_path, order([(3, 1, T0, 99)]), mode="append")

    @sv.transform(
        requires={
            "customers": [_.since >= datetime(2026, 1, 1)],
            "orders": [sv.unique("id")],
        },
        on_violation="quarantine",
    )
    def keyed(orders, customers):
        joined = orders.join(customers, orders.cid == customers.cid)
        return joined.filter(orders.ts >= customers.since).select(orders.id, orders.amount)

    node = keyed(DeltaSource(str(orders_path)), DeltaSource(str(customers_path)))
    node.refresh()
    assert rows(node) == []
    assert node._stage.pipe.sources["orders"].implied is None


def test_a_nested_field_is_not_pruned_by_a_top_level_columns_bounds(tmp_path):
    """#4311: `s.x` is the struct's field, not the top-level `x`: the file's
    bounds of `x` say nothing about it, and the matching row stays."""
    path = str(tmp_path / "t")
    st = pa.struct([("x", pa.string())])
    write_deltalake(path, pa.table({"x": ["z"], "s": pa.array([{"x": "a"}], st)}))
    assert DeltaSource(path, where="s.x = 'a'").snapshot().table.num_rows == 1
