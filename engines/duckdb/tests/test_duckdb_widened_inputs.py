"""An input the plan declares wider than it is runs at the declared width: DuckDB
adds two FLOAT columns as FLOAT, and `schema_mismatches` accepts a float32 column
for a declared double (#4490)."""

import json

import ibis
import pyarrow as pa

from sverify._run_schema import declared_columns, widened
from sverify.ibis_substrait import to_substrait_json
from sverify_duckdb import engine as E


def _plan() -> str:
    t = ibis.table({"a": "float64", "b": "float64", "n": "int64"}, name="t")
    return to_substrait_json(t.select(r=t.a + t.b > t.a, m=t.n))


def _data() -> pa.Table:
    return pa.table(
        {
            "a": pa.array([16777216.0], pa.float32()),
            "b": pa.array([1.0], pa.float32()),
            "n": pa.array([1], pa.int32()),
        }
    )


def test_widened_casts_float32_and_narrow_integers_to_the_declared_type() -> None:
    declared = declared_columns(json.loads(_plan()))["t"][0]
    got = widened(_data(), declared)
    assert got.schema.types == [pa.float64(), pa.float64(), pa.int64()]


def test_a_float32_input_adds_in_double_precision() -> None:
    out = E.run(_plan(), {"t": _data()}, guards=False)
    assert out.column("r").to_pylist() == [True]
