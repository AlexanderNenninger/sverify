"""A column added to a source table that a node doesn't read isn't a changed
plan: the node resumes, and rows that another source has purged stay (#5793)."""

import json

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from _engines import DUCKDB_POLARS
from sverify._plan_read import without_last
from sverify.engine import written_plan
from sverify.errors import SinkKept
from sverify.ibis_substrait import to_substrait_json
from sverify.incremental import MEANING_CHANGES, plan_digest, unseen_changes
from sverify.io import DeltaSink, from_query


def _plans(added: dict[str, str], more: dict[str, str]) -> dict[str, ibis.Table]:
    e = ibis.table({"k": "int64", "v": "float64", **more}, name="events")
    t = ibis.table({"x": "int64", "y": "int64", **added}, name="names")
    j = e.join(t, e.k == t.x)
    last = ibis.row_number().over(group_by="x", order_by="y")
    return {
        "select": t.select("x", "y"),
        "swapped": t.select("y", "x"),
        "computed": t.select(z=t.x + t.y),
        "filter": t.filter(t.y > 1).select("x"),
        "join": j.select("k", "y"),
        "join, filter": j.filter(j.y > 1).select("k", "y"),
        "left join": e.left_join(t, e.k == t.x).select("k", "y"),
        "semi join": e.semi_join(t, e.k == t.x).select("k", "v"),
        "anti join": e.anti_join(t, e.k == t.x).select("k", "v"),
        "cross join": e.cross_join(t).select("k", "x"),
        "isin": e.filter(e.k.isin(t.x)).select("k"),
        "twice": t.join(t.view(), "x").select("x", "y"),
        "aggregate": t.filter(t.y > 1).group_by("x").aggregate(s=t.y.sum(), n=ibis._.count()),
        "count": t.aggregate(n=t.count()),
        "compared to a maximum": e.filter(e.k == t.x.max()).select("k"),
        "window": t.mutate(r=last).select("x", "r"),
        "union": t.select("x").union(e.select(x="k")),
        "distinct": t.select("x").distinct(),
        "difference": t.select("x").difference(e.select(x="k")),
        "as-of join": e.asof_join(t, e.k >= t.x).select("k", "y"),
        "limit": t.order_by("y").limit(1).select("x"),
    }


ADDED = {
    "one": ({"note": "string"}, {}),
    "a struct and one": ({"s": "struct<a: int64, b: struct<c: string>>", "d": "date"}, {}),
    "in both tables": ({"note": "string"}, {"w": "int64", "u": "string"}),
}


def _digest(expr: ibis.Table) -> tuple[str, str]:
    plan = written_plan(to_substrait_json(expr))
    return plan, plan_digest(plan)


@pytest.mark.parametrize("name", list(_plans({}, {})))
@pytest.mark.parametrize("added", list(ADDED))
def test_the_plan_is_the_one_from_before_the_columns(name: str, added: str) -> None:
    _, before = _digest(_plans({}, {})[name])
    plan, _ = _digest(_plans(*ADDED[added])[name])
    if (name, added) == ("as-of join", "in both tables"):
        # It numbers the matches of each left row, so it reads all its columns.
        assert unseen_changes(before, plan, "portable") is None
        return
    assert unseen_changes(before, plan, "portable") == ()
    assert unseen_changes(before, plan, "duckdb") is None


@pytest.mark.parametrize("name", list(_plans({}, {})))
def test_another_query_is_another_plan(name: str) -> None:
    """Of the queries above, none is taken for another."""
    plan, _ = _digest(_plans(*ADDED["one"])[name])
    for other, expr in _plans({}, {}).items():
        same = unseen_changes(_digest(expr)[1], plan, "portable") is not None
        assert same == (other == name), other


@pytest.mark.parametrize("more", [{}, {"note": "string"}])
@pytest.mark.parametrize("landed", range(len(MEANING_CHANGES) + 1))
def test_reordered_columns_are_another_plan(landed: int, more: dict[str, str]) -> None:
    """The digest of a plan over `x, y` isn't that of the plan over `y, x`, also
    as an earlier release wrote it. It says nothing of a job that resumes at a
    version from before the reorder, whose plan is the recorded one (#5712)."""

    def plan(*names: str) -> str:
        t = ibis.table({**dict.fromkeys(names, "int64"), **more}, name="t")
        return written_plan(to_substrait_json(t.select("x", "y")))

    before = plan_digest(plan("x", "y"), MEANING_CHANGES[:landed])
    assert unseen_changes(before, plan("y", "x"), "portable") is None


@pytest.mark.parametrize(
    "query",
    [
        lambda t: t,
        lambda t: t.filter(t.note.notnull()).select("x"),
        lambda t: t.distinct().select("x"),
        lambda t: t.union(t, distinct=True).select("x"),
        lambda t: t.order_by("note").limit(1).select("x"),
        lambda t: t.group_by("note").aggregate(n=t.count()).select("n"),
        lambda t: t.join(ibis.table({"n": "string"}, name="u"), [("note", "n")]).select("x"),
    ],
)
def test_a_column_that_is_read_stays(query) -> None:
    t = ibis.table({"x": "int64", "note": "string"}, name="t")
    given = to_substrait_json(query(t))
    # The written plan has a distinct union as a grouping, the given one as a set.
    for plan in (given, written_plan(given)):
        assert without_last(json.loads(plan), {"t": 1}, bare=True) is None


def _relation(node: dict, kind: str) -> dict:
    """The first relation of `kind` below `node`."""
    while kind not in node:
        (body,) = node.values()
        node = body["input"]
    return node[kind]


@pytest.mark.parametrize("shape", ["emit of a filter", "older groupings"])
def test_an_unknown_shape_counts_as_reading(shape: str) -> None:
    t = ibis.table({"x": "int64", "y": "int64", "note": "string"}, name="t")
    query = t.filter(t.y > 1).group_by("x").aggregate(n=ibis._.count())
    plan = json.loads(written_plan(to_substrait_json(query)))
    assert without_last(plan, {"t": 1}, bare=True) is not None
    root = plan["relations"][0]["root"]["input"]
    if shape == "older groupings":
        aggregate = _relation(root, "aggregate")
        aggregate["groupings"] = [{"groupingExpressions": aggregate.pop("groupingExpressions")}]
    else:
        _relation(root, "filter")["common"] = {"emit": {"outputMapping": [0, 1, 2]}}
    assert without_last(plan, {"t": 1}, bare=True) is None


NAMES = pa.table({"x": pa.array([1, 2], pa.int64()), "y": pa.array([7, 8], pa.int64())})


@sv.transform()
def joined(events, names):
    return events.join(names, events.k == names.x).select("k", "y")


def _delta(root):
    deltalake = pytest.importorskip("deltalake")
    from sverify.io import DeltaSource

    uri = f"{root}/names"
    # Without the feed an append reads the table whole, which stops beside a purged source.
    feed = {"delta.enableChangeDataFeed": "true"}
    deltalake.write_deltalake(uri, NAMES, configuration=feed)

    def add() -> None:
        deltalake.DeltaTable(uri).alter.add_columns(deltalake.Field("note", "string"))

    def append() -> None:
        row = pa.table({"x": [3], "y": [9], "note": ["new"]})
        deltalake.write_deltalake(uri, row, mode="append")

    return lambda: DeltaSource(uri, name="names"), add, append


def _iceberg(root):
    sql = pytest.importorskip("pyiceberg.catalog.sql")
    from pyiceberg.types import StringType

    from sverify.io import IcebergSource

    catalog = sql.SqlCatalog("c", uri=f"sqlite:///{root}/c.db", warehouse=f"file://{root}")
    catalog.create_namespace("db")
    catalog.create_table("db.names", schema=NAMES.schema).append(NAMES)

    def add() -> None:
        with catalog.load_table("db.names").update_schema() as update:
            update.add_column("note", StringType())

    def append() -> None:
        row = pa.table({"x": [3], "y": [9], "note": ["new"]})
        catalog.load_table("db.names").append(row)

    return lambda: IcebergSource(catalog, "db.names", name="names"), add, append, catalog


@pytest.mark.filterwarnings("ignore::DeprecationWarning", "ignore::UserWarning")
@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("table", [_delta, _iceberg])
def test_a_restarted_job_resumes_and_keeps_the_only_copy(tmp_path, table, engine) -> None:
    """In Iceberg the column shows at the first restart, in Delta, where it is
    a version of its own, at the one after."""
    pytest.importorskip("deltalake")
    from sverify.io import DeltaSource

    source, add, append, *_ = table(tmp_path)
    ks = [1, 2]

    def query(k):
        return pa.table({"k": pa.array([x for x in ks if k is None or x > k], pa.int64())})

    def refresh(audit: bool = False):
        events = from_query(query, cursor_on="k", name="events")
        sink = DeltaSink(f"{tmp_path}/out")
        report = joined(events, source()).write(sink).refresh(engine=engine, audit=audit)
        assert "computed" not in str(report).splitlines()[1]
        return report.writes[0].mode

    joined(from_query(query, cursor_on="k", name="events"), source()).write(
        DeltaSink(f"{tmp_path}/out")
    ).refresh(engine=engine)
    add()
    ks.remove(1)
    assert refresh() != "overwrite"
    append()
    ks.append(3)
    assert refresh() != "overwrite"
    assert refresh() == "skipped"
    rows = DeltaSource(f"{tmp_path}/out").snapshot().table.to_pylist()
    assert sorted((r["k"], r["y"]) for r in rows) == [(1, 7), (2, 8), (3, 9)]


@pytest.mark.filterwarnings("ignore::DeprecationWarning", "ignore::UserWarning")
@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_an_unread_column_before_a_read_one_is_a_changed_plan(tmp_path, engine) -> None:
    """The record can't tell it from a changed query. The message names both,
    since the user may have changed nothing."""
    pytest.importorskip("deltalake")
    source, add, _, catalog = _iceberg(tmp_path)
    ks = [1, 2]

    def job():
        def query(k):
            return pa.table({"k": pa.array([x for x in ks if k is None or x > k], pa.int64())})

        events = from_query(query, cursor_on="k", name="events")
        return joined(events, source()).write(DeltaSink(f"{tmp_path}/out"))

    job().refresh(engine=engine)
    add()
    with catalog.load_table("db.names").update_schema() as update:
        update.move_first("note")
    ks.remove(1)
    with pytest.raises(SinkKept, match="the query, or the columns of a table it reads"):
        job().refresh(engine=engine)
    ks.insert(0, 1)
    assert job().refresh(engine=engine).writes[0].mode == "overwrite"
