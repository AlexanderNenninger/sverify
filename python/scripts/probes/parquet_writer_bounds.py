"""Whether an engine's Parquet writer records footer bounds that bound the
values it wrote (#3746, ruling 449, S5).

A sink's files carry each column's minimum and maximum in their footers, and
every reader that skips files by them, sverify's own `DeltaSource` and
`IcebergSource` among them, trusts them. This probe has the engine write a
table of edge values through the path a sink takes (`Runtime.write_files`),
reads the footers, reads the values back, and says per column whether the
footer's bounds bound every non-NULL value, NaN aside (Delta's and Iceberg's
bounds leave NaN out), in the order the format compares them. It also
reports what the footers hold: NULL counts, the field ids and nullability.

    python python/scripts/probes/parquet_writer_bounds.py duckdb > out.json

Run it with the engine's package installed; Spark on homelab.
"""

from __future__ import annotations

import json
import math
import sys
import tempfile
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from sverify._state import store_for

NAN, INF = float("nan"), float("inf")
LONG = "a" * 100
HIGH = "\U0010ffff" * 40

COLUMNS: dict[str, tuple[pa.DataType, list[Any]]] = {
    "int64": (pa.int64(), [-(2**63), 2**63 - 1, 0, None]),
    "int32": (pa.int32(), [-(2**31), 2**31 - 1, None]),
    "double": (pa.float64(), [NAN, -0.0, 0.0, -INF, INF, 1.5, None]),
    "double_nan_only": (pa.float64(), [NAN, NAN, None]),
    "double_signed_zero": (pa.float64(), [-0.0, -0.0, None]),
    "double_mixed_zero": (pa.float64(), [-0.0, 0.0, 1.0, None]),
    "double_zeros": (pa.float64(), [-0.0, 0.0, None]),
    "double_zeros_reversed": (pa.float64(), [0.0, -0.0, None]),
    "double_nan_and_values": (pa.float64(), [NAN, 2.0, -3.0, None]),
    "string": (pa.string(), ["", LONG, "zz", None]),
    "string_high": (pa.string(), [HIGH, "b", None]),
    "bool": (pa.bool_(), [True, False, None]),
    "date": (pa.date32(), [date(1, 1, 1), date(9999, 12, 31), None]),
    "timestamp": (pa.timestamp("us"), [datetime(1, 1, 1), datetime(9999, 12, 31, 23, 59), None]),
    "timestamp_utc": (
        pa.timestamp("us", tz="UTC"),
        [datetime(1900, 1, 1, tzinfo=UTC), datetime(2262, 1, 1, tzinfo=UTC), None],
    ),
    "decimal": (pa.decimal128(12, 2), [Decimal("-9999999999.99"), Decimal("0.01"), None]),
}


def _key(v: Any, signed_zero: bool = False) -> Any:
    if isinstance(v, datetime) and v.tzinfo:
        return v.replace(tzinfo=None)
    if signed_zero and isinstance(v, float):
        return (v, math.copysign(1.0, v))  # -0.0 < 0.0
    return v


def _holds(lo: Any, hi: Any, values: list[Any], signed_zero: bool = False) -> bool:
    """Whether [lo, hi] holds every non-NULL, non-NaN value. Delta compares
    -0.0 and 0.0 equal; Iceberg orders -0.0 below 0.0 (`signed_zero`), so a
    maximum of -0.0 over a file holding 0.0 would let its readers skip the
    file."""
    for v in values:
        if v is None or (isinstance(v, float) and math.isnan(v)):
            continue
        if isinstance(lo, float) and math.isnan(lo) or isinstance(hi, float) and math.isnan(hi):
            return False
        if not (_key(lo, signed_zero) <= _key(v, signed_zero) <= _key(hi, signed_zero)):
            return False
    return True


def main(engine: str) -> None:
    schema = pa.schema(
        [
            pa.field(n, t, nullable=True, metadata={b"PARQUET:field_id": str(i + 1).encode()})
            for i, (n, (t, _)) in enumerate(COLUMNS.items())
        ]
    )
    width = max(len(v) for _, v in COLUMNS.values())
    data = {n: pa.array(v + [None] * (width - len(v)), t) for n, (t, v) in COLUMNS.items()}
    table = pa.table(data, schema=schema)
    store = store_for(engine)
    state = store.kept(table.append_column("__weight", pa.array([1] * width, pa.int64())))
    out: dict[str, Any] = {"engine": engine, "columns": {}}
    with tempfile.TemporaryDirectory() as d:
        files = store.write_files(state, schema, f"{d}/sink")
        if files is None:
            print(json.dumps({"engine": engine, "writes_files": False}))
            return
        back = pa.concat_tables([pq.read_table(f) for f in files])
        metas = [pq.ParquetFile(f).metadata for f in files]
        arrow = metas[0].schema.to_arrow_schema()
        for name in COLUMNS:
            groups, physical, logical = [], None, None
            per_file = []  # (lo, hi, values) of each file: readers skip by file
            for f, meta in zip(files, metas, strict=True):
                leaves = {meta.schema.column(j).path: j for j in range(meta.num_columns)}
                j = leaves[name]
                physical = meta.schema.column(j).physical_type
                logical = str(meta.schema.column(j).logical_type)
                mine = [meta.row_group(g).column(j).statistics for g in range(meta.num_row_groups)]
                groups += mine
                mine = [g for g in mine if g is not None and g.has_min_max]
                if mine:
                    vals = pq.read_table(f, columns=[name]).column(name).to_pylist()
                    per_file.append((min(g.min for g in mine), max(g.max for g in mine), vals))
            values = back.column(name).to_pylist()
            ranged = [g for g in groups if g is not None and g.has_min_max]
            lo = min((g.min for g in ranged), default=None)
            hi = max((g.max for g in ranged), default=None)
            meta_ = arrow.field(name).metadata or {}
            out["columns"][name] = {
                "physical": physical,
                "logical": logical,
                "arrow": str(back.schema.field(name).type),
                "field_id": meta_.get(b"PARQUET:field_id", b"").decode() or None,
                "nullable": arrow.field(name).nullable,
                "files": len(files),
                "nulls": sum(g.null_count for g in groups if g and g.has_null_count),
                "null_counts_in_every_group": all(
                    g is not None and g.has_null_count for g in groups
                ),
                "lo": repr(lo),
                "hi": repr(hi),
                "bounded": None if lo is None else all(_holds(*p) for p in per_file),
                "bounded_iceberg": None
                if lo is None
                else all(_holds(*p, signed_zero=True) for p in per_file),
                "read_back_equal": repr(values) == repr(table.column(name).to_pylist()),
            }
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main(sys.argv[1])
