"""Sinks that sverify 0.12.0 wrote, under a release with a narrow change of
meaning (`MEANING_CHANGES`, ruling 544): only the nodes that it can move are
computed again, and a node that can't be stops."""

from __future__ import annotations

import importlib.util
import json
import shutil
import warnings
from decimal import Decimal
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

import sverify as sv
from _engines import PROFILED
from sverify import incremental
from sverify._unsupported import SverifyWarning
from sverify.incremental import marked, remarked
from sverify.nodes import SinkKept

pytest.importorskip("deltalake")
from deltalake import DeltaTable, write_deltalake  # noqa: E402

from sverify.io import DeltaSink  # noqa: E402

DATA = Path(__file__).parent / "data" / "narrow_changes"
CHANGED = "sverify changed what this plan computes (#5538)"
EVEN = 0.10000000149011612 + 0.699999988079071  # float32s, added as doubles: below 0.8
ODD = 0.5 + 0.30000001192092896


@pytest.fixture
def nodes() -> Any:
    spec = importlib.util.spec_from_file_location("narrow_nodes", DATA / "nodes.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def root(tmp_path: Path) -> Path:
    shutil.copytree(DATA / "tables-0.12.0", tmp_path / "t")
    return tmp_path / "t"


def stored(root: Path, name: str) -> list[dict[str, Any]]:
    table = pa.table(DeltaTable(str(root / name)).to_pyarrow_table())
    return table.sort_by(table.column_names[0]).to_pylist()


def version(root: Path, name: str) -> int:
    return DeltaTable(str(root / name)).version()


def refresh(nodes: Any, root: Path, name: str, engine: str, **kw: Any) -> tuple[str, Any]:
    done = nodes.node(name, root, **kw).refresh(engine=engine)
    return str(done.nodes[0].started), done.writes[0]


@pytest.mark.parametrize("engine", PROFILED)
def test_an_untouched_node_resumes(nodes: Any, root: Path, engine: str) -> None:
    before = version(root, "plain")
    started, write = refresh(nodes, root, "plain", engine)
    assert started.startswith("resumed")
    assert (write.mode, version(root, "plain")) == ("skipped", before)


@pytest.mark.parametrize("engine", PROFILED)
def test_a_sources_where_was_right(nodes: Any, root: Path, engine: str) -> None:
    """The engine runs it as the user wrote it, so #5538 didn't reach it. Its source has a
    `where`, which is computed again once (#5677), to the same rows."""
    before = stored(root, "where")
    assert [r["i"] for r in before] == [1, 3, 5, 7, 9]
    started, _ = refresh(nodes, root, "where", engine)
    assert "(#5677)" in started and "#5538" not in started
    assert stored(root, "where") == before
    shutil.rmtree(root / "where")
    refresh(nodes, root, "where", engine)
    assert stored(root, "where") == before


@pytest.mark.parametrize("engine", PROFILED)
def test_a_touched_node_is_computed_again_once(nodes: Any, root: Path, engine: str) -> None:
    wrong = [r["s"] for r in stored(root, "sums")]
    started, _ = refresh(nodes, root, "sums", engine)
    assert CHANGED in started
    assert [r["s"] for r in stored(root, "sums")] == [EVEN, ODD] * 5 != wrong
    started, write = refresh(nodes, root, "sums", engine)
    assert started.startswith("resumed") and write.mode == "skipped"


@pytest.mark.parametrize("release", ["0.12.0", "0.12.1"])
@pytest.mark.parametrize("engine", ["duckdb", "spark"])  # Polars refuses the query
def test_a_text_stored_as_a_number_is_text_again(
    nodes: Any, tmp_path: Path, engine: str, release: str
) -> None:
    pytest.importorskip({"spark": "pyspark"}.get(engine, engine))
    root = tmp_path / "t"
    shutil.copytree(DATA / f"tables-{release}", root)
    assert [r["c"] for r in stored(root, "text")] == [7, None] + [7] * 8
    started, _ = refresh(nodes, root, "text", engine)
    assert f"how sverify reads it since {release}" in started  # its NULL has a type now (#5402)
    assert [r["c"] for r in stored(root, "text")] == ["007", None] + ["007"] * 8
    write_deltalake(root / "in", nodes.rows(range(10, 12)), mode="append")
    started, write = refresh(nodes, root, "text", engine)
    assert started.startswith("resumed") and write.mode == "merge"
    assert [r["c"] for r in stored(root, "text")][-3:] == ["007"] * 3


@pytest.mark.parametrize("release", ["0.12.0", "0.12.1", "0.12.2"])
@pytest.mark.parametrize("engine", PROFILED)
def test_a_stored_column_of_nulls(nodes: Any, tmp_path: Path, engine: str, release: str) -> None:
    """A text beside one was stored as a number (#5630). A `NULL::BIGINT` column was right: a sink
    holds every integer as a BIGINT, and the plan's text is the same."""
    pytest.importorskip({"spark": "pyspark"}.get(engine, engine))
    root = tmp_path / "t"
    shutil.copytree(DATA / f"tables-{release}", root)
    assert [r["c"] for r in stored(root, "filled")] == [7] * 10
    started, _ = refresh(nodes, root, "filled", engine)
    assert f"how sverify reads it since {release}" in started
    assert [r["c"] for r in stored(root, "filled")] == ["007"] * 10
    for name in ("filled", "width"):
        assert refresh(nodes, root, name, engine)[0].startswith("resumed")
    assert DeltaTable(str(root / "width")).to_pyarrow_table().schema.field("b").type == pa.int64()


@pytest.mark.parametrize("release", ["0.12.0", "0.12.1"])
@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize(
    ("name", "why"),
    [
        ("constant_sql", "sverify changed what this plan computes (#6056)"),
        # The Ibis node's constant is a decimal now (#5616), so its plan is another one.
        ("constant", "how sverify reads it since"),
    ],
)
def test_a_sum_stored_as_an_integer_is_a_double_again(
    nodes: Any, tmp_path: Path, engine: str, release: str, name: str, why: str
) -> None:
    root = tmp_path / "t"
    shutil.copytree(DATA / f"tables-{release}", root)
    (root / "constant").rename(root / name)
    wrong = stored(root, name)[0]["v"]
    assert isinstance(wrong, int)
    started, _ = refresh(nodes, root, name, engine)
    assert why in started
    assert stored(root, name) == [{"v": 2.5}]
    write_deltalake(root / "in", nodes.rows(range(10, 13)), mode="append")
    started, write = refresh(nodes, root, name, engine)
    assert started.startswith("resumed") and write.mode == "merge"
    assert stored(root, name) == [{"v": 3.25}]


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("release", ["0.12.0", "0.12.1"])
def test_a_rounded_sum_and_the_node_it_feeds_are_corrected(
    nodes: Any, tmp_path: Path, engine: str, release: str
) -> None:
    """The second node's plan has no product, so it resumes, and gets the corrected rows."""
    root, right = tmp_path / "t", 3 * Decimal("0.0555")
    shutil.copytree(DATA / f"tables-{release}", root)
    wrong = stored(root, "fees")
    assert len(wrong) == 2 and all(r["fee"] != right for r in wrong)
    started, _ = refresh(nodes, root, "fees", engine)
    assert "sverify changed what this plan computes (#5678)" in started
    assert stored(root, "fees") == [{"i": 0, "fee": right}, {"i": 1, "fee": right}]
    assert refresh(nodes, root, "large", engine)[0].startswith("resumed")
    assert stored(root, "large") == stored(root, "fees")
    for name in nodes.OF_SALES:
        started, write = refresh(nodes, root, name, engine)
        assert started.startswith("resumed") and write.mode == "skipped"


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("held", [range(10), range(4, 10)], ids=["whole", "purged"])
def test_a_touched_node_over_a_query_stops(
    nodes: Any, root: Path, engine: str, held: range
) -> None:
    """A row that the fix corrects isn't told from one that the source lost."""
    before = stored(root, "query")
    with pytest.raises(SinkKept) as e:
        refresh(nodes, root, "query", engine, held=held)
    assert CHANGED in str(e.value) and "new sink" in str(e.value)
    assert stored(root, "query") == before


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("new", [(), (10, 11)], ids=["same", "behind"])
@pytest.mark.parametrize("written", ["0.12.0", "0.12.1"])
@pytest.mark.parametrize("first", [0, 4], ids=["whole", "purged"])
def test_a_touched_node_after_another_of_its_job(
    nodes: Any, tmp_path: Path, engine: str, new: tuple[int, ...], written: str, first: int
) -> None:
    """The job's source is at the other node's read, so the stored rows are compared
    with the source at the node's own record. 0.12.1 stored the right rows, so
    they stop nothing while the source has them, and neither do new ones."""
    root = tmp_path / "t"
    shutil.copytree(DATA / f"tables-{written}", root)
    before = stored(root, "query")
    source = nodes.query([*range(first, 10), *new])
    source.pipe(sv.transform()(nodes.plain)).write(DeltaSink(str(root / "other"))).refresh(
        engine=engine
    )
    if written == "0.12.0" or first:
        with pytest.raises(SinkKept, match="new sink") as e:
            refresh(nodes, root, "query", engine, source=source)
        lost = [i for i in range(10) if i < first or (written == "0.12.0" and i % 2 == 0)]
        assert e.value.rows is not None and e.value.rows.num_rows == len(lost)
        assert "source object of its own" not in str(e.value)
        assert stored(root, "query") == before
        return
    with warnings.catch_warnings():
        warnings.simplefilter("error", SverifyWarning)
        started, _ = refresh(nodes, root, "query", engine, source=source)
    assert started.startswith("computed")
    assert [r["i"] for r in stored(root, "query")] == [*range(10), *new]
    assert [r["s"] for r in stored(root, "query")] == [EVEN, ODD] * ((10 + len(new)) // 2)


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("written", ["0.12.0", "0.12.1", "0.12.2"])
def test_a_node_whose_written_plan_reads_otherwise(
    nodes: Any, tmp_path: Path, engine: str, written: str
) -> None:
    """#5552 moved the text, so the record has another plan's digest: the node is computed
    again where the source has every row, and stops where it lost some."""
    root = tmp_path / "t"
    shutil.copytree(DATA / f"tables-{written}", root)
    before = stored(root, "ratio")
    assert [r["q"] for r in before] == [3] * 9
    with pytest.raises(SinkKept, match="new sink") as e:
        refresh(nodes, root, "ratio", engine, held=range(4, 10))
    assert e.value.rows is not None and e.value.rows.num_rows == 3
    assert stored(root, "ratio") == before
    started, _ = refresh(nodes, root, "ratio", engine, held=nodes.RATIOS)
    assert started.startswith("computed")
    assert stored(root, "ratio") == before
    started, write = refresh(nodes, root, "ratio", engine, held=nodes.RATIOS)
    assert started.startswith("resumed") and write.mode == "skipped"


@pytest.mark.parametrize("engine", PROFILED)
def test_a_touched_node_with_final_buckets_stops(nodes: Any, root: Path, engine: str) -> None:
    before = stored(root, "hourly")
    with pytest.raises(SinkKept, match="holds final buckets of h") as e:
        refresh(nodes, root, "hourly", engine)
    assert CHANGED in str(e.value) and "new sink" in str(e.value)
    assert stored(root, "hourly") == before


@pytest.mark.parametrize("engine", PROFILED)
def test_a_touched_condition_sets_its_rows_aside(nodes: Any, root: Path, engine: str) -> None:
    """The query is untouched, and 0.12.0 kept the rows whose sum isn't above 0.8."""
    assert len(stored(root, "aside")) == 10
    started, _ = refresh(nodes, root, "aside", engine)
    assert "sverify changed what a condition that sets rows aside computes (#5538)" in started
    assert [r["i"] for r in stored(root, "aside")] == [1, 3, 5, 7, 9]
    assert len(stored(root, "aside_quarantine")) == 5
    started, write = refresh(nodes, root, "aside", engine)
    assert started.startswith("resumed") and write.mode == "skipped"


@pytest.mark.parametrize("engine", PROFILED)
def test_a_sink_that_already_had_the_fix(nodes: Any, tmp_path: Path, engine: str) -> None:
    """0.12.1 has #5538's fix and not its entry. Its rows are right, but its record
    is the same as over a table that 0.12.0 began, so the node is computed again:
    to the same rows, and it stops where they can't all be had again."""
    root = tmp_path / "t"
    shutil.copytree(DATA / "tables-0.12.1", root)
    names = [n for n in nodes.NAMES if n != "text"]  # 0.12.1 stored that one wrong too
    before = {n: stored(root, n) for n in names}
    assert [r["s"] for r in before["sums"]] == [EVEN, ODD] * 5
    assert refresh(nodes, root, "plain", engine)[0].startswith("resumed")
    assert "(#5677)" in refresh(nodes, root, "where", engine)[0]  # its source has a `where`
    for name in ("sums", "query", "aside"):
        assert "sverify changed what" in refresh(nodes, root, name, engine)[0]
    for name, held in (("query", range(4, 10)), ("hourly", range(10))):
        if name == "query":
            shutil.rmtree(root / name)
            shutil.copytree(DATA / "tables-0.12.1" / name, root / name)
        with pytest.raises(SinkKept):
            refresh(nodes, root, name, engine, held=held)
    assert {n: stored(root, n) for n in names} == before


#: Nodes with an entry that 0.12.2 has already, by its issue, and two that no entry names.
FIXED = {
    **dict.fromkeys(("sums", "query", "hourly", "aside"), "#5538"),
    **dict.fromkeys(("fees", "large"), "#5678"),
    "constant_sql": "#6056",
    **dict.fromkeys(("plain", "width"), ""),
}


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("name", FIXED)
def test_a_node_that_0_12_2_refreshed_resumes(
    nodes: Any, tmp_path: Path, engine: str, name: str
) -> None:
    """Its digest has the entries of 0.12.2 (`FIXED`), so none of them moves the node again,
    also where a node that is computed again would stop (`query`, `hourly`)."""
    root = tmp_path / "t"
    shutil.copytree(DATA / "tables-0.12.2", root)
    (root / "constant").rename(root / "constant_sql")  # the plan 0.12.2 gave it
    before = stored(root, name)
    if name == "sums":
        assert [r["s"] for r in before] == [EVEN, ODD] * 5
    elif name == "fees":
        assert [r["fee"] for r in before] == [3 * Decimal("0.0555")] * 2
    elif name == "constant_sql":
        assert before == [{"v": 2.5}]
    started, write = refresh(nodes, root, name, engine)
    assert started.startswith("resumed"), (FIXED[name], started)
    assert write.mode == "skipped"
    assert stored(root, name) == before


def test_only_a_marker_is_sverifys_change(monkeypatch: pytest.MonkeyPatch) -> None:
    text, other = json.dumps(["deferred", "(_.a > 0)"]), json.dumps(["deferred", "(_.a > 1)"])
    monkeypatch.setattr(incremental, "changes_of", lambda plan: (*"12345678", *plan.split()))
    assert marked(text, []) == marked(text, [""]) == text
    new = marked(text, ["#5538"])
    assert json.loads(new) == ["deferred", "(_.a > 0)", "#5538"]
    why = "sverify changed what a condition that sets rows aside computes (#5538)"
    assert remarked({"t": {text: "quarantine"}}, {"t": {new: "quarantine"}}) == why
    assert remarked({"t": {other: "quarantine"}}, {"t": {new: "quarantine"}}) is None
    assert remarked({"t": {text: "quarantine"}}, {"t": {new: "error"}}) is None
    assert remarked({}, {"t": {new: "quarantine"}}) is None
