"""How Spark's Parquet reader finds a column by field id (#3684, ruling 413 A3).

A file whose columns carry field ids under names the table no longer uses
(`old`, id 1; `k`, id 2), read in a schema that names them by id (`id`, id 1;
`key`, id 2; `gone`, id 3, which no file has):

- `option`: the session setting off, `spark.sql.parquet.fieldId.read.enabled`
  passed as an option of the read;
- `session`: the session setting on;
- `session-no-ids`: the setting on, a file without field ids, under
  `spark.sql.parquet.fieldId.read.ignoreMissing` false and true.

Each with the vectorized reader on and off. Run it on homelab with the
repository's environment:

    uv run python engines/spark/probes/parquet_field_ids.py > out.json
"""

import json
import sys
import tempfile

import pyarrow as pa
import pyarrow.parquet as pq
from pyspark.sql import types as T

from sverify_spark import engine as E

ENABLED = "spark.sql.parquet.fieldId.read.enabled"
IGNORE = "spark.sql.parquet.fieldId.read.ignoreMissing"


def field(name, typ, i):
    return T.StructField(name, typ, True, {"parquet.field.id": i})


SCHEMA = T.StructType(
    [field("id", T.LongType(), 1), field("key", T.StringType(), 2), field("gone", T.LongType(), 3)]
)


def observe(spark, path, options=None):
    try:
        r = spark.read.schema(SCHEMA)
        for k, v in (options or {}).items():
            r = r.option(k, v)
        return sorted((tuple(x) for x in r.parquet(path).collect()), key=repr)
    except Exception as e:
        return "raises: " + (str(e).strip().splitlines() or [type(e).__name__])[0][:240]


def main() -> None:
    spark = E.session()
    d = tempfile.mkdtemp()
    ids = pa.schema(
        [
            pa.field("old", pa.int64(), metadata={"PARQUET:field_id": "1"}),
            pa.field("k", pa.string(), metadata={"PARQUET:field_id": "2"}),
        ]
    )
    with_ids, without = f"{d}/ids.parquet", f"{d}/no-ids.parquet"
    pq.write_table(pa.table({"old": [1, 2], "k": ["x", None]}, schema=ids), with_ids)
    pq.write_table(pa.table({"id": [1, 2], "key": ["x", None]}), without)
    before = {k: spark.conf.get(k) for k in (ENABLED, IGNORE)}
    out = []
    for vectorized in ("true", "false"):
        spark.conf.set("spark.sql.parquet.enableVectorizedReader", vectorized)
        cases = [
            ("option", with_ids, {ENABLED: "false", IGNORE: "false"}, {ENABLED: "true"}),
            ("session", with_ids, {ENABLED: "true", IGNORE: "false"}, None),
            ("session-no-ids", without, {ENABLED: "true", IGNORE: "false"}, None),
            ("session-no-ids", without, {ENABLED: "true", IGNORE: "true"}, None),
        ]
        for name, path, conf, options in cases:
            for k, v in conf.items():
                spark.conf.set(k, v)
            out.append(
                {
                    "case": name,
                    "vectorized": vectorized == "true",
                    "session": conf,
                    "read_options": options or {},
                    "observed": observe(spark, path, options),
                }
            )
    spark.conf.unset("spark.sql.parquet.enableVectorizedReader")
    for k, v in before.items():
        spark.conf.set(k, v)
    json.dump({"spark": spark.version, "cases": out}, sys.stdout, indent=1)


if __name__ == "__main__":
    main()
