"""Where Polars's store keeps a view's state (`SVERIFY_STATE_LOCATION`)."""

import pyarrow as pa
import pytest

from sverify import _parts
from sverify._weighted import WEIGHT
from sverify.io import Changes, StaticSource
from sverify_polars.store import BACKEND

SCHEMA = pa.schema([("k", pa.string()), (WEIGHT, pa.int64())])


@pytest.mark.parametrize("uri", ["s3://bucket/state", "file:///tmp/state"])
def test_a_uri_is_refused_before_anything_is_written(uri, tmp_path, monkeypatch):
    """#5829: Polars made a local directory named as the URI, wrote to the URI and looked
    for the file in the directory, so each refresh failed and left files behind."""
    monkeypatch.setenv("SVERIFY_STATE_LOCATION", uri)
    monkeypatch.setattr(_parts, "_DIR", None)
    monkeypatch.chdir(tmp_path)
    src = StaticSource(pa.table({"k": ["a", None]}), name="t")
    node = src.pipe(lambda t: t.group_by("k").aggregate(n=t.count()))
    with pytest.raises(ValueError, match=rf"names a URI \({uri}\).*name a directory"):
        node.refresh(engine="polars")
    assert list(tmp_path.iterdir()) == []
    # The node goes on at a location that Polars can use.
    monkeypatch.setenv("SVERIFY_STATE_LOCATION", str(tmp_path))
    monkeypatch.setattr(_parts, "_DIR", None)
    node.refresh(engine="polars")
    src.apply(Changes(inserts=pa.table({"k": ["a"]})))
    node.refresh(engine="polars")
    assert sorted(node.to_arrow().column("n").to_pylist()) == [1, 2]


@pytest.mark.parametrize("weights", [[3, -2, 1], [None, None], []], ids=len)
def test_a_weighted_part_is_measured_without_its_footers(weights, tmp_path):
    """#5828: both bounds had one name, which Polars refuses."""
    table = pa.table({"k": ["a"] * len(weights), WEIGHT: pa.array(weights, pa.int64())})
    BACKEND.write(BACKEND.frame(table), SCHEMA, str(tmp_path / "part"))
    held = [w for w in weights if w is not None]
    want = (len(weights), min(held, default=None), max(held, default=None))
    assert BACKEND.measure(str(tmp_path / "part"), True) == want
