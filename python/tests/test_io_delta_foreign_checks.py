"""A sink that replaces a Delta table's rows drops the CHECK constraints a
`DeltaSink` added, which it knows by the last record, and no other's (#5769)."""

from pathlib import Path

import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _engines import DUCKDB_POLARS
from sverify.io import DeltaSink, StaticSource

pytest.importorskip("deltalake")
from deltalake import CommitProperties, DeltaTable, write_deltalake  # noqa: E402

from sverify.io.delta import METADATA_KEY  # noqa: E402

ROWS = pa.table({"x": pa.array([5], pa.int64())})


@sv.transform(requires={"t": [_.x > 0]}, ensures=[_.x > 0])
def positive(t):
    return t.select("x")


@sv.transform()
def anything(t):
    return t.select("x")


@sv.transform(requires={"t": [_.x > 0]}, ensures=[_.x > -1])
def above(t):
    return t.select("x")


def _job(node, uri: str, *xs: int):
    table = pa.table({"x": pa.array(xs, pa.int64())})
    source = StaticSource(table, name="t", version=[positive, above, anything].index(node))
    return node(source).write(DeltaSink(uri))


def _checks(uri: str) -> dict[str, str]:
    prefix = "delta.constraints."
    config = DeltaTable(uri).metadata().configuration
    return {k.removeprefix(prefix): v for k, v in config.items() if k.startswith(prefix)}


def _held(uri: str) -> list[int]:
    return sorted(DeltaTable(uri).to_pyarrow_table()["x"].to_pylist())


@pytest.fixture
def uri(tmp_path):
    return str(tmp_path / "out")


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("name", ["sverify_positive", "sverify_1", "positive"])
def test_a_check_of_a_table_no_sink_wrote_stays(uri, name, engine):
    write_deltalake(uri, ROWS)
    DeltaTable(uri).alter.add_constraint({name: "x > 0"})
    with pytest.raises(ValueError, match=f"constraints the view does not guarantee.*{name}"):
        _job(anything, uri, 1, -1).refresh(engine=engine)
    assert _checks(uri) == {name: "x > 0"} and _held(uri) == [5]


def test_a_check_added_beside_the_sinks_own_stays(uri):
    _job(positive, uri, 5).refresh()
    DeltaTable(uri).alter.add_constraint({"sverify_small": "x < 10"})
    with pytest.raises(ValueError, match="{'sverify_small': 'x < 10'}"):
        _job(anything, uri, 1, -1).refresh()
    assert _checks(uri) == {"sverify_1": "x > 0", "sverify_small": "x < 10"}
    DeltaTable(uri).alter.drop_constraint("sverify_small")
    _job(anything, uri, 1, -1).refresh()  # the way on that the error names
    assert _checks(uri) == {} and _held(uri) == [-1, 1]


def test_a_check_put_in_the_place_of_the_sinks_own_stays(uri):
    _job(positive, uri, 5).refresh()
    DeltaTable(uri).alter.drop_constraint("sverify_1")
    DeltaTable(uri).alter.add_constraint({"sverify_1": "x < 10"})
    with pytest.raises(ValueError, match="{'sverify_1': 'x < 10'}"):
        _job(anything, uri, 1, -1).refresh()
    assert _checks(uri) == {"sverify_1": "x < 10"}


def test_the_sinks_own_check_is_dropped(uri):
    _job(positive, uri, 5).refresh()
    _job(anything, uri, 1, -1).refresh()
    assert _checks(uri) == {} and _held(uri) == [-1, 1]


@pytest.mark.parametrize("foreign", [False, True])
def test_the_sinks_own_check_is_known_without_its_record(uri, foreign):
    """After other writers' commits and a cleaned-up log."""
    _job(positive, uri, 5).refresh()
    if foreign:
        DeltaTable(uri).alter.add_constraint({"sverify_small": "x < 10"})
    write_deltalake(uri, ROWS, mode="append")
    dt = DeltaTable(uri)
    dt.create_checkpoint()
    for v in range(dt.version()):
        Path(uri, "_delta_log", f"{v:020d}.json").unlink()
    if foreign:
        with pytest.raises(ValueError, match="{'sverify_small': 'x < 10'}"):
            _job(anything, uri, 1, -1).refresh()
        return
    _job(anything, uri, 1, -1).refresh()
    assert _checks(uri) == {} and _held(uri) == [-1, 1]


@pytest.mark.parametrize("cut", [False, True])
def test_the_sinks_own_check_is_known_past_an_old_maintenance_record(uri, cut):
    """0.12.1's `maintain` beside another job recorded the contract it had read
    before that job's write (#5766), whose check is another. With `cut`, the log
    has lost the write itself."""
    _job(positive, uri, 5).refresh()
    record = DeltaSink(uri).contract()
    assert record is not None
    _job(above, uri, 6).refresh()
    own = _checks(uri)
    assert own and own != {"sverify_1": "x > 0"}
    dt = DeltaTable(uri)
    commit = CommitProperties(custom_metadata={METADATA_KEY: record.to_json()})
    dt.create_write_transaction([], "append", dt.schema(), commit_properties=commit)
    if cut:
        dt = DeltaTable(uri)
        dt.create_checkpoint()
        for v in range(dt.version()):
            Path(uri, "_delta_log", f"{v:020d}.json").unlink()
    _job(anything, uri, 1, -1).refresh()
    assert _checks(uri) == {} and _held(uri) == [-1, 1]
