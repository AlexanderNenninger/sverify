"""A write raises on a double that its FLOAT doesn't hold, the same on each path that stores rows:
the Arrow one and each engine's writer, at every depth (ruling 660, amendments A and B). One rule,
`double_of`, says which columns are asked, and each path compares in its own language."""

from __future__ import annotations

import re
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from _engines import PROFILED
from sverify._state import store_for
from sverify.engines import UnsupportedError
from sverify.incremental import fitted

F, D = pa.float32(), pa.float64()
FLOAT_MAX = 3.4028234663852886e38  # the largest FLOAT, exactly


def _shape(name: str, x: pa.DataType) -> pa.DataType:
    text = pa.string()
    return {
        "number": x,
        "list": pa.list_(x),
        "list of lists": pa.list_(pa.list_(x)),
        "struct": pa.struct({"s": text, "x": x}),
        "struct of a list": pa.struct({"l": pa.list_(x)}),
        "list of structs": pa.list_(pa.struct({"x": x, "s": text})),
        "map": pa.map_(text, x),
        "list of maps": pa.list_(pa.map_(text, x)),
        "struct of a map": pa.struct({"m": pa.map_(text, x)}),
        "struct of a struct": pa.struct({"a": pa.struct({"x": x})}),
        "map of lists": pa.map_(text, pa.list_(x)),
    }[name]


def _holding(name: str, x: float | None) -> Any:
    """A value of the shape that holds `x` last, after a value that fits."""
    return {
        "number": x,
        "list": [0.5, None, x],
        "list of lists": [[0.5], None, [], [x]],
        "struct": {"s": None, "x": x},
        "struct of a list": {"l": [0.5, x]},
        "list of structs": [{"x": 0.5, "s": "a"}, None, {"x": x, "s": None}],
        "map": [("a", 0.5), ("b", x)],
        "list of maps": [[("a", 0.5)], None, [("b", x)]],
        "struct of a map": {"m": [("a", x)]},
        "struct of a struct": {"a": {"x": x}},
        "map of lists": [("a", [x])],
    }[name]


SHAPES = [
    *("number", "list", "list of lists", "struct", "struct of a list", "list of structs"),
    *("map", "list of maps", "struct of a map", "struct of a struct", "map of lists"),
]
FITS = [0.5, 0.0, -0.0, None, float("nan"), float("inf"), float("-inf"), FLOAT_MAX, 2.0**-149]
#: Rounded, rounded to zero, and past the largest FLOAT.
LOST = [0.1, 16_777_217.0, 1e-50, FLOAT_MAX * (1 + 1e-9), 1e300, -1e300]


def _refused(path: str, shape: str) -> str | None:
    """Why the engine stores no such column at all, in sverify's own words."""
    if path != "spark" or shape in ("number", "list", "list of lists"):
        return None
    return (
        "compares no map values"
        if shape in ("map", "list of maps", "map of lists")
        else "has no type for it"
    )


def _store(path: str, table: pa.Table, schema: pa.Schema, directory: Any) -> pa.Table:
    if path == "arrow":
        return fitted(table, schema)
    pytest.importorskip(f"sverify_{path}")
    if path == "spark":
        from spark_session import session

        session()  # skips without pyspark or a JVM
    store = store_for(path)
    rows = table.append_column("__weight", pa.array([1] * table.num_rows, pa.int64()))
    files = store.write_files(store.kept(rows), schema, str(directory))
    assert files
    return pa.concat_tables([pq.read_table(f, partitioning=None) for f in files])


@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("path", ["arrow", *PROFILED])
def test_every_path_stores_or_refuses_the_same_values(path: str, shape: str, tmp_path) -> None:
    given = pa.schema({"id": pa.int64(), "c": _shape(shape, D)})
    want = pa.schema({"id": pa.int64(), "c": _shape(shape, F)})

    def stored(i: int, *values: Any) -> list[Any]:
        rows = [{"id": k, "c": v} for k, v in enumerate([*values, None])]
        out = _store(path, pa.Table.from_pylist(rows, given), want, tmp_path / str(i))
        return out.sort_by("id").column("c").to_pylist()

    fits = [_holding(shape, x) for x in FITS]
    if refusal := _refused(path, shape):
        with pytest.raises(UnsupportedError, match=refusal):
            stored(0, *fits)
        return
    assert repr(stored(0, *fits)) == repr([*fits, None])  # NaN isn't itself, nor -0.0 0.0
    for i, x in enumerate(LOST, 1):
        # DuckDB's own cast raises past the largest FLOAT; elsewhere it gives an infinity.
        own = path == "duckdb" and abs(x) == 1e300
        ours = re.escape(f"a value of column c does not fit {want.field('c').type}")
        with pytest.raises(Exception, match="out of range" if own else ours):
            stored(i, *fits, _holding(shape, x))
