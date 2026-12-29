# sverify-spark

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


# `sverify_spark`

sverify's Spark engine (#1189): the Spark SQL dialect (`sverify_spark.dialect`: `SPARK`, `SPARK_CONF`), with shims where Spark differs from the portable semantics, proved against Spark's facts (`Rel.spark_sound`), and the runner on a Spark session (`sverify_spark.engine`), registered as the [ProfilePlugin](../reference/profiles.ProfilePlugin.md#sverify.profiles.ProfilePlugin) `PLUGIN` under the entry-point group `sverify.profiles`.

Spark's settings: a run reads the session's `spark.conf`: sverify's local session (`sverify_spark.engine.session`, which starts with `SPARK_CONF`) or the session passed as the engine. The facts were probed under ANSI mode, with `TIMESTAMP` as `TIMESTAMP_NTZ` and the session time zone UTC (spark-exec-settings); the writer's SQL relies on those and on `caseSensitive` and `escapedStringLiterals`, so a session that changes them refuses every run. The legacy statistics, decimal-precision and `percentile_disc` settings refuse only plans whose options they change.


## `PLUGIN`

``` python
PLUGIN
```

Spark's plugin, registered under the entry-point group `sverify.profiles`.


## `SETTINGS`

``` python
SETTINGS: tuple[Setting, ...]
```

The settings Spark's profile assumes.


# `sverify_spark.dialect`

Apache Spark SQL (and Databricks SQL) with the Lean model's semantics.

Targets Spark 4 with the session configuration of `SPARK_CONF`, above all ANSI mode: without it integer overflow wraps around and a bad cast is NULL, where the Lean model (and this SQL) raises. Every hook either emits SQL whose result is the Lean value, checked on a local Spark session by `engines/spark/tests/test_sql_spark.py`, or raises [Unsupported](../reference/sql.Unsupported.md#sverify.sql.Unsupported). The divergences:

- **Integers** are `BIGINT`. In ANSI mode `+`, `-`, `*`, negation and `MIN div -1` raise on overflow. `/` returns a double, so integer division is `div`, which truncates; `%` has the sign of the dividend. A literal without a cast is an `INT` (or a `DECIMAL` beyond 64 bits), so every integer constant is cast. `SUM` of `BIGINT` raises as soon as a partial sum overflows, though Lean's is the true total: it adds `DECIMAL(38,0)` values instead (exact) and checks the total against 64 bits.
- **Doubles** are IEEE, but in ANSI mode `/` raises on a zero divisor of either sign, IEEE division (`on_division_by_zero` = `IEEE`) included: that raise is what `sparkBin .fdivIeee` states (ruling 161). `CAST(x AS BIGINT)` truncates, raises on NaN and ±inf, but saturates at 2⁶³: the range is checked first. `FLOOR` and `CEIL` return `BIGINT`, so they keep NaN, ±inf and large values as they are. `POWER` is Java's `StrictMath.pow`, whose rounding is not the model's `pow`, and `power(±1, ±inf)` is NaN there where C's `pow` gives 1 (`pow_one_inf`), so double powers are refused.
- **Zero and NaN**: `=` and `<` are the model's: NaN equals itself and is largest, and -0.0 equals 0.0. `GROUP BY`, `DISTINCT` and window partitions treat them the same way (`NormalizeFloatingNumbers`).
- **NULL order**: `NULLS FIRST` is the default for ascending sorts; every key says where NULLs go.
- **Timestamps** are `TIMESTAMP_NTZ`: wall-clock microseconds like Lean. Plain `TIMESTAMP` is `TIMESTAMP_LTZ` (by `spark.sql.timestampType`), whose calendar fields follow the session time zone, and [date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc) returns one, so truncation is computed on `TIMESTAMP_NTZ` and `DATE` values instead and never touches the time zone. An instant (a UTC-zoned timestamp, D53) is a `TIMESTAMP_LTZ`, and the session's zone is UTC, so a cast between the two keeps the microseconds. Intervals are `INTERVAL DAY TO SECOND`, microseconds like Lean. `extract(SECOND …)` is a decimal with the microseconds; `WEEK` is ISO, and `dayofweek` counts from Sunday = 1. Spark holds timestamps beyond the portable profile's (years 0 and +10000), so the writer raises outside 0001-01-01 to 9999-12-31 before [date_part](../reference/sql.Dialect.md#sverify.sql.Dialect.date_part) (D32).
- **Strings**: string literals take backslash escapes (with `spark.sql.parser.escapedStringLiterals` off), so backslashes are doubled. Strings compare by UTF-8 bytes under the default collation `UTF8_BINARY`, which is Lean's code point order; a column with another collation (`UTF8_LCASE`, ICU) would compare differently. `length`, `locate` and [substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring) count characters. Regular expressions are Java's, which agree with Rust's on simple patterns (black boxes in Lean); `RLIKE` searches. [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper) and [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower) call the collated form, which does not follow the JVM's default locale, and raise on the scalars the engines map differently (D51); patterns with `\d`, `\w` or `\s` raise on non-ASCII text, where Java's tables differ from Rust's (#70).
- **Decimals** (#27) follow the portable profile's types, which are Spark's own (`DecimalPrecision`) up to 38 digits; past them Spark cuts the scale to no less than 6 (`spark.sql.decimalOperations.allowPrecisionLoss`), so a sum or product whose type would pass 38 digits at a scale above 6 is refused. A smaller scale rounds half away from zero (`ROUND_HALF_UP`), as the portable semantics does. `-x` rounds past 34 significant digits (SP-1), so a negation of more than 34 digits is `0 - x`, exact up to scale 6 at 38 digits, and refused past it. A double goes to a decimal as `round(x · 10ˢ)` in doubles, through `BIGINT`, since Spark reads a double as its shortest text. Division by an integer (an `AVG`) splits the quotient exactly and rounds its tail half away from zero ([decimal_div](../reference/sql.Dialect.md#sverify.sql.Dialect.decimal_div)), up to 12 decimal places and 32 integer digits.
- **Rows**: tables (Parquet, Delta, views) have no row order, so nothing can stand for Lean's list order, which `to_sql(..., rows="sequence")` asks for: [row_ordinal](../reference/sql.Dialect.md#sverify.sql.Dialect.row_ordinal) is refused. Under the default `rows="multiset"` ties and the rows of a FETCH are open, as `Rel.Allowed` leaves them, and the plan runs. A `SUM` or `AVG` of doubles is Spark's own, within the plan's bound of the portable profile's correctly rounded sum (D25, [float_sum](../reference/sql.Dialect.md#sverify.sql.Dialect.float_sum)).
- **Identifiers** are quoted with backticks; `spark.sql.caseSensitive` keeps `a` and `A` apart.


## `SPARK`

``` python
SPARK: Dialect
```

The Spark SQL dialect [Node.to_sql](../reference/Node.to_sql.md#sverify.Node.to_sql) and [Report.to_sql](../reference/Report.to_sql.md#sverify.Report.to_sql) write.


## `SPARK_CONF`

``` python
SPARK_CONF: dict[str, str]
```

Session settings the SQL relies on; `SparkSession.builder.config` each.
