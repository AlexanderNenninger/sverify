"""The type promotions Delta and Iceberg allow read on Spark as the reference reads them.

Spark reads a scan's files at the table's types without comparing each file's
own (`sverify_spark.scan`), so its read rests on `Scan`'s precondition, which
the formats' protocols meet (ruling 420). Each file type a protocol lets stand
under a table type must be a pair the fact `spark-parquet-read-widths` records
as reading the reference's values in all four ways it probes (the vectorized
reader on and off, the column found by name and by field id). The pins below
fail on a reader feature or format version added later, until its pairs are
probed.
"""

import json
from typing import get_args

import pytest

from _repo import ROOT, needs_repo
from sverify.io import delta

pytestmark = needs_repo

MATRIX = ROOT / "engines" / "spark" / "probes" / "parquet-read-widths.json"

PROMOTIONS: dict[str, list[tuple[str, str]]] = {
    # Without `typeWidening` a column keeps its type: changing it rewrites the table.
    # https://github.com/delta-io/delta/blob/master/PROTOCOL.md#type-widening
    "delta": [],
    # https://iceberg.apache.org/spec/#schema-evolution
    "iceberg v1, v2": [
        ("int32", "int64"),
        ("float32", "float64"),
        ("decimal(8,2)", "decimal(10,2)"),
    ],
    # v3 adds date to timestamp and to timestamp_ns.
    "iceberg v3": [("date32", "timestamp[us]"), ("date32", "timestamp[ns]")],
}


def probed(file: str, table: str) -> list[dict]:
    pairs = json.loads(MATRIX.read_text(encoding="utf-8"))["pairs"]
    found = [p for p in pairs if (p["file"], p["table"]) == (file, table)]
    assert len(found) == 4, f"{file} -> {table}: probed {len(found)} ways of 4"
    return found


def test_delta_native_reads_no_type_widening():
    assert {
        "deletionVectors",
        "timestampNtz",
        "v2Checkpoint",
        "vacuumProtocolCheck",
    } == delta._NATIVE_FEATURES


def test_iceberg_tables_are_read_at_format_versions_1_to_3():
    from pyiceberg.table import metadata

    members = get_args(get_args(metadata.TableMetadata)[0])
    assert {m.model_fields["format_version"].default for m in members} == {1, 2, 3}


ALLOWED = [p for pairs in PROMOTIONS.values() for p in pairs]


@pytest.mark.parametrize("file, table", ALLOWED, ids=[f"{f}->{t}" for f, t in ALLOWED])
def test_each_promotion_reads_the_reference_s_values_or_spark_refuses_the_type(file, table):
    """Spark has no nanosecond timestamp, so the route refuses a `timestamp[ns]`
    table before it reads a file (`spark-timestamp-precision`)."""
    found = probed(file, table)
    if table == "timestamp[ns]":
        assert all("nanosecond timestamps are not supported" in p.get("error", "") for p in found)
    else:
        assert {p["outcome"] for p in found} <= {"same", "same-not-widened"}
