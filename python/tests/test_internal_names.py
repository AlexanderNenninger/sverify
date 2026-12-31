"""Sinks that sverify 0.12.1 filled with wrong rows for a column named like one of its
own (#5801, #5807, #5870). Neither the plan nor the record shows the name, so the view tells
that it was affected (`IncrementalView.known`, ruling 544, amendment A)."""

from __future__ import annotations

import shutil
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _engines import PROFILED
from _upgrade import load_nodes
from sverify import incremental, odcs
from sverify._scan import Scan
from sverify.incremental import plan_digest
from sverify.openlineage import contract_facet

pytest.importorskip("deltalake")
from deltalake import DeltaTable, write_deltalake  # noqa: E402

from sverify.io import Changes, DeltaSink, DeltaSource, StaticSource  # noqa: E402
from sverify.io._common import drift  # noqa: E402

DATA = Path(__file__).parent / "data" / "internal_names"
CHANGED = "sverify changed what this plan computes"
#: Each affected node, the issue, and the node with the same rows whose names are harmless.
AFFECTED = {
    "hour": ("#5807", "hour_right"),
    "frame": ("#5807", "frame_right"),
    "path": ("#5801", "parts_right"),
    "mapped": ("#5801", "parts_right"),
    "weight": ("#5870", "weight_right"),
}


@pytest.fixture
def nodes() -> Any:
    return load_nodes("internal_names")


@pytest.fixture
def root(tmp_path: Path) -> Path:
    shutil.copytree(DATA / "tables-0.12.1", tmp_path / "t")
    return tmp_path / "t"


def stored(root: Path, name: str) -> list[tuple[Any, ...]]:
    rows = DeltaTable(str(root / name)).to_pyarrow_table().to_pylist()
    return sorted((tuple(r.values()) for r in rows), key=str)


def refresh(nodes: Any, root: Path, name: str, engine: str) -> tuple[str, str]:
    done = nodes.node(name, root).refresh(engine=engine)
    return str(done.nodes[0].started), done.writes[0].mode


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("name", AFFECTED)
def test_an_affected_node_is_computed_again_once(
    nodes: Any, root: Path, name: str, engine: str
) -> None:
    issue, right = AFFECTED[name]
    assert stored(root, name) != stored(root, right)
    started, _ = refresh(nodes, root, name, engine)
    assert CHANGED in started and issue in started
    assert stored(root, name) == stored(root, right)
    started, mode = refresh(nodes, root, name, engine)
    assert started.startswith("resumed") and mode == "skipped"


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("name", sorted({right for _, right in AFFECTED.values()}))
def test_a_node_without_such_a_name_resumes(nodes: Any, root: Path, name: str, engine: str) -> None:
    before = stored(root, name)
    started, mode = refresh(nodes, root, name, engine)
    assert started.startswith("resumed") and mode == "skipped"
    assert stored(root, name) == before


@pytest.mark.parametrize("engine", PROFILED)
def test_a_batch_after_the_recomputation_is_merged(nodes: Any, root: Path, engine: str) -> None:
    """The record keeps that it was done, so new rows need no further recomputation."""
    refresh(nodes, root, "hour", engine)
    write_deltalake(root / "in", nodes.rows([5, 6]), mode="append")
    started, _ = refresh(nodes, root, "hour", engine)
    assert started.startswith("resumed")
    refresh(nodes, root, "hour_right", engine)
    assert stored(root, "hour") == stored(root, "hour_right")


@pytest.mark.parametrize("name", [*AFFECTED, "hour_right"])
def test_a_document_of_a_node_has_its_records_digest(nodes: Any, root: Path, name: str) -> None:
    """Except where the source's partition columns are in the record's."""
    node = nodes.node(name, root)
    node.refresh(engine="duckdb")
    record = node.sink.contract()
    assert record is not None
    assert (node._digest(record.semantics) == record.plan) == (name not in ("path", "mapped"))
    assert not drift(record, node).plan_changed


def test_a_contract_is_exported_without_opening_the_table(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A source with a declared schema needs no credentials and no network."""

    def unreachable(self: DeltaSource, *_: Any) -> Any:
        raise OSError("no route to host")

    monkeypatch.setattr(DeltaSource, "table", unreachable)
    schema = pa.schema({"i": pa.int64(), "FILE": pa.string()})
    source = DeltaSource("s3://nowhere/t", name="t", schema=schema)

    @sv.transform(ensures=[sv.max_rows(10)], requires={"t": [sv.max_rows(10)]})
    def made(t: Any) -> Any:
        return t.select("i", k=t.FILE)

    node = source.pipe(made)
    with pytest.raises(OSError, match="no route"):
        source._partitioned_by()
    assert odcs.export(node)["name"] == node.name
    assert contract_facet(node) is not None


def test_a_source_that_is_partitioned_otherwise_later(
    nodes: Any, root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The record holds #5801's entry, and the table has no such column any more."""
    refresh(nodes, root, "path", "duckdb")
    monkeypatch.setattr(DeltaSource, "_partitioned_by", lambda self, version=None: [])
    started, mode = refresh(nodes, root, "path", "duckdb")
    assert started.startswith("resumed") and mode == "skipped"


def test_a_scan_whose_first_partition_column_is_not_the_file_is_refused() -> None:
    schema = pa.schema({"i": pa.int64(), "p": pa.string()})
    values = pa.table({"p": ["x"], "file": ["a.parquet"]})
    with pytest.raises(ValueError, match="its first column is the file"):
        Scan(("a.parquet",), schema, partitions=values)
    Scan(("a.parquet",), schema, partitions=values.select(["file", "p"]))


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("expired", [False, True], ids=["readable", "expired"])
def test_a_table_that_was_partitioned_by_file_when_it_was_read(
    nodes: Any, root: Path, engine: str, expired: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only the version that the record names shows the column. Where its metadata is gone,
    the node is computed again too."""
    path = str(root / "path_in")
    rows = DeltaTable(path).to_pyarrow_table()
    write_deltalake(path, rows, mode="overwrite", schema_mode="overwrite", partition_by=["i"])
    read = DeltaSource._partitioned_by

    def gone(self: DeltaSource, version: int | None = None) -> list[str]:
        if version is not None:
            raise FileNotFoundError(version)
        return read(self)

    if expired:
        monkeypatch.setattr(DeltaSource, "_partitioned_by", gone)
    assert DeltaSource(path)._partitioned_by() == ["i"]
    started, _ = refresh(nodes, root, "path", engine)
    assert CHANGED in started and "#5801" in started
    assert stored(root, "path") == stored(root, "parts_right")
    assert refresh(nodes, root, "path", engine)[0].startswith("resumed")


@pytest.mark.parametrize("at, resumes", [("__hi", False), ("at", True)])
def test_a_record_without_retention_is_not_resumed_unchecked(
    tmp_path: Path, at: str, resumes: bool
) -> None:
    """0.11 recorded no `retention`: such a view resumes only where no fix can have moved
    its rows, and a middle step's name isn't in the plan (#5807)."""
    path = str(tmp_path / "t")
    ts = pa.array([datetime(2026, 1, 1), datetime(2026, 1, 1, 1)], pa.timestamp("us"))
    write_deltalake(path, pa.table({"s": ["x", "y"], "ts": ts}))

    @sv.transform(requires={"t": [sv.arrives_within("ts", "PT2H")]})
    def hourly(t: Any) -> Any:
        named = t.select("s", **{at: t.ts})
        return named.group_by(hour=named[at].truncate("h")).aggregate(n=named.s.nunique())

    node = hourly(DeltaSource(path))
    node.refresh(engine="duckdb")
    view = node._stage.view
    digest = plan_digest(view.plan, incremental.MEANING_CHANGES[:4])
    old = incremental.Stored("x@v0", "x", digest, {}, {}, pa.table({}))
    assert view.retention is not None and "__hi" not in view.plan
    assert view._resumes_unchecked(old, True) == resumes


@pytest.mark.parametrize(
    "wrote, known", [(None, True), ("0.12.1", True), ("0.13.0.dev0", False), ("0.13.0", False)]
)
def test_a_record_of_a_release_with_the_entry_needs_no_old_metadata(
    nodes: Any, root: Path, monkeypatch: pytest.MonkeyPatch, wrote: str | None, known: bool
) -> None:
    """0.13.0 had the fix and recorded what it knew, so a later release resumes on its
    record also where the old version's metadata is gone."""
    node = nodes.node("parts_right", root)
    node.refresh(engine="duckdb")
    view, record = node._stage.view, node.sink.contract()
    assert record is not None

    def gone(self: DeltaSource, version: int | None = None) -> list[str]:
        raise FileNotFoundError(version)

    monkeypatch.setattr(DeltaSource, "_partitioned_by", gone)
    assert view._unseen(replace(record, sverify=wrote)) == (("#5801",) if known else ())


def _above(t: Any, keys: Any, name: str) -> Any:
    held = t.semi_join(keys, t.k == keys.k).select("k", **{name: t.v})
    return held.filter(held[name] > 0).select("k", amount=held[name])


def _below(t: Any, keys: Any, name: str) -> Any:
    held = t.select("k", **{name: t.v})
    held = held.filter(held[name] > 0)
    kept = held.semi_join(keys, held.k == keys.k)
    return kept.select("k", amount=kept[name])


def _largest(t: Any, keys: Any, name: str) -> Any:
    held = t.select("k", **{name: t.v})
    held = held.filter(held[name] > 0)
    return held.group_by("k").aggregate(largest=held[name].max(), n=held.count())


def _distinct(t: Any, keys: Any, name: str) -> Any:
    held = t.select("k", **{name: t.v})
    held = held.filter(held[name] > 0)
    return held.group_by("k").aggregate(n=held[name].nunique())


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("name", ["__weight", "__Weight"])
@pytest.mark.parametrize("query", [_above, _below, _largest, _distinct])
def test_a_step_may_name_a_column_like_the_weight(query: Any, name: str, engine: str) -> None:
    """The weight of a changed row has a name that no step has (#5870): before, these
    raised or were computed whole."""
    if query is _largest or query is _distinct:
        made = sv.transform()(lambda t: query(t, None, name))
    else:
        made = sv.transform()(lambda t, keys: query(t, keys, name))
    rows = pa.table({"k": [1, 1, 2], "v": [5, 5, 6]})
    new, gone = pa.table({"k": [1, 3], "v": [9, 8]}), pa.table({"k": [2], "v": [6]})
    now = pa.table({"k": [1, 1, 1, 3], "v": [5, 5, 9, 8]})

    def over(t: pa.Table) -> tuple[Any, Any]:
        source = StaticSource(t, name="t")
        others = [] if query is _largest or query is _distinct else [_keys()]
        return source, made(source, *others)

    source, node = over(rows)
    node.refresh(engine=engine)
    source.apply(Changes(inserts=new, deletes=gone))
    node.refresh(engine=engine)
    assert node._stage.view.strategy in ("state per group", "touched groups")
    _, fresh = over(now)
    fresh.refresh(engine=engine)
    assert sorted(map(str, node.to_arrow().to_pylist())) == sorted(
        map(str, fresh.to_arrow().to_pylist())
    )


@pytest.mark.parametrize("name, known", [("__weight", True), ("__WEIGHT", True), ("seven", False)])
def test_a_middle_step_named_like_the_weight_selects_the_node(name: str, known: bool) -> None:
    """The plan is the same under every name, so the query decides."""
    made = sv.transform()(lambda t, keys: _above(t, keys, name))
    node = made(StaticSource(pa.table({"k": [1], "v": [5]}), name="t"), _keys())
    node.refresh(engine="duckdb")
    view = node._stage.view
    assert name not in view.plan
    assert view.known == (("#5870",) if known else ())


def _keys() -> StaticSource:
    return StaticSource(pa.table({"k": [1, 2, 3]}), name="keys")


#: The names of the columns that sverify and its engine packages add to a table, but
#: `__weight`, which no user's column may have. Each goes through `fresh`, or stays in a query
#: that a user's names don't reach. The first three play a part in the queries below.
_TEXT = """__n0 __s0 __t0
__sverify_filename __sverify_s __sverify_p __sverify_file __sverify_pos __sverify_n
__sverify_rid __sverify_r __sverify_row __sverify_one __sverify_hit __sverify_qi __sverify_op
__sverify_old __sverify_new __sverify_digest __sverify_b0 __copy __n __k0 __d_0
__x0 __y0 __ok0 __shift __val __pos __k __r __i __slot __hi __lo __sv_m0 __sv_v0 __sv_kl0
__sv_kr0 __sv_g0 __sq0_k0 __sq0_a0 _asof_row _asof_rank _change_type _commit_version
_commit_timestamp file_row_number filename file file_path pos copies conditions source"""
OWN_NAMES = _TEXT.split()

_OVER_ALL: dict[str, Any] = {
    "delta rules": lambda t, k, a, *_: t.filter(t.id > 0),
    "state per group": lambda t, k, a, b, c: t.group_by(a).aggregate(
        n=t.count(), **{b: t[b].sum(), c: t[c].cast("float64").mean()}
    ),
    "semi join": lambda t, k, a, *_: t.semi_join(k, t[a] == k.k),
    "recomputed": lambda t, k, a, *_: t.mutate(d=ibis.today()).filter(lambda s: s.id > 0).drop("d"),
    "window": lambda t, k, a, *_: t.mutate(n=t.id.sum().over(ibis.window(group_by=a))),
}


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("query", _OVER_ALL)
def test_a_user_may_have_sverifys_own_names_in_capitals(
    tmp_path: Path, query: str, engine: str
) -> None:
    """#6778: a column with such a name has its own values in the sink and the quarantine
    table. The tables have all the names at once, and the same rows under plain names."""

    def result(at: str, names: list[str]) -> tuple[Any, Any]:
        def write(ids: list[int]) -> None:
            cols = {"id": pa.array(ids, pa.int64())}
            for i, name in enumerate(names):
                cols[name] = pa.array([None if n == 3 else n % 2 + i for n in ids], pa.int64())
            cdf = {"delta.enableChangeDataFeed": "true"}
            write_deltalake(str(tmp_path / at), pa.table(cols), mode="append", configuration=cdf)

        write([1, 2, 3, 99])
        made = sv.transform(requires={"t": [_.id < 90]}, on_violation="quarantine")(
            lambda t, k: _OVER_ALL[query](t, k, *names[:3])
        )
        keys = StaticSource(pa.table({"k": pa.array([0, 1], pa.int64())}), name="k")
        out = DeltaSink(str(tmp_path / f"{at}_out"))
        node = made(DeltaSource(str(tmp_path / at), name="t"), keys).write(out)
        node.refresh(engine=engine)
        write([4, 5, 98])
        DeltaTable(str(tmp_path / at)).delete("id = 2")
        node.refresh(engine=engine)
        aside = [tuple(r.values())[: 1 + len(names)] for r in node.quarantined().to_pylist()]
        return stored(tmp_path, f"{at}_out"), sorted(aside, key=str)

    plain = result("plain", [f"c{i}" for i in range(len(OWN_NAMES))])
    assert plain[0] and len(plain[1]) == 2
    assert result("own", [n.upper() for n in OWN_NAMES]) == plain
