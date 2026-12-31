"""Sinks that sverify 0.13.0 wrote with a column of integer lists: the column keeps its stored
type, though the report's changed (#6737, ruling 675 B4), and nothing is computed again."""

from __future__ import annotations

import shutil
from pathlib import Path

import pyarrow as pa
import pytest

pytest.importorskip("deltalake")
from deltalake import DeltaTable, write_deltalake  # noqa: E402

import sverify as sv  # noqa: E402
from _upgrade import DATA, load_nodes  # noqa: E402
from sverify.io import DeltaSink, DeltaSource  # noqa: E402

nodes = load_nodes("computed_lists")


@pytest.mark.parametrize("engine", nodes.ENGINES)
@pytest.mark.parametrize("name", nodes.QUERIES)
def test_a_stored_list_keeps_its_type(name: str, engine: str, tmp_path: Path) -> None:
    pytest.importorskip(engine)
    root = tmp_path / "t"
    shutil.copytree(DATA / "computed_lists" / "tables-0.13.0" / engine, root)

    def stored() -> tuple[object, list[tuple[object, ...]]]:
        table = DeltaTable(str(root / name)).to_pyarrow_table()
        return table.schema, sorted((tuple(r.values()) for r in table.to_pylist()), key=str)

    schema, before = stored()
    for ks in ([], [4, 5, 6]):
        if ks:
            write_deltalake(root / "in", nodes.rows(ks), mode="append")
        report = str(nodes.node(name, root).refresh(engine=engine))
        assert "resumed from" in report and "the plan changed" not in report
        column = nodes.rows(ks)["l" if name == "source" else "n"].to_pylist()
        new = column if name == "source" else [[n] for n in column]
        assert stored() == (schema, sorted([*before, *zip(ks, new, strict=True)], key=str))


CAST, PLAIN = nodes.QUERIES["cast"], nodes.QUERIES["computed"]


@pytest.mark.parametrize("engine", nodes.ENGINES)
@pytest.mark.parametrize(("first", "then"), [(CAST, PLAIN), (PLAIN, CAST)], ids=["lost", "gained"])
def test_a_list_cast_lost_or_gained_keeps_the_stored_type(
    first: str, then: str, engine: str, tmp_path: Path
) -> None:
    """The plan of `CAST([n] AS INTEGER[])` is `[n]`'s, so the node goes on (ruling 675 C15)."""
    pytest.importorskip(engine)
    feed = {"delta.enableChangeDataFeed": "true"}
    write_deltalake(tmp_path / "in", nodes.rows([1, 2, 3]), configuration=feed)

    def step(query: str) -> str:
        source = DeltaSource(str(tmp_path / "in"), name="w")
        node = source.pipe(sv.sql(query, name="w")).write(DeltaSink(str(tmp_path / "o")))
        return str(node.refresh(engine=engine))

    def stored() -> pa.Table:
        return DeltaTable(str(tmp_path / "o")).to_pyarrow_table().sort_by("k")

    step(first)
    schema = stored().schema
    assert schema.field("o").type.value_type == (pa.int32() if first == CAST else pa.int64())
    big = 2**31 - 1
    more = nodes.rows([4, 5]).set_column(1, "n", pa.array([big, None], pa.int32()))
    write_deltalake(tmp_path / "in", more, mode="append")
    report = step(then)
    assert "the plan changed" not in report
    assert stored().schema == schema
    assert stored()["o"].to_pylist() == [[1], [2], [None], [big], [None]]
