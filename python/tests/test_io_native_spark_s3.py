"""Spark reads a scan of files in an object store itself (#3684, N12 of #173;
tier 2 of the design note's cluster tests): a Delta table and Parquet files
read by field id with an equality delete, on moto's S3 server, over `s3://` with
Hadoop's S3A filesystem, on a classic session and on Spark Connect.

The client runs in a process of its own, with the driver's Parquet and
filesystem reads made to raise, so the rows can only come from the session's
own reader; the session gets the store's endpoint and keys from its own
settings, never from the source's `Storage`.

S3A is hadoop-aws and the AWS SDK's bundle, about 600 MB from Maven Central,
which these tests fetch through `spark.jars.packages`. They run where
`SVERIFY_SPARK_S3A` names that package (`org.apache.hadoop:hadoop-aws:3.5.0`
for pyspark 4.3's Hadoop 3.5.0), as on homelab; elsewhere they skip."""

import json
import os
import pickle
import subprocess
import sys
from collections import Counter
from dataclasses import replace

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from sverify._scan import EqualityDelete, Scan
from test_io_native import native, s3_orders

pytestmark = pytest.mark.backend("spark")

PACKAGE = os.environ.get("SVERIFY_SPARK_S3A")

CLIENT = """
import builtins, json, pickle, sys
import pyarrow.fs, pyarrow.parquet as pq
from pyspark.sql import SparkSession
from sverify_spark.dialect import SPARK_CONF
from sverify_spark.scan import spark_scan

kind, endpoint, package, path = sys.argv[1:]
with open(path, "rb") as f:
    scan = pickle.load(f)

def no_driver_read(*args, **kwargs):
    raise AssertionError("the driver opened a data file")

for name in ("read_schema", "read_table", "read_metadata", "ParquetFile", "ParquetDataset"):
    setattr(pq, name, no_driver_read)
pyarrow.fs.S3FileSystem = no_driver_read
real_open = builtins.open
builtins.open = lambda f, *a, **k: (
    no_driver_read() if str(f).endswith(".parquet") else real_open(f, *a, **k)
)

builder = SparkSession.builder
builder = builder.remote("local[2]") if kind == "connect" else builder.master("local[2]")
conf = {
    **SPARK_CONF,
    "spark.jars.packages": package,
    "spark.hadoop.fs.s3.impl": "org.apache.hadoop.fs.s3a.S3AFileSystem",
    "spark.hadoop.fs.s3a.endpoint": endpoint,
    "spark.hadoop.fs.s3a.endpoint.region": "us-east-1",
    "spark.hadoop.fs.s3a.path.style.access": "true",
    "spark.hadoop.fs.s3a.connection.ssl.enabled": "false",
    "spark.hadoop.fs.s3a.access.key": "test",
    "spark.hadoop.fs.s3a.secret.key": "test",
    "spark.ui.enabled": "false",
}
for k, v in conf.items():
    builder = builder.config(k, v)
spark = builder.getOrCreate()
if kind == "classic":
    from sverify_spark.scan import reads
    assert reads(spark, scan), "the session has a filesystem for s3"
rows = spark_scan(spark, scan).toArrow().to_pylist()
print(json.dumps(rows, default=str))
spark.stop()
"""


@pytest.fixture
def s3a():
    from spark_session import needs_jvm

    needs_jvm()
    if not PACKAGE:
        pytest.skip("set SVERIFY_SPARK_S3A to hadoop-aws's Maven coordinates to read over S3A")
    return PACKAGE


def bag(rows: list[dict]) -> Counter:
    return Counter(
        tuple("nan" if isinstance(v, float) and v != v else v for v in r.values()) for r in rows
    )


def read_in_client(kind: str, scan: Scan, endpoint: str, tmp_path) -> list[dict]:
    if kind == "connect":
        pytest.importorskip("grpc")
    path = tmp_path / "scan.pickle"
    path.write_bytes(pickle.dumps(replace(scan, storage=None)))
    out = subprocess.run(
        [sys.executable, "-c", CLIENT, kind, endpoint, PACKAGE or "", str(path)],
        capture_output=True,
        text=True,
        timeout=900,
    )
    assert out.returncode == 0, out.stderr[-4000:]
    return json.loads(out.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("kind", ["classic", "connect"])
@pytest.mark.parametrize("mapped", [True, False], ids=["mapped", "encoded paths"])
def test_a_delta_table_in_s3(kind, mapped, lake, s3a, tmp_path):
    """Partitioned, and column-mapped by name: physical names and partition
    values, all from the log. Or with the partition values in the paths."""
    root, store = lake
    src = s3_orders(root, store, mapped=mapped)
    scan = native(src)
    assert all(f.startswith("s3://") for f in scan.files)
    want = src.snapshot().table.to_pylist()
    got = read_in_client(kind, scan, store.options()["AWS_ENDPOINT_URL"], tmp_path)
    assert bag(got) == bag(want)


@pytest.mark.parametrize("kind", ["classic", "connect"])
def test_parquet_files_by_field_id_with_an_equality_delete(kind, lake, s3a, tmp_path):
    """Iceberg's shape: columns found by field id under other names, a column
    one file lacks, a narrower integer, and an equality delete file."""
    boto3 = pytest.importorskip("boto3")
    root, store = lake
    bucket = root.removeprefix("s3://")
    s3 = boto3.client(
        "s3",
        endpoint_url=store.options()["AWS_ENDPOINT_URL"],
        aws_access_key_id="test",
        aws_secret_access_key="test",
        region_name="us-east-1",
    )

    def put(name: str, table: pa.Table) -> str:
        local = tmp_path / name
        pq.write_table(table, local)
        s3.upload_file(str(local), bucket, name)
        return f"{root}/{name}"

    def field(name, type_, i):
        return pa.field(name, type_, metadata={"PARQUET:field_id": str(i)})

    a = put(
        "a.parquet",
        pa.table(
            {"old_id": pa.array([1, 2, 3], pa.int32()), "k": ["x", None, "z"]},
            schema=pa.schema([field("old_id", pa.int32(), 1), field("k", pa.string(), 2)]),
        ),
    )
    b = put(
        "b.parquet",
        pa.table(
            {"id": pa.array([4, 5], pa.int64()), "k": ["x", "y"], "v": [0.5, -0.0]},
            schema=pa.schema(
                [
                    field("id", pa.int64(), 1),
                    field("k", pa.string(), 2),
                    field("v", pa.float64(), 3),
                ]
            ),
        ),
    )
    dele = put(
        "d.parquet",
        pa.table(
            {"key": [None, "x"]},
            schema=pa.schema([field("key", pa.string(), 2)]),
        ),
    )
    schema = pa.schema([("id", pa.int64()), ("key", pa.string()), ("v", pa.float64())])
    scan = Scan(
        (a, b),
        schema,
        field_ids=(1, 2, 3),
        equality=(EqualityDelete(dele, (2,), ("key",), (a,)),),
    )
    got = read_in_client(kind, scan, store.options()["AWS_ENDPOINT_URL"], tmp_path)
    assert bag(got) == bag(
        [
            {"id": 3, "key": "z", "v": None},
            {"id": 4, "key": "x", "v": 0.5},
            {"id": 5, "key": "y", "v": 0.0},
        ]
    )
