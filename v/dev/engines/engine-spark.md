# Spark

<style>
main table, main .gd-table-scroll > table {
  table-layout: fixed; width: 100% !important; min-width: 0; font-size: 0.85rem;
}
main table th, main table td {
  overflow-wrap: anywhere; white-space: normal; vertical-align: top;
}
main table code { white-space: normal; }
main :not(pre) > code { font-size: 0.875em !important; line-height: inherit; }
main section.level2 {
  border-top: 1px solid var(--bs-border-color, #dee2e6);
  margin-top: 2.25rem; padding-top: 0.75rem;
}
</style>

`sverify-spark` runs a verified plan on Apache Spark 4 and writes it as Spark SQL.


# When you need it

You need Spark (`engine="spark"`) to:

- run a verified plan on a local Spark session, or on the session you pass as the engine;
- verify under Spark's own semantics (`semantics="spark"`);
- write a plan as Spark SQL (`dialect="spark"`), which needs no PySpark.


# Install

``` bash
# skip: installs software on the reader's machine
pip install 'sverify[spark]'     # runs plans: adds PySpark 4.3, needs Java 17 or 21
pip install sverify-spark        # writes Spark SQL and verifies under Spark's profile, without PySpark
```

The extra installs `sverify-spark[run]`, which requires `pyspark>=4.3.0,<4.4`. The package is released with sverify at the same version and registers its [EnginePlugin](../reference/engines.EnginePlugin.md#sverify.engines.EnginePlugin) in the entry-point group `sverify.engines`. The session needs a JVM (`JAVA_HOME` or `java` on `PATH`).

The engine is fixed to Spark 4.3, the minor its facts probe ([D70](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d70-engine-versions-probed-in-range-out-of-range)). A run on an unprobed patch of 4.3 warns ([EngineVersionWarning](../reference/errors.EngineVersionWarning.md#sverify.errors.EngineVersionWarning)), and a run on another minor is refused ([EngineVersionError](../reference/errors.EngineVersionError.md#sverify.errors.EngineVersionError)). The version your session reports decides. The [realizability table](../ledgers/realizability.md) names the probed patch.


# What sverify proves on Spark

Sverify verifies a plan under the portable profile and writes Spark SQL through a generated lowering. The proof states the result: for a plan without guards, Spark under ANSI mode returns the rows the portable semantics computes. For a plan with its guards kept, Spark returns those rows wherever it does not raise on the lowered plan. Both statements hold for a catalog of doubles and a plan whose constants are doubles ([what is proved](../design/proved-theorems.md)). The SQL writer is tested against the portable semantics and trusted ([what a proved engine run covers](../design/trusted-base.md#what-a-proved-engine-run-covers)).


# Spark's profile

Spark's profile states what Spark 4.3 computes under `SPARK_CONF`, from its [facts](https://github.com/AlexanderNenninger/sverify/tree/main/engines/spark/facts):

- Under ANSI mode, integer overflow and a zero divisor raise, as the portable semantics does ([int-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-int-arith.json), [int-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-int-divide.json)). Integer `div` and `%` truncate ([int-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-int-modulus.json)); `/` divides as doubles.
- A double divided by zero raises ([double-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-double-divide.json)).
- NULLs sort first ascending and last descending ([null-order](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-null-order.json)).
- Integer `AVG` is a `DOUBLE` ([avg-int](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-avg-int.json)).
- Decimals follow Hive's result types and round half up ([decimal-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-decimal-arith.json)).
- Regular expressions are `java.util.regex` ([regex](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-regex.json)).

The profile is a sibling of the others, and it refines neither DuckDB's nor Polars's nor the portable semantics ([Engine profiles](../design/engine-profiles.md#spark-as-a-profile)).


# Shims

Spark gives the portable profile's value natively for 39 options. For the rest, the translation applies 13 shims, each giving the portable profile's value, by a theorem or by tests (the [realizability table](../ledgers/realizability.md#shims) says which, row by row):

| Shim | What it does | Cost | Options |
|----|----|----|----|
| `decimal_negate_sub` | negates a decimal as `0 - x`, since Spark's `-x` rounds past 34 digits ([SP-1](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/SP-1.json)) | expression | dec.arith: `overflow` |
| `int_sum_decimal` | sums an integer column as exact `DECIMAL(38,0)` values, since Spark raises as soon as a partial sum leaves 64 bits | expression | agg.isum: `overflow` |
| `integer power as checked products` | writes integer `POWER` as products that raise on overflow | expression | int.pow: `on_domain_error`, int.pow: `overflow` |
| [decimal_cast](../reference/sql.Dialect.md#sverify.sql.Dialect.decimal_cast) | writes a double-to-decimal cast as the portable semantics rounds it | expression | cast.dec: `decimal_rescale` |
| `log(b, x) domain guard` | guards a logarithm's domain | expression | fp.log: `on_domain_error` |
| `substr_from_one` | takes a substring that starts before the string from position 1 | expression | `zero_start` |
| `int_avg_decimal` | computes an integer `AVG` as the exact sum divided by the count | expression | `avg_int_result` |
| `quantile_guard` | guards a quantile's interpolation | sort | `quantile_interp` |
| `writer_sort` | sorts on the keys, so that ties are picked by the portable profile's order | sort | agg.first: `tie_pick`, agg.list: `tie_order` |
| `null_order` | writes the NULL placement of every sort key | argument | `null_order` |
| `sort on the keys` | sorts on the keys where the plan needs rows clustered | sort | `clustered` |
| `collect_nulls_empty` | writes list aggregates over NULLs and empty groups as the portable semantics states them | expression | agg.list: `empty_group_aggregates` |
| `agg_nulls` | writes `FIRST` over NULLs as the portable semantics states it | expression | agg.first: `agg_nulls` |

The counts and each option's class are in the [realizability table](../ledgers/realizability.md#spark-430).


# Known engine differences

- A `BIGINT` `SUM` raises as soon as a partial sum leaves 64 bits, which depends on row order ([sum-int](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-sum-int.json)).
- Spark's cast of a double to a decimal rounds the double's shortest text, so `CAST(1.005D AS DECIMAL(10,2))` is 1.01 where the portable semantics gives 1.00 ([double-to-decimal](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-double-to-decimal.json), [Engine profiles](../design/engine-profiles.md#spark-as-a-profile)).
- Past 38 digits Spark cuts a decimal's scale to no less than 6 ([decimal-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-decimal-arith.json)).
- `TIME` casts and arithmetic need `spark.sql.timeType.enabled`, which `SPARK_CONF` sets and Spark 4.3 leaves off ([time-type](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-time-type.json)).
- The parser refuses a statement nested about 80 levels deep ([exec-parser-depth](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-exec-parser-depth.json)); sverify then raises [Unsupported](../reference/sql.Unsupported.md#sverify.sql.Unsupported) naming the fact.

The [ledgers](../ledgers/) render every Spark fact, searchable by id, function and option.


# Settings

A run reads the session's `spark.conf`. These settings refuse every run when they differ from `SPARK_CONF` (`sverify_spark.dialect`): `spark.sql.ansi.enabled`, `spark.sql.timestampType` (`TIMESTAMP_NTZ`), `spark.sql.session.timeZone` (UTC), `spark.sql.caseSensitive`, `spark.sql.parser.escapedStringLiterals` and `spark.sql.variable.substitute` (false), and `spark.sql.optimizer.excludedRules`, whose list has to hold `org.apache.spark.sql.catalyst.optimizer.InferFiltersFromConstraints` beside any rules of your own. Without it Spark copies a filter on a join key to the other table, where it can overflow on rows that the join drops ([exec-evaluation-order](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-exec-evaluation-order.json)). These refuse only the plans whose options they change: `spark.sql.legacy.statisticalAggregate`, `spark.sql.decimalOperations.allowPrecisionLoss` and `spark.sql.legacy.percentileDiscCalculation` ([`EngineTables.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/SubstraitLean/EngineTables.lean)). Sverify's local session starts with `SPARK_CONF`; a session you pass in is checked as it is.


# Reading tables in object stores

A Delta or Iceberg source reaches Spark as the Parquet files of its version, which the session reads with its own Parquet reader on a local session, a cluster and Spark Connect alike ([table formats](../examples/how-to-table-formats.md#reading-a-table-as-a-change-source)). The driver opens no data file: the read finds each column by field id or by the table's physical name ([\#3684](https://github.com/AlexanderNenninger/sverify/issues/3684)). Spark reads the files at the table's column types and doesn't compare them with each file's own types, which the format's protocol keeps equal to the table's or narrower ([trusted base](../design/trusted-base.md)).

The session reads with its own settings and credentials, never the source's [Storage](../reference/io.Storage.md#sverify.io.Storage) or an Iceberg catalog's FileIO options. On a cluster or Spark Connect, the deleted positions sverify reads in the driver go into the query plan, up to 10,000 in a file and 100,000 in all, and a table with more is refused ([\#3760](https://github.com/AlexanderNenninger/sverify/issues/3760)). Spark has no filesystem for `s3://`, so give it Hadoop's S3A for that scheme, with the store's endpoint and credentials as for any of its reads:

``` python
# skip: fetches hadoop-aws and the AWS SDK from Maven Central
from pyspark.sql import SparkSession

spark = (
    SparkSession.builder.config("spark.jars.packages", "org.apache.hadoop:hadoop-aws:3.5.0")
    .config("spark.hadoop.fs.s3.impl", "org.apache.hadoop.fs.s3a.S3AFileSystem")
    .getOrCreate()
)
```

hadoop-aws matches the Hadoop of PySpark 4.3, 3.5.0. Iceberg tables, and Delta tables with column mapping by id, are read by Parquet field id, which Spark does only with `spark.sql.parquet.fieldId.read.enabled` on the session (sverify's own session sets it, in `SPARK_CONF`). It changes only reads whose schema names field ids. A local session without a filesystem for the files' scheme reads the table through Arrow instead. A source with a [where](../reference/sql.Dialect.md#sverify.sql.Dialect.where) reads through Arrow on a local session and is refused on a cluster or Connect session, since its condition is DuckDB SQL.


# Limits

- Spark refuses `rows="sequence"` when the plan does not fix the row order, since its tables have no row order. A result sorted on a key of its input runs, with `rows="multiset"`.
- Spark refuses a double `POWER` and a double `atan2`: `POWER`'s rounding is not the model's `pow` and `power(±1, ±∞)` is NaN there, and `atan2` reads -0.0 as 0.0 (`pow_one_inf`, `round_zero_sign`).
- A decimal sum or product whose type would pass 38 digits at a scale above 6 is refused, as is division of a decimal by an integer (an `AVG` of decimals) whose result passes 12 decimal places, 32 integer digits, or 37 digits at a scale above 6, and a double-to-decimal cast to more than 18 digits.
- String columns must use the default `UTF8_BINARY` collation.
- The soundness theorem covers plans without guards.
- The SQL writer and the session are tested and trusted.

Spark 4.3 is in the 1.x promise ([Stability in 1.x](../semantics/stability.md#engines)). The other engines are [DuckDB](engine-duckdb.md) and [Polars](engine-polars.md); [Engines and installs](../design/engines.md) compares all of them, and names what exists outside the tree.
