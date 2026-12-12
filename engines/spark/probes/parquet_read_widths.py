"""Spark's Parquet reader against `Scan.widens` (#3684, ruling 413 W1).

`sverify_spark.scan` reads a scan's files in a schema built from the descriptor
alone, each column at the table's own width, and no longer checks
`Scan.widens` in the driver. This probe writes, for each pair of file type and
table type, one Parquet file of the file type's edge values (its bounds, zero,
NULL, and for doubles NaN, both zeros and the infinities), reads it with
`spark_scan`, and compares with `Scan.to_arrow`, the reference reader. It runs
with the vectorized reader on and off, and with the column found by name and
by field id (on sverify's session, which reads by field id; ruling 413 A6).

Each pair is one of:
- `same`: Spark reads the values `Scan.to_arrow` gives (`widens` accepts the pair);
- `raises`: Spark's reader refuses the file when the plan runs;
- `same-not-widened`: `widens` refuses the pair, and Spark reads the values the
  reference reader gives;
- `other-values`: Spark reads other values without raising (W2: back to the
  theory advisor);
- `raises-widened`: `widens` accepts the pair and Spark refuses it.

A second part (ruling 420 T5) reads each table type's equal pair from a file
Spark's own writer wrote at its defaults (decimals of up to 18 digits stored as
INT32 or INT64), as a table written by a Spark job is. A type Spark does not
write (the unsigned integers) is `not-written`.

Run it with the repository's environment, on homelab (a Spark session):

    uv run python engines/spark/probes/parquet_read_widths.py > out.json
"""

import decimal
import glob
import json
import math
import sys
import tempfile
from collections import Counter

import pyarrow as pa
import pyarrow.parquet as pq

from sverify._scan import Scan
from sverify_spark import engine as E
from sverify_spark.scan import spark_scan

D = decimal.Decimal

FILE_TYPES: dict[str, tuple[pa.DataType, list]] = {
    "int8": (pa.int8(), [-(2**7), 2**7 - 1, 0, None]),
    "int16": (pa.int16(), [-(2**15), 2**15 - 1, 0, None]),
    "int32": (pa.int32(), [-(2**31), 2**31 - 1, 0, None]),
    "int64": (pa.int64(), [-(2**63), 2**63 - 1, 0, None]),
    "uint8": (pa.uint8(), [0, 2**8 - 1, None]),
    "uint16": (pa.uint16(), [0, 2**16 - 1, None]),
    "uint32": (pa.uint32(), [0, 2**32 - 1, None]),
    "uint64": (pa.uint64(), [0, 2**64 - 1, None]),
    "float32": (
        pa.float32(),
        [-0.0, 0.0, 1.5, 3.4e38, float("inf"), float("-inf"), float("nan"), None],
    ),
    "float64": (
        pa.float64(),
        [-0.0, 0.0, 1.5, 1.7e308, float("inf"), float("-inf"), float("nan"), None],
    ),
    "decimal(8,2)": (pa.decimal128(8, 2), [D("999999.99"), D("-999999.99"), D("0.01"), None]),
    "decimal(10,2)": (pa.decimal128(10, 2), [D("99999999.99"), D("-0.01"), None]),
    "decimal(10,4)": (pa.decimal128(10, 4), [D("999999.9999"), D("0.0001"), None]),
    "decimal(18,0)": (pa.decimal128(18, 0), [D("999999999999999999"), D("-1"), None]),
    "string": (pa.string(), ["", "x", "2024-01-01", "7", None]),
    "large_string": (pa.large_string(), ["", "é", None]),
    "binary": (pa.binary(), [b"", b"\x00\xff", None]),
    "bool": (pa.bool_(), [True, False, None]),
    "date32": (pa.date32(), [0, 19000, -719162, None]),
    "timestamp[us]": (pa.timestamp("us"), [0, 1_700_000_000_000_000, None]),
    "timestamp[ms]": (pa.timestamp("ms"), [0, 1_700_000_000_000, None]),
    "timestamp[ns]": (pa.timestamp("ns"), [0, 1_700_000_000_000_000_000, None]),
    "timestamp[us,UTC]": (pa.timestamp("us", "UTC"), [0, None]),
    "time64[us]": (pa.time64("us"), [0, 86_399_999_999, None]),
    "list<int32>": (pa.list_(pa.int32()), [[1, None], [], None]),
    "list<int64>": (pa.list_(pa.int64()), [[2**40], None]),
}

NAMINGS = ("name", "id")
"""The column found by its name, and by its Parquet field id under another name."""

TABLE_TYPES: dict[str, pa.DataType] = {
    "int8": pa.int8(),
    "int16": pa.int16(),
    "int32": pa.int32(),
    "int64": pa.int64(),
    "uint8": pa.uint8(),
    "uint16": pa.uint16(),
    "uint32": pa.uint32(),
    "uint64": pa.uint64(),
    "float32": pa.float32(),
    "float64": pa.float64(),
    "decimal(8,2)": pa.decimal128(8, 2),
    "decimal(10,2)": pa.decimal128(10, 2),
    "decimal(10,4)": pa.decimal128(10, 4),
    "decimal(18,0)": pa.decimal128(18, 0),
    "string": pa.string(),
    "large_string": pa.large_string(),
    "binary": pa.binary(),
    "bool": pa.bool_(),
    "date32": pa.date32(),
    "timestamp[us]": pa.timestamp("us"),
    "timestamp[ns]": pa.timestamp("ns"),  # Iceberg v3: date to timestamp_ns
    "time64[us]": pa.time64("us"),
    "list<int32>": pa.list_(pa.int32()),
    "list<int64>": pa.list_(pa.int64()),
}


def key(v):
    if isinstance(v, float):
        return "nan" if math.isnan(v) else v + 0.0
    if isinstance(v, list):
        return tuple(key(x) for x in v)
    return v


def bag(t: pa.Table) -> Counter:
    return Counter(key(r["v"]) for r in t.to_pylist())


def first_line(e: BaseException) -> str:
    return (str(e).strip().splitlines() or [type(e).__name__])[0][:240]


def compare(spark, scan: Scan, widened: bool) -> dict:
    """One read: the outcome, and the values or error behind anything but `same`."""
    try:
        want, want_err = bag(scan.to_arrow()), None
    except Exception as e:  # the reference reader refuses it
        want, want_err = None, first_line(e)
    try:
        got, err = bag(spark_scan(spark, scan).toArrow()), None
    except Exception as e:
        got, err = None, first_line(e)
    if err is not None:
        kind = "raises-widened" if widened else "raises"
    elif want is not None and got == want:
        kind = "same" if widened else "same-not-widened"
    else:
        kind = "other-values"
    row: dict = {"outcome": kind}
    if kind == "other-values":
        row["spark"] = sorted(map(repr, got or {}))
        row["reference"] = want_err or sorted(map(repr, want or {}))
    if kind.startswith("raises"):
        row["error"] = err
    return row


def spark_written(spark, d: str) -> list[dict]:
    """Each table type's equal pair, from a file Spark's writer wrote at its defaults."""
    out = []
    for tname, t in TABLE_TYPES.items():
        values = FILE_TYPES[tname][1]
        path = f"{d}/spark-{len(out)}"
        row: dict = {"writer": "spark", "file": tname, "table": tname}
        try:
            spark.createDataFrame(pa.table({"v": pa.array(values, t)})).coalesce(1).write.parquet(
                path
            )
        except Exception as e:  # a type Spark does not write
            out.append(row | {"outcome": "not-written", "error": first_line(e)})
            continue
        parts = tuple(sorted(glob.glob(f"{path}/part-*.parquet")))
        row["physical"] = str(pq.ParquetFile(parts[0]).schema.column(0).physical_type)
        row["stored"] = str(pq.read_schema(parts[0]).field("v").type)
        for vectorized in ("true", "false"):
            spark.conf.set("spark.sql.parquet.enableVectorizedReader", vectorized)
            scan = Scan(parts, pa.schema([("v", t)]))
            out.append(row | {"vectorized": vectorized == "true"} | compare(spark, scan, True))
            print(f"{vectorized:5} spark-written {tname:<14} {out[-1]['outcome']}", file=sys.stderr)
    spark.conf.unset("spark.sql.parquet.enableVectorizedReader")
    return out


def main() -> None:
    spark = E.session()  # SPARK_CONF: field ids on (ruling 413 A6)
    d = tempfile.mkdtemp()
    out = []
    files: dict[tuple[str, str], str] = {}
    for naming in NAMINGS:
        for name, (t, values) in FILE_TYPES.items():
            path = f"{d}/{len(files)}.parquet"
            if naming == "id":  # another name in the file, found by its id
                f = pa.field("w", t, metadata={"PARQUET:field_id": "1"})
                pq.write_table(pa.table({"w": pa.array(values, t)}, schema=pa.schema([f])), path)
            else:
                pq.write_table(pa.table({"v": pa.array(values, t)}), path)
            files[naming, name] = path
    for vectorized in ("true", "false"):
        spark.conf.set("spark.sql.parquet.enableVectorizedReader", vectorized)
        for (naming, fname), path in files.items():
            for tname, t in TABLE_TYPES.items():
                ids = (1,) if naming == "id" else None
                scan = Scan((path,), pa.schema([("v", t)]), field_ids=ids)
                widened = Scan.widens(FILE_TYPES[fname][0], t)
                row = {"vectorized": vectorized == "true", "naming": naming, "file": fname,
                       "table": tname, "widens": widened}  # fmt: skip
                row |= compare(spark, scan, widened)
                out.append(row)
                print(
                    f"{vectorized:5} {naming:4} {fname:>18} -> {tname:<14} {row['outcome']}",
                    file=sys.stderr,
                )
    spark.conf.unset("spark.sql.parquet.enableVectorizedReader")
    written = spark_written(spark, d)
    json.dump(
        {"spark": spark.version, "pairs": out, "spark_written": written},
        sys.stdout,
        indent=1,
        default=str,
    )


if __name__ == "__main__":
    main()
