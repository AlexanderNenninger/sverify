"""Files that a `from_files` source has read are removed, such as moved to an
archive: a restarted node goes on from its stored rows, and stops where it
needs what the files held (#5612, ruling 548)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import ibis
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from ibis import _
from pyarrow.fs import LocalFileSystem

import sverify as sv
from _engines import PROFILED
from sverify import incremental
from sverify._needs import needs_of
from sverify.engine import plan_json, written_plan
from sverify.io import DeltaSink, DeltaSource, from_files
from sverify.nodes import AuditError, SinkKept
from test_own_source_forgot import held

pytest.importorskip("deltalake")
from deltalake import DeltaTable, write_deltalake  # noqa: E402

SCHEMA = pa.schema([("i", pa.int64()), ("g", pa.int64())])
GONE = "1 of the 2 files that events had read are gone (a.parquet)"
BACK = "put them back, and run the job again"


def rows(e: Any) -> Any:
    return e.select("i", "g")


def counts(e: Any) -> Any:
    return e.group_by("g").aggregate(n=e.count())


def late(e: Any) -> Any:
    return e.filter(e.i > 3).select("i")


def top(e: Any) -> Any:
    return e.aggregate(m=e.i.max())


class Drop:
    """A directory with 1 to 3 (group 0) in `a`, and 4 to 6 (group 1) in `b`."""

    def __init__(self, tmp: Path, engine: str, schema: pa.Schema | None = None) -> None:
        self.tmp, self.engine, self.schema = tmp, engine, schema
        (tmp / "drop").mkdir()
        self.put("a", {1: 0, 2: 0, 3: 0})
        self.put("b", {4: 1, 5: 1, 6: 1})

    def put(self, name: str, ids: dict[int, int]) -> None:
        table = pa.table({"i": list(ids), "g": list(ids.values())}, schema=SCHEMA)
        path = self.tmp / "drop" / f"{name}.parquet"
        path.parent.mkdir(exist_ok=True)
        pq.write_table(table, path)

    def remove(self, *names: str) -> None:
        for name in names:
            (self.tmp / "drop" / f"{name}.parquet").unlink()

    def job(self, *nodes: Any) -> list[Any]:
        """Each run of a job builds its nodes, over one source."""
        source = from_files(str(self.tmp / "drop"), name="events", schema=self.schema)
        return [source.pipe(n).write(DeltaSink(str(self.tmp / n.__name__))) for n in nodes]

    def run(self, node: Any, **kw: Any) -> str:
        (built,) = self.job(node)
        return str(built.refresh(engine=self.engine, **kw).nodes[0].started)

    def held(self, node: Any) -> list[tuple[Any, ...]]:
        return held(self.tmp / node.__name__)


@pytest.fixture(params=PROFILED)
def engine(request: pytest.FixtureRequest) -> str:
    """Named `engine`, so `_suite.backend` marks each case with its engine."""
    return request.param


@pytest.fixture
def drop(tmp_path: Path, engine: str) -> Drop:
    return Drop(tmp_path, engine)


@pytest.mark.parametrize("node", [rows, counts, late, top])
def test_the_rows_stay(drop: Drop, node: Any) -> None:
    drop.run(node)
    before = drop.held(node)
    drop.remove("a")
    started = drop.run(node)
    assert started.startswith("resumed")
    assert f"{GONE}, and what was computed from them stays" in started
    assert drop.held(node) == before


def test_a_new_file_goes_on(drop: Drop) -> None:
    drop.run(rows)
    drop.remove("a")
    drop.put("c", {7: 0})
    assert drop.run(rows).startswith("resumed")
    assert [r[0] for r in drop.held(rows)] == [1, 2, 3, 4, 5, 6, 7]


def test_a_group_stops_where_it_lost_rows(drop: Drop) -> None:
    drop.run(counts)
    drop.remove("a")
    drop.put("c", {7: 1})
    drop.run(counts)
    assert drop.held(counts) == [(0, 3), (1, 4)]
    drop.put("d", {8: 0})
    with pytest.raises(SinkKept) as e:
        drop.run(counts)
    assert "1 of the 4 files that events had read are gone (a.parquet)" in str(e.value)
    assert BACK in str(e.value)
    assert drop.held(counts) == [(0, 3), (1, 4)]


def test_a_file_that_comes_back(drop: Drop) -> None:
    drop.run(counts)
    drop.remove("a")
    drop.run(counts)
    drop.put("a", {1: 0, 2: 0, 3: 0})
    drop.put("c", {7: 0})
    started = drop.run(counts, audit=True)
    assert started.startswith("resumed") and "gone" not in started
    assert drop.held(counts) == [(0, 4), (1, 3)]


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("schema", [SCHEMA, None], ids=["declared", "found"])
def test_no_file_is_left(tmp_path: Path, engine: str, schema: pa.Schema | None) -> None:
    drop = Drop(tmp_path, engine, schema)
    drop.run(rows)
    before = drop.held(rows)
    drop.remove("a", "b")
    if schema is None:
        with pytest.raises(ValueError, match="give the source schema="):
            drop.run(rows)
    else:
        assert "2 of the 2 files that events had read are gone" in drop.run(rows)
    assert drop.held(rows) == before
    drop.put("c", {7: 0})
    assert drop.run(rows).startswith("resumed")
    assert drop.held(rows) == [*before, (7, 0)]


@pytest.mark.parametrize("restart", [False, True])
def test_an_audit_names_the_files(drop: Drop, restart: bool) -> None:
    (node,) = drop.job(rows)
    node.refresh(engine=drop.engine)
    before = drop.held(rows)
    drop.remove("a")
    if restart:
        (node,) = drop.job(rows)
    with pytest.raises(AuditError) as e:
        node.refresh(engine=drop.engine, audit=True)
    assert GONE in str(e.value) and BACK in str(e.value)
    assert drop.held(rows) == before


def behind(drop: Drop, node: Any, group: int) -> Any:
    """`late` is a read behind `node`, so after a restart the source stands at
    a read that isn't `node`'s. A file is gone by then, and one is new."""
    first, second = drop.job(late, node)
    first.refresh(engine=drop.engine)
    drop.put("c", {7: 1})
    second.refresh(engine=drop.engine)
    drop.remove("a")
    drop.put("d", {8: group})
    first, second = drop.job(late, node)
    first.refresh(engine=drop.engine)
    return second


@pytest.mark.parametrize("node, group", [(rows, 0), (counts, 1)])
def test_a_node_at_another_read_catches_up(drop: Drop, node: Any, group: int) -> None:
    second = behind(drop, node, group)
    assert "caught up from its own record" in str(second.refresh(engine=drop.engine))
    want = [(0, 3), (1, 5)] if node is counts else 8
    got = drop.held(node)
    assert (got if node is counts else len(got)) == want


def test_a_node_at_another_read_stops_until_the_file_is_back(drop: Drop) -> None:
    second = behind(drop, counts, 0)
    with pytest.raises(SinkKept) as e:
        second.refresh(engine=drop.engine)
    assert "1 of the 3 files that events had read are gone (a.parquet)" in str(e.value)
    assert BACK in str(e.value)
    assert drop.held(counts) == [(0, 3), (1, 4)]
    drop.put("a", {1: 0, 2: 0, 3: 0})
    drop.run(counts)
    assert drop.held(counts) == [(0, 4), (1, 4)]


@pytest.mark.parametrize("node", [rows, counts])
def test_a_file_that_only_this_node_read_is_not_forgotten(drop: Drop, node: Any) -> None:
    """The first node is behind, and so is the source that it restores: with that
    source's list, `node` would read the file again when it comes back."""
    first, second = drop.job(late, node)
    first.refresh(engine=drop.engine)
    drop.put("c", {7: 1})
    second.refresh(engine=drop.engine)
    before = drop.held(node)
    drop.remove("c")
    drop.put("d", {8: 0})
    first, second = drop.job(late, node)
    first.refresh(engine=drop.engine)
    with pytest.raises(SinkKept, match=r"c\.parquet"):
        second.refresh(engine=drop.engine)
    assert drop.held(node) == before
    drop.put("c", {7: 1})
    for n in drop.job(late, node):
        n.refresh(engine=drop.engine)
    assert drop.held(node) == ([(0, 4), (1, 4)] if node is counts else [*before, (8, 0)])
    assert drop.held(late) == [(4,), (5,), (6,), (7,), (8,)]


def groups_of(e: Any) -> Any:
    return e.select("g")


def odd(e: Any) -> Any:
    return e.filter(e.i % 2 == 1).select("i", "g")


@pytest.mark.parametrize("node, want", [(rows, 7), (odd, 4), (groups_of, 7)])
def test_a_file_that_only_this_node_read_comes_back(drop: Drop, node: Any, want: int) -> None:
    """Its rows are stored once, whether or not a refresh ran while it was gone."""
    first, second = drop.job(late, node)
    first.refresh(engine=drop.engine)
    drop.put("c", {7: 1})
    second.refresh(engine=drop.engine)
    before = drop.held(node)
    assert len(before) == want
    drop.remove("c")
    first, second = drop.job(late, node)
    first.refresh(engine=drop.engine)
    try:
        second.refresh(engine=drop.engine)
    except SinkKept as e:
        assert "c.parquet" in str(e)
    assert drop.held(node) == before
    drop.put("c", {7: 1})
    for _again in range(2):
        drop.run(node)
        assert drop.held(node) == before


@pytest.mark.parametrize("node", [late, counts])
@pytest.mark.parametrize("back", [True, False])
def test_a_file_that_went_before_a_node_read_it_stops_that_node(
    drop: Drop, node: Any, back: bool
) -> None:
    """The source counts it as read, for the node before: it wouldn't be read
    when it comes back, and nothing would say so."""

    def held_with(*new: int) -> bool:
        """Whether `node` has `a`, `b` and the `new` events of group 1, each once."""
        if node is counts:
            return drop.held(node) == [(0, 3), (1, 3 + len(new))]
        return drop.held(node) == [(i,) for i in (4, 5, 6, *new)]

    first, second = drop.job(rows, node)
    second.refresh(engine=drop.engine)
    drop.put("c", {7: 1})
    first.refresh(engine=drop.engine)
    drop.remove("c")
    first, second = drop.job(rows, node)
    first.refresh(engine=drop.engine)
    with pytest.raises(SinkKept, match=r"had events read c\.parquet, which is gone"):
        second.refresh(engine=drop.engine)
    assert held_with()
    if back:
        drop.put("c", {7: 1})
        for _again in range(2):
            for n in drop.job(rows, node):
                n.refresh(engine=drop.engine)
            assert held_with(7)
    else:  # a source of its own
        drop.put("d", {8: 1})
        drop.run(node)
        assert held_with(8)
        drop.put("c", {7: 1})
        for _again in range(2):  # new to this node, and read once
            drop.run(node)
            assert held_with(7, 8)


@pytest.mark.parametrize("node, reads", [(rows, 1), (counts, 1), (rows, 2), (counts, 2)])
def test_a_file_that_goes_between_two_nodes(drop: Drop, node: Any, reads: int) -> None:
    """The process read `c` for the first node, so the second has its rows from
    it, whether its own record has the file (`reads` 2) or not."""
    first, second = drop.job(late, node)
    second.refresh(engine=drop.engine)
    first.refresh(engine=drop.engine)
    drop.put("c", {7: 1})
    if reads == 2:
        second.refresh(engine=drop.engine)
    first, second = drop.job(late, node)
    first.refresh(engine=drop.engine)
    drop.remove("c")
    try:
        second.refresh(engine=drop.engine)
    except SinkKept as e:
        assert BACK in str(e)
    drop.put("c", {7: 1})
    for _again in range(2):
        for n in drop.job(late, node):
            n.refresh(engine=drop.engine)
        assert drop.held(node) == (
            [(0, 3), (1, 4)] if node is counts else [(i, int(i > 3)) for i in range(1, 8)]
        )


def moved(drop: Drop, how: str) -> None:
    at = drop.tmp / "drop"
    if how == "renamed":
        (at / "a.parquet").rename(at / "z.parquet")
    elif how == "to a sibling":
        (at / "2027").mkdir()
        (at / "2026" / "p.parquet").rename(at / "2027" / "p.parquet")
    else:
        both = pa.concat_tables([pq.read_table(at / f"{n}.parquet") for n in "ab"])
        pq.write_table(both, at / "ab.parquet")
        drop.remove("a", "b")


MOVES = {"renamed": 1, "to a sibling": 1, "merged": 2}
COUNTS_AS_BOTH = "renamed or moved inside the directory counts as both, and its rows are stored a"


@pytest.mark.parametrize("running", [False, True])
@pytest.mark.parametrize("how", MOVES)
def test_a_file_moved_inside_the_directory_is_read_again(
    drop: Drop, how: str, running: bool
) -> None:
    """The stated limit: it can't be told from a file that was removed and a new
    one. The report says so, once."""
    drop.put("2026/p", {10: 0, 11: 0, 12: 0})
    (node,) = drop.job(rows)
    node.refresh(engine=drop.engine)
    moved(drop, how)
    if not running:
        (node,) = drop.job(rows)
    said = str(node.refresh(engine=drop.engine).nodes[0].started)
    assert f"{MOVES[how]} of the 3 files that events had read are gone (" in said
    assert f"1 other file(s) are new. A file that was {COUNTS_AS_BOTH}" in said
    assert ("2027/p.parquet has the name of " in said) == (how == "to a sibling")
    assert len(drop.held(rows)) == 9 + 3 * MOVES[how]
    drop.put("e", {9: 1})
    assert COUNTS_AS_BOTH not in str(node.refresh(engine=drop.engine).nodes[0].started)


@pytest.mark.parametrize("node", [rows, counts])
@pytest.mark.parametrize("running", [False, True])
def test_a_file_archived_in_a_subfolder_stops(drop: Drop, node: Any, running: bool) -> None:
    (built,) = drop.job(node)
    built.refresh(engine=drop.engine)
    before, at = drop.held(node), drop.tmp / "drop"
    (at / "archive").mkdir()
    (at / "a.parquet").rename(at / "archive" / "a.parquet")
    if not running:
        (built,) = drop.job(node)
    for _again in range(2):  # it stays stopped
        with pytest.raises(SinkKept) as e:
            built.refresh(engine=drop.engine)
        assert f"has read {at}/a.parquet, which is gone, and {at}/archive/a.parquet is new" in str(
            e.value
        )
        assert drop.held(node) == before
    (at / "archive" / "a.parquet").rename(drop.tmp / "a.parquet")
    drop.put("c", {7: 1})
    built.refresh(engine=drop.engine)
    assert len(drop.held(node)) == (2 if node is counts else 7)


def test_a_new_file_of_the_same_name_in_a_sibling_folder_goes_on(drop: Drop) -> None:
    drop.put("2026/p", {10: 0})
    drop.run(rows)
    drop.remove("2026/p")
    drop.put("2027/p", {11: 0})
    assert drop.run(rows).startswith("resumed")
    assert len(drop.held(rows)) == 8


def test_a_subfolder_that_an_earlier_run_read_goes_on(drop: Drop) -> None:
    drop.put("archive/a", {1: 0, 2: 0, 3: 0})
    drop.run(rows)
    drop.remove("a")
    drop.put("c", {7: 1})
    assert drop.run(rows).startswith("resumed")
    assert len(drop.held(rows)) == 10


def test_an_audit_finds_a_file_moved_inside_the_directory(drop: Drop) -> None:
    drop.run(rows)
    moved(drop, "renamed")
    drop.run(rows)
    with pytest.raises(AuditError):
        drop.run(rows, audit=True)


FORMS: dict[str, Any] = {
    "path": lambda at: {"path": str(at)},
    "slash": lambda at: {"path": f"{at}/"},
    "uri": lambda at: {"path": at.as_uri()},
    "filesystem": lambda at: {"path": str(at), "filesystem": LocalFileSystem()},
}


@pytest.mark.parametrize("form", FORMS)
def test_a_directory_that_moved_stops(tmp_path: Path, form: str) -> None:
    drop = Drop(tmp_path, "duckdb")

    def run(at: Path, form: str = form) -> str:
        source = from_files(**FORMS[form](at), name="events")
        node = source.pipe(rows).write(DeltaSink(str(tmp_path / "rows")))
        return str(node.refresh(engine="duckdb").nodes[0].started)

    old, new = tmp_path / "drop", tmp_path / "mount" / "drop"
    run(old)
    new.parent.mkdir()
    old.rename(new)
    with pytest.raises(SinkKept) as e:
        run(new)
    assert f"reads the directory {new}, and a sink was computed from the files in {old}. " in str(
        e.value
    )
    assert "A relative path is read from the working directory" in str(e.value)
    assert len(drop.held(rows)) == 6
    new.rename(old)
    for spelled in FORMS:  # one directory, however it is written
        assert run(old, spelled).startswith("resumed")
    assert len(drop.held(rows)) == 6


@pytest.mark.parametrize("old, new", [("drop", "drop2"), ("drop2", "drop")])
def test_a_directory_whose_name_begins_as_the_other_is_another(
    tmp_path: Path, old: str, new: str
) -> None:
    for name in (old, new):
        (tmp_path / name).mkdir()
        pq.write_table(pa.table({"i": [1]}), tmp_path / name / "a.parquet")

    def run(name: str) -> None:
        source = from_files(str(tmp_path / name), name="events")
        source.pipe(top).write(DeltaSink(str(tmp_path / "top"))).refresh(engine="duckdb")

    run(old)
    with pytest.raises(SinkKept, match=f"reads the directory .*/{new}, .* files in .*/{old}\\."):
        run(new)


def table(name: str, **columns: str) -> Any:
    return ibis.table(columns, name=name)


CON: Any = None  # the plan needs no connection
E = table("e", i="int64", g="int64", v="int64")
D = table("d", j="int64", g="int64")
X = table("x", k="int64", g="int64")
BY = E.group_by("g")
RANKED = E.mutate(r=ibis.row_number().over(group_by="g", order_by="v"))
JOIN, HIDDEN, MEASURE = "a join needs", "a group that isn't stored", "measure"
NEEDS: dict[str, tuple[Any, str, str | None]] = {
    # The view, the table that a batch changes, and why it stops with a file of e gone.
    "projection": (E.select("i"), "e", None),
    "filter": (E.filter(E.v > 1), "e", None),
    "distinct": (E.select("g").distinct(), "e", None),
    "filter of a distinct": (E.select("g").distinct().filter(lambda t: t.g > 1), "e", None),
    "carried": (BY.aggregate(n=E.count(), s=E.v.sum(), a=E.v.min(), b=E.v.max()), "e", None),
    "distinct count": (BY.aggregate(n=E.v.nunique()), "e", None),
    "filter by a key": (BY.aggregate(n=E.count()).filter(lambda t: t.g > 1), "e", None),
    "window": (RANKED, "e", None),
    "top": (E.order_by("v").limit(3), "e", None),
    "union": (E.select("g").union(D.select("g")), "d", None),
    "join, own side": (E.join(D, "g"), "e", None),
    "join": (E.join(D, "g"), "d", JOIN),
    "left join": (D.left_join(E, "g"), "d", JOIN),
    "left join, other side": (E.left_join(D, "g"), "d", JOIN),
    "outer join": (E.outer_join(D, "g"), "d", JOIN),
    "semi join": (E.semi_join(D, "g"), "d", JOIN),
    "anti join": (D.anti_join(E, "g"), "d", JOIN),
    "in": (D.filter(D.g.isin(E.g)), "d", JOIN),
    "difference": (D.select("g").difference(E.select("g")), "d", JOIN),
    "self-join": (E.join(E.view(), "g"), "e", JOIN),
    "aggregate of a join": (E.join(D, "g").group_by("j").aggregate(n=_.count()), "d", JOIN),
    "having": (BY.aggregate(n=E.count()).filter(lambda t: t.n < 4), "e", HIDDEN),
    "having, other table": (BY.aggregate(n=E.count()).filter(lambda t: t.n < 4), "d", None),
    "rank": (RANKED.filter(lambda t: t.r == 0), "e", HIDDEN),
    "filter above a window": (
        E.mutate(s=E.v.sum().over(group_by="g")).filter(lambda t: t.v > 0),
        "e",
        HIDDEN,
    ),
    "join above a window": (RANKED.semi_join(D, "g"), "e", HIDDEN),
    "left join above a window": (RANKED.left_join(D, "g"), "e", None),
    "left join, window on the other side": (D.left_join(RANKED, "g"), "e", HIDDEN),
    "outer join, own side": (E.outer_join(D, "g"), "e", None),
    "anti join of a window": (D.anti_join(RANKED, "g"), "e", HIDDEN),
    "limit above a window": (RANKED.order_by("i").limit(3), "e", HIDDEN),
    "window above a filter": (
        E.filter(E.v > 0).mutate(r=ibis.row_number().over(group_by="g", order_by="v")),
        "e",
        None,
    ),
    "scalar": (E.filter(E.v > E.v.mean().as_scalar()), "e", JOIN),
    "scalar of another table": (D.filter(D.j > E.v.mean().as_scalar()), "d", JOIN),
    "scalar, own side": (E.filter(E.v > D.j.mean().as_scalar()), "d", JOIN),
    "scalar column": (D.mutate(m=E.v.mean().as_scalar()), "d", JOIN),
    "join above an in": (
        D.filter(D.g.isin(E.g)).join(X, "g"),
        "x",
        JOIN,
    ),
    "top by a sum": (
        BY.aggregate(s=E.v.sum()).order_by(_.s.desc()).select("g").limit(3),
        "e",
        HIDDEN,
    ),
    "largest group": (BY.aggregate(n=E.count()).aggregate(m=_.n.max()), "e", HIDDEN),
    "join on a count": (
        (c := BY.aggregate(n=E.count())).join(D, c.n == D.j).select("n"),
        "e",
        HIDDEN,
    ),
    "offset": (E.order_by("v").limit(3, offset=1), "e", HIDDEN),
    "average": (BY.aggregate(a=E.v.mean()), "e", MEASURE),
    "median": (BY.aggregate(a=E.v.median()), "e", MEASURE),
    "largest by": (BY.aggregate(i=E.i.argmax(E.v)), "e", MEASURE),
    "mode": (BY.aggregate(m=E.v.mode()), "e", MEASURE),
    "variance": (BY.aggregate(m=E.v.var()), "e", MEASURE),
    "comparison of a sum": (
        BY.aggregate(s=E.v.sum()).select("g", big=_.s > 4),
        "e",
        MEASURE,
    ),
    "ratio": (BY.aggregate(a=E.v.sum() / E.count()), "e", MEASURE),
    "ratio beside its parts": (
        BY.aggregate(s=E.v.sum(), n=E.count()).mutate(a=_.s / _.n),
        "e",
        None,
    ),
    "count without its key": (BY.aggregate(n=E.count()).select("n"), "e", MEASURE),
}


@pytest.mark.parametrize("case", NEEDS)
def test_what_a_view_needs_of_a_removed_file(case: str) -> None:
    view, changed, want = NEEDS[case]
    needs = needs_of(written_plan(plan_json(CON, view)))
    why = needs.refused({"e"}, {changed}, ())
    if why is None and needs.measured({"e"}, {changed}):
        why = MEASURE
    assert why is None if want is None else want in str(why)
    # Nothing is needed where no file is gone.
    every = {"d", "e", "x"}
    assert needs.refused((), every, every) is None
    assert not needs.measured((), every)


@pytest.mark.parametrize(
    "view",
    [
        BY.aggregate(m=E.v.min()),
        BY.aggregate(m=E.v.sum()),
        E.select("g").distinct(),
        E.order_by("v").limit(3),
        E.select("g").union(D.select("g"), distinct=True),
    ],
)
def test_a_delete_may_bring_a_removed_row_back(view: Any) -> None:
    needs = needs_of(written_plan(plan_json(CON, view)))
    assert needs.refused({"e"}, {"e"}, ()) is None
    assert needs.refused({"e"}, {"e"}, {"e"}) is not None


def test_a_plan_that_cannot_be_read_needs_everything() -> None:
    read = {"read": {"namedTable": {"names": ["e"]}}}
    plan = {"relations": [{"root": {"input": {"expand": {"input": read}}}}]}
    assert HIDDEN in str(needs_of(json.dumps(plan)).refused({"e"}, {"e"}, ()))


def paired(e: Any, d: Any) -> Any:
    return e.inner_join(d, "g").select("i", "j", "g")


def outer_left(e: Any, d: Any) -> Any:
    return e.left_join(d, "g").select("i", "j", "g")


def has_event(e: Any, d: Any) -> Any:
    return d.semi_join(e, "g").select("j")


class Two(Drop):
    """Beside the events, a directory of groups, each file with one row."""

    def group(self, j: int, g: int) -> Path:
        path = self.tmp / "groups" / f"{j}.parquet"
        path.parent.mkdir(exist_ok=True)
        schema = pa.schema([("j", pa.int64()), ("g", pa.int64())])
        pq.write_table(pa.table({"j": [j], "g": [g]}, schema=schema), path)
        return path

    def pair(self, node: Any) -> Any:
        events = from_files(str(self.tmp / "drop"), name="events", schema=self.schema)
        groups = from_files(str(self.tmp / "groups"), name="groups")
        step: Any = sv.transform(requires={"e": [], "d": []})(node)
        return step(events, groups).write(DeltaSink(str(self.tmp / node.__name__)))


@pytest.fixture
def two(tmp_path: Path, engine: str) -> Two:
    return Two(tmp_path, engine)


def stops_until_back(two: Two, node: Any, put_back: Any, missing: str) -> None:
    before = two.held(node)
    for _again in range(2):
        with pytest.raises(SinkKept) as e:
            two.pair(node).refresh(engine=two.engine)
        assert missing in str(e.value) and BACK in str(e.value)
        assert two.held(node) == before
    put_back()
    two.pair(node).refresh(engine=two.engine)


def test_a_join_stops_where_the_partner_of_a_removed_row_arrives(two: Two) -> None:
    """The events of group 0 had no partner, so no stored row shows them."""
    two.group(1, 1)
    two.pair(paired).refresh(engine=two.engine)
    two.remove("a")
    two.pair(paired).refresh(engine=two.engine)  # nothing new
    two.put("c", {7: 1})
    two.pair(paired).refresh(engine=two.engine)  # its own side reads the other whole
    two.group(2, 0)
    back = lambda: two.put("a", {1: 0, 2: 0, 3: 0})  # noqa: E731
    stops_until_back(two, paired, back, "a.parquet")
    partners = {i: j for i, j, _g in two.held(paired)}
    assert partners == {1: 2, 2: 2, 3: 2, 4: 1, 5: 1, 6: 1, 7: 1}


def test_a_left_join_stops_where_a_removed_partner_is_needed(two: Two) -> None:
    """Group 5 has no event yet, so nothing stored shows it: a new event of it
    would get a NULL."""
    two.group(1, 1)
    lost = two.group(2, 5)
    two.pair(outer_left).refresh(engine=two.engine)
    lost.unlink()
    two.put("c", {7: 5})
    stops_until_back(two, outer_left, lambda: two.group(2, 5), "2.parquet")
    assert (7, 2, 5) in two.held(outer_left)


def test_a_semi_join_without_its_key_stops_where_rows_differ(two: Two) -> None:
    """Group 1's event was removed. A new one would store the group again."""
    two.group(1, 0)
    two.pair(has_event).refresh(engine=two.engine)
    two.remove("a")
    two.put("c", {7: 0})
    back = lambda: two.put("a", {1: 0, 2: 0, 3: 0})  # noqa: E731
    stops_until_back(two, has_event, back, "a.parquet")
    assert two.held(has_event) == [(1,)]


def over_all(e: Any, d: Any) -> Any:
    return e.filter(e.i > d.j.max().as_scalar()).select("i")


def test_a_comparison_with_a_maximum_stops_where_its_table_lost_a_file(two: Two) -> None:
    """The maximum is 10 with both files, and 2 with the one that is left."""
    two.group(2, 0)
    lost = two.group(10, 0)
    two.pair(over_all).refresh(engine=two.engine)
    assert two.held(over_all) == []
    lost.unlink()
    two.put("c", {7: 0, 12: 0})
    stops_until_back(two, over_all, lambda: two.group(10, 0), "10.parquet")
    assert two.held(over_all) == [(12,)]


def test_a_running_job_holds_the_rows_it_read(two: Two) -> None:
    two.group(1, 1)
    running = two.pair(paired)
    running.refresh(engine=two.engine)
    two.remove("a")
    two.group(2, 0)
    running.refresh(engine=two.engine)
    assert len(two.held(paired)) == 6


def largest(e: Any) -> Any:
    return e.group_by("g").aggregate(n=e.count()).aggregate(m=ibis._.n.max())


def mean(e: Any) -> Any:
    return e.group_by("g").aggregate(m=e.i.mean())


@pytest.mark.parametrize(
    "node, lost, more, want",
    [
        (paired, {7: 5}, {}, [(7, 1, 5)]),  # no partner yet
        (largest, {7: 2, 8: 2}, {9: 2, 10: 2}, [(4,)]),  # below the maximum of 3
        (mean, {7: 0, -3: 0}, {14: 0}, [(0, 4.0), (1, 5.0)]),  # with the mean of its group
    ],
)
def test_a_removed_file_that_no_stored_row_shows_is_not_forgotten(
    two: Two, node: Any, lost: dict[int, int], more: dict[int, int], want: list[Any]
) -> None:
    """Only `node` read the file, and `late` is refreshed first after the restart, so the
    source is at a read without it. The stored rows agree with the files that are left."""

    def job() -> tuple[Any, Any]:
        events = from_files(str(two.tmp / "drop"), name="events", schema=SCHEMA)
        groups = from_files(str(two.tmp / "groups"), name="groups")
        step: Any = sv.transform(requires={"e": [], "d": []})(node) if node is paired else None
        built = events.pipe(node) if step is None else step(events, groups)
        sinks = [DeltaSink(str(two.tmp / n.__name__)) for n in (late, node)]
        return events.pipe(late).write(sinks[0]), built.write(sinks[1])

    def refresh(*nodes: Any) -> None:
        for n in nodes:
            n.refresh(engine=two.engine)

    two.group(0, 9)
    refresh(*job())
    two.put("c", lost)
    refresh(job()[1])
    before = two.held(node)
    two.remove("c")
    first, second = job()
    refresh(first)
    with pytest.raises(SinkKept, match=r"c\.parquet.*source object of its own") as e:
        refresh(second)
    assert BACK in str(e.value) and two.held(node) == before
    two.put("c", lost)
    refresh(*job())
    two.group(1, 5)
    if more:
        two.put("d", more)
    refresh(*job())
    assert two.held(node) == want


def matched(e: Any, d: Any) -> Any:
    return e.semi_join(d, "g").select("i", "g")


def both(e: Any, d: Any) -> Any:
    return e.select("i", "g").union(d.select(i="j", g="g"))


@pytest.mark.parametrize("cause", ["sverify changed", "vacuumed", "created again"])
@pytest.mark.parametrize("node", [matched, both])
def test_a_recompute_nobody_asked_for_needs_the_removed_file(
    two: Two, node: Any, cause: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The stored rows of `matched` don't show that the file is gone, and all of `both` are
    computed again where the changes of `groups` can't be read. Each stop names the file."""

    def group(j: int, g: int, mode: Any) -> None:
        schema = pa.schema([("j", pa.int64()), ("g", pa.int64())])
        write_deltalake(
            two.tmp / "deltas", pa.table({"j": [j], "g": [g]}, schema=schema), mode=mode
        )

    def refresh() -> None:
        events = from_files(str(two.tmp / "drop"), name="events", schema=SCHEMA)
        groups = DeltaSource(str(two.tmp / "deltas"), name="groups")
        step: Any = sv.transform(requires={"e": [], "d": []})(node)
        sink = DeltaSink(str(two.tmp / node.__name__))
        step(events, groups).write(sink).refresh(engine=two.engine)

    group(0, 0, "error")
    two.put("c", {7: 5})
    refresh()
    before = two.held(node)
    two.remove("c")
    if cause == "created again":
        shutil.rmtree(two.tmp / "deltas")
        group(0, 0, "error")
    elif cause == "vacuumed":
        group(0, 0, "overwrite")
        DeltaTable(two.tmp / "deltas").vacuum(0, dry_run=False, enforce_retention_duration=False)
    else:
        changes = (*incremental.MEANING_CHANGES, "#0")
        monkeypatch.setattr(incremental, "MEANING_CHANGES", changes)
    with pytest.raises(SinkKept) as e:
        refresh()
    assert "c.parquet" in str(e.value) and BACK in str(e.value)
    assert two.held(node) == before
    two.put("c", {7: 5})
    refresh()
    assert two.held(node) == before
    group(1, 5, "append")
    refresh()
    assert two.held(node) == sorted([*before, (7, 5) if node is matched else (1, 5)])


def small(e: Any) -> Any:
    return e.group_by("g").aggregate(n=e.count()).filter(lambda t: t.n < 3)


def test_a_group_that_a_filter_hid_stops(drop: Drop) -> None:
    """Both groups have three rows, so neither is stored."""
    drop.run(small)
    drop.remove("a")
    drop.put("c", {7: 0})
    with pytest.raises(SinkKept, match="a filter, a limit or another aggregate"):
        drop.run(small)
    assert drop.held(small) == []
    drop.put("a", {1: 0, 2: 0, 3: 0})
    drop.run(small)
    assert drop.held(small) == []


def average(e: Any) -> Any:
    return e.group_by("g").aggregate(a=(e.g * 2).mean())


def share(e: Any) -> Any:
    return e.select("i", a=e.i.mean().over(group_by=e.g))


def above(e: Any) -> Any:
    return e.mutate(n=e.count().over(group_by=e.g)).filter(lambda t: t.i > 3).select("i", "n")


@pytest.mark.parametrize("node", [share, above])
def test_a_window_stops_where_its_partition_lost_rows(drop: Drop, node: Any) -> None:
    """`share` doesn't have the partition's key; `above` hides the removed rows."""
    drop.run(node)
    before = drop.held(node)
    drop.remove("a")
    drop.put("c", {7: 0})
    with pytest.raises(SinkKept, match=BACK):
        drop.run(node)
    assert drop.held(node) == before
    drop.put("a", {1: 0, 2: 0, 3: 0})
    drop.run(node)
    assert drop.held(node)[-1] == ((7, 3.25) if node is share else (7, 4))


def test_an_average_stops_where_its_group_is_touched(drop: Drop) -> None:
    """A removed row leaves the average of a constant as it is, so comparing the
    stored value says nothing of the number of rows. A new group goes on."""
    drop.run(average)
    drop.put("x", {10: 1})
    drop.run(average)
    drop.remove("x")
    drop.put("c", {7: 2})
    drop.run(average)
    assert drop.held(average) == [(0, 0.0), (1, 2.0), (2, 4.0)]
    drop.put("d", {8: 1})
    with pytest.raises(SinkKept, match="an average, a median"):
        drop.run(average)
    drop.put("x", {10: 1})
    drop.run(average)
    assert drop.held(average) == [(0, 0.0), (1, 2.0), (2, 4.0)]


def test_a_view_in_sql_stops_too(drop: Drop) -> None:
    def job() -> Any:
        source = from_files(str(drop.tmp / "drop"), name="events")
        query = "SELECT g, count(*) AS n FROM events GROUP BY g HAVING count(*) < 3"
        return source.pipe(sv.sql(query)).write(DeltaSink(str(drop.tmp / "small")))

    job().refresh(engine=drop.engine)
    drop.remove("a")
    drop.put("c", {7: 0})
    with pytest.raises(SinkKept, match="a filter, a limit or another aggregate"):
        job().refresh(engine=drop.engine)
    assert drop.held(small) == []


def test_a_directory_that_is_gone_is_named(drop: Drop) -> None:
    drop.run(rows)
    (drop.tmp / "drop").rename(drop.tmp / "elsewhere")
    with pytest.raises(FileNotFoundError, match=r"events: the directory .*drop, which the source"):
        drop.run(rows)


def test_other_sources_say_nothing_of_it(tmp_path: Path) -> None:
    from sverify.io import from_query

    source = from_query(lambda since: None, cursor_on="i", name="e", schema=SCHEMA)
    assert source._gone(["a"]) == ""
