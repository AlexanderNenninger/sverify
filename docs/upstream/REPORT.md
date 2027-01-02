# Upstream report

<!-- Generated from `bugs/*.json` by `python -m sverify_dev.bugs --write`. -->

Sverify's upstream ledger holds 185 entries ([README](README.md)). 48 are bugs to report: each reproduces on the version named, and no upstream issue reports it. Each entry has the repro, what was searched and how sverify handles it. The `upstream-report` skill drafts the issue.

## To report

| Entry | Project | What goes wrong | Reproduces on |
|---|---|---|---|
| [DD-13](bugs/DD-13.json) | DuckDB | `quantile_cont` and `median` of a DECIMAL interpolate in doubles: the result can lie outside both inputs | duckdb 2.0.1, duckdb nightly 2.0.2.dev2611230823, duckdb main 06afe9150a (2026-11-30) |
| [DD-14](bugs/DD-14.json) | DuckDB | Docs: `contains` is said not to support collations, but it applies a `NOCASE` collation | duckdb 2.0.1, duckdb-web main 940c8fb5 (2026-11-30) |
| [DD-16](bugs/DD-16.json) | DuckDB | A cast of a date-only string with a trailing space to TIMESTAMP fails, though DATE and full timestamps accept it | duckdb 2.0.1, duckdb nightly 2.0.2.dev2611230823, duckdb main 06afe9150a (2026-11-30) |
| [DD-26](bugs/DD-26.json) | DuckDB | A raising filter over INTERSECT or EXCEPT runs on both inputs, and raises on a row that isn't in the result | duckdb 2.0.1 (2026-12-23) |
| [DD-28](bugs/DD-28.json) | DuckDB | A raising condition on a join key is copied to the other table, and raises on a row that the join drops | duckdb 2.0.1 (2026-12-24) |
| [DD-29](bugs/DD-29.json) | DuckDB | `list_position` gives a negative number for an element past position 2^31 - 1 | duckdb 2.0.1 (2026-12-27) |
| [PL-8](bugs/PL-8.json) | Polars | Docs: float division by a literal or one-row divisor does not follow IEEE 754 as documented | polars 2.2.0, polars main 3894d7fa (2026-11-30) |
| [PL-9](bugs/PL-9.json) | Polars | Docs: `round`'s `half_` modes do not round to the nearest value (2.675 gives 2.68) | polars 2.2.0, polars main 3894d7fa (2026-11-30) |
| [PL-10](bugs/PL-10.json) | Polars | Docs: `nan_max` and `nan_min` describe numpy's `nanmax` and `nanmin` backwards | polars 2.2.0, polars main 3894d7fa (2026-11-30) |
| [PL-11](bugs/PL-11.json) | Polars | Docs: `quantile` says it returns f64, and a `Float32` input stays `Float32` | polars 2.2.0, polars main 3894d7fa (2026-11-30) |
| [PL-12](bugs/PL-12.json) | Polars | Docs: `list.get` says an out-of-bounds index gives None, and by default it raises | polars 2.2.0, polars main 3894d7fa (2026-11-30) |
| [SP-3](bugs/SP-3.json) | Spark | Timestamp plus interval past the range raises a bare `ArithmeticException`, no error class | pyspark 4.3.0, openjdk 21.0.13, spark master 3ea97c9ac3 (2026-11-30) |
| [SP-4](bugs/SP-4.json) | Spark | An invalid constant regex raises an error class interpreted, a bare exception through codegen | pyspark 4.3.0, openjdk 21.0.13, spark master 3ea97c9ac3 (2026-11-30) |
| [SP-5](bugs/SP-5.json) | Spark | ANSI mode: `floor` and `ceil` of NaN return 0 | pyspark 4.3.0, openjdk 21.0.13, spark master 3ea97c9ac3 (2026-11-30) |
| [SP-6](bugs/SP-6.json) | Spark | `to_timestamp` past the microsecond range raises a bare `ArithmeticException` | pyspark 4.3.0, openjdk 21.0.13, spark master 3ea97c9ac3 (2026-11-30) |
| [SP-7](bugs/SP-7.json) | Spark | `TIMESTAMP_SECONDS` of a decimal with more than six fractional digits raises a bare `Rounding necessary` | pyspark 4.3.0, openjdk 21.0.13, spark master 3ea97c9ac3 (2026-11-30) |
| [SP-9](bugs/SP-9.json) | Spark | `upper` and `lower` of a UTF8_BINARY string follow the JVM's default locale | pyspark 4.3.0, openjdk 21.0.13, spark master 3ea97c9ac3 (2026-11-30) |
| [SP-10](bugs/SP-10.json) | Spark | ANSI `CAST` and `try_cast` of the double 2^63 to `BIGINT` give 9223372036854775807 instead of raising or NULL | pyspark 4.3.0, openjdk 21.0.13, spark master 3ea97c9ac3 (2026-11-30) |
| [SP-11](bugs/SP-11.json) | Spark | Decimal comparisons whose common type passes 38 digits round an operand: `2 = 1.5` is true | pyspark 4.3.0, openjdk 21.0.13, spark master 3ea97c9ac3 (2026-11-30) |
| [SG-9](bugs/SG-9.json) | SQLGlot | DuckDB: `agg(x) EXPORT_STATE` parses as the column alias `EXPORT_STATE` | sqlglot 30.35.0, sqlglot main cce8bd3bf (2026-11-30) |
| [SG-12](bugs/SG-12.json) | SQLGlot | Spark: a unary plus is dropped, so `+ '1'` reads as the string `'1'` | sqlglot 30.35.0, sqlglot main cce8bd3bf7, sqlglot (pinned) 30.22.0 (2026-11-30) |
| [SG-17](bugs/SG-17.json) | SQLGlot | Spark: `parse_json(s)` is written back as plain `s` | sqlglot 30.35.0, sqlglot main cce8bd3bf7, sqlglot (pinned) 30.22.0 (2026-11-30) |
| [SG-19](bugs/SG-19.json) | SQLGlot | Spark, BigQuery: pipe syntax folds its steps into one SELECT, so `|> LIMIT 1 |> WHERE …` filters before the limit | sqlglot 30.41.0 (2026-12-23) |
| [SG-21](bugs/SG-21.json) | SQLGlot | `NOT b IS NULL || 'x'` parses as `(NOT b IS NULL) || 'x'` | sqlglot 30.41.0, duckdb 2.0.1 (2026-12-31) |
| [SG-22](bugs/SG-22.json) | SQLGlot | DuckDB, T-SQL: two strings on one line, `'a' 'b'`, are joined | sqlglot 30.41.0, duckdb 2.0.1 (2026-12-31) |
| [SG-23](bugs/SG-23.json) | SQLGlot | `eliminate_qualify` keeps a table's name in the outer filter, where there is no such table | sqlglot 30.41.0 (2027-01-01) |
| [IB-2](bugs/IB-2.json) | Ibis | DuckDB: `time.truncate()` compiles to `DATE_TRUNC` of a `TIME`, which fails to bind | ibis-framework 12.0.0, ibis main 6d40f963, duckdb 2.0.1, polars 2.2.0 (2026-11-30) |
| [IB-3](bugs/IB-3.json) | Ibis | DuckDB: `argmin` and `argmax` of a group whose keys are all NULL return a value | ibis-framework 12.0.0, ibis main 6d40f963, duckdb 2.0.1, polars 2.2.0 (2026-11-30) |
| [IB-4](bugs/IB-4.json) | Ibis | A negative `following` or `preceding` writes `-1 following`, which DuckDB refuses | ibis-framework 12.0.0, ibis main 6d40f963, duckdb 2.0.1, polars 2.2.0 (2026-11-30) |
| [IB-10](bugs/IB-10.json) | Ibis | Ibis's Polars backend: `replace` replaces only the first occurrence | ibis-framework 12.0.0, ibis main 6d40f963, duckdb 2.0.1, polars 2.2.0 (2026-11-30) |
| [IB-11](bugs/IB-11.json) | Ibis | Ibis's Polars backend: `difference(distinct=False)` drops every copy of a matched row | ibis-framework 12.0.0, ibis main 6d40f963, duckdb 2.0.1, polars 2.2.0 (2026-11-30) |
| [IB-12](bugs/IB-12.json) | Ibis | Ibis's DuckDB type parser reads `DECIMAL(p)` with scale 3, where DuckDB means scale 0 | ibis-framework 12.0.0, ibis main 6d40f963, duckdb 2.0.1, polars 2.2.0 (2026-11-30) |
| [IB-14](bugs/IB-14.json) | Ibis | Compiling an expression with an unbound `ibis.param` raises a bare `KeyError` | ibis-framework 12.0.0, ibis main 6d40f963, duckdb 2.0.1, polars 2.2.0 (2026-11-30) |
| [IB-15](bugs/IB-15.json) | Ibis | Ibis's DuckDB SQL for `date - date` is a day count, typed as an interval, so comparing it with an interval fails | ibis-framework 12.0.0, ibis main 6d40f963, duckdb 2.0.1, polars 2.2.0 (2026-11-30) |
| [IB-16](bugs/IB-16.json) | Ibis | Ibis's Polars backend gives each `ibis.now()` in a query a value of its own | ibis-framework 12.0.0, ibis main f836ea6e, polars 2.2.0 (2026-12-10) |
| [IB-17](bugs/IB-17.json) | Ibis | DuckDB compiler passes a str interval unit, which SQLGlot's compiled build rejects | ibis-framework 12.0.0, ibis main f836ea6e, sqlglot 30.35.0, sqlglotc 30.35.0 (2026-12-12) |
| [IB-26](bugs/IB-26.json) | Ibis | Polars backend: asof_join with a strict comparison (> or <) also matches equal times | ibis-framework 12.0.0, duckdb 2.0.1, polars 2.2.0 (2026-12-23) |
| [IB-29](bugs/IB-29.json) | Ibis | Ibis's DuckDB type parser reads `TIME WITH TIME ZONE` as `time`, without its offset | ibis-framework 12.0.0, duckdb 2.0.1 (2026-12-25) |
| [IB-30](bugs/IB-30.json) | Ibis | Ibis types the `sign` of a decimal as the decimal, and its DuckDB SQL gives a `TINYINT` | ibis-framework 12.0.0, duckdb 2.0.1 (2026-12-30) |
| [IB-31](bugs/IB-31.json) | Ibis | Ibis's SQL leaves out the parentheses around some operands, so DuckDB computes another expression | ibis-framework 12.0.0, duckdb 2.0.1 (2026-12-31) |
| [IB-32](bugs/IB-32.json) | Ibis | A map's length is unsigned on DuckDB, though Ibis types it int64 | ibis-framework 12.0.0, duckdb 2.0.1 (2026-12-31) |
| [IB-35](bugs/IB-35.json) | Ibis | A table named like a generated CTE (`t3`) is read as the CTE | ibis-framework 12.0.0, duckdb 2.0.1, ibis main 8de89ca7 (2027-01-01) |
| [DL-6](bugs/DL-6.json) | delta-rs | add_constraint stores a decimal literal without its scale | deltalake 1.6.6 (2026-12-09) |
| [DL-7](bugs/DL-7.json) | delta-rs | `get_add_actions(flatten=True)` raises where a file with a deletion vector is listed before one without | deltalake 1.6.6 (2026-12-24) |
| [DL-8](bugs/DL-8.json) | delta-rs | add_constraint stores a condition without parentheses it needs | deltalake 1.7.0 (2026-12-31) |
| [DF-17](bugs/DF-17.json) | DataFusion | `date_trunc` to a month fails on a microsecond timestamp outside ±2⁶³ ns | datafusion 55.0.0, datafusion (Rust) 56.0.0 (2026-11-30) |
| [DF-20](bugs/DF-20.json) | DataFusion | The Substrait consumer has no `ListElement` reference | datafusion 55.0.0, datafusion (Rust) 56.0.0 (2026-11-30) |
| [DF-21](bugs/DF-21.json) | DataFusion | The Substrait consumer does not know Substrait's `variance` and `std_dev` | datafusion 55.0.0, datafusion (Rust) 56.0.0 (2026-11-30) |

## To comment on

An open upstream issue covers these; the case is worth a comment there.

| Entry | Project | Issue |
|---|---|---|
| [DD-12](bugs/DD-12.json) | DuckDB | [duckdb/duckdb-avro#148](https://github.com/duckdb/duckdb-avro/issues/148) |
| [DD-22](bugs/DD-22.json) | DuckDB | [duckdb/unity_catalog#48](https://github.com/duckdb/unity_catalog/issues/48) |
| [PL-2](bugs/PL-2.json) | Polars | [pola-rs/polars#25742](https://github.com/pola-rs/polars/issues/25742) |
| [PL-5](bugs/PL-5.json) | Polars | [pola-rs/polars#30759](https://github.com/pola-rs/polars/issues/30759) |
| [PL-6](bugs/PL-6.json) | Polars | [pola-rs/polars#30746](https://github.com/pola-rs/polars/issues/30746) |
| [PL-16](bugs/PL-16.json) | Polars | [pola-rs/polars#25491](https://github.com/pola-rs/polars/issues/25491) |
| [PL-18](bugs/PL-18.json) | Polars | [pola-rs/polars#22435](https://github.com/pola-rs/polars/issues/22435) |
| [SP-12](bugs/SP-12.json) | Spark | https://issues.apache.org/jira/browse/SPARK-60026 |
| [SG-20](bugs/SG-20.json) | SQLGlot | [tobymao/sqlglot#9685](https://github.com/tobymao/sqlglot/issues/9685) |
| [IB-1](bugs/IB-1.json) | Ibis | [ibis-project/ibis#12219](https://github.com/ibis-project/ibis/issues/12219) |
| [IB-7](bugs/IB-7.json) | Ibis | [ibis-project/ibis#12038](https://github.com/ibis-project/ibis/pull/12038) |
| [IB-8](bugs/IB-8.json) | Ibis | [ibis-project/ibis#10029](https://github.com/ibis-project/ibis/issues/10029) |
| [IB-9](bugs/IB-9.json) | Ibis | [ibis-project/ibis#12240](https://github.com/ibis-project/ibis/pull/12240) |
| [IB-13](bugs/IB-13.json) | Ibis | [ibis-project/ibis#11311](https://github.com/ibis-project/ibis/pull/11311) |
| [IB-20](bugs/IB-20.json) | Ibis | [ibis-project/ibis#12209](https://github.com/ibis-project/ibis/issues/12209) |
| [IB-24](bugs/IB-24.json) | Ibis | [ibis-project/ibis#11726](https://github.com/ibis-project/ibis/issues/11726) |
| [IB-28](bugs/IB-28.json) | Ibis | [ibis-project/ibis#12209](https://github.com/ibis-project/ibis/issues/12209) |
| [DL-2](bugs/DL-2.json) | delta-rs | [delta-io/delta-rs#5167](https://github.com/delta-io/delta-rs/issues/5167) |
| [DL-4](bugs/DL-4.json) | delta-rs | [delta-io/delta-rs#4991](https://github.com/delta-io/delta-rs/issues/4991) |
| [GD-1](bugs/GD-1.json) | Great Docs | [posit-dev/great-docs#774](https://github.com/posit-dev/great-docs/issues/774) |
| [DF-13](bugs/DF-13.json) | DataFusion | [apache/datafusion#26138](https://github.com/apache/datafusion/issues/26138) |
| [DF-14](bugs/DF-14.json) | DataFusion | [apache/datafusion#3520](https://github.com/apache/datafusion/issues/3520) |
| [DF-16](bugs/DF-16.json) | DataFusion | [apache/datafusion#26222](https://github.com/apache/datafusion/issues/26222) |
| [DF-19](bugs/DF-19.json) | DataFusion | [apache/datafusion#27192](https://github.com/apache/datafusion/pull/27192) |
| [ST-19](bugs/ST-19.json) | Substrait | [substrait-io/substrait-validator#608](https://github.com/substrait-io/substrait-validator/issues/608) |

## Filed and fixed

What was reported upstream and where it stands, with how sverify handles each.

| Entry | Project | Status | Upstream | Fixed in | How sverify handles it |
|---|---|---|---|---|---|
| [DD-1](bugs/DD-1.json) | DuckDB | fixed upstream | [duckdb/duckdb#25113](https://github.com/duckdb/duckdb/issues/25113), [duckdb/duckdb#27619](https://github.com/duckdb/duckdb/pull/27619) | 2.0.1 (unreleased; in the 2.0.1 and 2.1.0 nightlies) | sverify raises "non-ASCII text differs between engines" for these on non-ASCII text (#195, `Dialect.ascii_o... |
| [DD-3](bugs/DD-3.json) | DuckDB | filed | [duckdb/duckdb#28329](https://github.com/duckdb/duckdb/issues/28329), [duckdb/duckdb#28344](https://github.com/duckdb/duckdb/pull/28344) |  | The SQL writer returns NaN when an input is NaN (#54, `Dialect.var_nan`, `Dialect.nan_through`) on every di... |
| [DD-4](bugs/DD-4.json) | DuckDB | filed | [duckdb/duckdb#25521](https://github.com/duckdb/duckdb/issues/25521), [duckdb/duckdb#27969](https://github.com/duckdb/duckdb/pull/27969) |  | A `Scan` reads doubles raw (ruling 411, #3683) and passes `can_have_nan = true` to `read_parquet`, so DuckD... |
| [DD-5](bugs/DD-5.json) | DuckDB | filed | [duckdb/duckdb-python#568](https://github.com/duckdb/duckdb-python/issues/568) |  | sverify has no 128-bit integers. |
| [DD-6](bugs/DD-6.json) | DuckDB | fixed upstream | [duckdb/duckdb#29101](https://github.com/duckdb/duckdb/pull/29101) | the release after 2.0.1 (unreleased; on main since duckdb#29101) | No effect on sverify's results: |
| [DD-7](bugs/DD-7.json) | DuckDB | fixed upstream | [duckdb/duckdb#27300](https://github.com/duckdb/duckdb/pull/27300), [duckdb/duckdb#27619](https://github.com/duckdb/duckdb/pull/27619) | 2.0.1 | No workaround yet: |
| [DD-8](bugs/DD-8.json) | DuckDB | filed | [duckdb/duckdb-web#7936](https://github.com/duckdb/duckdb-web/issues/7936) |  | No effect on sverify's results: |
| [DD-9](bugs/DD-9.json) | DuckDB | filed | [duckdb/duckdb-web#7936](https://github.com/duckdb/duckdb-web/issues/7936) |  | No effect on sverify's results: |
| [DD-24](bugs/DD-24.json) | DuckDB | filed | [duckdb/duckdb#29616](https://github.com/duckdb/duckdb/issues/29616) |  | The engine fact records it as open. |
| [PL-7](bugs/PL-7.json) | Polars | fixed upstream | [pola-rs/polars#22284](https://github.com/pola-rs/polars/issues/22284), [pola-rs/polars#28521](https://github.com/pola-rs/polars/issues/28521) | 2.2.0 | sverify collects every translated plan with `predicate_pushdown=False` (`sverify_polars.engine`), so its pl... |
| [SP-1](bugs/SP-1.json) | Spark | filed | https://issues.apache.org/jira/browse/SPARK-45438 |  | The Spark profile (#739) writes `negate` of a `DECIMAL(p,s)` as `-x` up to 34 digits and as `0 - x` past th... |
| [SP-2](bugs/SP-2.json) | Spark | filed | https://issues.apache.org/jira/browse/SPARK-59859 |  | The reference raises outside 0001-01-01 … 9999-12-31 (`date_range`, #251), so the Spark profile needs a ran... |
| [SG-1](bugs/SG-1.json) | SQLGlot | fixed upstream | [tobymao/sqlglot#8887](https://github.com/tobymao/sqlglot/issues/8887), [tobymao/sqlglot#8898](https://github.com/tobymao/sqlglot/pull/8898) | 30.30.0 | The lift refuses such names (#252, b387dcd). |
| [SG-3](bugs/SG-3.json) | SQLGlot | fixed upstream | [tobymao/sqlglot#8541](https://github.com/tobymao/sqlglot/issues/8541), [tobymao/sqlglot#8888](https://github.com/tobymao/sqlglot/issues/8888), [tobymao/sqlglot#8896](https://github.com/tobymao/sqlglot/pull/8896) | 30.30.0 | Obsolete for sverify: |
| [SG-4](bugs/SG-4.json) | SQLGlot | fixed upstream | [tobymao/sqlglot#8889](https://github.com/tobymao/sqlglot/issues/8889), [tobymao/sqlglot#8892](https://github.com/tobymao/sqlglot/pull/8892) | 30.30.0 | The lift refuses a number with an underscore not between two digits (`_check_numbers`). |
| [SG-5](bugs/SG-5.json) | SQLGlot | fixed upstream | [tobymao/sqlglot#8890](https://github.com/tobymao/sqlglot/issues/8890), [tobymao/sqlglot#8893](https://github.com/tobymao/sqlglot/pull/8893) | 30.30.0 | The lift refuses `t.*` in a SELECT with a USING or NATURAL join, where `qualify` leaves the keys out of the... |
| [SG-6](bugs/SG-6.json) | SQLGlot | fixed upstream | [tobymao/sqlglot#8891](https://github.com/tobymao/sqlglot/issues/8891), [tobymao/sqlglot#8897](https://github.com/tobymao/sqlglot/pull/8897) | 30.30.0 | The lift and the replay write it out as `(SELECT * FROM t)` on SQLGlot's own tokens before parsing (`sql_li... |
| [SG-7](bugs/SG-7.json) | SQLGlot | fixed upstream | [ibis-project/ibis#12124](https://github.com/ibis-project/ibis/issues/12124), [ibis-project/ibis#12104](https://github.com/ibis-project/ibis/pull/12104), [ibis-project/ibis#12101](https://github.com/ibis-project/ibis/issues/12101) | the Ibis release after 12.0.0 (unreleased; on main since f73d329) | sverify supports `sqlglot>=30.8.0,<30.36`, for users and development alike (#2955). |
| [SG-8](bugs/SG-8.json) | SQLGlot | filed | [tobymao/sqlglot#9429](https://github.com/tobymao/sqlglot/issues/9429) |  | The SQL lift refuses an INTERVAL string with `ago`, from the tokens, before parsing (`_check_intervals`, #626) |
| [SG-10](bugs/SG-10.json) | SQLGlot | fixed upstream | [tobymao/sqlglot#8840](https://github.com/tobymao/sqlglot/pull/8840) | 30.30.0 | None since SQLGlot 30.30.0, which reads `~` and `!~` as `regexp_matches`: |
| [SG-11](bugs/SG-11.json) | SQLGlot | fixed upstream | [tobymao/sqlglot#8704](https://github.com/tobymao/sqlglot/pull/8704) | 30.26.0 | No workaround since #3578: |
| [SG-13](bugs/SG-13.json) | SQLGlot | fixed upstream | [tobymao/sqlglot#8592](https://github.com/tobymao/sqlglot/pull/8592) | 30.23.0 | No workaround since #3578: |
| [SG-14](bugs/SG-14.json) | SQLGlot | filed | [tobymao/sqlglot#9428](https://github.com/tobymao/sqlglot/issues/9428), [tobymao/sqlglot#8676](https://github.com/tobymao/sqlglot/pull/8676) |  | The SQL lift refuses a predicate of the dialect's `Surface.loose` (DuckDB: |
| [SG-15](bugs/SG-15.json) | SQLGlot | filed | [tobymao/sqlglot#9426](https://github.com/tobymao/sqlglot/issues/9426) |  | The SQL lift refuses `t.*` in a SELECT with a USING or NATURAL join, and `*` over a chain of joins that `qu... |
| [SG-16](bugs/SG-16.json) | SQLGlot | filed | [tobymao/sqlglot#9430](https://github.com/tobymao/sqlglot/issues/9430) |  | The SQL lift adds the 1 back for negative indices (`sql_lift/nested.py`). |
| [SG-18](bugs/SG-18.json) | SQLGlot | filed | [tobymao/sqlglot#9428](https://github.com/tobymao/sqlglot/issues/9428) |  | Spark's lift refuses `a = b < c` and `a <> b < c`, an equality whose right operand is an unparenthesised or... |
| [IB-33](bugs/IB-33.json) | Ibis | fixed upstream | [ibis-project/ibis#12001](https://github.com/ibis-project/ibis/pull/12001) | 13.0.0 (unreleased) | The check of a computed column's type on the caller's own connection (`check_values_there`) asks DuckDB's `... |
| [DL-1](bugs/DL-1.json) | delta-rs | fixed upstream | [delta-io/delta-rs#4797](https://github.com/delta-io/delta-rs/pull/4797), [delta-io/delta-rs#4978](https://github.com/delta-io/delta-rs/issues/4978), [delta-io/delta-rs#5005](https://github.com/delta-io/delta-rs/pull/5005) | 1.7.0 | Test against moto in another process (`moto_server`). |
| [DL-3](bugs/DL-3.json) | delta-rs | fixed upstream | [delta-io/delta-rs#4927](https://github.com/delta-io/delta-rs/pull/4927), [delta-io/delta-rs#5114](https://github.com/delta-io/delta-rs/issues/5114) | 1.7.0 (the pyarrow readers refuse a column-mapped table) | `DeltaSource` reads a column-mapped table through `QueryBuilder` (delta-rs's own reader inside the `deltala... |
| [PI-1](bugs/PI-1.json) | pyiceberg | fixed upstream | [apache/iceberg-python#4401](https://github.com/apache/iceberg-python/pull/4401), [apache/iceberg-python#4396](https://github.com/apache/iceberg-python/issues/4396), [apache/iceberg-python#4130](https://github.com/apache/iceberg-python/issues/4130) | unreleased (main after 0.12.0, apache/iceberg-python#4401) | `IcebergSource` reads file statistics into preconditions (`io/_common.py`, `stats_facts`) and drops a doubl... |
| [PI-3](bugs/PI-3.json) | pyiceberg | fixed upstream | [apache/iceberg-python#3833](https://github.com/apache/iceberg-python/issues/3833), [apache/iceberg-python#4065](https://github.com/apache/iceberg-python/pull/4065), [apache/iceberg-python#4114](https://github.com/apache/iceberg-python/issues/4114), [apache/iceberg-python#4118](https://github.com/apache/iceberg-python/pull/4118) | unreleased (main after 0.12.0, apache/iceberg-python#4065 and #4118) | An `IcebergSink` refuses rows that the projection would change, before it writes. |
| [PI-4](bugs/PI-4.json) | pyiceberg | filed | [apache/iceberg-python#5129](https://github.com/apache/iceberg-python/issues/5129), [apache/iceberg-python#5130](https://github.com/apache/iceberg-python/pull/5130) |  | An `IcebergSource` refuses a node that reads such a column where a data file's fields have other names or i... |
| [DF-1](bugs/DF-1.json) | DataFusion | filed | [apache/datafusion#12956](https://github.com/apache/datafusion/issues/12956), [apache/datafusion#25742](https://github.com/apache/datafusion/pull/25742) |  | Frontend no longer used (#264) |
| [DF-2](bugs/DF-2.json) | DataFusion | fixed upstream | [apache/datafusion#17716](https://github.com/apache/datafusion/issues/17716), [apache/datafusion#18691](https://github.com/apache/datafusion/pull/18691) | 52.0.0 | Frontend no longer used (#264) |
| [DF-3](bugs/DF-3.json) | DataFusion | fixed upstream | [apache/datafusion#22661](https://github.com/apache/datafusion/issues/22661), [apache/datafusion#22664](https://github.com/apache/datafusion/pull/22664), [apache/datafusion#24461](https://github.com/apache/datafusion/issues/24461) | 56.0.0 (unreleased) | Frontend no longer used (#264) |
| [DF-4](bugs/DF-4.json) | DataFusion | filed | [apache/datafusion#27058](https://github.com/apache/datafusion/issues/27058), [apache/datafusion#27073](https://github.com/apache/datafusion/pull/27073) |  | none |
| [DF-6](bugs/DF-6.json) | DataFusion | fixed upstream | [apache/datafusion#23608](https://github.com/apache/datafusion/issues/23608), [apache/datafusion#23672](https://github.com/apache/datafusion/pull/23672) | 55.0.0 | Frontend no longer used (#264) |
| [DF-8](bugs/DF-8.json) | DataFusion | filed | [apache/datafusion#25208](https://github.com/apache/datafusion/issues/25208), [apache/datafusion#17910](https://github.com/apache/datafusion/issues/17910), [apache/datafusion#25527](https://github.com/apache/datafusion/pull/25527), [apache/datafusion#23468](https://github.com/apache/datafusion/pull/23468) |  | Grouping sets come through the SQLGlot lift instead (M2) |
| [DF-9](bugs/DF-9.json) | DataFusion | filed | [apache/datafusion#11545](https://github.com/apache/datafusion/issues/11545) |  | Not needed anymore |
| [DF-10](bugs/DF-10.json) | DataFusion | filed | [apache/datafusion#27059](https://github.com/apache/datafusion/issues/27059), [apache/datafusion#27072](https://github.com/apache/datafusion/pull/27072) |  | None: |
| [DF-11](bugs/DF-11.json) | DataFusion | fixed upstream | [apache/datafusion#22049](https://github.com/apache/datafusion/issues/22049), [apache/datafusion#22051](https://github.com/apache/datafusion/pull/22051) | 54.0.0 | None: |
| [DF-15](bugs/DF-15.json) | DataFusion | fixed upstream | [apache/datafusion#24433](https://github.com/apache/datafusion/pull/24433) | 56.0.0 | None: |
| [DF-18](bugs/DF-18.json) | DataFusion | fixed upstream | [apache/datafusion#21060](https://github.com/apache/datafusion/issues/21060), [apache/datafusion#21405](https://github.com/apache/datafusion/pull/21405) | 55.0.0 | `translate` is not modelled (`core/Sverify/Core/Text.lean`, #60); |
| [ST-13](bugs/ST-13.json) | Substrait | filed | [substrait-io/substrait#1353](https://github.com/substrait-io/substrait/issues/1353) |  | The cases are triaged `case` in `docs/upstream/substrait-cases.json`: |
| [ST-14](bugs/ST-14.json) | Substrait | filed | [substrait-io/substrait#1355](https://github.com/substrait-io/substrait/issues/1355) |  | sverify reads `logb` as the YAML defines it. |
| [ST-15](bugs/ST-15.json) | Substrait | filed | [substrait-io/substrait#1354](https://github.com/substrait-io/substrait/issues/1354) |  | The replay checks each case's options against the YAML impl its arguments select before it runs the case; |

## By class and project

| Project | report | filed | fixed | duplicate | not-a-bug | spec-gap | unverified | total |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| DuckDB | 6 | 6 | 10 | 2 | 2 | 0 | 3 | 29 |
| Polars | 5 | 0 | 2 | 5 | 4 | 0 | 10 | 26 |
| Spark | 8 | 2 | 0 | 1 | 0 | 0 | 4 | 15 |
| SQLGlot | 7 | 5 | 9 | 1 | 1 | 0 | 0 | 23 |
| Ibis | 16 | 0 | 1 | 8 | 0 | 0 | 9 | 34 |
| delta-rs | 3 | 0 | 2 | 2 | 0 | 0 | 1 | 8 |
| pyiceberg | 0 | 1 | 2 | 0 | 0 | 0 | 1 | 4 |
| Great Docs | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 1 |
| DataFusion | 3 | 5 | 7 | 4 | 5 | 0 | 1 | 25 |
| Substrait | 0 | 3 | 0 | 1 | 0 | 16 | 0 | 20 |
| total | 48 | 22 | 33 | 25 | 12 | 16 | 29 | 185 |

The classes:

- `report`: reproduces on the latest release or main, and no upstream issue reports it.
- `filed`: reported upstream, still open.
- `fixed`: fixed on the project's main, released or due in a release.
- `duplicate`: an open upstream issue covers it: a comment there with the case.
- `not-a-bug`: documented or intended, or matters only to sverify's model (an engine fact).
- `spec-gap`: Substrait leaves it unspecified: for the spec discussion.
- `unverified`: not yet checked against the latest release.

filed: [DD-3](bugs/DD-3.json), [DD-4](bugs/DD-4.json), [DD-5](bugs/DD-5.json), [DD-8](bugs/DD-8.json), [DD-9](bugs/DD-9.json), [DD-24](bugs/DD-24.json), [SP-1](bugs/SP-1.json), [SP-2](bugs/SP-2.json), [SG-8](bugs/SG-8.json), [SG-14](bugs/SG-14.json), [SG-15](bugs/SG-15.json), [SG-16](bugs/SG-16.json), [SG-18](bugs/SG-18.json), [PI-4](bugs/PI-4.json), [DF-1](bugs/DF-1.json), [DF-4](bugs/DF-4.json), [DF-8](bugs/DF-8.json), [DF-9](bugs/DF-9.json), [DF-10](bugs/DF-10.json), [ST-13](bugs/ST-13.json), [ST-14](bugs/ST-14.json), [ST-15](bugs/ST-15.json).

fixed: [DD-1](bugs/DD-1.json), [DD-6](bugs/DD-6.json), [DD-7](bugs/DD-7.json), [DD-17](bugs/DD-17.json), [DD-18](bugs/DD-18.json), [DD-19](bugs/DD-19.json), [DD-20](bugs/DD-20.json), [DD-21](bugs/DD-21.json), [DD-25](bugs/DD-25.json), [DD-27](bugs/DD-27.json), [PL-7](bugs/PL-7.json), [PL-14](bugs/PL-14.json), [SG-1](bugs/SG-1.json), [SG-3](bugs/SG-3.json), [SG-4](bugs/SG-4.json), [SG-5](bugs/SG-5.json), [SG-6](bugs/SG-6.json), [SG-7](bugs/SG-7.json), [SG-10](bugs/SG-10.json), [SG-11](bugs/SG-11.json), [SG-13](bugs/SG-13.json), [IB-33](bugs/IB-33.json), [DL-1](bugs/DL-1.json), [DL-3](bugs/DL-3.json), [PI-1](bugs/PI-1.json), [PI-3](bugs/PI-3.json), [DF-2](bugs/DF-2.json), [DF-3](bugs/DF-3.json), [DF-6](bugs/DF-6.json), [DF-11](bugs/DF-11.json), [DF-15](bugs/DF-15.json), [DF-18](bugs/DF-18.json), [DF-22](bugs/DF-22.json).

not-a-bug: [DD-2](bugs/DD-2.json), [DD-15](bugs/DD-15.json), [PL-1](bugs/PL-1.json), [PL-3](bugs/PL-3.json), [PL-4](bugs/PL-4.json), [PL-13](bugs/PL-13.json), [SG-2](bugs/SG-2.json), [DF-5](bugs/DF-5.json), [DF-7](bugs/DF-7.json), [DF-23](bugs/DF-23.json), [DF-24](bugs/DF-24.json), [DF-25](bugs/DF-25.json).

spec-gap: [ST-1](bugs/ST-1.json), [ST-2](bugs/ST-2.json), [ST-3](bugs/ST-3.json), [ST-4](bugs/ST-4.json), [ST-5](bugs/ST-5.json), [ST-6](bugs/ST-6.json), [ST-7](bugs/ST-7.json), [ST-8](bugs/ST-8.json), [ST-9](bugs/ST-9.json), [ST-10](bugs/ST-10.json), [ST-11](bugs/ST-11.json), [ST-12](bugs/ST-12.json), [ST-16](bugs/ST-16.json), [ST-17](bugs/ST-17.json), [ST-18](bugs/ST-18.json), [ST-20](bugs/ST-20.json).
