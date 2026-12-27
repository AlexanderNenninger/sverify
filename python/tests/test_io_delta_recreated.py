"""A Delta source dropped and created again at the same path (#516): its
versions start over, and its table id is new. A sink holds rows of the old
table, so it must be rewritten from the new one, whatever the epochs say."""

import shutil

import pyarrow as pa
import pytest
from deltalake import DeltaTable, write_deltalake
from ibis import _

import sverify as sv
from _engines import DUCKDB_POLARS
from sverify.io import DeltaSink, DeltaSource, from_query
from sverify.io._common import Contract, other_tables
from sverify.nodes import SinkKept

SCHEMA = pa.schema([("id", pa.int64()), ("amount", pa.int64())])


@sv.transform(requires={"orders": [_.amount >= 0]})
def paid(orders):
    return orders.filter(orders.amount > 0)


def create(src: str, ids: list[int]) -> None:
    DeltaTable.create(src, SCHEMA, configuration={"delta.enableChangeDataFeed": "true"})
    append(src, ids)


def append(src: str, ids: list[int]) -> None:
    write_deltalake(src, pa.table({"id": ids, "amount": [5] * len(ids)}), mode="append")


def ids(uri: str) -> list[int]:
    return sorted(r["id"] for r in DeltaTable(uri).to_pyarrow_table().to_pylist())


@pytest.fixture
def lake(tmp_path):
    """orders at v4 (ids 1-5), and `paid` stored from it."""
    src, sink = str(tmp_path / "orders"), str(tmp_path / "paid")
    create(src, [1, 2])
    for i in (3, 4, 5):
        append(src, [i])
    node = paid(DeltaSource(src)).write(DeltaSink(sink))
    node.refresh()
    assert ids(sink) == [1, 2, 3, 4, 5]
    return src, sink, node


def recreate(src: str, ids: list[int], more: int = 0) -> None:
    shutil.rmtree(src)
    create(src, ids)
    for i in range(more):
        append(src, [100 + i])


def test_recreated_at_lower_versions_same_process(lake):
    src, sink, node = lake
    recreate(src, [10, 11])  # now at v1, below the sink's epoch 4
    report = node.refresh()
    assert "created again" in str(report)
    assert report.writes[0].mode == "overwrite"
    assert ids(sink) == sorted(node.to_arrow().column("id").to_pylist()) == [10, 11]
    # The next refresh skips: the sink holds this state.
    assert node.refresh().writes[0].mode == "skipped"
    append(src, [12])
    node.refresh()
    assert ids(sink) == [10, 11, 12]


def test_recreated_at_lower_versions_restarted_job(lake):
    src, sink, _node = lake
    recreate(src, [10, 11])
    again = paid(DeltaSource(src)).write(DeltaSink(sink))
    assert again.refresh().writes[0].mode == "overwrite"
    assert ids(sink) == [10, 11]
    assert paid(DeltaSource(src)).write(DeltaSink(sink)).refresh().writes[0].mode == "skipped"


def test_recreated_at_higher_versions_same_process(lake):
    src, sink, node = lake
    recreate(src, [10, 11], more=4)  # now at v5: the CDF from v4 is the new table's
    report = node.refresh()
    assert "created again" in str(report)
    assert (
        ids(sink)
        == sorted(node.to_arrow().column("id").to_pylist())
        == [10, 11, 100, 101, 102, 103]
    )


def test_recreated_at_higher_versions_restarted_job(lake):
    src, sink, _node = lake
    recreate(src, [10, 11], more=4)
    again = paid(DeltaSource(src)).write(DeltaSink(sink))
    report = again.refresh()
    assert "resumed" not in str(report)
    assert report.writes[0].mode == "overwrite"
    assert ids(sink) == [10, 11, 100, 101, 102, 103]


def test_the_contract_records_the_table_id(lake):
    src, sink, _node = lake
    contract = DeltaSource(sink).contract()
    assert contract is not None
    assert contract.table_ids == {"orders": DeltaTable(src).metadata().id}


def test_other_tables():
    def contract(sources, table_ids):
        return Contract(
            node="v",
            plan="p",
            sources=sources,
            epoch=sum(sources.values()),
            not_null=[],
            checks={},
            unique=[],
            table_ids=table_ids,
        )

    done = contract({"a": 4, "b": 2}, {"a": "x"})
    assert other_tables(done, contract({"a": 5, "b": 2}, {"a": "x"})) == []
    assert other_tables(done, contract({"a": 5, "b": 2}, {"a": "y"})) == ["a"]
    assert other_tables(done, contract({"a": 4, "b": 1}, {"a": "x"})) == ["b"]
    # A contract written before table ids were recorded: only the versions.
    assert other_tables(contract({"a": 4}, {}), contract({"a": 5}, {"a": "y"})) == []
    # Ruling 515: the same id at a lower version is the slower writer of
    # #517, unless the table no longer holds the recorded version. Only that
    # case asks the source.
    asked = []

    def gone(t, n):
        asked.append((t, n))
        return t == "a"

    assert other_tables(done, contract({"a": 3, "b": 2}, {"a": "x"}), gone=gone) == ["a"]
    assert other_tables(done, contract({"a": 5, "b": 2}, {"a": "x"}), gone=gone) == []
    assert other_tables(done, contract({"a": 3, "b": 2}, {"a": "x"})) == []
    assert asked == [("a", 4)]


def test_a_delta_source_holds_every_version_it_read(lake):
    """Ruling 515: Delta has no rollback that keeps the table's id with its
    versions going down (a restore commits a new version), so its source
    answers that it holds every version, also one it never had."""
    from sverify.io._common import rolled_back

    src, _sink, _node = lake
    assert not rolled_back(DeltaSource(src), 4)
    assert not rolled_back(DeltaSource(src), 99)


def test_recreated_at_the_same_version(lake):
    """Back at the version the pipeline holds (#3751): the new table's rows
    replace the old ones, though the version says unchanged."""
    src, sink, node = lake
    recreate(src, [10, 11], more=3)  # v4 again
    node.refresh()
    assert ids(sink) == sorted(node.to_arrow().column("id").to_pylist()) == [10, 11, 100, 101, 102]
    assert node.refresh().writes[0].mode == "skipped"


def test_a_sink_created_again_empty_is_written_in_full(lake):
    """The sink's table dropped and created empty (#3751): with no record,
    the next write replaces the rows rather than add the change."""
    src, sink, node = lake
    schema = DeltaTable(sink).schema().to_arrow()
    shutil.rmtree(sink)
    DeltaTable.create(sink, schema)
    append(src, [6])
    assert node.refresh().writes[0].mode == "overwrite"
    assert ids(sink) == [1, 2, 3, 4, 5, 6]
    assert node.refresh().writes[0].mode == "skipped"


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("more", [0, 1], ids=["the same version", "a higher one"])
@pytest.mark.parametrize("lacks", [False, True], ids=["same rows", "a row less"])
def test_a_resumed_job_goes_on_as_a_restarted_one(tmp_path, engine, more, lacks):
    """It compares the rows of its sink with the version it resumed from, whose files went
    with the old table. The new one has a version of that number, so its read said that
    nothing was gone, and each refresh stopped with "No files found" until a restart."""
    src, queried = str(tmp_path / "names"), pa.table({"k": [1, 2]})

    def job():
        events = from_query(
            lambda since: queried if since is None else queried.slice(0, 0),
            cursor_on="k",
            name="events",
            schema=queried.schema,
        )
        found = sv.transform()(lambda e, n: e.join(n, e.k == n.id).select("k", "amount"))
        return found(events, DeltaSource(src, name="names")).write(DeltaSink(str(tmp_path / "out")))

    def stored() -> list[int]:
        rows = DeltaTable(str(tmp_path / "out")).to_pyarrow_table().to_pylist()
        return sorted(r["k"] for r in rows)

    create(src, [1, 2])
    job().refresh(engine=engine)
    node = job()
    assert "resumed" in (node.refresh(engine=engine).nodes[0].started or "")
    recreate(src, [1] if lacks else [2, 1], more)
    for going in (node, job()):
        if lacks:  # row 2 may be in the sink alone by now
            with pytest.raises(SinkKept):
                going.refresh(engine=engine)
        else:
            going.refresh(engine=engine)
        assert stored() == [1, 2]
