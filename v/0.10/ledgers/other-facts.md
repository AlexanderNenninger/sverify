# Other engines' facts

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
main .ledger-meta {
  font-style: italic; font-size: 0.9em; color: var(--bs-secondary-color, #6c757d);
}
main .ledger-meta p { margin-bottom: 0.75rem; }
</style>

Each fact records what the engine does at a pinned version, what the reference semantics does, and the checks behind it, from [`engines/<engine>/facts/`](https://github.com/AlexanderNenninger/substrait-lean/tree/main/engines) ([the format](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/fact.schema.json)). Evidence runs from `docs` to [source](../reference/io.Sink.md#sverify.io.Sink.source), `engine_test`, `probe`, `fuzz` and `proof`.


# integers


## spark-floor-remainder: `(x % k + k) % k` is the floor remainder of BIGINTs


Engine: spark 4.3.0; area: integers; status: no-finding; evidence: probe.


Verdict: native

`%` of BIGINTs truncates, so the writer's `date_bin` takes `((u - o) % k + k) % k` (sql/core/temporal.py): for o = 3 and k = 10, `u - that` gives −7, −7, 3, −7 for u = −1, −7, 7, 0, and −9223372036854775807 for u = MIN + 3, without overflow.

The reference: `Time.bucket k o u = floorTo k (u - o) + o`.

Constructs: `%`.

Settings: `{"spark.sql.ansi.enabled": ["true", "false"]}`.

Provenance:

- 2026-11-08, probe, by sverify_dev.probe_spark (session lowerings-271, \#271): `sverify_dev.probe_spark`'s `_writer_probes`, run locally with ANSI on and off, on the folded and the codegen path, which agree on each. pyspark 4.3.0, Java 21.0.13, macOS arm64, session time zone UTC (BASE_CONF); probes.json's header records the earlier homelab run.
  - probe `floor-remainder-bigint` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)


## spark-int-abs: [abs](../reference/types.Within.md#sverify.types.Within.abs) of integers: `abs(MIN)` raises under ANSI, is `MIN` without


Engine: spark 4.3.0; area: integers; status: no-finding; evidence: probe.


Verdict: ANSI on: `overflow: ERROR`; ANSI off: `abs(MIN)` is `MIN`

[abs](../reference/types.Within.md#sverify.types.Within.abs) keeps the width. Under ANSI `abs(MIN)` raises `ARITHMETIC_OVERFLOW` at every width; without it, it returns `MIN`.

The reference: [abs](../reference/types.Within.md#sverify.types.Within.abs) with `overflow: ERROR`, the only value the model accepts for it, so `abs(MIN)` is an overflow issue. Spark under ANSI is native.

Options: `overflow`.

Rows of the choice tables: `int.abs` `overflow` (i8, i16, i32, i64).

Constructs: [abs](../reference/types.Within.md#sverify.types.Within.abs).

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

Provenance:

- 2026-11-05, source-reading, by Spark characterization session (#738): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/arithmetic.scala#L167-L230> `Abs(child, failOnError = ansiEnabled)`: `MathUtils.negateExact` for a negative input when `failOnError`
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `tinyint-abs` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `smallint-abs` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `int-abs` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `bigint-abs` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/int8.sql.out#L553-L562> `abs(q2)` of a `bigint` column is a `bigint` (ANSI on). No golden case takes [abs](../reference/types.Within.md#sverify.types.Within.abs) of a type's minimum


## spark-int-arith: Integer `+ - *` and unary `-`: raise under ANSI, wrap without


Engine: spark 4.3.0; area: integers; status: no-finding; evidence: probe.


Verdict: ANSI on: `overflow: ERROR` at every width; ANSI off: `SILENT`

Spark keeps the operands' width: `TINYINT + TINYINT` is a `TINYINT`, and so on up to `BIGINT`. With `spark.sql.ansi.enabled` on (the default since 4.0) `+`, `-`, `*` and unary `-` raise past the width (`BINARY_ARITHMETIC_OVERFLOW` for `TINYINT` and `SMALLINT`, `ARITHMETIC_OVERFLOW` for `INT` and `BIGINT`). With it off they wrap in two's complement: `127Y + 1Y` is -128, `-(-2⁶³)` is -2⁶³.

`try_add`, `try_subtract` and `try_multiply` give NULL on overflow in either mode (spark-try-variants). An integer literal without a suffix is an `INT`, so `2147483647 + 1` raises under ANSI (spark-literal-types).

The reference: `add`, `subtract`, `multiply`, `negate` with `overflow: ERROR` when the plan omits it (#202); `SILENT` when the plan asks. Spark under ANSI gives [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) natively at every width; without ANSI it gives `SILENT`.

Options: `overflow`.

Rows of the choice tables: `int.arith` `overflow` (i8, i16, i32, i64).

Constructs: `+`, `-`, `*`, `unary -`, `negative`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: issues [\#202](https://github.com/AlexanderNenninger/substrait-lean/issues/202).

Provenance:

- 2026-11-05, docs, by Spark characterization session (#738): Spark's docs at tag v4.3.0.
  - <https://github.com/apache/spark/blob/v4.3.0/docs/sql-ref-ansi-compliance.md#L68-L98> Arithmetic Operations: ANSI raises on integer overflow; off, it wraps
- 2026-11-05, source-reading, by Spark characterization session (#738): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/arithmetic.scala#L51-L95> `UnaryMinus`: `negateExact` when `failOnError` (ANSI), plain negation otherwise
  - <https://github.com/apache/spark/blob/v4.3.0/sql/api/src/main/scala/org/apache/spark/sql/catalyst/util/MathUtils.scala> `addExact`, `subtractExact`, `multiplyExact`, `negateExact`: Java's exact arithmetic wrapped in `withOverflow`
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `tinyint-add` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `tinyint-subtract` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `tinyint-multiply` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `tinyint-negate` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `smallint-add` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `smallint-subtract` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `smallint-multiply` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `smallint-negate` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `int-add` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `int-subtract` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `int-multiply` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `int-negate` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `bigint-add` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `bigint-subtract` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `bigint-multiply` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `bigint-negate` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `integer-literal-overflow` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/operators.sql.out#L260-L265> `1 + 2` is an `int`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/int2.sql.out#L194-L202> `smallint * smallint('2')` is a `smallint` (rows that would overflow are filtered out)
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/int4.sql.out#L194-L215> `int * smallint('2')` over a column holding 2147483647 raises `ARITHMETIC_OVERFLOW`, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/int8.sql.out#L909-L930> `bigint(-9223372036854775808) * bigint(-1)` raises `ARITHMETIC_OVERFLOW`, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/try_arithmetic.sql.out#L58-L79> `try_add(1, (2147483647 + 1))` raises `ARITHMETIC_OVERFLOW` from the inner `INT` addition, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/try_arithmetic.sql.out#L58-L63> the same query is -2147483647 with ANSI off: `2147483647 + 1` wraps to -2147483648
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/try_arithmetic.sql.out#L628-L633> `try_multiply(1, (2147483647 + 1))` is -2147483648, an `int`, ANSI off
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/try_aggregates.sql.out#L106-L111> `try_sum(col + 1L)` over 9223372036854775807 and 1 is -9223372036854775806: `col + 1L` wraps, ANSI off


## spark-int-divide: `div` truncates and returns `BIGINT`; `/` on integers is a double division


Engine: spark 4.3.0; area: integers; status: open; evidence: fuzz.


Verdict: `div`: truncate, `BIGINT`; zero divisor raises (ANSI) or NULL; `MIN div -1` raises only at 64 bits

`a div b` (`IntegralDivide`) truncates toward zero (`-7 div 2` is -3) and always returns `BIGINT`, whatever the operands' width. So `TINYINT -128 div -1` is 128, `SMALLINT -32768 div -1` 32768 and `INT -2147483648 div -1` 2147483648: no overflow below 64 bits. `BIGINT MIN div -1` raises `ARITHMETIC_OVERFLOW` under ANSI and wraps to `MIN` without it.

A zero divisor raises `DIVIDE_BY_ZERO` under ANSI and gives NULL without it, for `div` and `/`.

`a / b` on integers casts both to `DOUBLE` and divides: `-7 / 2` is -3.5 (spark-implicit-casts).

The reference: `divide` on integers truncates toward zero and returns the operands' type, with `on_division_by_zero: ERROR` when the plan omits it (`NULL` when asked) and `overflow: ERROR` at `MIN / -1` at the declared width; `on_domain_error` never applies. Spark's `div` truncates natively and raises on zero under ANSI; at `i8`, `i16`, `i32` its `BIGINT` result needs a cast back, which raises under ANSI where the reference does.

Options: `division_type`, `on_division_by_zero`, `overflow`, `on_domain_error`.

Rows of the choice tables: `int.div` `division_type` (i8, i16, i32, i64); `int.div` `on_division_by_zero` (i8, i16, i32, i64); `int.div` `overflow` (i8, i16, i32, i64); `int.div` `on_domain_error` (i8, i16, i32, i64).

Constructs: `div`, `/`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

Provenance:

- 2026-11-05, docs, by Spark characterization session (#738): Spark's docs at tag v4.3.0.
  - <https://github.com/apache/spark/blob/v4.3.0/docs/sql-ref-ansi-compliance.md#L68-L98>
- 2026-11-05, source-reading, by Spark characterization session (#738): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/arithmetic.scala#L683-L720> `DivModLike`: a zero divisor is NULL unless `failOnError`, which raises `DIVIDE_BY_ZERO`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/arithmetic.scala#L956-L973> `IntegralDivide`: `dataType` is `LongType`; `checkDivideOverflow` only for `LongType` operands
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `tinyint-div-min` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `tinyint-div-zero` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `tinyint-slash-zero` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `tinyint-div-mod-signs` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `smallint-div-min` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `smallint-div-zero` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `smallint-slash-zero` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `smallint-div-mod-signs` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `int-div-min` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `int-div-zero` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `int-slash-zero` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `int-div-mod-signs` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `bigint-div-min` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `bigint-div-zero` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `bigint-slash-zero` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `bigint-div-mod-signs` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/operators.sql.out#L168-L173> `5 div 2` is 2, a `bigint`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/operators.sql.out#L176-L195> `5 div 0` raises `DIVIDE_BY_ZERO`, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/numeric.sql.out#L4895-L4900> `div` of `DECIMAL(38,0)` -9999999999999999999999 by 10^21 is -9, a `bigint`: it truncates toward zero
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/operators.sql.out#L122-L127> `5 / 2` is 2.5, a `double`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/operators.sql.out#L130-L149> `5 / 0` raises `DIVIDE_BY_ZERO`, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/int8.sql.out#L678-L697> `bigint('-9223372036854775808') / smallint('0')` raises `DIVIDE_BY_ZERO`, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/int8.sql.out#L933-L938> `bigint(-9223372036854775808) / bigint(-1)` is 9.223372036854776E18, a `double`: no overflow
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/typeCoercion/native/division.sql.out#L10-L15> `tinyint / tinyint` is a `double`
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 9594 of 9594 results as the fact says; Spark's value differs from Rel.eval's (sverify's lift, reference profile) on 0 of 1146 rows compared.

int_divide\[0\]: 300 rows, `a div b`, `a / b`, 2400 of 2400 results as the fact says (raised: DIVIDE_BY_ZERO 48); Spark differs from Rel.eval on 0 of 288; int_divide\[1\]: 300 rows, `a div b`, `a / b`, 2400 of 2400 results as the fact says (raised: DIVIDE_BY_ZERO 48); Spark differs from Rel.eval on 0 of 288; int_divide\[2\]: 300 rows, `a div b`, `a / b`, 2400 of 2400 results as the fact says (raised: DIVIDE_BY_ZERO 52); Spark differs from Rel.eval on 0 of 287; int_divide\[3\]: 300 rows, `a div b`, `a / b`, 2394 of 2394 results as the fact says (raised: ARITHMETIC_OVERFLOW 2, DIVIDE_BY_ZERO 58); Spark differs from Rel.eval on 0 of 283.

Spark 4.3.0, Java 21.0.12.1, Linux amd64, local\[2\], session time zone UTC. - in [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/fuzz.json) int_divide\[0\], int_divide\[1\], int_divide\[2\], int_divide\[3\]


## spark-int-modulus: `%` is the truncated remainder, `pmod` the floored one


Engine: spark 4.3.0; area: integers; status: no-finding; evidence: probe.


Verdict: `%`: `TRUNCATE`; `MIN % -1` is 0; zero divisor raises (ANSI) or NULL

`a % b` keeps the width and takes the dividend's sign (`-7 % 2` is -1, `7 % -2` is 1): `division_type: TRUNCATE`. `pmod(a, b)` is the floored remainder (`pmod(-7, 2)` is 1, `pmod(-7, -2)` is -1).

`MIN % -1` is 0 at every width, in both modes; `%` never overflows. A zero divisor raises `REMAINDER_BY_ZERO` under ANSI and gives NULL without it.

The reference: `modulus` with `division_type: TRUNCATE` (the remainder has the dividend's sign), `on_division_by_zero: ERROR` when omitted, `MIN % -1` is 0 (`min_mod_neg_one`), no overflow. Spark's `%` under ANSI is native.

Options: `division_type`, `on_division_by_zero`, `min_mod_neg_one`, `overflow`.

Rows of the choice tables: `int.mod` `division_type` (i8, i16, i32, i64); `int.mod` `on_division_by_zero` (i8, i16, i32, i64); `int.mod` `min_mod_neg_one` (i8, i16, i32, i64); `int.mod` `overflow` (i8, i16, i32, i64).

Constructs: `%`, `mod`, `pmod`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

Provenance:

- 2026-11-05, source-reading, by Spark characterization session (#738): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/arithmetic.scala#L1045-L1139> `Remainder`: Java's `%`, a `DivModLike`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/arithmetic.scala#L1140-L1290> `Pmod`: `((a % n) + n) % n`
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `tinyint-mod-min` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `tinyint-pmod-min` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `tinyint-mod-zero` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `tinyint-div-mod-signs` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `smallint-mod-min` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `smallint-pmod-min` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `smallint-mod-zero` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `smallint-div-mod-signs` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `int-mod-min` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `int-pmod-min` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `int-mod-zero` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `int-div-mod-signs` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `bigint-mod-min` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `bigint-pmod-min` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `bigint-mod-zero` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `bigint-div-mod-signs` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/operators.sql.out#L284-L289> `5 % 3` is 2, an `int`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/operators.sql.out#L292-L297> `pmod(-7, 3)` is 2: the floored remainder
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/int2.sql.out#L305-L310> `smallint(-32768) % smallint(-1)` is 0, a `smallint`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/int8.sql.out#L941-L946> `bigint(-9223372036854775808) % bigint(-1)` is 0, a `bigint`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/operators.sql.out#L492-L511> a select list with `mod(7, 0)` raises `REMAINDER_BY_ZERO`, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/operators.sql.out#L584-L603> a select list with `pmod(cast(2 as smallint), cast(0 as smallint))` raises `REMAINDER_BY_ZERO`, ANSI on


## spark-int-pow: `power` of integers returns a double


Engine: spark 4.3.0; area: integers; status: open; evidence: fuzz.


Verdict: no integer `power`: `power(2, 63)` is 9.223372036854776E18

Spark's `power` casts both arguments to `DOUBLE` and returns a `DOUBLE` (`StrictMath.pow`) for every integer width, so there is no integer power: `power(2, 63)` is 9.223372036854776E18, `power(2, 64)` 1.8446744073709552E19, `power(-2, 1024)` +inf, `power(0, -1)` +inf, `power(2, -1)` 0.5. Neither overflow nor a negative exponent raises, under ANSI or without it.

The writer's rendering of the integer power ([Dialect.int_pow](../reference/sql.Dialect.md#sverify.sql.Dialect.int_pow), [int_pow_var](../reference/sql.Dialect.md#sverify.sql.Dialect.int_pow_var), `SparkDialect.int_product`) multiplies with Spark's checked `*`, so it raises just where the result leaves 64 bits or the exponent is negative.

The reference: `power` on integers returns the integer type, with `overflow: ERROR`; a negative exponent raises (`negExponent` in `Safety.lean`), and `on_domain_error` never applies (ST-11). An integer power on Spark needs a cast of the double back, exact only below 2⁵³, or a refusal.

Options: `overflow`, `on_domain_error`.

Rows of the choice tables: `int.pow` `overflow` (i64); `int.pow` `overflow` (i8, i16, i32; evidence probe); `int.pow` `on_domain_error` (i64); `int.pow` `on_domain_error` (i8, i16, i32; evidence probe).

Constructs: `power`, `pow`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: issues [\#202](https://github.com/AlexanderNenninger/substrait-lean/issues/202), [\#2824](https://github.com/AlexanderNenninger/substrait-lean/issues/2824).

Provenance:

- 2026-11-05, source-reading, by Spark characterization session (#738): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/mathExpressions.scala#L1428-L1431> `Pow` is a `BinaryMathExpression` of `StrictMath.pow`: `DoubleType` inputs and result
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `int-power` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 1200 of 1200 results as the fact says; Spark's value differs from Rel.eval's (sverify's lift, reference profile) on 37 of 300 rows compared.

int_pow\[0\]: 300 rows, `power(a, b)`, 1200 of 1200 results as the fact says; Spark differs from Rel.eval on 37 of 300.

Spark 4.3.0, Java 21.0.12.1, Linux amd64, local\[2\], session time zone UTC. - in [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/fuzz.json) int_pow\[0\] - 2026-11-21, probe, by D71 session (power is strict), Spark 4.3.0 local\[1\] - `SELECT power(CAST(NULL AS DOUBLE), 0), power(CAST(NULL AS BIGINT), 0), power(CAST(NULL AS DOUBLE), 0.0)` gives `NULL, NULL, NULL: a NULL base with a zero exponent is NULL, not 1 (D71)` - 2026-12-05, probe, by session quantile-2983 (#2824, ruling 314) - in [`engines/spark/tests/test_spark_renderings.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/tests/test_spark_renderings.py) test_an_integer_power_is_exact_and_raises_past_64_bits: bases up to 2^31 in magnitude by exponents up to 200 equal the reference where the result fits, and both raise past it and at a negative exponent.


## spark-int-shift: Shifts promote to `INT` and take the count modulo the width


Engine: spark 4.3.0; area: integers; status: open; evidence: fuzz.


Verdict: `shiftleft(a, n)`: Java's `<<`, count mod 32 (`INT`) or mod 64 (`BIGINT`)

`shiftleft`, `shiftright`, `shiftrightunsigned` (and the operators `<<`, `>>`, `>>>`) take `INT` or `BIGINT`; a `TINYINT` or `SMALLINT` operand is promoted to `INT`, so the result is an `INT`. They are Java's shifts: the count is taken modulo 32 for `INT` and 64 for `BIGINT` (`shiftleft(-8, 32)` is -8, `shiftleft(-8, 33)` -16, `shiftleft(-8, -1)` 0 for `INT`), and bits shifted out are dropped. Neither mode raises.

`&`, `|`, `^` and `~` keep the width (`TINYINT & TINYINT` is a `TINYINT`).

The reference: `shift_left` and `shift_right` (`functions_arithmetic.yaml`) with the range open (ST-1); the reference drops shifted-out bits and raises for a count outside `[0, width)`. Spark's masked count needs a guard, and an `i8` or `i16` shift a cast back to its width.

Options: `shift_range`.

Rows of the choice tables: `int.shift` `shift_range` (i8, i16, i32, i64).

Constructs: `shiftleft`, `shiftright`, `shiftrightunsigned`, `<<`, `>>`, `>>>`, `&`, `|`, `^`, `~`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

Provenance:

- 2026-11-05, source-reading, by Spark characterization session (#738): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/mathExpressions.scala#L1501-L1600> `ShiftLeft`, `ShiftRight`, `ShiftRightUnsigned` (`BitShiftOperation`): `IntegerType` or `LongType` inputs, Java's `<<`, `>>`, `>>>`
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `tinyint-shifts` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `smallint-shifts` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `int-shifts` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `bigint-shifts` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `tinyint-bitwise` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `smallint-bitwise` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `int-bitwise` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `bigint-bitwise` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `int-shift-operator` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/bitwise.sql.out#L327-L332> `20181117 >> 2` is 5045279, an `int`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/bitwise.sql.out#L335-L340> `20181117 << 2` is 80724468, an `int`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/bitwise.sql.out#L343-L348> `20181117 >>> 2` is 5045279, an `int`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/int4.sql.out#L520-L525> `shiftleft(int(-1), 31)` is -2147483648: bits shifted out are dropped, no raise under ANSI
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/int8.sql.out#L883-L888> `shiftleft(bigint(-1), 63)` is -9223372036854775808, no raise under ANSI
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 14400 of 14400 results as the fact says.

int_shift\[0\]: 300 rows, `shiftleft(a, n)`, `shiftright(a, n)`, `shiftrightunsigned(a, n)`, 3600 of 3600 results as the fact says; int_shift\[1\]: 300 rows, `shiftleft(a, n)`, `shiftright(a, n)`, `shiftrightunsigned(a, n)`, 3600 of 3600 results as the fact says; int_shift\[2\]: 300 rows, `shiftleft(a, n)`, `shiftright(a, n)`, `shiftrightunsigned(a, n)`, 3600 of 3600 results as the fact says; int_shift\[3\]: 300 rows, `shiftleft(a, n)`, `shiftright(a, n)`, `shiftrightunsigned(a, n)`, 3600 of 3600 results as the fact says.

Spark 4.3.0, Java 21.0.12.1, Linux amd64, local\[2\], session time zone UTC. - in [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/fuzz.json) int_shift\[0\], int_shift\[1\], int_shift\[2\], int_shift\[3\]


# decimals


## spark-decimal-arith: Decimal arithmetic: Hive's result types, half up, overflow raises (ANSI) or NULL


Engine: spark 4.3.0; area: decimals; status: no-finding; evidence: probe.


Verdict: result types borrow scale past 38 digits; `decimal_rescale`: `TIE_AWAY_FROM_ZERO`; overflow: [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) (ANSI) or NULL

Result types follow Hive's rules (`DecimalPrecision`): `DECIMAL(10,2) + DECIMAL(10,1)` is `DECIMAL(12,2)`, `*` is `DECIMAL(21,3)` (scale s₁ + s₂), `/` is `DECIMAL(22,13)` (scale max(6, s₁ + p₂ + 1)), `%` is `DECIMAL(10,2)`. Past 38 digits, with `spark.sql.decimalOperations.allowPrecisionLoss` on (the default), the scale is cut to no less than 6: `DECIMAL(38,10) * DECIMAL(38,10)` is `DECIMAL(38,6)`; with it off the scale is kept and the integer digits shrink (`DECIMAL(38,20)`).

A result with more digits than its scale rounds half away from zero (`ROUND_HALF_UP` on `java.math.BigDecimal`): `CAST(0.125 AS DECIMAL(10,2))` is 0.13 and -0.125 gives -0.13; `round` does the same, `bround` rounds half to even. `1.00 / 8` is 0.125000, `2 / 3` 0.666667.

A result past its precision raises `NUMERIC_VALUE_OUT_OF_RANGE` under ANSI and is NULL without it (`a + a` for `a` = 10³⁸ - 1). `sum` of `DECIMAL(p,s)` returns `DECIMAL(p + 10, s)` and `avg` `DECIMAL(p + 4, s + 4)`; a decimal `sum` past 38 digits raises under ANSI (`ARITHMETIC_OVERFLOW` on the codegen path, `NUMERIC_VALUE_OUT_OF_RANGE` on the folded one) and is NULL without it. `DECIMAL(39,0)` is refused when the query is analysed.

Negation and [abs](../reference/types.Within.md#sverify.types.Within.abs) are different: they round to 34 significant digits (SP-1, spark-decimal-negate).

The reference: `functions_arithmetic_decimal.yaml` gives the result types (multiply: scale s₁ + s₂, divide: max(6, s₁ + p₂ + 1), precision capped at 38 by borrowing scale) and no rounding; the reference rounds half away from zero (`decimal_rescale`), with `overflow: ERROR`. Decimal division is refused until \#27; ST-8 records the open rounding. Spark under ANSI gives the YAML's types, the reference's rounding and its overflow natively.

Options: `overflow`, `decimal_rescale`, `decimal_result_type`.

Rows of the choice tables: `dec.arith` `overflow` (decimal); `dec.arith` `decimal_rescale` (decimal); `cast.dec` `decimal_rescale` (decimal).

Constructs: `+`, `-`, `*`, `/`, `%`, `round`, `bround`, `CAST AS DECIMAL`, `sum`, `avg`.

Settings: `{"spark.sql.ansi.enabled": [true, false], "spark.sql.decimalOperations.allowPrecisionLoss": [true, false]}`.

See: issues [\#27](https://github.com/AlexanderNenninger/substrait-lean/issues/27).

Provenance:

- 2026-11-05, source-reading, by Spark characterization session (#738): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/arithmetic.scala#L443-L449> `Add.resultDecimalType`: `adjustPrecisionScale` with precision loss allowed, `bounded` otherwise
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/arithmetic.scala#L630-L636> `Multiply.resultDecimalType`: scale s₁ + s₂
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/arithmetic.scala#L892-L897> `Divide.resultDecimalType`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/api/src/main/scala/org/apache/spark/sql/types/Decimal.scala#L352-L430> `changePrecision`: `ROUND_HALF_UP` by default
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/aggregate/Sum.scala#L183-L196> `CheckOverflowInSum`: NULL or a raise by the eval mode
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `decimal-types` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `decimal-rescale` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `decimal-divide` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `decimal-precision-loss` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `decimal-precision-loss-off` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `decimal-overflow-add` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `decimal-overflow-multiply` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `decimal-overflow-scaled` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `decimal-divide-zero` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `decimal-aggregates` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `decimal-sum-overflow` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `decimal-too-wide` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `decimal-abs-compare` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/decimalArithmeticOperations.sql.out#L93-L101> `DECIMAL(38,18)` operands: `+` and `-` are `decimal(38,17)`, `*` and `/` `decimal(38,6)` (precision loss allowed, ANSI on)
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/decimalArithmeticOperations.sql.out#L115-L120> `10.3 * 3.0` is `decimal(6,2)`: scale s1 + s2
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/decimalArithmeticOperations.sql.out#L270-L278> after `set spark.sql.decimalOperations.allowPrecisionLoss=false`, `DECIMAL(38,18) * DECIMAL(38,18)` is `decimal(38,36)` and `/` `decimal(38,18)`, ANSI off
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/decimalArithmeticOperations.sql.out#L163-L185> `(5e36BD + 0.1) + 5e36BD` raises `NUMERIC_VALUE_OUT_OF_RANGE.WITH_SUGGESTION`, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/decimalArithmeticOperations.sql.out#L121-L126> the same query is NULL, a `decimal(38,1)`, ANSI off
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/decimalArithmeticOperations.sql.out#L10-L29> decimal `1.0 / 0.0` raises `DIVIDE_BY_ZERO`, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/decimalArithmeticOperations.sql.out#L10-L15> the same is NULL, a `decimal(8,6)`, ANSI off
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/group-by.sql.out#L786-L791> `AVG` of `DECIMAL(9,0)` is `decimal(13,4)`, `SUM` `decimal(19,0)`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/math.sql.out#L194-L199> `round(525, -1)` is 530: half up
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/math.sql.out#L546-L551> `bround(525, -1)` is 520: half to even
- 2026-11-19, manual-repro, by session claude/duckdb-coercions (pyspark 4.3.0, OpenJDK 21, local\[1\]; \#1484, ruling 131): The cancelling sum of `duckdb-decimal-addsub-operand-cast`: Spark gives a value at its own result type (`Add.resultDecimalType` with precision loss), which differs from the exact sum by the rounded term.
  - `SELECT typeof(a + b), a + b FROM (SELECT CAST('10000000000000000000000000000' AS DECIMAL(38,0)) AS a, CAST('-0.0000000001' AS DECIMAL(38,10)) AS b)` gives `decimal(38,6), 10000000000000000000000000000.000000 under spark.sql.ansi.enabled true and false, both operand orders: the scale borrowed to 6 digits rounds the -0.0000000001 away; no raise, no NULL`
- 2026-11-20, probe, by sverify_dev.probe_spark (session claude/exact-limb-state, \#1873): A `DECIMAL(38,0)` `sum` stays `DECIMAL(38,0)`; past 38 digits it raises under ANSI (`NUMERIC_VALUE_OUT_OF_RANGE` folded, `ARITHMETIC_OVERFLOW` on the codegen path) and is NULL without it. The exact limbs of \#1447 rely on the raise; a refresh on Spark refuses a session without ANSI, and the finish refuses a NULL limb.

`sverify_dev.probe_spark`'s `_writer_probes`, run locally with `--only`, ANSI on and off, on the folded and the codegen path. pyspark 4.3.0, Java 21.0.13, macOS arm64, session time zone UTC; probes.json's header records the earlier homelab run. - probe `limb-decimal-sum-overflow` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)


## spark-decimal-compare-scale: A comparison, IN, join key, GREATEST or LEAST of decimals of different scales rounds the operand of the higher scale where the common type passes 38 digits


Engine: spark 4.3.0; area: decimals; status: shimmed; evidence: probe.


Verdict: `CAST(2 AS DECIMAL(38,0)) = CAST(1.5 AS DECIMAL(38,10))` is true: the comparison is not exact past 38 digits of common type; the writer refuses that case

Spark compares two decimals of different precision or scale in the wider type `DECIMAL(i + s, s)`, with `s` the larger scale and `i` the larger count of integer digits. Where `i + s` passes 38 digits it cuts the scale (`allowPrecisionLoss`, the setting `spark-decimal-arith` records), which rounds the operand of the higher scale half up: `CAST(2 AS DECIMAL(38,0)) = CAST(1.5 AS DECIMAL(38,10))` is true and `>` is false, `CAST(1.50 AS DECIMAL(38,2)) = CAST(1.5000000001 AS DECIMAL(38,10))` is true. It raises nothing, and gives the same under ANSI and without it (SP-11).

`GREATEST` and `LEAST` bring their operands to the same common type: `GREATEST(CAST(1.50 AS DECIMAL(38,2)), CAST(1.5000000001 AS DECIMAL(38,10)))` is `1.50` of type `DECIMAL(38,2)` (not `1.5000000001`), `LEAST` is `1.50`, and `a IN (b)` is true. A join `ON a = b` on the same pair matches the row.

Where the wider type has 38 digits or fewer the comparison is exact: `CAST(2 AS DECIMAL(28,0)) = CAST(1.5 AS DECIMAL(38,10))` is false, `>` true; a BIGINT counts as `DECIMAL(20,0)`. Values that do not fit a 28-digit integer part still compare exactly (a 38-digit integer is greater than 1.5), because the cut keeps the integer digits.

The reference: The reference compares the exact values (#1498: decimals compare exactly, at the larger scale). Spark gives it natively where the common type fits 38 digits, and a wrong answer past that; the Spark writer refuses a comparison, `GREATEST` or `LEAST` whose common type has more than 38 digits (`SparkDialect.decimal_pair`, called by [decimal_compare](../reference/sql.Dialect.md#sverify.sql.Dialect.decimal_compare) and by the `GREATEST`/`LEAST` writer; an operand of unknown kind, a `NULL` literal, is not checked; Ibis writes an explicit cast to the common type for `GREATEST` and `IN`, so those reach it through the cast's own overflow: cast an operand to fewer digits). An exact form (integer part and fraction compared apart) is possible and not written.

Options: `decimal_rescale`.

Rows of the choice tables: `dec.arith` `decimal_rescale` (decimal).

Constructs: `=`, `<`, `>`, `IN`, `JOIN ON`, `GREATEST`, `LEAST`, `CAST`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: upstream ledger [SP-11](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/facts/upstream-bugs.md#SP-11); issues [\#1484](https://github.com/AlexanderNenninger/substrait-lean/issues/1484).

Provenance:

- 2026-11-19, probe, by sverify_dev.probe_spark (pyspark 4.3.0, Java 21, macOS arm64; \#1484): `decimal-compare-scale-fits` shows the rounding: its second row, 2 against 1.5 at scales 0 and 10, gives `(False, True, False)`, equal. The boundary (28 integer digits fit, 29 round) was probed by hand on the same session and is not in probes.json.
  - probe `decimal-compare-scale-wide` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `decimal-compare-scale-fits` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `decimal-greatest-scale` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `decimal-compare-scale-bigint` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)


## spark-decimal-div-rendering: [decimal_div](../reference/sql.Dialect.md#sverify.sql.Dialect.decimal_div): a decimal by an integer, split into Spark's exact steps and rounded half away from zero


Engine: spark 4.3.0; area: decimals; status: shimmed; evidence: probe.


Verdict: The rendering gives `roundDivInt?` of the unscaled values on every edge class probed, up to 38 digits at 6 places and 37 at 12; the writer refuses wider quotients

What `SparkDialect.decimal_div` writes for `BinFn.ddiv` (a decimal `AVG`, and `sverify_decimal_div`), not Spark's own `/`, which rounds at a scale of its own first (spark-decimal-arith).

With `n = CAST(NULLIF(b, 0) AS DECIMAL(20, 0))`: the remainder `r = a % n` (it keeps `a`'s sign), the whole part `q = (a - r) / n` cast to the result's integer digits, and the tail `(2·r·10ᵏ ± n) DIV 2n`, whose sign term makes the truncating `DIV` round half away from zero; the result is `q` plus the tail at scale `k`. A zero divisor gives NULL.

Each step's type stays within 38 digits where the writer writes it: at most 12 places, 32 integer digits, and 6 places at 38 digits. Past those the writer refuses the quotient ([to_duckdb](../reference/sql.Dialect.md#sverify.sql.Dialect.to_duckdb)), naming this fact's parent spark-decimal-arith. A decimal divisor of more than 18 digits is refused before the hook (`_Writer.decimal`).

The reference: `BinFn.ddiv`: `roundDivInt?` of the unscaled operands (`core/Sverify/Core/Expr.lean`), NULL for a zero divisor.

Constructs: `%`, `/`, `DIV`, `NULLIF`, `CASE`, `CAST AS DECIMAL`.

See: issues [\#2824](https://github.com/AlexanderNenninger/substrait-lean/issues/2824).

Provenance:

- 2026-11-29, probe, by session templates-opus (#2824, ruling 314): Spark 4.3.0 (pyspark 4.3.0), Java 21, macOS arm64, local session with sverify's SPARK_CONF.
  - in [`engines/spark/tests/test_spark_renderings.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/tests/test_spark_renderings.py) test_decimal_division_is_the_exact_quotient_rounded_half_away: nine (precision, scale, result) shapes, dividends 0, ±1, ±5, the halves of ±2, 10^p - 1 and the largest remainder of each divisor, divisors ±1, ±2, 3, 7, -8, 14, 0, 10^18 + 1 and the bounds of 64 bits; every quotient is roundDivInt?'s.


## spark-decimal-int-literal-digits: An integer literal next to a decimal counts its own digits (pickMinimumPrecision); a typed INT counts 10


Engine: spark 4.3.0; area: decimals; status: decided; evidence: probe.


Verdict: `1` is DECIMAL(1,0), `100` DECIMAL(3,0), `2147483648` DECIMAL(10,0); a cast INT is DECIMAL(10,0), BIGINT DECIMAL(20,0)

With `spark.sql.legacy.literal.pickMinimumPrecision` on (the default), an integer literal beside a decimal counts as a decimal of its own digits: for `e DECIMAL(5,2)`, `1 - e` and `e - 1.5` are DECIMAL(6,2), `e * 100` DECIMAL(9,2) (p₁ + p₂ + 1 with 100 as DECIMAL(3,0)). For `d DECIMAL(15,2)`, `1 - d` is DECIMAL(16,2), `d * 1` DECIMAL(17,2), `100 * d` DECIMAL(19,2), `d + 2147483648` DECIMAL(16,2).

A typed integer counts its type's digits: `CAST(1 AS INT) - d` is DECIMAL(16,2) and `d * CAST(1 AS INT)` DECIMAL(26,2) (INT as DECIMAL(10,0)), `CAST(1 AS BIGINT) - d` DECIMAL(23,2) (BIGINT as DECIMAL(20,0)).

`d * (1 - d)` is DECIMAL(32,4) and holds the product of d = -9999999999999.99; `e * e` is DECIMAL(11,4). The setting off was not probed.

The reference: D79 (ruling 336): the reference types a decimal `+`, `-`, `*` and `%` with an integer literal counted at its own digits, DECIMAL(max(1, digits \|v\|), 0), and any other integer operand as DECIMAL(19,0). For `d DECIMAL(15,2)`, `1 - d` is DECIMAL(16,2), `100 * d` DECIMAL(19,2), `d * (1 - d)` DECIMAL(32,4) and `d - 1.5` DECIMAL(16,2), from the Ibis producer and the SQL lift alike. Each writer casts to the plan's type, so the values agree where the plan's type holds them. Spark's writer casts every integer constant to BIGINT, a DECIMAL(20,0) there (`CAST(1 AS BIGINT) - d`), and its refusals read that type.

Options: `decimal_result_type`.

Constructs: `+`, `-`, `*`.

Settings: `{"spark.sql.ansi.enabled": [true], "spark.sql.decimalOperations.allowPrecisionLoss": [true], "spark.sql.legacy.literal.pickMinimumPrecision": [true]}`.

Provenance:

- 2026-11-29, probe, by lift audit session (pyspark 4.3.0, local\[1\], macOS arm64)
  - in [`engines/spark/probes/decimal_int_literal_digits.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/decimal_int_literal_digits.py)
  - `1 - d` gives `decimal(16,2) [Decimal('-11.34'), Decimal('10000000000000.99')]`
  - `d * (1 - d)` gives `decimal(32,4) [Decimal('-139.9356'), Decimal('-100000000000009799999999999.9901')]`
  - `100 * d` gives `decimal(19,2) [Decimal('1234.00'), Decimal('-999999999999999.00')]`
  - `d - 1.5` gives `decimal(16,2) [Decimal('10.84'), Decimal('-10000000000001.49')]`
  - `1 - e` gives `decimal(6,2) [Decimal('-0.50'), None]`
  - `e * 100` gives `decimal(9,2) [Decimal('150.00'), None]`
  - `e - 1.5` gives `decimal(6,2) [Decimal('0.00'), None]`
  - `d * 1` gives `decimal(17,2) [Decimal('12.34'), Decimal('-9999999999999.99')]`
  - `e * e` gives `decimal(11,4) [Decimal('2.2500'), None]`
  - `d + 2147483648` gives `decimal(16,2) [Decimal('2147483660.34'), Decimal('-9997852516351.99')]`
  - `CAST(1 AS INT) - d` gives `decimal(16,2) [Decimal('-11.34'), Decimal('10000000000000.99')]`
  - `d * CAST(1 AS INT)` gives `decimal(26,2) [Decimal('12.34'), Decimal('-9999999999999.99')]`
  - `CAST(1 AS BIGINT) - d` gives `decimal(23,2) [Decimal('-11.34'), Decimal('10000000000000.99')]`


## spark-decimal-modulus: Decimal `%`: truncated, exact, Substrait's result type; a zero divisor raises under ANSI and is NULL without


Engine: spark 4.3.0; area: decimals; status: no-finding; evidence: probe.


Verdict: no finding for value and type; `on_division_by_zero` follows `spark.sql.ansi.enabled`

`a % b` of two decimals is the truncated remainder, exact, with the dividend's sign: `7.50 % 2.0` is 1.50, `-7.50 % 2.0` is -1.50, `7.50 % -2.0` is 1.50.

The result type is Substrait's: `DECIMAL(min(p₁−s₁, p₂−s₂) + max(s₁, s₂), max(s₁, s₂))`: `DECIMAL(10,2) % DECIMAL(5,1)` is `DECIMAL(6,2)`, `DECIMAL(10,3) % DECIMAL(3,1)` is `DECIMAL(5,3)`, `DECIMAL(28,6) % DECIMAL(28,6)` is `DECIMAL(28,6)`. It stays exact where an operand upscaled to the common scale needs more than 38 digits (`99999999999999999999999999999999999999 % 7.0000000001` is 1.6880508122).

A zero divisor raises `REMAINDER_BY_ZERO` with `spark.sql.ansi.enabled` true and gives NULL with it false; a NULL operand gives NULL.

The reference: D62 (ruling 181): `a % b` on decimals is the truncated remainder of the two values at scale max(s₁, s₂): it takes the dividend's sign, its type is DECIMAL(min(p₁−s₁, p₂−s₂) + max(s₁, s₂), max(s₁, s₂)), a NULL operand gives NULL, and a zero divisor raises (`Issue.divByZero`, as `imod`). Spark matches it in value and type; the profile's ANSI setting decides the zero divisor.

Options: `decimal_result_type`, `division_type`, `on_division_by_zero`.

Rows of the choice tables: `dec.mod` `on_division_by_zero` (decimal); `dec.mod` `division_type` (decimal).

Constructs: `%`.

Settings: `{"spark.sql.ansi.enabled": ["true", "false"]}`.

Provenance:

- 2026-11-20, manual-repro, by lift-dates session (pyspark 4.3.0, local\[1\])
  - `select typeof(a%b), a%b from (select cast('7.50' as decimal(10,2)) a, cast('2.0' as decimal(5,1)) b)` gives `decimal(6,2), 1.50`
  - `-7.50 % 2.0; 7.50 % -2.0 (decimal(10,2) % decimal(5,1))` gives `-1.50; 1.50`
  - `7.50 % 0.0, ansi false` gives `NULL`
  - `7.50 % 0.0, ansi true` gives `[REMAINDER_BY_ZERO] Remainder by zero`
  - `7.50 % NULL; NULL % 2.0` gives `NULL; NULL`
  - `1234567.123 (10,3) % 3.7 (3,1)` gives `decimal(5,3), 2.923`
  - `99999999999999999999999999999999999999 (38,0) % 7 (38,0)` gives `decimal(38,0), 1`
  - `1.123456789012345678901234567890123456 (38,36) % 3 (38,0)` gives `decimal(38,36), 1.123456789012345678901234567890123456`
  - `99999999999999999999999999999999999999 (38,0) % 7.0000000001 (38,10)` gives `decimal(38,10), 1.6880508122`
  - `12345.678901 (28,6) % 7.5 (28,6)` gives `decimal(28,6), 0.678901`


## spark-decimal-negate: Negation of decimals rounds to 34 significant digits, half to even (SP-1)


Engine: spark 4.3.0; area: decimals; status: shimmed; evidence: fuzz.


Verdict: `-x`, and `abs(x)` of a negative `x`, past 34 digits: rounded half to even, or a raise at 10³⁸ - 1

`-x` of a decimal with more than 34 significant digits rounds it to 34 digits, half to even, in both modes and on both paths: `-12345678901234567890123456789012345678` (a `DECIMAL(38,0)`) gives -12345678901234567890123456789012350000, and `-88926501604876820962013312199159205000` gives 88926501604876820962013312199159200000 (a tie, to the even digit). `abs(x)` returns a positive `x` unchanged and negates a negative one, so it rounds only those. At 10³⁸ - 1 the rounding reaches 10³⁸, which does not fit, so `-x` raises `NUMERIC_VALUE_OUT_OF_RANGE` even with ANSI off.

`0 - x` is exact where its type keeps the scale: an `INT` 0 is `DECIMAL(10,0)`, so `0 - x` of a `DECIMAL(38,s)` needs 39 digits and, with `spark.sql.decimalOperations.allowPrecisionLoss` on (the default), keeps the scale up to `s = 6` and drops one digit past it, rounding half up: `0 - x` of a `DECIMAL(38,10)` is a `DECIMAL(38,9)` (spark-decimal-arith).

`Decimal.unary_-` negates the Scala `BigDecimal`, whose default `MathContext` is `DECIMAL128` (34 digits, `HALF_EVEN`); `Decimal.abs` calls it for a negative value only. Upstream bug SP-1.

The reference: `negate` and [abs](../reference/types.Within.md#sverify.types.Within.abs) of decimals are exact, and never overflow (the negation of a `DECIMAL(p,s)` fits it). Spark is wrong past 34 digits; a writer spells `-x` as `0 - x` and `abs(x)` as `CASE WHEN x < 0 THEN 0 - x ELSE x END`, exact for a scale up to 6; past it `0 - x` loses the last digit unless precision loss is off.

Options: `overflow`, `raise_set`.

Rows of the choice tables: `dec.arith` `overflow` (decimal).

Constructs: `unary -`, `negative`, [abs](../reference/types.Within.md#sverify.types.Within.abs).

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: upstream ledger [SP-1](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/facts/upstream-bugs.md#SP-1).

Provenance:

- 2026-11-05, source-reading, by Spark characterization session (#738): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/api/src/main/scala/org/apache/spark/sql/types/Decimal.scala#L567-L575> `unary_-`: `Decimal(-decimalVal, precision, scale)` on a Scala `BigDecimal`; [abs](../reference/types.Within.md#sverify.types.Within.abs) calls it
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/arithmetic.scala#L70> `UnaryMinus` on decimals generates `unary_$minus()`
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `decimal-negate-34-digits` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `decimal-negate-max` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `decimal-overflow-subtract` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, source-reading, by Spark evidence session: Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/api/src/main/scala/org/apache/spark/sql/types/Decimal.scala#L567-L575> `unary_-` builds `-decimalVal` (a Scala `BigDecimal`, `MathContext.DECIMAL128`); [abs](../reference/types.Within.md#sverify.types.Within.abs) is `if (this < Decimal.ZERO) this.unary_- else this`
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 7084 of 7084 results as the fact says; Spark's value differs from Rel.eval's (sverify's lift, reference profile) on 795 of 1111 rows compared.

decimal_negate\[0\]: 300 rows, `-x`, `abs(x)`, `0 - x`, 3536 of 3536 results as the fact says (raised: NUMERIC_VALUE_OUT_OF_RANGE.WITHOUT_SUGGESTION 120); Spark differs from Rel.eval on 394 of 554; decimal_negate\[1\]: 300 rows, `-x`, `abs(x)`, `0 - x`, 3548 of 3548 results as the fact says (raised: NUMERIC_VALUE_OUT_OF_RANGE.WITHOUT_SUGGESTION 120); Spark differs from Rel.eval on 401 of 557.

Spark 4.3.0, Java 21.0.12.1, Linux amd64, local\[2\], session time zone UTC. - in [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/fuzz.json) decimal_negate\[0\], decimal_negate\[1\] - 2026-11-06, probe, by the Spark profile's decimals (#739), engines/spark/tests/test_spark_decimal.py: sverify_spark.dialect writes -x as 0 - x past 34 digits where its type keeps the scale (up to 37 digits, or 38 at scale 6 or less) and refuses DECIMAL(38, s) with s \> 6; Spark.decimal_negate_sub (engines/spark/Sverify/Spark/Shims.lean). Spark 4.3.0, Java 21.0.13, macOS arm64, local\[2\]. - test `engines/spark/tests/test_spark_decimal.py::test_negation_past_34_digits_is_exact` DECIMAL(38,0), (38,6), (37,20), (35,3): the written -x and abs(x) are exact on Spark and equal Rel.eval's


# doubles


## spark-double-arith: Double `+ - *`: IEEE, NaN from `inf - inf`, `±inf` on overflow


Engine: spark 4.3.0; area: doubles; status: open; evidence: fuzz.


Verdict: IEEE in both modes: `nan_creation` NaN, `float_overflow` `±inf`

`DOUBLE` and `FLOAT` arithmetic is the JVM's, IEEE 754 round to nearest even: `0.1 + 0.2` is 0.30000000000000004. ANSI mode checks no double arithmetic: `inf - inf`, `inf + -inf` and `0 * inf` are NaN, and `1e308 * 10` is +inf, `1e308 + 1e308` +inf, in both modes. `FLOAT` stays single precision (`3e38f * 10f` is +inf as a `FLOAT`, spark-fp32).

Spark's docs state the infinity rules: `inf * 0` is NaN.

The reference: `add`, `subtract`, `multiply` round once (`TIE_TO_EVEN`) and raise a domain issue for `inf - inf` and `0 · inf` (`nan_creation`: raise, \#257, ST-5); a finite result past the largest double raises (#575, ST-9). Spark is native for rounding and needs guards for the other two.

Options: `rounding`, `nan_creation`, `float_overflow`.

Rows of the choice tables: `fp.arith` `rounding` (fp64); `fp.arith` `rounding` (fp32; evidence probe); `fp.arith` `nan_creation` (fp64); `fp.arith` `nan_creation` (fp32; evidence probe); `fp.arith` `float_overflow` (fp64); `fp.arith` `float_overflow` (fp32; evidence probe).

Constructs: `+`, `-`, `*`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: issues [\#257](https://github.com/AlexanderNenninger/substrait-lean/issues/257), [\#575](https://github.com/AlexanderNenninger/substrait-lean/issues/575).

Provenance:

- 2026-11-05, docs, by Spark characterization session (#738): Spark's docs at tag v4.3.0.
  - <https://github.com/apache/spark/blob/v4.3.0/docs/sql-ref-datatypes.md#L290-L318> Floating Point Special Values: positive/negative infinity semantics
- 2026-11-05, source-reading, by Spark characterization session (#738): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/arithmetic.scala> `Add`, `Subtract`, `Multiply` on `DoubleType`/`FloatType`: plain Java arithmetic; the exact variants only for integral types
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `double-nan-creation` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-overflow` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-rounding-arith` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `float-arith` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `float-edges` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/float8.sql.out#L197-L202> `double('Infinity') + 100.0` is Infinity, a `double`, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/float8.sql.out#L563-L572> `f1 * '1e200'` with f1 = -1.2345678901234E200 is -Infinity, no raise, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/aggregates_part1.sql.out#L261-L267> `avg` over -infinity and infinity is NaN: `-inf + inf` in the sum is NaN, ANSI on
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 3600 of 3600 results as the fact says; Spark's value differs from Rel.eval's (sverify's lift, reference profile) on 86 of 900 rows compared.

double_arith\[0\]: 300 rows, `a + b`, `a - b`, `a * b`, 3600 of 3600 results as the fact says; Spark differs from Rel.eval on 86 of 900.

Spark 4.3.0, Java 21.0.12.1, Linux amd64, local\[2\], session time zone UTC. - in [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/fuzz.json) double_arith\[0\]


## spark-double-divide: Double `/`: a zero divisor raises (ANSI) or gives NULL, never inf


Engine: spark 4.3.0; area: doubles; status: open; evidence: fuzz.


Verdict: `on_division_by_zero`: [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) (ANSI) or `NULL`; `inf / inf` NaN; overflow `±inf`

`a / b` on doubles is IEEE except at a zero divisor: `1.0 / 0.0`, `0.0 / 0.0`, `1.0 / -0.0`, `NaN / 0.0` and `inf / 0.0` raise `DIVIDE_BY_ZERO` under ANSI and are NULL without it; never ±inf or NaN. `FLOAT` the same. `try_divide` gives NULL in both modes.

Otherwise IEEE: `inf / inf` is NaN, `1e308 / 1e-308` +inf, the quotient rounded once.

The reference: `divide` with `on_division_by_zero: ERROR` when omitted; `IEEE`, `NULL`, `LIMIT` when asked. `±inf / ±inf` is a domain issue (#257); a finite quotient past the largest double raises (#575). Spark under ANSI gives [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) natively; without ANSI, `NULL`. `IEEE` is written as Spark's `/`, which raises at a zero divisor of either sign, as `sparkBin .fdivIeee` states; the `CASE` written before returned the opposite infinity at a `-0.0` divisor (ruling 161).

Options: `on_division_by_zero`, `nan_creation`, `on_domain_error`, `float_overflow`, `rounding`.

Rows of the choice tables: `fp.div` `on_division_by_zero` (fp64); `fp.div` `on_division_by_zero` (fp32; evidence probe); `fp.div` `nan_creation` (fp64); `fp.div` `nan_creation` (fp32; evidence probe); `fp.div` `on_domain_error` (fp64); `fp.div` `on_domain_error` (fp32; evidence probe); `fp.div` `float_overflow` (fp64); `fp.div` `float_overflow` (fp32; evidence probe); `fp.div` `rounding` (fp64); `fp.div` `rounding` (fp32; evidence probe).

Constructs: `/`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: issues [\#257](https://github.com/AlexanderNenninger/substrait-lean/issues/257), [\#575](https://github.com/AlexanderNenninger/substrait-lean/issues/575).

Provenance:

- 2026-11-05, docs, by Spark characterization session (#738): Spark's docs at tag v4.3.0.
  - <https://github.com/apache/spark/blob/v4.3.0/docs/sql-ref-ansi-compliance.md#L374-L394> `try_divide`: NULL instead of the exception on dividing 0
- 2026-11-05, source-reading, by Spark characterization session (#738): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/arithmetic.scala#L683-L720> `DivModLike`: a zero divisor of any type is NULL, or raises `DIVIDE_BY_ZERO` when `failOnError`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/arithmetic.scala#L867-L955> `Divide`: `DoubleType` and decimals only
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `double-divide-zero` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-nan-creation` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-overflow` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `float-divide-zero` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-rounding-arith` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/operators.sql.out#L130-L149> `5 / 0` (a `double` division) raises `DIVIDE_BY_ZERO`, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/try_aggregates.sql.out#L82-L101> `try_sum(col / 0)` raises `DIVIDE_BY_ZERO` from the `double` quotient, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/try_aggregates.sql.out#L82-L87> the same query is NULL, a `double`: each `col / 0` is NULL, ANSI off
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/try_arithmetic.sql.out#L330-L335> `try_divide(1, 0)` is NULL, a `double`, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/try_arithmetic.sql.out#L284-L289> `try_divide(1, 0)` is NULL, ANSI off
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/float8.sql.out#L205-L210> `double('Infinity') / double('Infinity')` is NaN, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/float4.sql.out#L173-L178> `float('Infinity') / float('Infinity')` is NaN, ANSI on
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 1200 of 1200 results as the fact says; Spark's value differs from Rel.eval's (sverify's lift, reference profile) on 13 of 285 rows compared.

double_divide_mod\[0\]: 300 rows, `a / b`, 1200 of 1200 results as the fact says (raised: DIVIDE_BY_ZERO 30); Spark differs from Rel.eval on 13 of 285.

Spark 4.3.0, Java 21.0.12.1, Linux amd64, local\[2\], session time zone UTC. - in [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/fuzz.json) double_divide_mod\[0\]


## spark-double-modulus: Double `%`: Java's truncated remainder; `pmod` adds `b` to a negative remainder; zero divisor raises (ANSI) or NULL


Engine: spark 4.3.0; area: doubles; status: open; evidence: fuzz.


Verdict: `%`: `fmod`, `fmod(x, ±inf) = x`; zero divisor [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) (ANSI) or `NULL`

`a % b` on doubles is Java's `%`, C's `fmod`: the dividend's sign (`-7.5 % 2` is -1.5, `7.5 % -2` 1.5), `-6.0 % 2` is -0.0, `5 % inf` 5, `inf % 2` NaN. A zero divisor raises `REMAINDER_BY_ZERO` under ANSI and is NULL without it.

`pmod(a, b)` is `r = a % b`, then `(r + b) % b` when `r < 0` and `r` otherwise (`MathUtils.pmod`): `pmod(-7.5, 2)` is 0.5 and `pmod(-5, inf)` NaN, but a nonnegative remainder comes back as it is, also for a negative `b` (`pmod(4.76, -3.625)` is 1.135) and for -0.0 (`pmod(-0.0, 5)` is -0.0).

The reference: `modulus` on doubles (sverify's `sverify_fmod`): the truncated remainder (`fmod`), with a zero divisor an error as on integers, and `fmod(x, ±inf) = x`; `inf % y` is a domain issue (`nan_creation`), and the zero is `ONE_ZERO`. Spark's `%` under ANSI is native but for the sign of a zero remainder.

Options: `division_type`, `on_division_by_zero`, `nan_creation`, `zero_sign`.

Rows of the choice tables: `fp.mod` `division_type` (fp64); `fp.mod` `division_type` (fp32; evidence probe); `fp.mod` `on_division_by_zero` (fp64); `fp.mod` `on_division_by_zero` (fp32; evidence probe); `fp.mod` `nan_creation` (fp64); `fp.mod` `nan_creation` (fp32; evidence probe); `fp.mod` `zero_sign` (fp64); `fp.mod` `zero_sign` (fp32; evidence probe).

Constructs: `%`, `mod`, `pmod`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

Provenance:

- 2026-11-05, source-reading, by Spark characterization session (#738): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/arithmetic.scala#L1045-L1139> `Remainder` on doubles: Java's `%`
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `double-modulus` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-divide-zero` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-nan-creation` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `float-divide-zero` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, source-reading, by Spark evidence session: Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/api/src/main/scala/org/apache/spark/sql/catalyst/util/MathUtils.scala#L116-L124> `pmod` of `Float` and `Double`: `val r = a % n; if (r < 0) (r + n) % n else r`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/arithmetic.scala#L1183-L1191> `Pmod` dispatches to `MathUtils.pmod` by type
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 2380 of 2380 results as the fact says.

double_divide_mod\[1\]: 300 rows, `a % b`, `pmod(a, b)`, 2380 of 2380 results as the fact says (raised: REMAINDER_BY_ZERO 60).

Spark 4.3.0, Java 21.0.12.1, Linux amd64, local\[2\], session time zone UTC. - in [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/fuzz.json) double_divide_mod\[1\]


## spark-elem-rounding: Elementary functions: `StrictMath` (fdlibm) for exp, logs, pow; `java.lang.Math` for the rest


Engine: spark 4.3.0; area: doubles; status: open; evidence: fuzz.


Verdict: exp, ln, log10, pow: fdlibm, the same everywhere; sqrt, trig: `Math`, within 1 ulp, may vary

`exp`, `expm1`, `ln`, `log10`, `log1p`, `log(b, x)` and `power` call `java.lang.StrictMath`, whose results are fdlibm's bit for bit on every JVM. `log2(x)` is `StrictMath.log(x) / StrictMath.log(2)`, two roundings: it can be an ulp off the correctly rounded log₂. `sqrt`, `sin`, `cos`, `tan`, `asin`, `acos`, `atan`, `atan2`, `cbrt` and the hyperbolic functions call `java.lang.Math`, which the JIT may replace with intrinsics within 1 ulp of the exact result (Java's spec), so the last bit can differ between platforms and JVMs. `sqrt` is correctly rounded on every JVM.

A `FLOAT` argument is widened to `DOUBLE` and the result is a `DOUBLE` (spark-fp32).

The reference: The reference computes these with Lean's `Float` (the platform's libm, in double) and fixes `rounding: TIE_TO_EVEN`; the last bits are each engine's (#54). sverify's ε (#85) per function and platform comes from these facts.

Options: `rounding`, `platform`.

Rows of the choice tables: `fp.elem` `rounding` (fp64); `fp.pow` `rounding` (fp64); `fp.atan2` `rounding` (fp64); `fp.elem` `rounding` (fp32; evidence probe); `fp.pow` `rounding` (fp32; evidence probe); `fp.atan2` `rounding` (fp32; evidence probe); `fp.log` `rounding` (fp64); `fp.log` `rounding` (fp32; evidence probe).

Constructs: `exp`, `ln`, `log10`, `log2`, `log`, `power`, `sqrt`, `sin`, `cos`, `tan`, `asin`, `acos`, `atan`, `atan2`, `cbrt`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: issues [\#54](https://github.com/AlexanderNenninger/substrait-lean/issues/54), [\#85](https://github.com/AlexanderNenninger/substrait-lean/issues/85).

Provenance:

- 2026-11-05, source-reading, by Spark characterization session (#738): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/mathExpressions.scala#L66-L87> `UnaryMathExpression`: codegen calls `java.lang.Math.<name>`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/mathExpressions.scala#L571-L573> `Exp`: `StrictMath.exp`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/mathExpressions.scala#L779-L846> `Log`, `Log2` (`StrictMath.log(x) / StrictMath.log(2)`), `Log10`, `Log1p`: `StrictMath`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/mathExpressions.scala#L1428-L1431> `Pow`: `StrictMath.pow`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/mathExpressions.scala#L1000> `Sqrt`: `math.sqrt`
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `double-math-domain` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-power` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `float-edges` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/numeric.sql.out#L4959-L4964> `exp(1.0)` is 2.7182818284590455, fdlibm's `StrictMath.exp(1)`, one ulp above the correctly rounded e (2.718281828459045)
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/float8.sql.out#L528-L537> `exp(ln(1004.3))` is 1004.3000000000004, `exp(ln(1.2345678901234E200))` 1.234567890123379E200
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/numeric.sql.out#L5135-L5140> `log(0.99923, 4.58934e34)` is -103611.55579543479, a `double`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/float8.sql.out#L464-L469> `sqrt(double('64'))` is 8.0
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/float8.sql.out#L472-L477> `power(double('144'), double('0.5'))` is 12.0
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 12000 of 12000 results as the fact says; Spark's value differs from Rel.eval's (sverify's lift, reference profile) on 92 of 1500 rows compared.

elem_rounding\[0\]: 300 rows, `exp(x)`, `sqrt(x)`, `sin(x)`, `cos(x)`, `tan(x)`, `atan(x)`, `cbrt(x)`, 8400 of 8400 results as the fact says; Spark differs from Rel.eval on 92 of 1500; elem_rounding\[1\]: 300 rows, `ln(x)`, `log10(x)`, `log2(x)`, 3600 of 3600 results as the fact says.

Spark 4.3.0, Java 21.0.12.1, Linux amd64, local\[2\], session time zone UTC. - in [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/fuzz.json) elem_rounding\[0\], elem_rounding\[1\]


## spark-float-keys: Double keys at joins, grouping, `DISTINCT` and partitions: one zero and one NaN


Engine: spark 4.3.0; area: doubles; status: no-finding; evidence: probe.


Verdict: `-0.0` and `0.0` are one key, and every NaN is one key, at every relational boundary probed; a group key comes out as `0.0` or the quiet NaN

Each pair of the keys `0.0` (0x0000000000000000), `-0.0` (0x8000000000000000), a quiet NaN (0x7FF8000000000000), a negative quiet NaN (0xFFF8000000000000), a quiet NaN with a payload (0x7FF8000000000001) and a signalling NaN (0x7FF0000000000001) was put at an inner, left, `LEFT SEMI` and `LEFT ANTI` join on `k = k`, a `GROUP BY`, a `DISTINCT` and a window `PARTITION BY`. At every boundary the two zeros are one key, and every NaN is one key with every other NaN. No key is unequal to itself.

A `GROUP BY`'s key comes out as `0.0` for a group of zeros and as the quiet NaN (0x7FF8000000000000) for a group of NaNs, whichever member came first (spark-zero-order, spark-nan-equality: `NormalizeFloatingNumbers`).

The payload and signalling cases are weaker evidence: the keys were built in the JVM by `Double.longBitsToDouble`, and a signalling NaN read back through `doubleToRawLongBits` was already the quiet NaN, so the boundaries may have seen canonical NaNs only. The sign of NaN and the two zeros are settled.

This settles the left, semi and anti joins and the window partitions on zeros and NaN, which spark-zero-order and spark-zero-sign left open (ruling 289, I1).

The reference: D31: keys compare by canonical codes, one zero and one NaN (`Row.canon`); a group's key is a member of its class or the class's canonical value (`IsReps`).

Options: `zero_sign`, `nan_equality`, `nan_zero_grouping`.

Constructs: `JOIN`, `LEFT JOIN`, `LEFT SEMI JOIN`, `LEFT ANTI JOIN`, `GROUP BY`, `DISTINCT`, `PARTITION BY`.

Settings: `{"master": "local[1]"}`.

Provenance:

- 2026-11-29, probe, by sverify_dev.probe_float_keys (session parity-2539): PySpark 4.3.0, local\[1\] session on homelab (Linux x86_64); keys built from their bits in the JVM.
  - in [`python/tools/sverify_dev/probe_float_keys.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/probe_float_keys.py) python -m sverify_dev.probe_float_keys \[-spark\]


## spark-float-power-atan2: `power` and `atan2` of FLOAT arguments run as DOUBLE


Engine: spark 4.3.0; area: doubles; status: no-finding; evidence: probe.


Verdict: FLOAT arguments are promoted to DOUBLE and the result is a `DOUBLE`: `pow_one_inf` and `zero_sign` are the fp64 behaviour

`power` and `atan2` take doubles, so a `FLOAT` argument is promoted and the result is `DOUBLE` (`typeof(power(a, b))` is `double`). `power(1.0F, NaN)`, `power(1.0F, inf)` and `power(-1.0F, inf)` are NaN, not C's 1 (`pow_one_inf` is NAN, spark-math-domain). `atan2(-0.0F, -1.0F)` is `π`, `atan2(0.0F, -1.0F)` is `π`, and `atan2(-0.0F, 1.0F)` is `+0.0` where IEEE gives `-0.0` (`zero_sign`, spark-zero-sign); `power(-0.0F, -1.0F)` is `-inf`.

The reference: `pow_one_inf`: the reference's ONE, Spark's NaN; `zero_sign`: IEEE's, Spark's `atan2` adds `0.0` to its arguments. Both as for fp64 (Profile.spark); nothing contradicts the profile.

Options: `pow_one_inf`, `zero_sign`, `round_zero_sign`.

Rows of the choice tables: `fp.pow` `pow_one_inf` (fp32; evidence probe); `fp.atan2` `zero_sign` (fp32; evidence probe); `fp.atan2` `round_zero_sign` (fp32; evidence probe); `fp.pow` `zero_sign` (fp32; evidence probe).

Constructs: `power`, `atan2`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: issues [\#746](https://github.com/AlexanderNenninger/substrait-lean/issues/746).

Provenance:

- 2026-11-15, probe, by session \#746 (Spark facts), sverify_dev.probe_spark on homelab, Spark 4.3.0 local session: `-NaN` in the probe's text is NaN with a sign bit (the printer); the quotes above write NaN.
  - `SELECT a, b, power(a, b), typeof(power(a, b)), atan2(a, b), typeof(atan2(a, b)) FROM VALUES (CAST(1.0 AS FLOAT), CAST('NaN' AS FLOAT)), (CAST(1.0 AS FLOAT), CAST('Infinity' AS FLOAT)), (CAST(-1.0 AS FLOAT), CAST('Infinity' AS FLOAT)), (CAST('NaN' AS FLOAT), CAST(0.0 AS FLOAT)), (CAST(0.0 AS FLOAT), CAST(0.0 AS FLOAT)), (-CAST(0 AS FLOAT), -CAST(1 AS FLOAT)), (-CAST(0 AS FLOAT), CAST(1 AS FLOAT)), (CAST(0 AS FLOAT), -CAST(1 AS FLOAT)) AS s(a, b)` gives `(1.0, NaN, NaN, double, NaN, double); (1.0, inf, NaN, double, 0.0, double); (-1.0, inf, NaN, double, -0.0, double); (NaN, 0.0, 1.0, double, NaN, double); (0.0, 0.0, 1.0, double, 0.0, double); (-0.0, -1.0, -inf, double, 3.141592653589793, double); (-0.0, 1.0, -0.0, double, 0.0, double); (0.0, -1.0, inf, double, 3.141592653589793, double), ANSI on and off`
  - in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json) construct float-power-atan2


## spark-float-round-floor: `round` of a float keeps its type and gives +0.0; `floor` and `ceil` of a FLOAT return a `BIGINT`


Engine: spark 4.3.0; area: doubles; status: shimmed; evidence: probe.


Verdict: `round` and `bround`: no conversion, `-0.4` and `-0.0` give `+0.0`; `floor` and `ceil`: a `BIGINT`, NaN is 0, `±inf` and values past 64 bits saturate (ANSI off) or raise ARITHMETIC_OVERFLOW (ANSI on), as for DOUBLE

`round(a)` and `bround(a)` of a `FLOAT` stay `FLOAT` and of a `DOUBLE` stay `DOUBLE` (no [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int)): `round(-0.4)` and `round(-0.0)` are `+0.0` (`round_zero_sign` is POSITIVE), as spark-round has them for doubles.

`floor(a)` and `ceil(a)` of a `FLOAT` return a `BIGINT`, as for a `DOUBLE` (spark-floor-ceil-bigint): `ceil(-0.4F)` is `0` and `CAST(ceil(-0.4F) AS DOUBLE)` is `+0.0`, `floor(-0.0F)` is `0`. NaN gives `0`; with `spark.sql.ansi.enabled` off `+inf` and `3e38F` give `9223372036854775807`; with it on, a query holding them raises ARITHMETIC_OVERFLOW.

The reference: `round`, `floor` and `ceil` are floats to floats; the sign of a zero result is `round_zero_sign`, left open by the reference (`eval` gives `+0.0`), and [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) is Spark's conversion that the writer casts back (`Profile.spark`: `round_zero_sign` POSITIVE, [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int)). The FLOAT results agree with `Profile.spark`; nothing contradicts it.

Options: `round_zero_sign`, [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int).

Rows of the choice tables: `fp.round` `round_zero_sign` (fp32; evidence probe); `fp.round` `round_zero_sign` (fp64; evidence probe); `fp.round` [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) (fp32; evidence probe); `fp.round` [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) (fp64; evidence probe); `fp.floor` `round_zero_sign` (fp32; evidence probe); `fp.floor` [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) (fp32; evidence probe).

Constructs: `round`, `bround`, `floor`, `ceil`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: issues [\#271](https://github.com/AlexanderNenninger/substrait-lean/issues/271), [\#746](https://github.com/AlexanderNenninger/substrait-lean/issues/746).

Provenance:

- 2026-11-15, probe, by session \#746 (Spark facts), sverify_dev.probe_spark on homelab, Spark 4.3.0 local session: The FLOAT probes: `sverify_dev.probe_spark`.
  - `SELECT a, round(a), bround(a), floor(a), ceil(a), typeof(round(a)), typeof(floor(a)), typeof(ceil(a)), CAST(ceil(a) AS DOUBLE) FROM VALUES (CAST(-0.4 AS FLOAT)), (-CAST(0 AS FLOAT)), (CAST(0.5 AS FLOAT)), (CAST(-2.5 AS FLOAT)) AS s(a)` gives `(-0.4000000059604645, 0.0, 0.0, -1, 0, float, bigint, bigint, 0.0); (-0.0, 0.0, 0.0, 0, 0, float, bigint, bigint, 0.0); (0.5, 1.0, 0.0, 0, 1, float, bigint, bigint, 1.0); (-2.5, -3.0, -2.0, -3, -2, float, bigint, bigint, -2.0), ANSI on and off`
  - `SELECT floor(CAST(NaN AS FLOAT)), ceil(CAST(NaN AS FLOAT)), floor(CAST(Infinity AS FLOAT)), ceil(CAST(3e38 AS FLOAT))` gives `ANSI off: (0, 0, 9223372036854775807, 9223372036854775807); ANSI on: error ARITHMETIC_OVERFLOW`
  - in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json) constructs float-round-floor, float-floor-nonfinite; the double rows are double-round and double-floor-ceil


## spark-floor-ceil-bigint: `floor` and `ceil` of a double return a `BIGINT`


Engine: spark 4.3.0; area: doubles; status: shimmed; evidence: probe.


Verdict: a `BIGINT`, not a double: no `-0.0`, no NaN or ±inf; the writer casts back to a double

`floor(x)` and `ceil(x)` of a `DOUBLE` return a `BIGINT` (`typeof(ceil(CAST(-0.4 AS DOUBLE)))` is `bigint`), so a negative value above `-1` has a `ceil` of `0` without a sign, and `CAST(ceil(-0.4) AS DOUBLE)` is `+0.0`. The other engines return a double: DuckDB and Polars give IEEE's `-0.0` there (duckdb-R15-round, polars-round). NaN, ±inf and values past 64 bits are spark-round's (SP-5).

The reference: `floor` and `ceil` are doubles to doubles (`UnFn.ffloor`, `UnFn.fceil`); the sign of a zero result is `round_zero_sign`, which the reference leaves open (`eval` gives `+0.0`). Spark's writer casts the `BIGINT` back to a double for doubles below `2⁵²` and keeps the others (`sverify.sql.spark`, `whole`), which gives the reference's `+0.0`.

Options: `round_zero_sign`, [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int).

Rows of the choice tables: `fp.floor` `round_zero_sign` (fp64); `fp.floor` [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) (fp64).

Constructs: `floor`, `ceil`.

Settings: `{"spark.sql.ansi.enabled": [true]}`.

See: issues [\#271](https://github.com/AlexanderNenninger/substrait-lean/issues/271).

Provenance:

- 2026-11-09, probe, by canon PR session (claude/canon-congruence), Spark 4.3.0 local session (sverify.spark_engine.session), Python 3.12 in python/.venv: spark.sql.ansi.enabled true. Recorded apart from spark-round, which also says that `floor` and `ceil` return `BIGINT`, so that the type and the zero's sign stay two findings (theory advisor, 2026-11-09).
  - `SELECT typeof(round(CAST(-0.4 AS DOUBLE))), typeof(ceil(CAST(-0.4 AS DOUBLE)))` gives `double, bigint`
  - `SELECT ceil(x), CAST(ceil(x) AS DOUBLE) FROM VALUES (CAST(-0.4 AS DOUBLE)), (CAST(-0.04 AS DOUBLE)), (CAST(-0.6 AS DOUBLE)) AS t(x)` gives `(0, 0.0), (0, 0.0), (0, 0.0); every 0.0 has a positive sign bit`


## spark-fp32: `FLOAT` `+`, `-`, `*` in single precision; `/` and ANSI `FLOAT + INT` are `DOUBLE`


Engine: spark 4.3.0; area: doubles; status: open; evidence: fuzz.


Verdict: `FLOAT + - * FLOAT` is `FLOAT`; `FLOAT / FLOAT` `DOUBLE`; `FLOAT + INT`: `DOUBLE` (ANSI) or `FLOAT`; math functions return `DOUBLE`

`FLOAT + FLOAT`, `-` and `*` stay `FLOAT`, rounded to single precision: `0.1f + 0.2f` is 0.30000001192092896, `16777216f + 1f` 16777216. `FLOAT + DOUBLE` is `DOUBLE`. `FLOAT + INT` is `DOUBLE` under ANSI and `FLOAT` without it, and `BIGINT + FLOAT` the same. `/` casts both sides to `DOUBLE` and divides in double precision, so `FLOAT / FLOAT` is a `DOUBLE`.

`sqrt` and the other math functions return `DOUBLE`; `round` keeps `FLOAT`, `floor` gives `BIGINT`. `sum` and `avg` of `FLOAT` return `DOUBLE` (`sum(0.1f, 0.2f)` is 0.30000000447034836); `max` keeps `FLOAT`. A double past the float range casts to ±inf, in both modes (`CAST(1e40D AS FLOAT)`); a `1.5F` literal is a `FLOAT`.

The reference: `fp32` arithmetic is refused in every profile until \#417's stage 3. Spark has native single precision; its aggregates and math functions widen to double.

Options: `fp32`, `implicit_casts`.

Rows of the choice tables: `fp32` (fp32).

Constructs: `FLOAT`, `REAL`, `+`, `*`, `/`, `sqrt`, `sum`, `avg`, `max`, `CAST AS FLOAT`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: issues [\#417](https://github.com/AlexanderNenninger/substrait-lean/issues/417).

Provenance:

- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `float-arith` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `float-edges` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `float-literal` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `float-cast-overflow` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `sum-float` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `implicit-casts-numeric` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/literals.sql.out#L205-L210> `1F`, `1.2F`, `.10f` are `float` literals
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/float4.sql.out#L214-L223> a `float` column stores `1.2345678901234e+20` as 1.2345679E20, single precision
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/float4.sql.out#L301-L309> `f1 + '-10'` on a `float` column is a `double` (the string reads as a double): 1004.3 gives 994.2999877929688
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/literals.sql.out#L221-L243> `-3.4028235E39f` is a parse error, `INVALID_NUMERIC_LITERAL_RANGE`: a float literal past the range does not become -inf
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/typeCoercion/native/division.sql.out#L682-L687> `cast(1 as float) / cast(1 as float)` is a `double`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/float4.sql.out#L173-L178> `float('Infinity') / float('Infinity')` is NaN, a `double`
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 5970 of 5970 results as the fact says.

fp32\[0\]: 300 rows, `a + b`, `a * b`, `a / b`, `a + i`, `sqrt(a)`, 5970 of 5970 results as the fact says (raised: DIVIDE_BY_ZERO 30).

Spark 4.3.0, Java 21.0.12.1, Linux amd64, local\[2\], session time zone UTC. - in [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/fuzz.json) fp32\[0\]


## spark-ieee-arith-linux-x86-64: Double `+ - * /` are binary64, round to nearest even, on Linux x86_64 (D31)


Engine: spark 4.3.0; area: doubles; status: no-finding; evidence: probe.


Verdict: binary64, round to nearest even, no contraction, no flush to zero: native for D31

On Linux x86_64, the JVM's `double` operators (strictfp since Java 17, JEP 306), local\[1\] session: every result of `+ - * /` on doubles is the exact result rounded once to binary64, to nearest with ties to even, bit for bit, on 22432 operations (22432 per path).

The operands: every pair of a table of edge values (zeros, subnormals, the smallest normal, one and its neighbour, `2⁻⁵³`, `2⁵³`, the largest double, the infinities, NaN, and their negatives), pseudo-random operands at every exponent from 0 to 2046 paired with operands at random exponents, both ways round, and ties (`1 + 2⁻⁵³`, `1 + 3 · 2⁻⁵³`, subnormals times `0.5`).

No contraction: `a * b - c`, with `c` the rounded product of 2,000 random pairs whose product is inexact, is `0.0` for every pair; a fused multiply-add would give the residual. No flush to zero: every subnormal result is the subnormal.

Signed zeros and NaN agree with IEEE 754 on two columns; a NaN's sign is not compared (D31 leaves it open; polars-exec-platform records it per platform). Division by zero is left out: it is `on_division_by_zero` (the engine's `fp.div` facts).

No upstream test pins the platform's rounding; the probe is rerun per platform and engine version.

The reference: D31: `add`, `subtract`, `multiply` and `divide` of doubles are the exact result rounded once to binary64, to nearest, ties to even (`FloatCode.fadd` … in `core/Sverify/Core/FloatArith.lean`). The engine is native for D31 on this platform.

Options: `rounding`.

Rows of the choice tables: `fp.arith` `rounding` (fp64); `fp.div` `rounding` (fp64).

Constructs: `+`, `-`, `*`, `/`.

Settings: `{"platform": ["Linux x86_64"], "spark.sql.ansi.enabled": true}`.

Provenance:

- 2026-11-07, probe, by sverify_dev.probe_float_arith -spark -seed 929 (commit eb24c710), Python 3.12.3: Mismatches by class: \[{}\].
  - in [`python/tools/sverify_dev/probe_float_arith.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/probe_float_arith.py)


## spark-ieee-arith-macos-arm64: Double `+ - * /` are binary64, round to nearest even, on macOS arm64 (D31)


Engine: spark 4.3.0; area: doubles; status: no-finding; evidence: probe.


Verdict: binary64, round to nearest even, no contraction, no flush to zero: native for D31

On macOS arm64, the JVM's `double` operators (strictfp since Java 17, JEP 306), local\[1\] session: every result of `+ - * /` on doubles is the exact result rounded once to binary64, to nearest with ties to even, bit for bit, on 22432 operations (22432 per path).

The operands: every pair of a table of edge values (zeros, subnormals, the smallest normal, one and its neighbour, `2⁻⁵³`, `2⁵³`, the largest double, the infinities, NaN, and their negatives), pseudo-random operands at every exponent from 0 to 2046 paired with operands at random exponents, both ways round, and ties (`1 + 2⁻⁵³`, `1 + 3 · 2⁻⁵³`, subnormals times `0.5`).

No contraction: `a * b - c`, with `c` the rounded product of 2,000 random pairs whose product is inexact, is `0.0` for every pair; a fused multiply-add would give the residual. No flush to zero: every subnormal result is the subnormal.

Signed zeros and NaN agree with IEEE 754 on two columns; a NaN's sign is not compared (D31 leaves it open; polars-exec-platform records it per platform). Division by zero is left out: it is `on_division_by_zero` (the engine's `fp.div` facts).

No upstream test pins the platform's rounding; the probe is rerun per platform and engine version.

The reference: D31: `add`, `subtract`, `multiply` and `divide` of doubles are the exact result rounded once to binary64, to nearest, ties to even (`FloatCode.fadd` … in `core/Sverify/Core/FloatArith.lean`). The engine is native for D31 on this platform.

Options: `rounding`.

Rows of the choice tables: `fp.arith` `rounding` (fp64); `fp.div` `rounding` (fp64).

Constructs: `+`, `-`, `*`, `/`.

Settings: `{"platform": ["macOS arm64"], "spark.sql.ansi.enabled": true}`.

Provenance:

- 2026-11-07, probe, by sverify_dev.probe_float_arith -spark -seed 929 (commit eb24c710), Python 3.12.11: Mismatches by class: \[{}\].
  - in [`python/tools/sverify_dev/probe_float_arith.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/probe_float_arith.py)


## spark-limb-split: Comparisons with and products by power-of-two literals split a double exactly


Engine: spark 4.3.0; area: doubles; status: no-finding; evidence: probe.


Verdict: native: the split of `_exact_sum._split` is `frexp`'s on every double tested

The exact limbs of a maintained double aggregate (#1447) split each finite double `x` into a grid position `p` and an integer mantissa `m` with `x = m · 2^(p - 1074)`. Substrait has no `frexp`, and Spark's lowering refuses `POWER` (`Math.pow`, within 1 ulp), so the split scales `|x|` into `[1, 2)` with comparisons and products by power-of-two literals: a value below `2^-50` goes up by `2^537 · 2^537`, one below 1 by `2^52`, into `[1, 2^1024)`; then ten steps compare `a` with `2^(2^b)` (b from 9 to 0) and scale it by `2^-(2^b)` where it is at or above. A subnormal's mantissa is its scaled value, the others' `a · 2^52`, cast to `BIGINT`.

On Spark 4.3.0 the plan's result equals `frexp`'s for every `2^k` (k from -1074 to 1023) and its predecessor `2^k - ulp`, 5e-324, the largest subnormal, the smallest normal, the largest double, 2,000 random values across the exponent range, all with both signs: the comparisons and products are exact and Catalyst folds none of the paired literals into an infinity. Zero, NaN and the infinities give mantissa 0.

The plan's row check (an integer mantissa below `2^53`, at least `2^52` for a normal value) checks the normal form only; the give-back rests on this fact (#1873).

The reference: D25/D30's exact moments (`LinearAgg.no_drift`); `docs/trusted-base.md` lists the split as trusted, with this fact and `test_the_split_is_frexp` as its evidence.

Constructs: `*`, `<`, `>=`, `CAST AS BIGINT`.

Settings: `{"spark.sql.ansi.enabled": true}`.

See: issues [\#1447](https://github.com/AlexanderNenninger/substrait-lean/issues/1447); pull requests [\#1873](https://github.com/AlexanderNenninger/substrait-lean/pull/1873).

Provenance:

- 2026-11-20, probe, by session claude/exact-limb-state (#1873): Run locally: pyspark 4.3.0, Java 21.0.13, macOS arm64, `local[2]`, the session of `sverify_spark.engine.session` (ANSI on). The same test passes on DuckDB and Polars. An earlier run of the split on 48,280 values (20,000 random) gave no mismatch on the three engines.
  - test `python/tests/test_exact_sum.py::test_the_split_is_frexp[spark]`
  - test `python/tests/test_exact_sum.py::test_limbs_are_the_exact_moments`


## spark-literal-sign: A double zero literal keeps its sign, and a CASE returns its branch's bits


Engine: spark 4.3.0; area: doubles; status: no-finding; evidence: probe.


Verdict: no flip: -0.0D and CAST('-0.0' AS DOUBLE) are -0.0 directly and through a CASE branch; a NaN literal is the positive NaN

A double zero literal keeps its sign bit: `-0.0D` and `CAST('-0.0' AS DOUBLE)` are `0x8000000000000000`, and `CAST('NaN' AS DOUBLE)` is `0x7ff8000000000000`, selected directly or as the value of a `CASE` branch.

A `CASE` returns the chosen branch's value unchanged: `CASE WHEN x = 0 THEN 0.0D ELSE x END` is +0.0 for x = 0.0 and x = -0.0, and `... THEN -0.0D ...` is -0.0 for both, so the branch alone sets the zero's sign. x = 1.0 comes back as itself.

sverify's Spark SQL writes a double -0.0 as `-0.0D` and NaN as `CAST('NaN' AS DOUBLE)`. The bare `-0.0` (without `D`) is a decimal and gives 0.0 (spark-zero-sign).

A negated NaN literal is the positive NaN where the optimizer folds it and -NaN where the query runs as a job (spark-negated-nan-literal).

The reference: One zero and one NaN (`zero_sign: ONE_ZERO`, `nan_kind: ONE_NAN`); an engine may return any member of a value's equivalence class (D47 amended, ruling 299). Each result here is the literal's own member.

Options: `zero_sign`, `nan_kind`.

Rows of the choice tables: `nan_kind` (fp64).

Constructs: `CASE`, `CAST AS DOUBLE`, `literal`.

Settings: `{"spark.sql.ansi.enabled": [true]}`.

Provenance:

- 2026-11-29, probe, by Claude session for \#2540 (ruling 301, item 2), sign_probe.py on homelab, job 1129-124121-8a0f8a: Spark 4.3.0 (pyspark 4.3.0), local session from python/tests/spark_session.py (SPARK_CONF: ANSI on, TIMESTAMP_NTZ, UTC), Linux x86_64. Bits are `struct.pack('>d', v).hex()` of the double the Python driver receives from [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect).
  - `SELECT CASE WHEN x = 0 THEN 0.0D ELSE x END FROM t -- x = 0.0, -0.0, 1.0` gives `0000000000000000, 0000000000000000, 3ff0000000000000`
  - `SELECT CASE WHEN x = 0 THEN -0.0D ELSE x END FROM t -- x = 0.0, -0.0, 1.0` gives `8000000000000000, 8000000000000000, 3ff0000000000000`
  - `SELECT -0.0D; SELECT CAST('-0.0' AS DOUBLE); SELECT x FROM t WHERE x = -0.0 row` gives `8000000000000000; 8000000000000000; 8000000000000000`
  - `SELECT CAST('NaN' AS DOUBLE); SELECT CASE WHEN x = 1 THEN CAST('NaN' AS DOUBLE) ELSE x END FROM t WHERE x = 1.0` gives `7ff8000000000000; 7ff8000000000000`


## spark-math-domain: Math domain errors: NaN for `sqrt`, `asin`, `acos`; NULL for logs of x ≤ 0


Engine: spark 4.3.0; area: doubles; status: open; evidence: fuzz.


Verdict: `on_domain_error`: `NAN` (sqrt, asin, acos, pow), `NULL` (logs); `on_log_zero`: NULL (ST-16)

`sqrt(-1)`, `asin(2.5)`, `acos(2.5)`, `power(-8, 1/3)`, `power(±1, ±inf)`, `power(1, NaN)` and `sin(±inf)` are NaN, in both modes: `power` is `StrictMath.pow`, whose rules give NaN where C's `pow` gives 1. `atan2(0, 0)` is 0, and Spark adds 0.0 to both arguments, so `atan2(-0.0, -0.0)` is 0.0 where C's `atan2` gives -π.

The logarithms `ln`, `log10`, `log2` and `log(b, x)` return NULL for any `x ≤ 0` (and `b ≤ 0`), a rule Spark keeps from Hive: `ln(0)`, `ln(-0.0)` and `ln(-1)` are NULL, never -inf, NaN or a raise, ANSI or not. `log(1, 8)` is +inf. Substrait's `on_log_zero` has no `NULL` value (spec gap ST-16).

The reference: `on_domain_error: ERROR` and `on_log_zero: ERROR` (#215); `sin(±inf)` is a domain issue; `atan2(0, 0)` is open (ST-2). Spark needs guards for every domain error; a NULL from a log has to be told apart from a NULL input.

Options: `on_domain_error`, `on_log_zero`, `pow_one_inf`, `zero_sign`.

Rows of the choice tables: `fp.elem` `on_domain_error` (fp64); `fp.pow` `on_domain_error` (fp64); `fp.atan2` `on_domain_error` (fp64); `fp.elem` `on_domain_error` (fp32; evidence probe); `fp.pow` `on_domain_error` (fp32; evidence probe); `fp.atan2` `on_domain_error` (fp32; evidence probe); `fp.log` `on_domain_error` (fp64); `fp.log` `on_domain_error` (fp32; evidence probe); `fp.log` `on_log_zero` (fp64); `fp.log` `on_log_zero` (fp32; evidence probe); `fp.pow` `pow_one_inf` (fp64); `fp.atan2` `zero_sign` (fp64); `fp.pow` `zero_sign` (fp64).

Constructs: `sqrt`, `ln`, `log`, `log10`, `log2`, `asin`, `acos`, `atan2`, `power`, `sin`, `cos`, `tan`, `exp`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: upstream ledger [ST-16](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/facts/spec-gaps.md#ST-16); issues [\#215](https://github.com/AlexanderNenninger/substrait-lean/issues/215).

Provenance:

- 2026-11-05, source-reading, by Spark characterization session (#738): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/mathExpressions.scala#L89-L112> `UnaryLogExpression`: values ≤ `yAsymptote` (0.0) are NULL, as in Hive
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/mathExpressions.scala#L1396-L1405> `Atan2`: `math.atan2(y + 0.0, x + 0.0)`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/mathExpressions.scala#L1628-L1665> `Logarithm(base, x)`: NULL if either is ≤ 0
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `double-math-domain` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-atan2` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-power` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `float-edges` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, source-reading, by Spark evidence session: Read at tag v4.3.0 (commit 98bc0212). `StrictMath.pow`'s specification: a NaN exponent gives NaN, and so does a base of absolute value 1 with an infinite exponent.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/mathExpressions.scala#L1428-L1431> `Pow` is `StrictMath.pow`, interpreted and in codegen
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 10800 of 10800 results as the fact says.

math_domain\[0\]: 300 rows, `sqrt(a)`, `asin(a)`, `acos(a)`, `ln(a)`, `log10(a)`, `log(a, b)`, `power(a, b)`, `atan2(a, b)`, `sin(a)`, 10800 of 10800 results as the fact says.

Spark 4.3.0, Java 21.0.12.1, Linux amd64, local\[2\], session time zone UTC. - in [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/fuzz.json) math_domain\[0\]


## spark-nan-equality: NaN equals NaN in `=`, grouping, `DISTINCT` and joins


Engine: spark 4.3.0; area: doubles; status: no-finding; evidence: probe.


Verdict: `NAN_IS_NAN` everywhere; `-NaN` groups with NaN

Spark documents `NaN = NaN` as true; NaN values group together and match in join keys. NaNs with the sign bit set group, deduplicate and join with NaN too: the optimizer's `NormalizeFloatingNumbers` replaces every NaN (and -0.0) in grouping, join and window keys by the canonical NaN (and 0.0). `count(DISTINCT x)` over NaN, -NaN, 0.0, -0.0 is 2.

Arrays compare their elements the same way: `array(NaN) = array(NaN)` is true.

The reference: `NAN_IS_NAN` (#89, an override of IEEE equality) for `=`, grouping, `DISTINCT` and joins. Spark is native.

Options: `nan_equality`, `nan_zero_grouping`.

Rows of the choice tables: `cmp` `nan_equality` (fp32, fp64).

Constructs: `=`, `<=>`, `GROUP BY`, `DISTINCT`, `JOIN`, `INTERSECT`, `count(DISTINCT)`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: issues [\#89](https://github.com/AlexanderNenninger/substrait-lean/issues/89).

Provenance:

- 2026-11-05, docs, by Spark characterization session (#738): Spark's docs at tag v4.3.0.
  - <https://github.com/apache/spark/blob/v4.3.0/docs/sql-ref-datatypes.md#L319-L329> NaN Semantics: NaN = NaN, grouped together, normal in join keys, last in ascending order
- 2026-11-05, source-reading, by Spark characterization session (#738): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/optimizer/NormalizeFloatingNumbers.scala#L29-L60> NaN and -0.0 are normalised in grouping, join and window keys
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/optimizer/NormalizeFloatingNumbers.scala#L179-L201>
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `double-compare` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-group-nan-zero` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-distinct-nan-zero` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-join-nan-zero` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `set-operations-nan-zero` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `count-distinct-nan` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `array-equality-nan` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/group-by.sql.out#L1018-L1037> `GROUP BY` over two `double('NaN')` rows gives one group, NaN with count 2
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/array.sql.out#L1149-L1154> `array_distinct(array(0.0, -0.0, -0.0, NaN, NaN))` is \[0.0,NaN\]: the NaNs deduplicate (the `-0.0` literals are decimals, already 0.0)
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/typeCoercion/native/mapZipWith.sql.out#L254-L260> `map_zip_with` of `map(float('NaN'), 1)` and `map(float('NaN'), 2)` matches the NaN keys: {NaN:{"v1":1,"v2":2}}


## spark-nan-order: NaN sorts above +inf; `max` and [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest) return NaN


Engine: spark 4.3.0; area: doubles; status: no-finding; evidence: probe.


Verdict: `nan_order: GREATEST` in sorts, `<`, `max`, [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest), quantiles

NaN is larger than every other value, +inf included: `NaN > inf` is true, `1 < NaN` true; ascending sorts put NaN after +inf (NULLs come first by default); `greatest(1, NaN)` is NaN and `least(1, NaN)` 1; `max` over 1, NaN, -1 is NaN and `min` -1. Quantiles order NaN last: `median(1, NaN, 3)` is 3.0, `percentile_cont(1.0)` NaN.

`SQLOrderingUtil.compareDoubles` orders NaN above everything and -0.0 equal to 0.0.

The reference: `GREATEST`: NaN above +inf in sorts, `<`, `MAX`, [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest) (#89). Spark is native.

Options: `nan_order`.

Rows of the choice tables: `cmp` `nan_order` (fp32, fp64); `agg.order` `nan_order` (fp32, fp64); `agg.quant` `nan_order` (fp64).

Constructs: `<`, `>`, `ORDER BY`, [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest), [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least), `max`, `min`, `median`, `percentile_cont`, `percentile_disc`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: issues [\#89](https://github.com/AlexanderNenninger/substrait-lean/issues/89).

Provenance:

- 2026-11-05, docs, by Spark characterization session (#738): Spark's docs at tag v4.3.0.
  - <https://github.com/apache/spark/blob/v4.3.0/docs/sql-ref-datatypes.md#L304-L329> positive infinity sorts lower than NaN; NaN goes last in ascending order
- 2026-11-05, source-reading, by Spark characterization session (#738): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/util/SQLOrderingUtil.scala#L28-L45> `compareDoubles`, `compareFloats`: NaN greatest, the two zeros equal
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `double-compare` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-sort` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-sort-desc` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-min-max` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `quantiles-double` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `window-range-double` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/group-by.sql.out#L1018-L1037> `ORDER BY col1` puts NaN after Infinity: -Infinity, 0.0, Infinity, NaN
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/window_part2.sql.out#L343-L357> a `RANGE` frame `1.1 preceding and 'NaN' following` on a `float` column ends at the last row (100.0) for every row: `x + NaN` sorts above every value
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/join-asof-corners.sql.out#L259-L267> ASOF join of NaN with `t.k >= r.k` over r.k in (1.0, NaN) matches NaN: NaN \>= NaN and NaN \> 1.0 (`spark.sql.join.asofJoin.enabled=true` turns the feature on)


## spark-nan-sign: A NaN's sign survives arithmetic and shows; grouping normalises it


Engine: spark 4.3.0; area: doubles; status: open; evidence: fuzz.


Verdict: `nan_kind`: the sign bit is kept by `-x`; `inf - inf` is -NaN on x86-64

Spark passes a NaN's bits through: `-x` flips the sign bit of NaN, `x * -1.0` keeps the sign of the NaN operand, [abs](../reference/types.Within.md#sverify.types.Within.abs) clears it. A NaN that arithmetic creates (`inf - inf`, `inf * 0`, `sqrt(-1)`) has the sign bit set on the probes' x86-64 JVM, as the x86 default NaN does; on aarch64 the default NaN is positive. `CAST(x AS STRING)` prints `NaN` for both. Grouping, joins and `DISTINCT` replace every NaN by the canonical one (spark-nan-equality).

The reference: One NaN (`nan_kind: ONE_NAN`). A writer canonicalises NaN where a result's bits are observed (a `CAST` to binary, a Parquet sink).

Options: `nan_kind`, `platform`.

Rows of the choice tables: `nan_kind` (fp64); `nan_kind` (fp32; evidence probe).

Constructs: `unary -`, `*`, [abs](../reference/types.Within.md#sverify.types.Within.abs), `CAST AS STRING`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

Provenance:

- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `double-nan-sign` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-nan-creation` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-math-domain` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-join-nan-zero` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 4800 of 4800 results as the fact says.

nan_sign\[0\]: 300 rows, `-a`, `abs(a)`, `a * -1.0D`, `b - b`, 4800 of 4800 results as the fact says.

Spark 4.3.0, Java 21.0.12.1, Linux amd64, local\[2\], session time zone UTC. - in [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/fuzz.json) nan_sign\[0\]


## spark-negated-nan-literal: Constant folding gives a negated NaN literal the positive sign


Engine: spark 4.3.0; area: doubles; status: no-finding; evidence: probe.


Verdict: folded, -(CAST('NaN' AS DOUBLE)) is the positive NaN; run as a job it is -NaN; -x of a NaN column is -NaN either way

`-(CAST('NaN' AS DOUBLE))` and `-CAST('NaN' AS DOUBLE)`, alone or as a `CASE` branch, are the positive NaN (`0x7ff8000000000000`) where Spark's optimizer folds the constant on the driver, and `0xfff8000000000000` where `ConstantFolding` and `ConvertToLocalRelation` are excluded and the query runs as a job. The bits are the same inside the JVM (`Double.doubleToRawLongBits`) and at the Python driver, so the transfer keeps a NaN's sign.

`-x` of a NaN column is -NaN on both paths, as spark-nan-sign records. `CAST('-NaN' AS DOUBLE)` is the positive NaN on both. A NaN literal, `-0.0D` and a `CASE` branch's zero keep their bits on both paths (spark-literal-sign).

sverify's writer never emits a negative NaN, and a NaN's sign lies inside the NaN class (D47 amended), so no plan's result depends on it.

The reference: One zero and one NaN (`zero_sign: ONE_ZERO`, `nan_kind: ONE_NAN`); an engine may return any member of a value's equivalence class (D47 amended, ruling 299).

Options: `nan_kind`.

Rows of the choice tables: `nan_kind` (fp64).

Constructs: `unary -`, `CASE`, `literal`.

Settings: `{"spark.sql.ansi.enabled": [true]}`.

Provenance:

- 2026-11-29, probe, by Claude session for \#2540 (ruling 301, item 2), sign_probe.py on homelab, job 1129-124121-8a0f8a: Spark 4.3.0 (pyspark 4.3.0), local session from python/tests/spark_session.py (SPARK_CONF: ANSI on, TIMESTAMP_NTZ, UTC), Linux x86_64. Bits are `struct.pack('>d', v).hex()` of the double the Python driver receives from [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect).
  - `SELECT -(CAST('NaN' AS DOUBLE))` gives `7ff8000000000000`
  - `SELECT CASE WHEN x = 1 THEN -(CAST('NaN' AS DOUBLE)) ELSE x END FROM t WHERE x = 1.0` gives `7ff8000000000000`
- 2026-11-29, probe, by Claude session for \#2540 (ruling 301, item 2), homelab job 1129-143842-d42fce: Spark 4.3.0 (pyspark 4.3.0), local session from python/tests/spark_session.py (SPARK_CONF: ANSI on), Linux x86_64. Each query once with the optimizer's default rules and once with ConstantFolding and ConvertToLocalRelation excluded.
  - `SELECT java_method('java.lang.Long','toHexString', CAST(java_method('java.lang.Double','doubleToRawLongBits', -(CAST('NaN' AS DOUBLE))) AS BIGINT)), -(CAST('NaN' AS DOUBLE)) FROM t -- folded / spark.sql.optimizer.excludedRules = ConstantFolding, ConvertToLocalRelation` gives `folded: jvm 7ff8000000000000, driver 7ff8000000000000; job: jvm fff8000000000000, driver fff8000000000000`
  - `the same for -CAST('NaN' AS DOUBLE) and CASE WHEN x = 1 THEN -(CAST('NaN' AS DOUBLE)) ELSE x END` gives `folded 7ff8000000000000; job fff8000000000000 (JVM and driver alike)`
  - `the same for -x over a NaN column, and CAST('-NaN' AS DOUBLE)` gives `-x: fff8000000000000 on both paths; CAST('-NaN'): 7ff8000000000000 on both`
  - `the same for CAST('NaN' AS DOUBLE), -0.0D, CASE WHEN x = 0 THEN -0.0D ELSE x END at x = 0.0, CASE WHEN x = 0 THEN 0.0D ELSE x END at x = -0.0` gives `7ff8000000000000, 8000000000000000, 8000000000000000, 0000000000000000 on both paths`


## spark-nested-float-compare: `=` and `<` of arrays and structs: one zero and one NaN in their elements


Engine: spark 4.3.0; area: doubles; status: no-finding; evidence: probe.


Verdict: the zeros, and NaNs of either sign or payload, are equal element by element, and neither is less

Each pair of elements, `0.0` against `-0.0` (both ways), NaN against `-NaN`, NaN against a NaN with a payload, and the controls `0.0` and NaN against themselves, was put in a one-element list, a two-element list `[1.0, x]`, a list of lists `[[x]]`, a struct `{f: x}` and a struct holding a list `{f: [x]}` (arrays and structs), and `a = b`, `a < b` and `b < a` were evaluated. In every shape `a = b` is true and neither `<` holds: element-wise, `=` and `<` hold the zeros equal and every NaN equal (spark-zero-order, spark-nan-equality).

The rows came from Python doubles through `createDataFrame`. Read back by `doubleToRawLongBits`, every element reached Spark with its bits: `-0.0` as `-0.0`, `-NaN` as 0xFFF8000000000000 and the NaN with a payload as 0x7FF8000000000001. So the zero, NaN-sign and payload cases are each compared as given.

This is the fact ruling 305 asked for before narrowing `zero_sign`'s scope at `=` and `<` of lists and structs.

The reference: `BinFn.apply .eq` of lists and structs compares their elements' canonical codes, and `.lt` orders them element by element by `Value.le`, one zero and one NaN (D31): the pairs are equal, and neither is less.

Options: `zero_sign`, `nan_equality`, `nan_order`.

Constructs: `=`, `<`, `ARRAY`, `STRUCT`.

Settings: `{"master": "local[1]"}`.

Provenance:

- 2026-11-29, probe, by sverify_dev.probe_float_keys -compare (session parity-2539): PySpark 4.3.0, local\[1\] session on homelab (Linux x86_64).
  - in [`python/tools/sverify_dev/probe_float_keys.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/probe_float_keys.py) python -m sverify_dev.probe_float_keys -compare \[-spark\]


## spark-round: `round` rounds half up on the double's shortest decimal; `bround` half even


Engine: spark 4.3.0; area: doubles; status: open; evidence: fuzz.


Verdict: `round(x)`: `TIE_AWAY_FROM_ZERO`; `round(x, d)` on the decimal text: `round(2.675, 2)` is 2.68

`round(x, d)` on a double turns it into a `BigDecimal` from its shortest decimal text (Scala's `BigDecimal(d)`, `Double.toString`) and rounds that `HALF_UP`, then converts back. So `round(x)` is half away from zero (`round(2.5)` 3, `round(-2.5)` -3, `round(0.5)` 1), and `round(x, d)` rounds the decimal the double prints as, not its binary value: `round(2.675, 2)` is 2.68, `round(0.285, 2)` 0.29, `round(1.005, 2)` 1.01, where the binary values lie below the halves. Negative digits work (`round(1250, -2)` 1300). Integer `round` and `bround` keep the type, so negative digits can overflow it: `round(127y, -1)` (a `TINYINT`) raises `ARITHMETIC_OVERFLOW` under ANSI and wraps to -126 without it. NaN and ±inf come back unchanged; a rounded negative value that reaches zero is 0.0 (`round(-0.4)`). `d` must be a constant.

`bround` is the same with `HALF_EVEN` (`bround(2.5)` 2, `bround(0.285, 2)` 0.28). `round` of a `FLOAT` stays `FLOAT`.

`floor` and `ceil` of a double return `BIGINT`, not a double: they saturate without ANSI (`floor(1e20)` is 2⁶³ - 1), raise `ARITHMETIC_OVERFLOW` for ±inf and values past 64 bits under ANSI, and give 0 for NaN in both modes (SP-5). `floor(x, d)` returns a decimal.

The zero of `round` and `bround` of a double is `+0.0` wherever the result is a zero, the input `-0.0` included: `round(-0.0)`, `bround(-0.0)` and `round(-0.0, 2)` are `0.0`, as are `round(-0.4)`, `round(-1e-300)` and `bround(-0.5)` (`round_zero_sign` POSITIVE). The reference keeps a zero input and gives `+0.0` for a non-zero value that rounds to zero, so the two differ at the input `-0.0` only, and below `d = -308` not at all. `Profile.spark` keeps the reference's `-0.0` there, a row "within an open class" (ruling 298, `Spark.roundOwn`, `docs/trusted-base.md`): the two zeros are one class of `round_zero_sign`, which the reference leaves open (#2685).

The writer's rendering of the reference's round to `d` digits ([Dialect.float_round_to](../reference/sql.Dialect.md#sverify.sql.Dialect.float_round_to)) is `ROUND(x · 10^d) / 10^d` (`ROUND(x / 10^-d) · 10^-d` for `d < 0`), with `x` where that is not finite, so Spark's own `round(x, d)` of the shortest text is never called.

The reference: `round` with `rounding: TIE_AWAY_FROM_ZERO` (#335), the only value the model accepts, to `d` digits with DuckDB's formula on the binary value (`x · 10ᵈ` rounded, then divided), so `round(2.675, 2)` is 2.67. `floor` and `ceil` return the double. Spark's `round(x)` is native; to `d` digits it differs where the decimal text sits on a half the binary value misses, and `floor`, `ceil` need a cast and guards.

Options: `rounding`.

Rows of the choice tables: `fp.round` `rounding` (fp64); `fp.round` `rounding` (fp32; evidence probe).

Constructs: `round`, `bround`, `floor`, `ceil`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: upstream ledger [SP-5](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/facts/upstream-bugs.md#SP-5); issues [\#335](https://github.com/AlexanderNenninger/substrait-lean/issues/335), [\#2824](https://github.com/AlexanderNenninger/substrait-lean/issues/2824).

Provenance:

- 2026-11-05, source-reading, by Spark characterization session (#738): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/mathExpressions.scala#L1688-L1830> `RoundBase.nullSafeEval`: `DoubleType` → `BigDecimal(d).setScale(_scale, mode).toDouble`; NaN and ±inf unchanged
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/mathExpressions.scala#L1919-L1923> `Round`: `HALF_UP`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/mathExpressions.scala#L1959-L1963> `BRound`: `HALF_EVEN`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/mathExpressions.scala#L599-L660> `Floor`: `LongType` result for doubles
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `double-round` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-round-digits` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-floor-ceil` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-floor-ceil-finite` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-floor-nan` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-floor-inf` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `float-edges` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/float8.sql.out#L367-L377> `round(f1)` on a `double` stays `double`: -34.84 gives -35.0, 1004.3 1004.0
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/float8.sql.out#L380-L401> `ceil(f1)` over a column holding 1.2345678901234E200 raises `ARITHMETIC_OVERFLOW`, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/float8.sql.out#L428-L449> `floor(f1)` over the same column raises `ARITHMETIC_OVERFLOW`, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/math.sql.out#L42-L63> `round(127y, -1)` raises `ARITHMETIC_OVERFLOW`, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/math.sql.out#L42-L47> the same with ANSI off is -126, a `tinyint`: 130 wrapped
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/math.sql.out#L394-L415> `bround(127y, -1)` raises `ARITHMETIC_OVERFLOW`, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/math.sql.out#L266-L271> the same with ANSI off is -126, a `tinyint`
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 11956 of 11956 results as the fact says; Spark's value differs from Rel.eval's (sverify's lift, reference profile) on 41 of 1200 rows compared.

round\[0\]: 300 rows, `round(x, 0)`, `bround(x, 0)`, `round(x, 1)`, `bround(x, 1)`, `round(x, 2)`, `bround(x, 2)`, `round(x, -2)`, `bround(x, -2)`, `floor(x)`, `ceil(x)`, 11956 of 11956 results as the fact says (raised: ARITHMETIC_OVERFLOW 60); Spark differs from Rel.eval on 41 of 1200.

Spark 4.3.0, Java 21.0.12.1, Linux amd64, local\[2\], session time zone UTC. - in [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/fuzz.json) round\[0\] - 2026-11-09, probe, by canon PR session (claude/canon-congruence), Python 3.12 in python/.venv: Spark 4.3.0 local session (sverify.spark_engine.session), spark.sql.ansi.enabled true. Rechecks that a rounded negative value that reaches zero is +0.0, for the round-to-zero sign option; `ceil` is a BIGINT, which has no signed zero. - `SELECT round(x), round(x, 1), ceil(x), bround(x), CAST(ceil(x) AS DOUBLE) FROM VALUES (CAST(-0.4 AS DOUBLE)), (CAST(-0.04 AS DOUBLE)), (CAST(-0.6 AS DOUBLE)) AS t(x)` gives `(0.0, -0.4, 0, 0.0, 0.0), (0.0, 0.0, 0, 0.0, 0.0), (-1.0, -0.6, 0, -1.0, 0.0); every 0.0 has a positive sign bit; ceil is BIGINT` - 2026-11-29, probe, by ruling 292 session (pyspark 4.3.0, local\[1\], spark.sql.ansi.enabled=true, a DOUBLE column): `round(x, d)` and sverify's rendering (`SparkDialect.float_round_to`) give +0.0 at (-0.0, 2), (-0.004, 2), (-4.0, -1), (0.0, 2), (-0.4, 0), (-0.0, -1), (-0.0, -1000) and (-42.0, -1000): a zero result is +0.0 wherever it comes from, the input -0.0 included (#2685). - in [`engines/spark/probes/round_digits_zero_sign.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/round_digits_zero_sign.py) - 2026-11-29, probe, by \#2685 session (pyspark 4.3.0, local\[1\], spark.sql.ansi.enabled=true, a DOUBLE column): The probe's output, native calls and sverify's rendering (`SparkDialect.float_round_to`, [float_round](../reference/sql.Dialect.md#sverify.sql.Dialect.float_round), [float_round_even](../reference/sql.Dialect.md#sverify.sql.Dialect.float_round_even)), the sign read with math.copysign. The reference (`substrait-check --rows`) gives -0.0 for round(-0.0) and round(-0.0, 2), and 0.0 for round(-0.4), round(-0.004, 2) and round(-1e-300, 2). - in [`engines/spark/probes/round_digits_zero_sign.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/round_digits_zero_sign.py) - `round(-0.0, 2)` gives `native 0.0 (+), written 0.0 (+)` - `round(-0.004, 2)` gives `native 0.0 (+), written 0.0 (+)` - `round(-4.0, -1)` gives `native 0.0 (+), written 0.0 (+)` - `round(0.0, 2)` gives `native 0.0 (+), written 0.0 (+)` - `round(-0.4, 0)` gives `native 0.0 (+), written 0.0 (+)` - `round(-0.0, -1)` gives `native 0.0 (+), written 0.0 (+)` - `round(-0.0, -1000)` gives `native 0.0 (+), written 0.0 (+)` - `round(-42.0, -1000)` gives `native 0.0 (+), written 0.0 (+)` - `round(-0.0)` gives `native 0.0 (+), written 0.0 (+)` - `bround(-0.0)` gives `native 0.0 (+), written 0.0 (+)` - `round(0.0)` gives `native 0.0 (+), written 0.0 (+)` - `bround(0.0)` gives `native 0.0 (+), written 0.0 (+)` - `round(-0.4)` gives `native 0.0 (+), written 0.0 (+)` - `bround(-0.4)` gives `native 0.0 (+), written 0.0 (+)` - `round(-0.5)` gives `native -1.0 (-), written -1.0 (-)` - `bround(-0.5)` gives `native 0.0 (+), written 0.0 (+)` - `round(-1e-300)` gives `native 0.0 (+), written 0.0 (+)` - `bround(-1e-300)` gives `native 0.0 (+), written 0.0 (+)` - 2026-12-05, probe, by session quantile-2983 (#2824, ruling 314) - in [`engines/spark/tests/test_spark_renderings.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/tests/test_spark_renderings.py) test_round_to_digits_is_the_formula: doubles whose shortest text rounds the other way, huge, infinite and NaN ones, at -2, 1, 2, 3 and 22 digits equal the reference.


## spark-ulp-libm: Elementary functions: Spark's distance from the exact value, and from libm's


Engine: spark 4.3.0; area: doubles; status: open; evidence: probe.


Verdict: each function within 1 ulp of exact (log2, log(b, x): by formula 2.5); measured at most 1.24 ulp, on macOS arm64 and Linux x86_64

S, Spark's distance from the exact value, in ulps, by source: `ln`, `log10`: 1 (`StrictMath`, fdlibm; Java SE `Math.log`: 'within 1 ulp of the exact result'); `log2` is `ln x / ln 2`: 1 + 1 + 0.5 = 2.5 by formula; `log(b, x)` is `ln x / ln b`: 2.5; `sin`, `cos`, `tan`, `asin`, `acos`, `atan`: 1 (Java SE `Math`: within 1 ulp of the exact result, for every argument). Java 17 and 21, the JVMs Spark 4.3 runs on, give the same sentences. R, the reference's own distance (its `libm`), is in duckdb-ulp-libm: ln 1, log10 2, log2 2, sin, cos, asin, acos, atan 1, tan 3 (2.4 measured on macOS), `log(b, x)` 2.5 by its formula. The plan's bound uses S + R per call (`EngineProfile.elemUlps`, ruling 132). `exp` (`StrictMath.exp`, 1 ulp) has no entry: the plan's bound uses `rule_exp`, which allows one ulp on each side, and Spark's measured 0.78 ulp is inside it.

Measured against the correctly rounded value (mpmath, 300 bits; `sverify_dev.probe_spark_ulp`, DOUBLE inputs, 1 500 draws per function on macOS arm64 under JDK 21, 3 000 on Linux x86_64, glibc 2.39), the largest distance in ulps. macOS: exp 0.78, ln 0.61, log10 0.63, log2 0.89, log(b, x) 1.09, sin 0.98, cos 0.91, tan 0.71, asin 0.67, acos 0.82, atan 0.71; sin, cos, tan of arguments up to 1e300: 0.94, 0.95, 0.72. Linux: exp 0.78, ln 0.61, log10 0.63, log2 1.00, log(b, x) 1.24, sin 0.51, cos 0.50, tan 0.51, asin 0.70, acos 0.82, atan 0.71; huge arguments of sin, cos, tan: 0.50, 0.50, 0.54. Every maximum is below S. `engines/spark/tests/test_spark_math.py` compares Spark with the reference binary (the checker, read through an exact product with 2^500) on macOS arm64 against the stated bound, and CI runs it on Linux.

The plan's bound for `sin`, `cos` and `tan` is stated for \|x\| up to 2^20 only (`Epsilon.trigArgMax`): Java gives them one ulp for every argument, but the reference's glibc errs by up to 14 ulp at huge ones (duckdb-ulp-libm). glibc 2.39 changes to its large-argument reduction (`__branred`) at \|x\| = 105414350 for `sin` and `cos` (`sysdeps/ieee754/dbl-64/s_sin.c`, `k < 0x419921FB`) and at 1e8 for `tan` (`s_tan.c`, 'The case 1e8 \< abs(x) \< 2\*\*1024'): 2^20 sits well inside, and the largest power of two inside both is 2^26.

Polars's `fp.div` precondition is text only today; see ruling 157.

The reference: The reference's value is the platform's libm (`FMath.apply`); the bound is the sum of both distances, tested and not proved (ruling 132, \#271).

Options: `rounding`.

Rows of the choice tables: `fp.elem` `rounding` (fp64); `fp.log` `rounding` (fp64).

Constructs: `exp`, `ln`, `log10`, `log2`, `log`, `sin`, `cos`, `tan`, `asin`, `acos`, `atan`.

Settings: `{"platform": ["macOS arm64", "Linux x86_64"]}`.

See: issues [\#271](https://github.com/AlexanderNenninger/substrait-lean/issues/271).

Provenance:

- 2026-11-19, docs, by Spark math session (#271)
  - <https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/lang/Math.html> sin, cos, tan, asin, acos, atan, log, log10: each result within 1 ulp of the exact result
- 2026-11-19, probe, by sverify_dev.probe_spark_ulp on macOS arm64 and homelab (Spark math session, \#271): Spark 4.3.0 local\[2\], ANSI on; seeds fixed by function name.
- 2026-11-19, source-reading, by Spark math session (#271)
  - <https://github.com/bminor/glibc/blob/glibc-2.39/sysdeps/ieee754/dbl-64/s_sin.c#L232-L242> sin, cos: \|x\| \< 105414350 is reduced by reduce_sincos; beyond it \_\_branred
  - <https://github.com/bminor/glibc/blob/glibc-2.39/sysdeps/ieee754/dbl-64/s_tan.c> tan: the case 1e8 \< abs(x) \< 2\*\*1024 uses \_\_branred
- 2026-11-19, probe, by Spark math session (#271), ruling 157: Polars log10, log2 and log(b, x) and DuckDB log10, log2 and log(b, x), each against the reference binary on Linux (glibc 2.39), Polars also on macOS arm64: every distance is at most 1.58 in units of 2^-53 times the result's magnitude, against plan bounds of 8.2 to 10. DuckDB on macOS is unmeasured.


## spark-unary-zero-sign: `sqrt`, `sin`, `tan`, `asin` and `atan` of `-0.0` are `-0.0`


Engine: spark 4.3.0; area: doubles; status: no-finding; evidence: probe.


Verdict: the unary elementary functions keep the sign of a zero argument, as IEEE and the reference do; only `atan2` reads a zero's sign differently (spark-zero-sign)

`sqrt(-0.0)`, `sin(-0.0)`, `tan(-0.0)`, `asin(-0.0)` and `atan(-0.0)` are `-0.0`, and the same functions of `0.0` are `0.0`; `cos(-0.0)` and `exp(-0.0)` are `1.0`. The reference gives the same zeros. So the unary functions need no shim at `zero_sign`: the one function of the former group `fp.elem` whose zero Spark reads differently is `atan2`, which has its own group, `fp.atan2` (ruling 163).

The reference: The reference's `Float.sqrt`, `sin`, … of `-0.0` keep the sign (the platform's libm); Spark's `StrictMath` and `java.lang.Math` return the argument's zero. Nothing contradicts the profile.

Options: `zero_sign`.

Rows of the choice tables: `fp.elem` `zero_sign` (fp64; evidence probe); `fp.elem` `zero_sign` (fp32; evidence probe).

Constructs: `sqrt`, `sin`, `tan`, `asin`, `atan`.

Settings: `{"spark.sql.ansi.enabled": [true]}`.

See: issues [\#271](https://github.com/AlexanderNenninger/substrait-lean/issues/271).

Provenance:

- 2026-11-19, probe, by Spark math session (#271, ruling 163), Spark 4.3.0 local\[2\] on macOS arm64: Java's functions return the argument for these (`Math.sin(-0.0)` is `-0.0`, JLS and the Math javadoc: if the argument is a zero, the result is a zero with the same sign). Linux is not probed.
  - `SELECT k, sqrt(x), sin(x), tan(x), asin(x), atan(x), cos(x), exp(x) FROM t, where t holds (0, -0.0) and (1, 0.0) as DOUBLE` gives `k = 0: -0.0, -0.0, -0.0, -0.0, -0.0, 1.0, 1.0; k = 1: 0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 1.0 (the sign of each result read with copysign)`
  - `SELECT sqrt(-CAST(0 AS FLOAT)), sin(-CAST(0 AS FLOAT)), tan(-CAST(0 AS FLOAT)), asin(-CAST(0 AS FLOAT)), atan(-CAST(0 AS FLOAT)), typeof(sqrt(-CAST(0 AS FLOAT)))` gives `-0.0 for each of the five, and the type is double: a FLOAT argument is promoted`


## spark-zero-order: The two zeros compare equal; grouping normalises to 0.0; `min`, `max` keep the first


Engine: spark 4.3.0; area: doubles; status: open; evidence: fuzz.


Verdict: `=`: -0.0 = 0.0; group key 0.0; sorts tie; `min`/`max` return the zero seen first

`-0.0 = 0.0` and `-0.0 <=> 0.0` are true, `-0.0 < 0.0` false; a sort keeps the zeros as ties in input order. Grouping, `DISTINCT`, joins and set operations normalise -0.0 to 0.0, so a group key is 0.0 whichever zero came first, and the joined side keeps its own value (`0.0` joins `-0.0`).

`min` and `max` keep the first of two equal zeros in one partition: over (-0.0, 0.0) both are -0.0, over (0.0, -0.0) both 0.0. With several partitions the merge picks by partition order, so the sign depends on the data's order and partitioning (reproduced 2026-11-17: 1 partition gives the first zero of the input, 4 partitions gave +0.0 for all four orders tried, ANSI on and off; sverify's writer prints the class's `+0.0`, `test_min_and_max_of_mixed_zeros_are_the_canonical_zero`). [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest) and [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least) keep the first argument: `greatest(-0.0, 0.0)` and `least(-0.0, 0.0)` are -0.0, `greatest(0.0, -0.0)` and `least(0.0, -0.0)` are 0.0 (probe `double-compare`, `engines/spark/probes/probes.json`), which is the reference's `Value.pick`.

The reference: `ONE_ZERO` (#89): the zero class is one value at every identity boundary. Spark's grouping is native. `min` and `max` pick a member of the class by order and partitioning, which D31 allows (`AggFn.Picks`); the writer prints the canonical `+0.0` there. [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest), [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least) and a sorted column keep the first of equal zeros, as the reference does: no shim.

Options: `zero_sign`, `nan_zero_grouping`.

Rows of the choice tables: `cmp` `zero_sign` (fp64); `cmp` `zero_sign` (fp32; evidence probe); `agg.order` `zero_sign` (fp64); `agg.order` `zero_sign` (fp32; evidence probe).

Constructs: `=`, `<`, `ORDER BY`, `GROUP BY`, `DISTINCT`, `JOIN`, `min`, `max`, [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest), [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least).

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: issues [\#89](https://github.com/AlexanderNenninger/substrait-lean/issues/89).

Provenance:

- 2026-11-05, source-reading, by Spark characterization session (#738): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/util/SQLOrderingUtil.scala#L28-L45>
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/optimizer/NormalizeFloatingNumbers.scala#L179-L201> -0.0 becomes 0.0
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `double-compare` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-sort` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-group-nan-zero` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-group-zero-first` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-distinct-nan-zero` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-join-nan-zero` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-min-max-zero` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 5784 of 5784 results as the fact says.

zero_order\[0\]: 300 rows, `min(x)`, `max(x)`, `count(DISTINCT x)`, 984 of 984 results as the fact says; zero_order\[1\]: 300 rows, `a = b`, `a < b`, `a <=> b`, `greatest(a, b)`, 4800 of 4800 results as the fact says.

Spark 4.3.0, Java 21.0.12.1, Linux amd64, local\[2\], session time zone UTC. - in [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/fuzz.json) zero_order\[0\], zero_order\[1\] - 2026-11-17, manual-repro, by worker 2 (#1512), local Spark 4.3.0, local\[2\]: `SELECT min(x), max(x)` over rows (-0.0, 0.0, -0.0, 0.0) in four orders, with 1 and 4 partitions (`repartition`), spark.sql.ansi.enabled on and off: 1 partition gives the first row's zero for both (-0.0 for two orders, +0.0 for two), 4 partitions gave +0.0 in all eight cases.

`greatest(x, y)` and `least(x, y)` of (-0.0, 0.0) and (0.0, -0.0) through the written plan, with `y` a stored column or a literal: always the first argument. - in [`engines/spark/tests/test_negzero_spark.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/tests/test_negzero_spark.py) test_min_and_max_of_mixed_zeros_are_the_canonical_zero, test_least_and_greatest_of_both_zeros_keep_the_first_argument_on_spark


## spark-zero-sign: Two zeros in double arithmetic; a `-0.0` literal is a decimal


Engine: spark 4.3.0; area: doubles; status: open; evidence: fuzz.


Verdict: IEEE zeros: `-0.0 * 1` is -0.0, `-(0.0)` is -0.0; `-0.0` without `D` is 0.0

Arithmetic keeps IEEE's two zeros: `-0.0 + 0.0` is 0.0, `-0.0 + -0.0` -0.0, `-0.0 * 0.0` -0.0, `-(0.0)` -0.0, `0.0 / -1.0` -0.0; `abs(-0.0)` is 0.0. Casting `-0.0` to `STRING` gives `-0.0`.

A literal `-0.0` without a suffix is `DECIMAL(1,1)`, so `CAST(-0.0 AS DOUBLE)` is 0.0; `-0.0D` and `CAST('-0.0' AS DOUBLE)` are -0.0.

Comparisons, grouping and joins treat the zeros as equal (spark-zero-order).

Round 2 (probes, 2026-11-16, \#1461; ANSI on and off): `-0.0` and `0.0` are one key in a window `PARTITION BY` (count 3 on each row), in `GROUP BY` and `DISTINCT` (key `0.0`), in a join, in `IN` and `IN (subquery)`, and tie in a window `ORDER BY` (`rank` 1). `sqrt`, `sin`, `atan`, `tan` and `asin` of `-0.0` are `-0.0`, `exp` is `1.0`, [abs](../reference/types.Within.md#sverify.types.Within.abs) and `-x` give `0.0`, `-0.0 * 1.0` is `-0.0`. `min` and `max` of `-0.0` values keep `-0.0`; `sum` and `avg` give `+0.0`. `atan2(-0.0, -1.0D)` is `π`, where the reference gives `-π`. `0.0 % -0.0` raises under ANSI and is NULL otherwise.

The reference: Values stay raw (D31, \#1461): arithmetic and the elementary functions give IEEE's signed zeros, and `-0.0` equals `0.0` at the identity boundaries (`zero_sign: ONE_ZERO`). Spark adds `0.0` to `atan2`'s arguments, so `atan2(-0.0, -1.0)` is `π` where the reference gives `-π`: the writer refuses double `atan2`.

Options: `zero_sign`, `round_zero_sign`.

Rows of the choice tables: `fp.arith` `zero_sign` (fp64); `fp.arith` `zero_sign` (fp32; evidence probe); `fp.neg` `zero_sign` (fp64); `fp.neg` `zero_sign` (fp32; evidence probe); `fp.div` `zero_sign` (fp64); `fp.div` `zero_sign` (fp32; evidence probe); `fp.atan2` `round_zero_sign` (fp64; evidence probe).

Constructs: `+`, `-`, `*`, `/`, `unary -`, [abs](../reference/types.Within.md#sverify.types.Within.abs).

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: issues [\#89](https://github.com/AlexanderNenninger/substrait-lean/issues/89).

Provenance:

- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `double-zero-sign` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-zero-literal` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-modulus` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `float-edges` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/literals.sql.out#L782-L787> `select -0, -0.0`: `-0.0` is a `decimal(1,1)` 0.0, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/literals.sql.out#L782-L787> the same, ANSI off
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 7042 of 7042 results as the fact says.

zero_sign\[0\]: 300 rows, `a + b`, `a * b`, `a / b`, `-a`, `abs(a)`, `CAST(a AS STRING)`, 7042 of 7042 results as the fact says (raised: DIVIDE_BY_ZERO 30).

Spark 4.3.0, Java 21.0.12.1, Linux amd64, local\[2\], session time zone UTC. - in [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/fuzz.json) zero_sign\[0\] - 2026-11-30, probe, by rulings 317 and 318 session on homelab: Observed, the same constant-folded and through a column: atan2(-0.0D, 1.0D) +0.0, atan2(0.0D, 1.0D) +0.0, atan2(-1e-300D, 1e300D) -0.0 (IEEE's underflow), atan2(1.0D, -0.0D) 1.5707963267948966; and atan2(-0.0D, -1.0D) 3.141592653589793, constant-folded. Spark adds 0.0 to the arguments, so a zero `y` gives +0.0 and a tiny nonzero `y` keeps IEEE's member. pyspark 4.3.0, ANSI, `local[1]`, Linux x86_64. - in [`engines/spark/probes/atan2_zero.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/atan2_zero.py)


# strings


## spark-case: [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper), [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower): full Unicode mappings (ICU by default, the JVM's under a conf), in the JVM's default locale


Engine: spark 4.3.0; area: strings; status: no-finding; evidence: probe.


Verdict: `char_set: UTF8` with full mappings (`ß` → `SS`, final sigma) under a JVM locale without special casing; ASCII fast path

[upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper) and [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower) map ASCII text byte by byte and anything else with Java's `String.toUpperCase()` and `toLowerCase()`: Unicode's full mappings, context included. `upper('ß')` is `SS`, `upper('ﬁ')` `FI`, `upper('straße')` `STRASSE` (the length grows from 6 to 7), `lower('İ')` `i̇` (two code points), `lower('ΣΑΣ')` `σας` with a final sigma, `upper('ǅ')` `Ǆ`, `lower('Ⅻ')` `ⅻ`.

The no-argument `toUpperCase()` uses the JVM's default locale, so a JVM started in a Turkish or Azeri locale maps `i` to `İ` (a setting outside Spark's own configuration). The probes ran in an English locale.

The reference: [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper), [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower) with `char_set: UTF8`, a black box (Rust's `str::to_uppercase`, Unicode's full mappings); Lean evaluates them on ASCII only. ST-10 records that Substrait leaves simple and full mappings open. Spark's mappings are Unicode's full ones, as Rust's are, under a locale without special casing.

Options: `char_set`, [settings](../reference/types.Route.md#sverify.types.Route.settings), `case_mapping`.

Rows of the choice tables: `str.case` `char_set` (string); `str.case` `case_mapping` (string).

Constructs: [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper), [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower), `ucase`, `lcase`, `initcap`.

Settings: `{"spark.sql.ansi.enabled": [true, false], "spark.sql.icu.caseMappings.enabled": [true, false]}`.

See: upstream ledger [SP-9](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/facts/upstream-bugs.md#SP-9).

Provenance:

- 2026-11-18, probe, by the same probe under `uv run --with pyspark==<version>` (D51 facts, C3), one JVM per version, default settings
  - pyspark 4.0.1 and 4.1.1 map 1552 scalars for [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper) and 1460 for [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower): 28 fewer in each direction than 4.3.0, newer additions (U+16EA0 to U+16EBF, U+A7CE to U+A7D5) that DuckDB does not map either: every one of them is in the raise sets already; pyspark 4.2.0 gives 4.3.0's table exactly. The table of the raise sets therefore holds for pyspark 4.0 to 4.3
- 2026-11-18, source-reading, by D51 facts (C2 of the ruling on the raise sets)
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/internal/SQLConf.scala> `spark.sql.icu.caseMappings.enabled` (since 4.0.0, default true): ICU, not the JVM, implements case mappings under UTF8_BINARY collation
  - <https://github.com/apache/spark/blob/v4.3.0/common/unsafe/src/main/java/org/apache/spark/sql/catalyst/util/CollationSupport.java#L188-L224> `Upper.exec` and `Lower.exec`: `execBinaryICU` when the conf is on, `execBinary` (`UTF8String.toUpperCase`) when off
  - <https://github.com/apache/spark/blob/v4.3.0/common/unsafe/src/main/java/org/apache/spark/sql/catalyst/util/CollationAwareUTF8String.java#L398-L443> the default path: a fully ASCII string byte by byte, any other through ICU's `UCharacter.toUpperCase(String)` / `toLowerCase(String)`, which take the default locale
  - <https://github.com/apache/spark/blob/v4.3.0/common/unsafe/src/main/java/org/apache/spark/unsafe/types/UTF8String.java#L792-L840> the JVM path: `String.toUpperCase()` / `toLowerCase()` without a locale argument, so the JVM's default locale
- 2026-11-18, probe, by sverify_dev.case_tables -spark-setting (D51 facts, pyspark 4.3.0, OpenJDK 21.0.13, ICU 78.3 with Unicode 17)
  - in [`engines/spark/probes/case-tables-settings.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/case-tables-settings.json) every scalar under the ICU path (the default) and the JVM path (`spark.sql.icu.caseMappings.enabled=false`), in the JVM's default locale (de_DE here) and with `user.language` tr, az and lt, as differences from the default table. The JVM path lacks 55 pairs ICU has (`upper('ƛ')`, U+019B to U+A7DC): scalars DuckDB leaves alone too, so they are in the raise sets already. tr and az: `lower('İ')` is `i`, and in a string with a non-ASCII scalar `I` lowers to `ı` and `i` uppercases to `İ` (`lower('Ié')` is `ıé`); lt: [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower) of `Ì`, `Í`, `Ĩ` keeps a dot above
- 2026-11-18, probe, by sverify_dev.case_tables (D51 facts, pyspark 4.3.0 on OpenJDK 21, macOS arm64)
  - in [`engines/spark/probes/case-tables.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/case-tables.json) every Unicode scalar value (without surrogates) through [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper) and [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower) alone: 1580 values for [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper) and 1488 for [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower), the same as Polars; full mappings, and a final sigma; the context strings of `CONTEXT` are in the file's `context`
  - in [`engines/case-differences.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/case-differences.json) the values the three tier-1 engines map differently: 157 for [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper), 56 for [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower) (213 in all, none in both); Polars and Spark agree on every one-character string, so each is DuckDB's simple mapping against their full one, and the final sigma is a context rule apart from them
- 2026-11-05, source-reading, by Spark characterization session (#738): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/common/unsafe/src/main/java/org/apache/spark/unsafe/types/UTF8String.java#L792-L840> `toUpperCase`/`toLowerCase`: the ASCII path, else `toString().toUpperCase()` (`toUpperCaseSlow`)
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `string-case` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/collations-string-functions.sql.out#L2255-L2274> [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower) of the UTF8_BINARY column turns `İo` into `i̇o`: `i` plus U+0307, two code points for one
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/collations-string-functions.sql.out#L2211-L2230> [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper) of the same rows: `İo` → `İO`, ASCII rows upper-cased byte by byte


## spark-case-collated: [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper) and [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower) through `COLLATE UNICODE` give the same mapping in every JVM locale


Engine: spark 4.3.0; area: strings; status: workaround; evidence: probe.


Verdict: `collate(upper(collate(x, 'UNICODE')), 'UTF8_BINARY')` maps as the D51 table under any JVM locale; the result is a plain byte-compared string

The plain [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper) and [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower) follow the JVM's default locale (`spark-case`): under `tr`, `az` or `lt` they map ASCII `I` and `i` in a string with a non-ASCII scalar otherwise, and the writer cannot read the locale of each executor's JVM. Wrapped as `collate(upper(collate(x, 'UNICODE')), 'UTF8_BINARY')` (and [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower)), the call takes the ICU branch with the collation's own locale, so the JVM's does not enter.

L1: driver and executor JVMs (`local-cluster`, one executor JVM per run) under `user.language` tr, az, lt, el, nl, hy and de: the collated form's [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper) and [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower) tables over every Unicode scalar are identical to the default table (no difference), and the context words (`Ié`, `İ`, `Ì`, `Í`, `Ĩ`, `ΑΣ`, `ΑΣΑ`, `ǆ`, `ß`, `ﬁ`) give the same results in every locale. The plain functions on the same executors differ under tr and az (`lower('Ié')` is `ıé`).

L2: pyspark 4.0.1 (bundled ICU 76.1, Unicode 16.0), 4.1.1 (ICU 77.1, Unicode 16.0), 4.2.0 and 4.3.0 (ICU 78.3, Unicode 17.0), each with `spark.sql.icu.caseMappings.enabled` true and false, on OpenJDK 21.0.13 (entries `pyspark_<version>_icu_<value>` of `case-tables-collated.json`): the two values give the same table on each, so the conf and the JDK do not enter this fact (the conf is read on the `UTF8_BINARY` branch only). 4.2.0 and 4.3.0 give the default table, 1580 scalars for [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper) and 1488 for [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower); 4.0.1 and 4.1.1 lack 28 scalars per direction ([upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper): U+A7CF, U+A7D3, U+A7D5 and U+16EBB to U+16ED3; [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower): U+A7CE, U+A7D2, U+A7D4 and U+16EA0 to U+16EB8), Unicode 17 additions. Every one lies in D51's raise sets (`tests/test_case_tables.py`), so the narrowed guard, the raise sets, holds on all four versions, and a new pyspark shows up as a new entry.

L3: the result is a string under `UTF8_BINARY` (`typeof` says `string collate UTF8_BINARY` on 4.3.0 and `string` on 4.0.1; its schema type is `StringType` on both): equality, `ORDER BY`, `GROUP BY`, `DISTINCT` and join keys go by bytes, and it concatenates and compares with an uncollated string without a collation error. The checks can fail: over `é`, `a`, `É`, `B`, `e` + U+0301 (canonically equal to `é`) and `z`, by bytes the upper-cased values are five distinct values, the decomposed row joins only itself and is not equal to `É`, and `ORDER BY` gives `A`, `B`, `E` + U+0301, `Z`, `É`, `É`; under `UNICODE` they would be four values with `É` before `Z`. Recorded on every pyspark of L2 (`string_checks` of each entry).

L4: an invalid UTF-8 value (`CAST(unhex('C3') AS STRING)`) gives U+FFFD under both the plain and the collated form. A table from sverify's readers holds none: pyarrow refuses invalid UTF-8 for a string array.

The writer writes [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper) and [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower) as the collated form (the function table's Spark SQL), for every string.

The reference: D51: [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper) and [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower) map each scalar as the engines agree and raise on the scalars they map differently; this form, with the raise set as its guard, is what Spark's writer emits. The probes ran on a local driver and a `local-cluster` executor; a cluster (Spark Connect, a managed service) whose build replaces ICU or the collation rules is outside this fact.

Options: `char_set`.

Constructs: `collate(upper(collate(x, 'UNICODE')), 'UTF8_BINARY')`, `collate(lower(collate(x, 'UNICODE')), 'UTF8_BINARY')`.

Settings: `{"spark.sql.icu.caseMappings.enabled": [true, false]}`.

See: upstream ledger [SP-9](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/facts/upstream-bugs.md#SP-9); issues [\#2824](https://github.com/AlexanderNenninger/substrait-lean/issues/2824).

Provenance:

- 2026-11-18, source-reading, by D51 facts (Fable's ruling 66)
  - <https://github.com/apache/spark/blob/v4.3.0/common/unsafe/src/main/java/org/apache/spark/sql/catalyst/util/CollationSupport.java#L188-L224> `Upper.exec`: the `UTF8_BINARY` branch reads `useICU` and passes no locale; any other collation goes to `execICU`, which uses the collation's locale
- 2026-11-18, probe, by sverify_dev.case_tables -collated, -executor-locale, collated_string_checks (D51 facts L1 to L4)
  - in [`engines/spark/probes/case-tables-collated.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/case-tables-collated.json) the collated tables as differences from the default table, per driver locale and per executor locale, and the context words (the string checks of the first probe, on pyspark 4.0.1 and 4.3.0, are superseded by those of the entries below)
- 2026-11-18, probe, by sverify_dev.case_tables -pyspark-entry (D51, ruling 68)
  - in [`engines/spark/probes/case-tables-collated.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/case-tables-collated.json) entries pyspark\_*icu*\<true\|false\> for pyspark 4.0.1, 4.1.1, 4.2.0 and 4.3.0: the pyspark, JDK, bundled ICU and Unicode version, the collated tables as differences from the default table, the context words, and the string checks with `e` + U+0301 and `z`
- 2026-12-05, probe, by session quantile-2983 (#2824, ruling 314)
  - in [`engines/spark/tests/test_spark_renderings.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/tests/test_spark_renderings.py) test_upper_and_lower_are_the_references: ASCII with I and i and letters outside ASCII equal the reference.


## spark-digests: `md5`, `sha1`, `sha2`, `crc32`: lowercase hex of the UTF-8 bytes


Engine: spark 4.3.0; area: strings; status: no-finding; evidence: probe.


Verdict: `md5(s)`, `sha2(s, 256)`: hex strings of the UTF-8 bytes; `sha2` with a bad length is NULL

`md5`, `sha1` and `sha2(s, n)` hash the string's UTF-8 bytes (a string argument is cast to `BINARY`) and return lowercase hex `STRING`s: `md5('abc')` is `900150983cd24fb0d6963f7d28e17f72`, `sha2('abc', 256)` `ba7816bf…15ad`, `md5('é')` the digest of the two bytes `c3 a9`. `sha2` takes 224, 256, 384, 512 or 0 (256); any other length gives NULL in both modes. `crc32` returns a `BIGINT`.

The reference: `md5` and `sha256` (sverify's black boxes) are the lowercase hex digest of the UTF-8 bytes. Spark is native with `md5(s)` and `sha2(s, 256)`.

Options: [digests](../reference/io.Stored.md#sverify.io.Stored.digests).

Constructs: `md5`, `sha1`, `sha`, `sha2`, `crc32`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

Provenance:

- 2026-11-05, source-reading, by Spark characterization session (#738): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/hash.scala#L67-L160> `Md5`, `Sha2`: `DigestUtils` on the bytes, hex output; `Sha2` returns NULL for other bit lengths
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `string-digests` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)


## spark-match-functions: `LIKE`, `contains`, `startswith`, `instr`, `RLIKE`, [replace](../reference/sql.Dialect.md#sverify.sql.Dialect.replace) are case-sensitive


Engine: spark 4.3.0; area: strings; status: no-finding; evidence: probe.


Verdict: `case_sensitivity: CASE_SENSITIVE`; `ILIKE` and `(?i)` for the other, `(?i)` ASCII only

`'ABC' LIKE 'a%'`, `contains('ABC', 'b')`, `startswith('ABC', 'a')`, `endswith('ABC', 'c')`, `'ABC' RLIKE 'b'` are false and `instr('ABC', 'b')` is 0: every match function compares code points exactly, and so does `=` under the default `UTF8_BINARY` collation. `ILIKE` folds case. In a regex, `(?i)` folds ASCII only (`'É' RLIKE '(?i)é'` is false) unless `(?iu)` is given.

`LIKE` escapes with `\` by default or `ESCAPE`; `_` matches one code point (`'é' LIKE '_'`). `startswith(s, '')` is true.

Spark refuses a `LIKE` pattern that ends in a lone escape character. The writer's rendering (`SparkDialect.like_pattern`) appends a backslash to a computed pattern with an odd number of trailing backslashes, which reads as a literal backslash, as the reference reads a lone trailing one.

The reference: `starts_with`, `ends_with`, `strpos`, [like](../reference/sql.Dialect.md#sverify.sql.Dialect.like), [replace](../reference/sql.Dialect.md#sverify.sql.Dialect.replace) with `case_sensitivity: CASE_SENSITIVE`. Spark is native.

Options: `case_sensitivity`.

Rows of the choice tables: `str.match` `case_sensitivity` (string).

Constructs: `LIKE`, `ILIKE`, `contains`, `startswith`, `endswith`, `instr`, `locate`, `RLIKE`, [replace](../reference/sql.Dialect.md#sverify.sql.Dialect.replace), `=`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: issues [\#2824](https://github.com/AlexanderNenninger/substrait-lean/issues/2824).

Provenance:

- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `string-case-sensitivity` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `string-like-escape` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `string-regex` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `string-misc` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/string-functions.sql.out#L1408-L1413> `contains('Spark SQL', 'SPARK')` is false: case-sensitive
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/regexp-functions.sql.out#L574-L579> `regexp_count('the fox', 'FOX')` is 0: regex matching is case-sensitive
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/regexp-functions.sql.out#L582-L587> `regexp_count('the fox', '(?i)FOX')` is 1: `(?i)` folds case
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/ilike.sql.out#L42-L47> `'A' ilike 'a'` is true: ILIKE folds case
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/ilike.sql.out#L66-L71> `'a_%b' ilike 'a\\__b'` is true: `\` escapes `_` by default
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/ilike.sql.out#L147-L152> `'A€a' ilike '_€_'` is true: `_` matches one code point, `€` being three UTF-8 bytes
- 2026-12-05, probe, by session quantile-2983 (#2824, ruling 314)
  - in [`engines/spark/tests/test_spark_renderings.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/tests/test_spark_renderings.py) test_like_of_a_pattern_ending_in_a_backslash: patterns ending in one, two and three backslashes, from a column, equal the reference.


## spark-regex: Regexes are `java.util.regex`: ASCII classes, `$1` references, `''` without a match


Engine: spark 4.3.0; area: strings; status: open; evidence: fuzz.


Verdict: Java's syntax; `\\d`, `\\w` ASCII; no match extracts `''`; bad patterns raise

Patterns are `java.util.regex.Pattern`s: backreferences and lookaround work; `\d` and `\w` are ASCII (`'٣' RLIKE '^\d$'` and `'é' RLIKE '^\w$'` are false); `.` does not match `\n`. `regexp_extract` returns `''` when the pattern does not match, or its group did not take part; a group index past the pattern's raises `INVALID_PARAMETER_VALUE.REGEX_GROUP_INDEX`. `regexp_replace` takes `$1` for a group (`\1` is a literal 1). `regexp_count('aaa', 'aa')` counts non-overlapping matches (1).

A pattern that does not compile raises in both modes: `INVALID_PARAMETER_VALUE.PATTERN` on the folded path, and a bare `java.util.regex.PatternSyntaxException` with no error class on the codegen path (SP-4). A NULL pattern gives NULL.

Inside RE2's syntax Java differs in five places, all on the reference's ASCII patterns: `.` also stops at `\r` (and `\u0085`, `\u2028`, `\u2029`); `$` also matches before a final `\n`; `\s` adds `\x0B`; a repeated group that can match `''` takes one more, empty, iteration, so `regexp_extract('aaa', '(a*)*', 1)` is `''` where RE2 gives `'aaa'`; and `regexp_replace` does not skip an empty match right after a match, so `regexp_replace('abc', 'b*', '-')` is `-a--c-` where RE2 gives `-a-c-`. `SparkDialect` writes `.` as `[^\n]`, `$` as `\z` and `\s` as `[\t\n\f\r ]`, refuses the last two shapes, and writes a first-match replace (Spark replaces every match) as one anchored match of prefix, pattern and rest.

The reference: `regexp_extract`, `regexp_replace` with a constant pattern (#50), RE2's syntax, which has no backreferences or lookaround; a pattern that does not match extracts `''`. Lean evaluates the classes on ASCII only (`Text.classesDiffer`). Java's syntax is a superset of RE2's for the constructs sverify writes; the replacement's syntax differs (`$1`).

Options: `regex_dialect`, `case_sensitivity`, `raise_set`, `non_ascii_text`.

Rows of the choice tables: `str.ascii` `non_ascii_text` (string).

Constructs: `RLIKE`, `regexp`, `regexp_like`, `regexp_extract`, `regexp_extract_all`, `regexp_replace`, `regexp_count`, `regexp_instr`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: upstream ledger [SP-4](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/facts/upstream-bugs.md#SP-4); issues [\#50](https://github.com/AlexanderNenninger/substrait-lean/issues/50).

Provenance:

- 2026-11-05, source-reading, by Spark characterization session (#738): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/regexpExpressions.scala#L826-L838> `extract`: `EMPTY_UTF8` without a match or for a group that did not take part
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `string-regex` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `string-regex-invalid` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `string-regex-group-out-of-range` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `string-regex-null-pattern` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `string-case-sensitivity` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/regexp-functions.sql.out#L90-L94> `regexp_extract('a b m', '(\\d+)?', 1)` is `''`: the group did not take part
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/regexp-functions.sql.out#L130-L145> `regexp_extract(..., '(\\d+)([a-z]+)', 3)` raises `INVALID_PARAMETER_VALUE.REGEX_GROUP_INDEX` (2 groups)
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/regexp-functions.sql.out#L182-L196> `regexp_extract('1a 2b 14m', '(?l)')` raises `INVALID_PARAMETER_VALUE.PATTERN`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/regexp-functions.sql.out#L379-L393> `regexp_extract_all('abc', col0, 1)` with `col0 = '], ['` from a VALUES row raises `INVALID_PARAMETER_VALUE.PATTERN` too
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/regexp-functions.sql.out#L590-L595> `regexp_count` with two lookaheads `(?=...)` is 2: Java's lookaround works
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/regexp-functions.sql.out#L606-L611> `regexp_count('abc', null)` is NULL
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 3600 of 3600 results as the fact says.

regex\[0\]: 300 rows, `s RLIKE (CASE i WHEN 0 THEN '(\\d+)' WHEN 1 THEN '(\\w)(\\w)' WHEN 2 THEN 'a(b)?c' WHEN 3 THEN '(.)\\1' WHEN 4 THEN '^(\\s*)x' WHEN 5 THEN '(é+)' WHEN 6 THEN '([a-c]+)-(\\d)' WHEN 7 THEN '(?<=a)(b)' END)`, `regexp_extract(s, CASE i WHEN 0 THEN '(\\d+)' WHEN 1 THEN '(\\w)(\\w)' WHEN 2 THEN 'a(b)?c' W`, 3600 of 3600 results as the fact says.

Spark 4.3.0, Java 21.0.12.1, Linux amd64, local\[2\], session time zone UTC. - in [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/fuzz.json) regex\[0\] - 2026-11-28, probe, by \#2540 S1 (session types-casts-caff57), pyspark 4.3.0, Java 21.0.13, macOS arm64; engines/spark/tests/test_spark_regex.py against Rel.eval - `SELECT regexp_extract('aaa', '(a*)*', 1)` gives `'' (RE2 and Rel.eval: 'aaa')` - `SELECT regexp_replace('abc', 'b*', '-')` gives `-a--c- (RE2 and Rel.eval: -a-c-)` - test `engines/spark/tests/test_spark_regex.py::test_spark_is_the_reference`


## spark-repeat-count: `REPEAT` with a count past INT raises under ANSI


Engine: spark 4.3.0; area: strings; status: open; evidence: probe.


Verdict: raises where the reference gives a value

`REPEAT(s, n)` takes an INT count: under ANSI a BIGINT count past 2³¹ − 1 raises `CAST_OVERFLOW`, even for `''`, which the reference repeats into `''`; without ANSI it gives `''`. A count of 0 gives `''`.

The reference: `BinFn.strRepeat`: `s` repeated `n` times, `''` for `n ≤ 0`; an error only past `Text.repeatMax` bytes.

Constructs: `REPEAT`.

Settings: `{"spark.sql.ansi.enabled": ["true", "false"]}`.

Provenance:

- 2026-11-08, probe, by sverify_dev.probe_spark (session lowerings-271, \#271): `sverify_dev.probe_spark`'s `_writer_probes`, run locally with ANSI on and off, on the folded and the codegen path, which agree on each. pyspark 4.3.0, Java 21.0.13, macOS arm64, session time zone UTC (BASE_CONF); probes.json's header records the earlier homelab run.
  - probe `repeat-bigint-count` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)


## spark-repeat-nonpositive: `repeat(s, n)` is `''` for `n ≤ 0`


Engine: spark 4.3.0; area: strings; status: no-finding; evidence: probe.


Verdict: `repeat('ab', -1)` and `repeat('ab', 0)` are `''`

`repeat(s, n)` with `n ≤ 0` gives the empty string.

The reference: `UnFn.strRepeat`: `''` for `n ≤ 0` (`Text.repeatStr`).

Constructs: [repeat](../reference/sql.Dialect.md#sverify.sql.Dialect.repeat).

Settings: `{"spark.sql.ansi.enabled": "true", "spark.sql.session.timeZone": "UTC", "spark.sql.timestampType": "TIMESTAMP_NTZ"}`.

Provenance:

- 2026-11-08, probe, by \#1166 restatement probe (session youthful-margulis), spark 4.3.0, macOS arm64
  - `select repeat('ab', -1)` gives `''`
  - `select repeat('ab', 0)` gives `''`


## spark-string-order: Strings compare and sort by UTF-8 bytes; `false` before `true`


Engine: spark 4.3.0; area: strings; status: no-finding; evidence: probe.


Verdict: code point order (UTF8_BINARY), not Java's UTF-16 order; booleans `false < true`

Under the default collation (`UTF8_BINARY`) Spark compares strings by their UTF-8 bytes, unsigned, which is code point order: `''` \< `U+0000` \< `B` \< `Z` \< `a` \< `ab` \< `b` \< `é` \< `z` \< `U+FFFF` \< `U+10000` \< `U+1F600`. A supplementary character sorts above `U+FFFF`, where Java's `String.compareTo` (UTF-16 units) would put it below. `<`, `BETWEEN`, [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest), [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least) and `ORDER BY` agree, in both ANSI modes.

Booleans order `false` before `true` (`false < true`, `greatest(false, true)` is `true`). NULL placement is spark-null-order's.

The reference: Strings in code point order (Lean's `String` order); booleans `false < true` (#1492). `SparkDialect.orders_text` writes them natively.

Constructs: `<`, `BETWEEN`, [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest), [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least), `ORDER BY`.

Settings: `{"spark.sql.ansi.enabled": ["true", "false"], "spark.sql.session.timeZone": "UTC", "spark.sql.timestampType": "TIMESTAMP_NTZ"}`.

Provenance:

- 2026-11-28, probe, by \#2540 S5 probe (session types-casts-caff57), pyspark 4.3.0, Java 21.0.13, macOS arm64, local\[1\]
  - `SELECT s FROM VALUES (''), ('\u0000'), ('B'), ('Z'), ('a'), ('ab'), ('b'), ('é'), ('z'), ('\uffff'), ('\U00010000'), ('\U0001F600'), (NULL) AS t(s) ORDER BY s ASC NULLS LAST` gives `the values in Python's code point order, then NULL; ansi on and off`
  - `SELECT a.s, b.s FROM VALUES <the 12 values and NULL> AS a(s), VALUES <the same> AS b(s) WHERE a.s < b.s` gives `66 pairs, exactly those with a < b in code point order; ansi on and off`
  - `SELECT greatest('\uffff', '\U00010000', 'é'), least('\uffff', '\U00010000', 'é'), 'é' BETWEEN 'a' AND '\uffff'` gives `U+10000, é, true`
  - `SELECT false < true, true < false, greatest(false, true), least(false, true)` gives `true, false, true, false`


## spark-string-plain: `length`, `reverse`, [trim](../reference/sql.Dialect.md#sverify.sql.Dialect.trim), `ascii`, [repeat](../reference/sql.Dialect.md#sverify.sql.Dialect.repeat), `levenshtein`: code points, spaces only


Engine: spark 4.3.0; area: strings; status: no-finding; evidence: probe.


Verdict: code points throughout; [trim](../reference/sql.Dialect.md#sverify.sql.Dialect.trim) strips U+0020 only; native

`length` and `char_length` count code points (`length('😀a')` is 2, a combining accent counts on its own), [octet_length](../reference/sql.Dialect.md#sverify.sql.Dialect.octet_length) UTF-8 bytes. `reverse` reverses code points, so a combining accent moves to the other side of its letter. [trim](../reference/sql.Dialect.md#sverify.sql.Dialect.trim), `btrim`, `ltrim`, `rtrim` strip the space U+0020 only, never tabs or newlines; `trim(BOTH 'x' FROM s)` strips the given characters. `ascii('é')` is 233, the code point; `ascii('')` 0. `repeat('ab', -1)` is empty. `levenshtein` counts code points (`levenshtein('héllo', 'hello')` is 1).

Strings order and compare by UTF-8 bytes, which is code point order (`UTF8String.binaryCompare`), under the default `UTF8_BINARY` collation.

The reference: `character_length` counts code points; `reverse` reverses them; `btrim(s)` trims spaces only; strings order by code point. Spark is native.

Options: `char_set`, `non_ascii_text`.

Rows of the choice tables: `str.ascii` `non_ascii_text` (string).

Constructs: `length`, `char_length`, [octet_length](../reference/sql.Dialect.md#sverify.sql.Dialect.octet_length), `reverse`, [trim](../reference/sql.Dialect.md#sverify.sql.Dialect.trim), `btrim`, `ltrim`, `rtrim`, `ascii`, [repeat](../reference/sql.Dialect.md#sverify.sql.Dialect.repeat), `levenshtein`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

Provenance:

- 2026-11-05, source-reading, by Spark characterization session (#738): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/common/unsafe/src/main/java/org/apache/spark/unsafe/types/UTF8String.java#L972-L990> [trim()](../reference/sql.Dialect.md#sverify.sql.Dialect.trim): skips 0x20 bytes only
  - <https://github.com/apache/spark/blob/v4.3.0/common/unsafe/src/main/java/org/apache/spark/unsafe/types/UTF8String.java#L1174-L1190> `reverse`: by characters
  - <https://github.com/apache/spark/blob/v4.3.0/common/unsafe/src/main/java/org/apache/spark/unsafe/types/UTF8String.java#L2063-L2090> `compareTo`/`binaryCompare`: byte order
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `string-length` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `string-trim` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `string-misc` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `string-order` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/charvarchar.sql.out#L1219-L1224> `ascii('§')`, `ascii('÷')`, `ascii('×10')` are 167, 247, 215: the code point, not the first UTF-8 byte
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/strings.sql.out#L990-L995> `ascii('')` is 0
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/strings.sql.out#L1022-L1026> `repeat('Pg', -4)` is the empty string
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/string-functions.sql.out#L460-L465> `trim(' xyz ')`, `ltrim`, `rtrim` strip the spaces
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/string-functions.sql.out#L476-L481> `trim(BOTH 'x' FROM 'xxxbarxxx')` is `bar`


## spark-strpos: `instr`, `locate`, `position`: 1-based characters, 0 when absent


Engine: spark 4.3.0; area: strings; status: no-finding; evidence: probe.


Verdict: `string_positions`: 1-based code points; 0 without a match

`instr('héllo', 'l')`, `locate('l', 'héllo')` and `position('l' IN 'héllo')` are 3: code points from 1. Without a match they are 0. `instr(s, '')` is 1. `locate(t, s, start)` starts at [start](../reference/types.SourceRefresh.md#sverify.types.SourceRefresh.start) (1-based) and gives 0 for a start below 1. `instr(s, t, position, occurrence)` takes a 1-based start and the occurrence to find (1 by default), counting overlapping matches (`instr('aaaa', 'aa', 1, 3)` is 3). A negative position counts from the end and searches backwards: `instr('abcabc', 'b', -1)` is 5, `instr('abcabc', 'b', -3)` 2, `instr('abcabc', 'b', -1, 2)` 2. A position of 0, or one beyond either end (`instr('abc', 'b', 10)`, `instr('abc', 'b', -10)`), gives 0. An empty needle gives 1 at any position, negative ones included (`instr('hello', '', 3)` is 1). A NULL position or occurrence gives NULL.

The reference: `strpos(s, t)` is the 1-based character position of the first match, 0 when there is none (#209). Spark is native.

Options: `string_positions`, `negative_start`.

Rows of the choice tables: `str.match` `string_positions` (string).

Constructs: `instr`, `locate`, `position`, `charindex`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: issues [\#209](https://github.com/AlexanderNenninger/substrait-lean/issues/209).

Provenance:

- 2026-11-05, source-reading, by Spark characterization session (#738): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/common/unsafe/src/main/java/org/apache/spark/unsafe/types/UTF8String.java#L1238-L1260> `indexOf(v, start)`: counts characters
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `string-positions` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `string-case-sensitivity` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/string-functions.sql.out#L70-L75> `position('bar' in 'foobarbar')` is 4, 1-based; NULL in, NULL out
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/string-functions.sql.out#L2614-L2619> `instr('你好世界你好', '你好', 1, 2)` is 5: positions in code points
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/string-functions.sql.out#L2694-L2699> `instr('abc', 'd', 1, 1)` is 0 without a match
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/string-functions.sql.out#L2566-L2571> `instr('hello', '', 1)` is 1
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/string-functions.sql.out#L2550-L2555> `instr('abcabc', 'b', 0, 1)` is 0: a start of 0 finds nothing
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/string-functions.sql.out#L2462-L2467> `instr('abcabc', 'b', -1)` is 5: a negative start counts from the end
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/string-functions.sql.out#L2478-L2483> `instr('abcabc', 'b', -3)` is 2: the search runs backwards
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/string-functions.sql.out#L2526-L2531> `instr('abcabc', 'b', -1, 2)` is 2: the second match from the end
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/string-functions.sql.out#L2670-L2675> `instr('aaaa', 'aa', 1, 3)` is 3: overlapping matches count
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/string-functions.sql.out#L2574-L2579> `instr('hello', '', 3)` is 1, not 3
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/string-functions.sql.out#L2582-L2587> `instr('hello', '', -1)` is 1
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/string-functions.sql.out#L2710-L2715> `instr('abc', 'b', 10, 1)` is 0: a start past the end
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/string-functions.sql.out#L2718-L2723> `instr('abc', 'b', -10, 1)` is 0: a start before the beginning
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/string-functions.sql.out#L2734-L2739> `instr('a', 'b', 1, cast(null as int))` is NULL


## spark-substring: [substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring): 1-based characters; a start of 0 is 1; negative counts from the end


Engine: spark 4.3.0; area: strings; status: open; evidence: fuzz.


Verdict: `negative_start: WRAP_FROM_END`, 1-based code points; start 0 reads as 1

`substring(s, pos, len)` counts code points from 1. A negative `pos` counts from the end (`substring('héllo', -3, 2)` is `ll`), and a window that starts before the string is cut at its start (`substring('héllo', -6, 2)` is `h`, `(-10, 3)` empty). A `pos` of 0 reads as 1: `substring('héllo', 0, 2)` is `hé`, two characters. A negative or zero `len` gives the empty string. Neither mode raises.

The writer's rendering of the reference's substring (`Writer.substring`) calls [substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring) with starts of at least 1 only: from a start below 1 it takes the characters from 1 to `a + n - 1`, and without a length the whole string.

The reference: `substring(s, start, length)`, 1-based, `negative_start: WRAP_FROM_END` (#209), the window cut at the string's ends. A start of 0 covers positions 0 and 1 of a length-2 window, so `substring('héllo', 0, 2)` is `h`. Spark agrees but at a start of 0, where it returns one character more; a writer maps a start of 0 (and a negative start that reaches before the string) to the reference's window.

Options: `negative_start`, `string_positions`.

Rows of the choice tables: `str.sub` `negative_start` (string); `str.sub` `string_positions` (string).

Constructs: [substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring), `substr`, `substring_index`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: issues [\#209](https://github.com/AlexanderNenninger/substrait-lean/issues/209), [\#2824](https://github.com/AlexanderNenninger/substrait-lean/issues/2824).

Provenance:

- 2026-11-05, source-reading, by Spark characterization session (#738): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/common/unsafe/src/main/java/org/apache/spark/unsafe/types/UTF8String.java#L664-L683> `substringSQL`: `start = pos > 0 ? pos - 1 : (pos < 0 ? numChars() + pos : 0)`, end clamped to the `int` range
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `string-substring` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `string-substring-no-length` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/string-functions.sql.out#L372-L377> `substr('Spark SQL', -3)` is `SQL`: a negative start counts from the end (ANSI on)
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/string-functions.sql.out#L338-L343> The same with ANSI off: `SQL`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/string-functions.sql.out#L1997-L2012> `to_binary(..., substr('base64whynot', 0, 6))` reports the format `'BASE64'`: start 0 reads as 1 and takes six characters
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/collations-string-functions.sql.out#L2668-L2687> `substr(s, 2, 2)` of `i̇o` (`i`, U+0307, `o`) is U+0307 then `o`: code points, a combining mark counted alone
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 1200 of 1200 results as the fact says.

substring\[0\]: 300 rows, `substring(s, p, l)`, 1200 of 1200 results as the fact says.

Spark 4.3.0, Java 21.0.12.1, Linux amd64, local\[2\], session time zone UTC. - in [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/fuzz.json) substring\[0\] - 2026-12-05, probe, by session quantile-2983 (#2824, ruling 314) - in [`engines/spark/tests/test_spark_renderings.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/tests/test_spark_renderings.py) test_substring_from_a_start_below_one: starts from -2^31 to 2^31 - 1, below and past the string, by lengths 0, 1, 3, 10 and none, equal the reference.


## spark-substring-range: [substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring) positions and lengths are `INT`: wider ones raise (ANSI) or wrap


Engine: spark 4.3.0; area: strings; status: open; evidence: fuzz.


Verdict: `substring_range`: a `BIGINT` past 32 bits raises `CAST_OVERFLOW` (ANSI) or wraps

[substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring)'s position and length are `INT`; a `BIGINT` argument is cast. Under ANSI 4294967297 (2³² + 1) raises `CAST_OVERFLOW`; without ANSI it wraps to 1 (`substring('hello', 4294967297, 2)` is `he`). Any value from 2³¹ to 2³² raises under ANSI where the reference computes.

Within `INT`, the end of the window is clamped to the `int` range: `substring('héllo', 2, 2147483647)` is `éllo`.

The reference: `substring_range`: offsets outside `[-2³², 2³²)` raise (#336). Spark under ANSI raises from 2³¹ on, a stricter range: an extra raise where the reference returns a string.

Options: `substring_range`, `raise_set`.

Rows of the choice tables: `str.sub` `substring_range` (string).

Constructs: [substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring), `substr`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: issues [\#336](https://github.com/AlexanderNenninger/substrait-lean/issues/336).

Provenance:

- 2026-11-05, source-reading, by Spark characterization session (#738): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/common/unsafe/src/main/java/org/apache/spark/unsafe/types/UTF8String.java#L664-L683>
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `string-substring-bigint` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `string-substring-bigint-length` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `string-substring` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/string-functions.sql.out#L364-L369> `substr('Spark SQL', 5)` has the length `2147483647` (an `int`) in its schema and returns `k SQL`: the window's end is clamped (ANSI on)
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/string-functions.sql.out#L330-L335> The same with ANSI off
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 794 of 794 results as the fact says.

substring_range\[0\]: 300 rows, `substring(s, p, l)`, 794 of 794 results as the fact says (raised: CAST_OVERFLOW 30).

Spark 4.3.0, Java 21.0.12.1, Linux amd64, local\[2\], session time zone UTC. - in [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/fuzz.json) substring_range\[0\]


# temporal


## spark-calendar-range: Calendar parts and truncations agree with the reference from 0001 to 9999


Engine: spark 4.3.0; area: temporal; status: shimmed; evidence: probe.


Verdict: native in 0001-01-01 … 9999-12-31 on TIMESTAMP_NTZ under UTC; the written SQL raises outside

At 0001-01-01, the leap days 0004-02-29, 1600-02-29 and 2000-02-29, 1900-02-28 and 1900-03-01 (1900 is not a leap year), both sides of the Gregorian switch (1582-10-04 and 1582-10-15, ten days apart in history and eleven in the proleptic calendar) and 9999-12-31, each at 23:59:59.999999, the engine gives the proleptic Gregorian values `core/Sverify/Core/Time.lean`'s `#guard`s give: 0001-01-01 is a Monday (its own week), the week of 9999-12-31 starts 9999-12-27, its ISO week is 52 and its weekday Friday.

sverify's session pins `spark.sql.timestampType` to `TIMESTAMP_NTZ` and the session time zone to UTC (`sverify_spark/dialect.py`'s `SPARK_CONF`), so no calendar field depends on a zone. Spark holds timestamps past both ends (`TIMESTAMP_NTZ '0000-12-31'`, `'+10000-01-01'`), and `9999-12-31 + INTERVAL 1 MONTH` is `+10000-01-31`.

The reference: D32: the reference's timestamps are 0001-01-01 00:00:00 to 9999-12-31 23:59:59.999999 (`Time.tsMin`, `Time.tsMax`); [date_part](../reference/sql.Dialect.md#sverify.sql.Dialect.date_part), truncation to a week or longer, `date_bin`, `strftime` and adding months raise outside them (`Issue.overflow`), and the writers guard, since the engine computes there.

Constructs: [date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc), `year`, `quarter`, `month`, `weekofyear`, `day`, `dayofweek`, `dayofyear`.

Settings: `{"spark.sql.ansi.enabled": "true", "spark.sql.session.timeZone": "UTC", "spark.sql.timestampType": "TIMESTAMP_NTZ"}`.

Provenance:

- 2026-11-08, probe, by D32 probe (session youthful-margulis), spark 4.3.0, macOS arm64: Columns: date_trunc week, month, quarter, year; year, quarter, month, ISO week, day, dow (Sunday 0), doy.
  - `SELECT cast(cast(date_trunc('WEEK', t) as date) as string), cast(cast(date_trunc('MONTH', t) as date) as string), cast(cast(date_trunc('QUARTER', t) as date) as string), cast(cast(date_trunc('YEAR', t) as date) as string), year(t), quarter(t), month(t), weekofyear(t), day(t), dayofweek(t) - 1, dayofyear(t) FROM (SELECT TIMESTAMP_NTZ '0001-01-01 23:59:59.999999' AS t)` gives `["0001-01-01", "0001-01-01", "0001-01-01", "0001-01-01", 1, 1, 1, 1, 1, 1, 1]`
  - `SELECT cast(cast(date_trunc('WEEK', t) as date) as string), cast(cast(date_trunc('MONTH', t) as date) as string), cast(cast(date_trunc('QUARTER', t) as date) as string), cast(cast(date_trunc('YEAR', t) as date) as string), year(t), quarter(t), month(t), weekofyear(t), day(t), dayofweek(t) - 1, dayofyear(t) FROM (SELECT TIMESTAMP_NTZ '0004-02-29 23:59:59.999999' AS t)` gives `["0004-02-23", "0004-02-01", "0004-01-01", "0004-01-01", 4, 1, 2, 9, 29, 0, 60]`
  - `SELECT cast(cast(date_trunc('WEEK', t) as date) as string), cast(cast(date_trunc('MONTH', t) as date) as string), cast(cast(date_trunc('QUARTER', t) as date) as string), cast(cast(date_trunc('YEAR', t) as date) as string), year(t), quarter(t), month(t), weekofyear(t), day(t), dayofweek(t) - 1, dayofyear(t) FROM (SELECT TIMESTAMP_NTZ '1582-10-04 23:59:59.999999' AS t)` gives `["1582-10-04", "1582-10-01", "1582-10-01", "1582-01-01", 1582, 4, 10, 40, 4, 1, 277]`
  - `SELECT cast(cast(date_trunc('WEEK', t) as date) as string), cast(cast(date_trunc('MONTH', t) as date) as string), cast(cast(date_trunc('QUARTER', t) as date) as string), cast(cast(date_trunc('YEAR', t) as date) as string), year(t), quarter(t), month(t), weekofyear(t), day(t), dayofweek(t) - 1, dayofyear(t) FROM (SELECT TIMESTAMP_NTZ '1582-10-15 23:59:59.999999' AS t)` gives `["1582-10-11", "1582-10-01", "1582-10-01", "1582-01-01", 1582, 4, 10, 41, 15, 5, 288]`
  - `SELECT cast(cast(date_trunc('WEEK', t) as date) as string), cast(cast(date_trunc('MONTH', t) as date) as string), cast(cast(date_trunc('QUARTER', t) as date) as string), cast(cast(date_trunc('YEAR', t) as date) as string), year(t), quarter(t), month(t), weekofyear(t), day(t), dayofweek(t) - 1, dayofyear(t) FROM (SELECT TIMESTAMP_NTZ '1600-02-29 23:59:59.999999' AS t)` gives `["1600-02-28", "1600-02-01", "1600-01-01", "1600-01-01", 1600, 1, 2, 9, 29, 2, 60]`
  - `SELECT cast(cast(date_trunc('WEEK', t) as date) as string), cast(cast(date_trunc('MONTH', t) as date) as string), cast(cast(date_trunc('QUARTER', t) as date) as string), cast(cast(date_trunc('YEAR', t) as date) as string), year(t), quarter(t), month(t), weekofyear(t), day(t), dayofweek(t) - 1, dayofyear(t) FROM (SELECT TIMESTAMP_NTZ '1900-02-28 23:59:59.999999' AS t)` gives `["1900-02-26", "1900-02-01", "1900-01-01", "1900-01-01", 1900, 1, 2, 9, 28, 3, 59]`
  - `SELECT cast(cast(date_trunc('WEEK', t) as date) as string), cast(cast(date_trunc('MONTH', t) as date) as string), cast(cast(date_trunc('QUARTER', t) as date) as string), cast(cast(date_trunc('YEAR', t) as date) as string), year(t), quarter(t), month(t), weekofyear(t), day(t), dayofweek(t) - 1, dayofyear(t) FROM (SELECT TIMESTAMP_NTZ '1900-03-01 23:59:59.999999' AS t)` gives `["1900-02-26", "1900-03-01", "1900-01-01", "1900-01-01", 1900, 1, 3, 9, 1, 4, 60]`
  - `SELECT cast(cast(date_trunc('WEEK', t) as date) as string), cast(cast(date_trunc('MONTH', t) as date) as string), cast(cast(date_trunc('QUARTER', t) as date) as string), cast(cast(date_trunc('YEAR', t) as date) as string), year(t), quarter(t), month(t), weekofyear(t), day(t), dayofweek(t) - 1, dayofyear(t) FROM (SELECT TIMESTAMP_NTZ '2000-02-29 23:59:59.999999' AS t)` gives `["2000-02-28", "2000-02-01", "2000-01-01", "2000-01-01", 2000, 1, 2, 9, 29, 2, 60]`
  - `SELECT cast(cast(date_trunc('WEEK', t) as date) as string), cast(cast(date_trunc('MONTH', t) as date) as string), cast(cast(date_trunc('QUARTER', t) as date) as string), cast(cast(date_trunc('YEAR', t) as date) as string), year(t), quarter(t), month(t), weekofyear(t), day(t), dayofweek(t) - 1, dayofyear(t) FROM (SELECT TIMESTAMP_NTZ '9999-12-31 23:59:59.999999' AS t)` gives `["9999-12-27", "9999-12-01", "9999-10-01", "9999-01-01", 9999, 4, 12, 52, 31, 5, 365]`
  - test `python/tests/test_time.py::test_d32_probe_points`


## spark-date-range: Dates and timestamps compute past 9999; `date_add` wraps at 2³¹ days (SP-2)


Engine: spark 4.3.0; area: temporal; status: open; evidence: fuzz.


Verdict: `date_range`: no raise at 9999-12-31; day counts wrap; timestamps past 294247 raise a bare `ArithmeticException`

`DATE` is a 32-bit day count and `TIMESTAMP`/`TIMESTAMP_NTZ` a 64-bit microsecond count, so arithmetic goes past 9999-12-31 without a raise in either mode: `DATE'9999-12-31' + 1` is `+10000-01-01`, `TIMESTAMP'9999-12-31 23:59:59' + INTERVAL 1 DAY` `+10000-01-01 23:59:59`, and before year 1 the proleptic Gregorian calendar goes on (`DATE'0001-01-01' - 1` is `0000-12-31`; `make_date(0, 1, 1)` is year 0).

`date_add(d, n)` adds the days as `int`s without a check, so a sum past 2³¹ - 1 days wraps: `date_add(DATE'2024-01-01', 2147483647)` is `-5877587-06-21`, in both modes (SP-2). Timestamps check: `timestampadd(YEAR, 300000, …)` raises `DATETIME_OVERFLOW`, but `TIMESTAMP_NTZ'+294247-01-10 04:00:54.775807' + INTERVAL 1 DAY` raises a bare `java.lang.ArithmeticException: long overflow` with no error class (SP-3).

Adding months clamps to the month's last day (`DATE'2024-01-31' + INTERVAL 1 MONTH` is 2024-02-29). `make_date(2024, 2, 30)` raises under ANSI and is NULL without it.

The reference: `date_range`: date arithmetic raises outside 0001-01-01 … 9999-12-31 (#251); adding months keeps the day or takes the month's last day (`Time.addMonths`). Spark needs a range guard on every result, and its wrap at 2³¹ days returns a wrong date where the reference raises.

Options: `date_range`, `raise_set`.

Rows of the choice tables: `time.arith` `date_range` (date, timestamp); `time.arith` `date_range` (timestamp_tz; evidence probe).

Constructs: `date_add`, `date_sub`, `+ INTERVAL`, [add_months](../reference/sql.Dialect.md#sverify.sql.Dialect.add_months), `timestampadd`, `make_date`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: upstream ledger [SP-2](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/facts/upstream-bugs.md#SP-2), [SP-3](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/facts/upstream-bugs.md#SP-3), [SP-6](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/facts/upstream-bugs.md#SP-6); issues [\#251](https://github.com/AlexanderNenninger/substrait-lean/issues/251).

Provenance:

- 2026-11-05, source-reading, by Spark characterization session (#738): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/datetimeExpressions.scala#L524-L545> `DateAdd`: `start + d` on `Int`s, no overflow check, eval and codegen
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `date-range` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `date-range-far` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `date-literal-far` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `make-date-zero` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `make-date-invalid` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `timestamp-range` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `timestamp-ltz-range` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `timestamp-add-overflow` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `timestamp-overflow` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `date-months` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/datetime-special.sql.out#L2-L7> `date'999999-03-18'` and `date'-0001-1-28'` are valid dates, `+999999-03-18` and `-0001-01-28`, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/datetime-special.sql.out#L2-L7> the same dates with ANSI off
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/datetime-special.sql.out#L18-L23> `timestamp'99999-03-18T12:03:17'` is `+99999-03-18 12:03:17` and `timestamp'-000001'` `-0001-01-01 00:00:00`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/date.sql.out#L675-L680> `make_date(-44, 3, 15)` is `-0044-03-15`: the proleptic calendar goes on before year 1
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/date.sql.out#L683-L695> `make_date(2013, 2, 30)` raises `DATETIME_FIELD_OUT_OF_BOUNDS.WITHOUT_SUGGESTION`, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/date.sql.out#L64-L76> `make_date(2000, 1, 33)` raises `DATETIME_FIELD_OUT_OF_BOUNDS.WITHOUT_SUGGESTION`, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/date.sql.out#L57-L62> `make_date(2000, 1, 33)` is NULL with ANSI off
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/timestamp-ntz-nanos.sql.out#L631-L636> `TIMESTAMP_NTZ '1960-01-31 03:04:05.123456789' + INTERVAL '1' MONTH` is `1960-02-29 …`: the month's last day (file sets `spark.sql.timestampNanosTypes.enabled=true`)
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 3360 of 3360 results as the fact says.

date_range\[0\]: 300 rows, `unix_date(date_add(date_from_unix_date(k), n))`, `unix_date(date_from_unix_date(k) + 1)`, 2400 of 2400 results as the fact says; date_range\[1\]: 300 rows, `unix_micros(CAST(timestamp_micros(us) AS TIMESTAMP_NTZ) + make_dt_interval(n, 0, 0, 0))`, 960 of 960 results as the fact says (raised: java.lang.ArithmeticException 60).

Spark 4.3.0, Java 21.0.12.1, Linux amd64, local\[2\], session time zone UTC. - in [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/fuzz.json) date_range\[0\], date_range\[1\]


## spark-temporal-micros: Dates and timestamps as days and microseconds, as `sverify_spark.dialect` writes them


Engine: spark 4.3.0; area: temporal; status: no-finding; evidence: probe.


Verdict: native

`CAST(ts AS DATE)` of a TIMESTAMP_NTZ floors to its day (1969-12-31 23:59:59.999999 gives 1969-12-31), from 0001-01-01 to 9999-12-31.

`CAST(timestamp_micros(us) AS TIMESTAMP_NTZ)` and `unix_micros(CAST(ts AS TIMESTAMP_LTZ))`, under the session time zone UTC, are inverse: -1 is 1969-12-31 23:59:59.999999, and the range 0001-01-01 to 9999-12-31 23:59:59.999999 round-trips.

`unix_date(a) - unix_date(b)` as BIGINTs is the difference of day numbers: −3652058, 3652058 and −1 for 0001-01-01/9999-12-31, the reverse, and 1969-12-31/1970-01-01.

The reference: `UnFn.toDate` (days, rounding down), `UnFn.asTime` and `Time` microseconds since 1970, `BinFn.dateDiff` (the day numbers' difference).

Constructs: `CAST(TIMESTAMP_NTZ AS DATE)`, `timestamp_micros`, `unix_micros`, `unix_date`.

Settings: `{"spark.sql.ansi.enabled": ["true", "false"]}`.

Provenance:

- 2026-11-08, probe, by sverify_dev.probe_spark (session lowerings-271, \#271): `sverify_dev.probe_spark`'s `_writer_probes`, run locally with ANSI on and off, on the folded and the codegen path, which agree on each. pyspark 4.3.0, Java 21.0.13, macOS arm64, session time zone UTC (BASE_CONF); probes.json's header records the earlier homelab run.
  - probe `timestamp-to-date` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `micros-to-timestamp` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `timestamp-to-micros` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `unix-date-diff` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)


## spark-temporal-renderings: [date_part](../reference/sql.Dialect.md#sverify.sql.Dialect.date_part), [date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc) and [add_months](../reference/sql.Dialect.md#sverify.sql.Dialect.add_months) on a timestamp: the compositions sverify writes give the reference's values


Engine: spark 4.3.0; area: temporal; status: shimmed; evidence: probe.


Verdict: Each hook gives the reference's value on every edge probed; only the range guard reads the session time zone, which sverify pins to UTC

What `SparkDialect` writes, on `TIMESTAMP_NTZ`: [date_part](../reference/sql.Dialect.md#sverify.sql.Dialect.date_part) `dow` as `dayofweek(ts) - 1`, `doy` as `dayofyear`, `week` as `extract(WEEK)`, `second` as `second(ts)`, `millisecond` and `microsecond` as `extract(SECOND)` times 1000 or 10⁶ cast to `BIGINT` (the fraction is never negative, so the cast's truncation floors); [time_part](../reference/sql.Dialect.md#sverify.sql.Dialect.time_part) of a `TIME` from its microseconds ([time_diff](../reference/sql.Dialect.md#sverify.sql.Dialect.time_diff)), by integer division and remainder.

[date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc) stays in `TIMESTAMP_NTZ` and `DATE` (Spark's own [date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc) returns `TIMESTAMP_LTZ`): a day as `CAST(CAST(ts AS DATE) AS TIMESTAMP_NTZ)`, a week from `dayofweek`, a month, quarter or year by `trunc` of the date, and the hour, minute, second and millisecond by subtracting `make_dt_interval` of the parts below.

[add_months](../reference/sql.Dialect.md#sverify.sql.Dialect.add_months) of a timestamp is `ts + make_ym_interval(0, m)`, which clamps to a shorter month's end and keeps the time of day; of a date, [add_months](../reference/sql.Dialect.md#sverify.sql.Dialect.add_months).

The renderings read no session time zone: under `America/Los_Angeles` and `Asia/Kolkata` they give the same values. The guard of the reference's range of timestamps reads the instant through `TIMESTAMP_LTZ`, and so the zone; sverify refuses a session whose zone is not UTC (`check_pinned`, spark-time-zones).

The probe of \#2824 S8 (`temporal_hooks.py`) found the plain builtins agree with the hooks for `second` and `millisecond` without a `FLOOR`, which the writer no longer writes.

The writer's rendering of the time bucket (`date_bin`) takes the timestamp's microseconds and subtracts `((us - origin) % k + k) % k`, a floor for negative offsets too, and raises outside the reference's timestamps. The writer's rendering of `strftime` (`Writer.strftime`) concatenates the format's fields from the date parts, each padded with zeros and the year to four digits, and is NULL for a NULL timestamp (#2837).

The reference: `UnFn.datePart`, `UnFn.dateTrunc` and `UnFn.addMonths` (`Time.addMonths`: the same day of the month, clamped to its end), raising outside 0001-01-01 to 9999-12-31 (D32).

Constructs: `dayofweek`, `dayofyear`, `extract`, `second`, `trunc`, `date_sub`, `make_dt_interval`, `make_ym_interval`, [add_months](../reference/sql.Dialect.md#sverify.sql.Dialect.add_months), `CAST AS DATE`, `CAST AS TIMESTAMP_NTZ`.

See: issues [\#2824](https://github.com/AlexanderNenninger/substrait-lean/issues/2824).

Provenance:

- 2026-11-29, probe, by session templates-opus (#2824, ruling 314): Spark 4.3.0 (pyspark 4.3.0), Java 21, macOS arm64, local session with sverify's SPARK_CONF.
  - in [`engines/spark/tests/test_spark_renderings.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/tests/test_spark_renderings.py) All seven days in the first week of 0001 and the last of 9999, a second's fraction at its ends before and after 1970; the first and last instant of a day and a month (a leap day, the range's ends) at nine units, also under two other session zones; month ends, Feb 29 and the time of day, plus and minus a month and a year, and the DATE of the result; past the range, both raise.
  - in [`engines/spark/probes/temporal_hooks.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/temporal_hooks.py) Each hook against the plain builtin it replaces on edge instants.
- 2026-12-05, probe, by session quantile-2983 (#2824, ruling 314)
  - in [`engines/spark/tests/test_spark_renderings.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/tests/test_spark_renderings.py) test_a_bucket_floors_before_the_epoch_too and test_strftime_is_written_from_the_date_parts: the ends of the reference's timestamps, instants either side of the epoch and of a 15-minute boundary, and NULL, equal the reference.


## spark-time-type: `TIME` casts and arithmetic need `spark.sql.timeType.enabled`; `TIME + INTERVAL` raises past midnight


Engine: spark 4.3.0; area: temporal; status: no-finding; evidence: probe.


Verdict: `time_interval_months`: refused; with `spark.sql.timeType.enabled` (sverify's session sets it), `TIME` is microsecond-exact and `TIME + INTERVAL` raises past midnight

Spark 4.3.0 gates operations on `TIME`, not the type: with `spark.sql.timeType.enabled` off (the default), `CAST(col AS TIME)` and `TIME ± INTERVAL` raise `UNSUPPORTED_TIME_TYPE`, while a `TIME` literal, a `VALUES` row and an Arrow or Parquet `TIME` column read whatever it says. `spark.conf.set` turns it on or off for the next query. `TIME + INTERVAL 1 MONTH` is rejected when the query is analysed (`DATATYPE_MISMATCH.BINARY_OP_DIFF_TYPES`).

With it on, in both ANSI modes: `TIME` is `time(6)`, from `00:00:00` to `23:59:59.999999`; `CAST(TIMESTAMP_NTZ AS TIME)` keeps the microseconds; `<`, [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest) and `ORDER BY` order by time of day, NULL placement as spark-null-order. `time_diff('MICROSECOND', TIME '00:00:00', t)` and `time_from_micros(n)` are inverses on 0 to 86399999999 (both bounds probed), and `time_from_micros` outside raises `DATETIME_FIELD_OUT_OF_BOUNDS`. [time_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.time_trunc) takes `HOUR` to `MICROSECOND`. `second(t)` drops the fraction, `extract(SECOND FROM t)` is a `decimal(8,6)`, and there is no `MICROSECOND` field of a `TIME` (`INVALID_EXTRACT_FIELD`). `TIME ± INTERVAL` raises `DATETIME_OVERFLOW` past midnight where the reference wraps.

Data: an Arrow `time64[us]` column and a Parquet `TIME` column read as `TimeType(6)` with their microseconds; `toArrow` gives `time64[ns]`, the same values.

sverify's Spark session sets `spark.sql.timeType.enabled` (`SPARK_CONF`), and a run of a plan with a time of day on a session without it is refused before it starts, naming the setting (`sverify_spark.engine.check_time_type`). `SparkDialect` writes a time of day's parts and `TIME + INTERVAL`'s wrap in integer microseconds through [time_diff](../reference/sql.Dialect.md#sverify.sql.Dialect.time_diff) and `time_from_micros`, and truncation with [time_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.time_trunc).

The reference: A time of day is microseconds since midnight (`Time.timeOfDay`); `TIME + INTERVAL` wraps around midnight; `TIME ± INTERVAL` of months is refused (`time_interval_months`). sverify writes the wrap and the parts in integer microseconds, so Spark's raise past midnight is never reached.

Options: `time_interval_months`.

Rows of the choice tables: `time.arith` `time_interval_months` (time).

Constructs: `+ INTERVAL`, `- INTERVAL`, `CAST AS TIME`, `TIME`, `extract`, `hour`, `minute`, `second`, [time_diff](../reference/sql.Dialect.md#sverify.sql.Dialect.time_diff), `time_from_micros`, [time_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.time_trunc).

Settings: `{"spark.sql.ansi.enabled": [true, false], "spark.sql.timeType.enabled": [false, true]}`.

Provenance:

- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `time-type` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `time-months` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `time-type-enabled` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `time-months-enabled` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/time.sql.out#L1667-L1688> `'10:00:01' :: TIME(1) - INTERVAL '1' MONTH` fails analysis with `DATATYPE_MISMATCH.BINARY_OP_DIFF_TYPES`, ANSI on (the suite enables `TIME` under tests)
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/time.sql.out#L1587-L1592> `TIME(4) + INTERVAL '01:04:05.56' HOUR TO SECOND` is a `time(6)`, `13:47:38.6834`
- 2026-11-28, probe, by \#2540 TIME PR (session types-casts-caff57), pyspark 4.3.0, Java 21.0.13, macOS arm64, local\[1\]; F287 S3/S4
  - `SELECT CAST(ts AS TIME) FROM VALUES (TIMESTAMP_NTZ'2024-01-01 03:00:00') AS v(ts)` gives `setting unset or false: UNSUPPORTED_TIME_TYPE; true (also set at runtime): 03:00:00`
  - `SELECT TIME'01:00:00'; SELECT t FROM VALUES (TIME'12:00:00') AS s(t)` gives `01:00:00 and 12:00:00 (time(6)) with the setting unset, false or true`
  - `SELECT time_diff('MICROSECOND', TIME'00:00:00', t), time_from_micros(time_diff(…)) = t, time_trunc('HOUR'|'MILLISECOND'|'MICROSECOND', t) FROM VALUES (TIME'00:00:00'), (TIME'00:00:00.000001'), (TIME'23:59:59.999999'), (NULL)` gives `0, 1, 86399999999, NULL; round trip true; 23:00 / 23:59:59.999 / 23:59:59.999999 at the top; ansi on and off alike`
  - `SELECT time_from_micros(86400000000), time_from_micros(-1)` gives `DATETIME_FIELD_OUT_OF_BOUNDS, ansi on and off`
  - `SELECT TIME'23:00:00' + INTERVAL 2 HOUR` gives `DATETIME_OVERFLOW, ansi on and off`
  - `SELECT hour(t), minute(t), second(t), extract(SECOND FROM t) FROM … TIME'13:14:15.678901'` gives `13, 14, 15, 15.678901 (decimal(8,6)); extract(MICROSECOND …) INVALID_EXTRACT_FIELD`
  - spark.createDataFrame(pyarrow time64\[us\]) and spark.read.parquet of a TIME column: TimeType(6), values kept; toArrow() gives time64\[ns\]
  - test `engines/spark/tests/test_spark_time.py`


## spark-time-zones: Time zones: the session's zone for `TIMESTAMP_LTZ`; a DST gap shifts forward, an overlap takes the earlier offset


Engine: spark 4.3.0; area: temporal; status: no-finding; evidence: probe.


Verdict: LTZ in the session zone; gap → later wall time; overlap → earlier offset; bad zone raises

`TIMESTAMP` is `TIMESTAMP_LTZ` (an instant shown in `spark.sql.session.timeZone`) unless `spark.sql.timestampType` is `TIMESTAMP_NTZ`, as sverify sets it. Text and `TIMESTAMP_NTZ` values become instants in the session zone with `java.time`'s rules: in `America/New_York`, `2024-03-10 02:30` (in the spring gap) becomes 03:30 EDT, and `2024-11-03 01:30` (in the autumn overlap) the earlier offset, EDT (05:30Z).

A string with an offset cast to `TIMESTAMP_NTZ` drops the offset (`'2024-01-05T10:00:00Z'` and `'…+02:00'` both give 10:00). `from_utc_timestamp`, `to_utc_timestamp` and `convert_timezone` shift by a zone's offset; an unknown zone raises `INVALID_TIMEZONE` in both modes.

The reference: Time zones are outside the model; sverify's Spark session pins UTC and `TIMESTAMP_NTZ` (`sverify_spark.dialect.SPARK_CONF`), so no plan depends on them.

Options: `time_zones`, [settings](../reference/types.Route.md#sverify.types.Route.settings).

Constructs: `TIMESTAMP_LTZ`, `TIMESTAMP_NTZ`, `from_utc_timestamp`, `to_utc_timestamp`, `convert_timezone`, `spark.sql.session.timeZone`.

Settings: `{"spark.sql.ansi.enabled": [true, false], "spark.sql.session.timeZone": ["UTC", "America/New_York"], "spark.sql.timestampType": "TIMESTAMP_NTZ"}`.

Provenance:

- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `time-zone-gap` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `time-zone-overlap` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `time-zone-convert` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `time-zone-invalid` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `cast-string-to-timestamp` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `type-names-ltz-default` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/timestamp.sql.out#L299-L304> `make_timestamp(…, make_time(6, 30, 45.678), 'CET')` is `2021-07-10 21:30:45.678` in the session zone America/Los_Angeles, a `timestamp` (LTZ)
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/timestamp-ltz.sql.out#L42-L47> `make_timestamp_ltz(2021, 7, 11, 6, 30, 45.678, 'CET')` is `2021-07-10 21:30:45.678` in America/Los_Angeles
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/timestamp-ltz.sql.out#L157-L162> `convert_timezone('Europe/Brussels', timestamp_ltz'2022-03-23 00:00:00 America/Los_Angeles')` is `2022-03-23 08:00:00`, a `timestamp_ntz`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/timestamp-ntz.sql.out#L234-L239> `convert_timezone('Europe/Moscow', 'America/Los_Angeles', timestamp_ntz'2022-01-01 00:00:00')` is `2021-12-31 13:00:00`


## spark-timestamp-precision: Timestamps are microseconds; extra digits are dropped


Engine: spark 4.3.0; area: temporal; status: no-finding; evidence: probe.


Verdict: microseconds, -290308 … +294247; nanoseconds truncated on parse

`TIMESTAMP_LTZ` and `TIMESTAMP_NTZ` hold a 64-bit count of microseconds, from `-290308-12-21 19:59:06.224192` to `+294247-01-10 04:00:54.775807`. Parsing `2024-01-01 00:00:00.123456789` keeps `.123456` and drops the rest, in a cast and in a literal, without an error in either mode. Behind `spark.sql.timestampNanosTypes.enabled`, a preview flag that is off in production and on under Spark's own tests (`Utils.isTesting`), Spark 4.3.0 also has `TIMESTAMP_NTZ(p)` and `TIMESTAMP_LTZ(p)` for p from 7 to 9: a cast to them keeps p digits and floors the rest (`.123456789` as `timestamp_ntz(7)` is `.1234567`). The cast.sql cases rely on that test default; timestamp-ntz-nanos.sql sets the flag.

The reference: `precision_timestamp` at 0, 3, 6, 9 (#323); the reference's timestamps are microseconds. Spark is native at 6; nanosecond timestamps lose digits.

Options: `timestamp_precision`.

Constructs: `TIMESTAMP`, `TIMESTAMP_NTZ`, `TIMESTAMP_LTZ`, `CAST AS TIMESTAMP`, `unix_micros`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: upstream ledger [SP-7](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/facts/upstream-bugs.md#SP-7); issues [\#323](https://github.com/AlexanderNenninger/substrait-lean/issues/323).

Provenance:

- 2026-11-05, docs, by Spark characterization session (#738): Spark's docs at tag v4.3.0.
  - <https://github.com/apache/spark/blob/v4.3.0/docs/sql-ref-datatypes.md#L22-L80> `TimestampType`, `TimestampNTZType`: microsecond precision
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `timestamp-precision` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `timestamp-extremes` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/timestamp.sql.out#L684-L689> `TIMESTAMP_SECONDS(0.1234567d)` is `1969-12-31 16:00:00.123456`: the seventh digit is dropped
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/timestamp.sql.out#L1221-L1231> `timestamp'2011-11-11 11:11:11' - interval '12:12:12.123456789' hour to second`: the interval parses as `12:12:12.123456`, the result is `2011-11-10 22:58:58.876544`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/timestamp.sql.out#L615-L627> `TIMESTAMP_SECONDS(1230219000123123)` raises `DATETIME_OVERFLOW`: past the 64-bit microsecond range, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/timestamp.sql.out#L587-L599> the same `DATETIME_OVERFLOW` with ANSI off
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/timestamp.sql.out#L675-L681> `TIMESTAMP_SECONDS(0.1234567)` (a decimal) raises `java.lang.ArithmeticException: Rounding necessary` with no error class, where a double truncates
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/cast.sql.out#L1485-L1490> `cast(cast('2020-01-01 00:00:00.123456789' as timestamp_ntz(9)) as timestamp_ntz)` is `….123456` (the nanosecond preview types are on under tests)
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/cast.sql.out#L1291-L1296> `typeof(cast('2022-01-01 00:00:00.123456789' as timestamp_ntz(9)))` is `timestamp_ntz(9)`, with the flag at its test default
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/cast.sql.out#L1299-L1304> the same for `timestamp_ltz(7)`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/cast.sql.out#L1373-L1378> `.123456789` cast to `timestamp_ntz(7)` and back to string is `.1234567`: floored to 7 digits
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/timestamp-ntz-nanos.sql.out#L2-L7> with `--SET spark.sql.timestampNanosTypes.enabled=true`, `CAST('2020-01-01 00:00:00.123456789' AS timestamp_ntz(7))` is a `timestamp_ntz(7)` column, `.1234567`
- 2026-11-05, source-reading, by Spark evidence session: Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/internal/SQLConf.scala#L765-L780> `spark.sql.timestampNanosTypes.enabled` is internal, since 4.3.0, a preview (SPARK-56822), and defaults to `Utils.isTesting`: off in production, on in Spark's tests


## spark-timestamp-session-zone: `TIMESTAMP` (LTZ) `+ INTERVAL` follows the session time zone


Engine: spark 4.3.0; area: temporal; status: no-finding; evidence: probe.


Verdict: the same instant plus a day is 10:00 or 11:00 UTC across a DST change, by `spark.sql.session.timeZone`

`TIMESTAMP '2024-03-30 11:00:00 UTC' + INTERVAL 1 DAY` is 2024-03-31 12:00 in Europe/Berlin (10:00 UTC) under that session zone and 2024-03-31 11:00 under UTC. sverify pins UTC and `TIMESTAMP_NTZ` (`SPARK_CONF`), so its plans never meet this.

The reference: `Kind.timeTz` is refused: the reference's calendar arithmetic on instants would need a time zone the plan does not carry.

Constructs: `TIMESTAMP + INTERVAL`.

Settings: `{"spark.sql.ansi.enabled": "true", "spark.sql.session.timeZone": "Europe/Berlin, then UTC"}`.

Provenance:

- 2026-11-08, probe, by \#1166 restatement probe (session youthful-margulis), spark 4.3.0, macOS arm64
  - `SET spark.sql.session.timeZone=Europe/Berlin; select cast(TIMESTAMP '2024-03-30 11:00:00 UTC' + INTERVAL 1 DAY as string)` gives `2024-03-31 12:00:00`
  - `SET spark.sql.session.timeZone=UTC; select cast(TIMESTAMP '2024-03-30 11:00:00 UTC' + INTERVAL 1 DAY as string)` gives `2024-03-31 11:00:00`


## spark-week-parts: ISO weeks; `dayofweek` from Sunday; `date_trunc('week')` to Monday; floors before 1970


Engine: spark 4.3.0; area: temporal; status: no-finding; evidence: probe.


Verdict: ISO `weekofyear`, `YEAROFWEEK`, `DOW_ISO`; `dayofweek` 1 = Sunday; floor before the epoch

`weekofyear` and `extract(WEEK …)` are ISO weeks (2021-01-03 is week 53 of 2020), `extract(YEAROFWEEK …)` the ISO year, `extract(DOW_ISO …)` 1 = Monday … 7 = Sunday. `dayofweek` and `extract(DOW …)` count 1 = Sunday … 7 = Saturday, and `weekday` 0 = Monday … 6 = Sunday. `date_trunc('week', …)` and `trunc(d, 'week')` go back to Monday.

Before 1970 parts and truncations floor: `date_trunc('second', 1969-12-31 23:59:59.5)` is 23:59:59, `extract(SECOND …)` 59.500000 (a decimal). `datediff` counts days; `timestampdiff(MONTH, 2024-01-31, 2024-02-29)` is 0, whole months only.

`date_format` and [to_date](../reference/sql.Dialect.md#sverify.sql.Dialect.to_date) take Java `DateTimeFormatter` patterns; the week-based letters (`Y`, `w`, `u`, `e`) raise `INCONSISTENT_BEHAVIOR_CROSS_VERSION` in both modes. Spark has no `date_bin`; `window(ts, '5 minutes')` buckets from the epoch.

The reference: [date_part](../reference/sql.Dialect.md#sverify.sql.Dialect.date_part) and [date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc) (`Time.lean`): ISO weeks, Monday-based `isodow`, flooring before the epoch; `strftime` is opaque. Spark is native for the ISO parts; `dayofweek` is a different numbering a writer maps.

Options: `week_numbering`.

Constructs: `weekofyear`, `dayofweek`, `weekday`, `extract`, [date_part](../reference/sql.Dialect.md#sverify.sql.Dialect.date_part), [date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc), `trunc`, `dayofyear`, `date_diff`, `timestampdiff`, `date_format`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

Provenance:

- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `week-parts` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `pre-1970-parts` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `date-diff` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `date-format` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `date-format-legacy-pattern` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `date-bin` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/extract.sql.out#L106-L111> `extract(week …)` of 2011-05-06 is 18, the ISO week
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/extract.sql.out#L50-L55> `extract(yearofweek …)` is 2011, an `int`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/extract.sql.out#L162-L167> `extract(dow …)` of Friday 2011-05-06 is 6 (1 = Sunday)
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/extract.sql.out#L178-L183> `extract(dow_iso …)` of the same Friday is 5 (1 = Monday)
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/date.sql.out#L214-L220> `dayofweek('2007-02-03')`, a Saturday, is 7; `dayofweek(null)` NULL
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/date.sql.out#L223-L229> `weekday('2007-02-03')`, a Saturday, is 5 (0 = Monday)
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/timestamp.sql.out#L226-L231> `date_trunc('week', timestamp '2004-02-29 15:44:17.71393')`, a Sunday, is Monday `2004-02-23 00:00:00`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/extract.sql.out#L274-L279> `extract(second …)` is a `decimal(8,6)`, `9.123456`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/datetime-formatting-invalid.sql.out#L466-L480> `date_format(…, 'Y')` raises `INCONSISTENT_BEHAVIOR_CROSS_VERSION.DATETIME_PATTERN_RECOGNITION`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/datetime-formatting-invalid.sql.out#L534-L546> `date_format(…, 'e')` raises `INCONSISTENT_BEHAVIOR_CROSS_VERSION.DATETIME_WEEK_BASED_PATTERN`


# casts


## spark-bigint-to-double: `CAST(BIGINT AS DOUBLE)` rounds to nearest, ties to even


Engine: spark 4.3.0; area: casts; status: no-finding; evidence: probe.


Verdict: native

A BIGINT past 2⁵³ casts to the nearest double, ties to even: 2⁵³+1 gives 2⁵³, 2⁵³+3 gives 2⁵³+4, and `MIN` and `MAX` give ∓2⁶³; NULL stays NULL.

The reference: `UnFn.itof`: `FloatCode.ofInt`, the nearest double, ties to even.

Constructs: `CAST(BIGINT AS DOUBLE)`.

Settings: `{"spark.sql.ansi.enabled": ["true", "false"]}`.

Provenance:

- 2026-11-08, probe, by sverify_dev.probe_spark (session lowerings-271, \#271): `sverify_dev.probe_spark`'s `_writer_probes`, run locally with ANSI on and off, on the folded and the codegen path, which agree on each. pyspark 4.3.0, Java 21.0.13, macOS arm64, session time zone UTC (BASE_CONF); probes.json's header records the earlier homelab run.
  - probe `bigint-to-double` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)


## spark-cast-double-to-int: Casts to integers truncate; out of range raises (ANSI) or saturates and wraps


Engine: spark 4.3.0; area: casts; status: no-finding; evidence: probe.


Verdict: `float_to_int: TRUNCATE`; `cast_failure`: raise (ANSI), else `INT`/`BIGINT` saturate, narrower wrap, NaN 0

A double or decimal cast to an integer truncates toward zero (1.9 → 1, -2.5 → -2), in both modes. Under ANSI a value outside the target's range, NaN and ±inf raise `CAST_OVERFLOW`; `try_cast` gives NULL for them.

Without ANSI a double saturates at `INT` and `BIGINT` (`CAST(1e20 AS INT)` is 2147483647, -inf gives `MIN`) and gives 0 for NaN; `TINYINT` and `SMALLINT` go through `INT` and then wrap (`CAST(130.0 AS TINYINT)` is -126, `CAST(3e9 AS TINYINT)` -1). A decimal or `BIGINT` cast to a narrower integer wraps (`CAST(300 AS TINYINT)` is 44).

Under ANSI the double 2⁶³ (`9.223372036854775807E18D`) casts to 9223372036854775807 rather than raising, and −2⁶³ to `MIN`: the range test admits 2⁶³ itself (SP-10). `SparkDialect.float_to_int` checks −2⁶³ ≤ x \< 2⁶³ before the cast, so the reference's raise at 2⁶³ stays.

Under ANSI the query raises; which row the error names is unspecified, and it varies between runs and between the folded and the generated code paths (F287 T1a, 2026-11-28: six runs of the probe suite on homelab, Spark 4.3.0, Java 21.0.13.1).

The reference: `float_to_int: TRUNCATE` (#209); `cast_failure` as the cast states, `THROW_EXCEPTION` for `UNSPECIFIED` (ST-6). Spark under ANSI is native; `try_cast` is `RETURN_NULL`.

Options: [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int), `cast_failure`.

Rows of the choice tables: [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) (any); `cast.num` [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) (any); `cast_failure` (any).

Constructs: `CAST AS TINYINT`, `CAST AS SMALLINT`, `CAST AS INT`, `CAST AS BIGINT`, `try_cast`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: upstream ledger [SP-10](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/facts/upstream-bugs.md#SP-10); issues [\#209](https://github.com/AlexanderNenninger/substrait-lean/issues/209).

Provenance:

- 2026-11-05, docs, by Spark characterization session (#738): Spark's docs at tag v4.3.0.
  - <https://github.com/apache/spark/blob/v4.3.0/docs/sql-ref-ansi-compliance.md#L100-L198> Cast: ANSI raises on overflow and malformed input
- 2026-11-05, source-reading, by Spark characterization session (#738): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/Cast.scala#L1138-L1200> `castToLong`, `castToInt`: `exactNumeric` under ANSI, `numeric.toLong`/`toInt` otherwise
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `cast-double-to-int` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `cast-decimal-to-int` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `cast-int-narrow` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `try-cast-numeric` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/int4.sql.out#L552-L570> `int(x)` of doubles -2.5 … 2.5 truncates toward zero: -2.5 → -2, -0.5 → 0, 2.5 → 2
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/int2.sql.out#L334-L352> `smallint(x)` of `decimal(38,18)` -2.5 … 2.5 truncates the same way
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/float8.sql.out#L895-L900> `int(double('-2147483648.6'))` is -2147483648: truncated into range, no raise
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/float4.sql.out#L386-L401> `int(float('2147483647'))` (2³¹ as a float) raises `CAST_OVERFLOW` under ANSI
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/float8.sql.out#L927-L942> `bigint(double('-9223372036854780000'))` raises `CAST_OVERFLOW` under ANSI
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/cast.sql.out#L2603-L2618> `CAST('2147483648' :: long AS int)` raises `CAST_OVERFLOW` (ANSI on)
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/cast.sql.out#L1664-L1669> The same with ANSI off is -2147483648: `BIGINT` to `INT` wraps
- 2026-11-08, probe, by sverify_dev.probe_spark (session lowerings-271, \#271): `sverify_dev.probe_spark`'s `_writer_probes`, run locally with ANSI on and off, on the folded and the codegen path, which agree on each. pyspark 4.3.0, Java 21.0.13, macOS arm64, session time zone UTC (BASE_CONF); probes.json's header records the earlier homelab run.
  - probe `double-to-bigint-edge` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-20, probe, by sverify_dev.probe_spark (session claude/exact-limb-state, \#1873): A double holding an integer below `2^53` (`±(2^53 - 1)`, `2^52 + 1`, 1, `-0.0`, `2^21 - 1`) casts to that `BIGINT` exactly, with ANSI on and off: the exact limbs' mantissa cast (#1447).

`sverify_dev.probe_spark`'s `_writer_probes`, run locally with `--only`, ANSI on and off, on the folded and the codegen path. pyspark 4.3.0, Java 21.0.13, macOS arm64, session time zone UTC; probes.json's header records the earlier homelab run. - probe `limb-double-integer-to-bigint` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json) - 2026-11-28, probe, by \#2630 session (pyspark 4.3.0, local\[1\], spark.sql.ansi.enabled=true, a DOUBLE column, Java 21.0.13, macOS arm64): `CAST(x AS BIGINT)` and `TRY_CAST(x AS BIGINT)` at the edges of the 64-bit range (ruling 290, S1): 2^63, the next double above it, the largest double below it, -2^63, the next double below it, the smallest above it, NaN, +inf, -inf, -0.0, -1.5 and 2.5, against the reference's truncating cast.

Only 2^63 differs: both casts give 9223372036854775807 where the reference raises (`CAST`) or gives NULL (`TRY_CAST`). The next double above 2^63, the next below -2^63, NaN and both infinities raise `ArithmeticException` (`CAST`) or give NULL (`TRY_CAST`), as the reference does; -2^63 casts to `MIN`, and the rest truncate.

Ruling 290's P6: on the excepted input, 2^63, both casts return a value (9223372036854775807) and raise nowhere, so a lowering that evaluates the native cast there and discards its value is safe. Where `CAST` raises (past 2^63, NaN, ±inf), the template's own guard raises too; `TRY_CAST` raises nowhere.

Which error the template reports (S3, P6): the template as the Spark dialect writes it, guarding 2^63 and above and -(2^63 + 2^11) and below, on a column and on a constant Spark folds, at 2^63, the next double above it, 1e19, NaN, +inf, -inf and the next double below -2^63. Every row raises the guard's error (sverify's message, `badCast`), never CAST's own, so the issue kind is the reference's; -2^63 and the smallest double above it cast. The probe's SQL is the template exactly as `SparkDialect.float_to_int` renders it, its raise arm typed BIGINT; the column is a `bigint` on every row. - in [`engines/spark/probes/cast_double_to_bigint_edges.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/cast_double_to_bigint_edges.py) - in [`engines/spark/probes/cast_double_to_bigint_guard.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/cast_double_to_bigint_guard.py)


## spark-cast-int-narrow: A narrowing cast that does not fit raises under ANSI


Engine: spark 4.3.0; area: casts; status: no-finding; evidence: probe.


Verdict: `CAST(BIGINT AS INT)` out of range raises `CAST_OVERFLOW`

Under ANSI mode a cast to a narrower integer that does not fit raises `CAST_OVERFLOW`.

Under ANSI the query raises; which row the error names is unspecified, and it varies between runs and between the folded and the generated code paths (F287 T1a, 2026-11-28: six runs of the probe suite on homelab, Spark 4.3.0, Java 21.0.13.1).

The reference: `UnFn.narrow` raises where the value does not fit (`badCast`): Spark under ANSI raises natively.

Constructs: `CAST(BIGINT AS INT)`.

Settings: `{"spark.sql.ansi.enabled": "true", "spark.sql.session.timeZone": "UTC", "spark.sql.timestampType": "TIMESTAMP_NTZ"}`.

Provenance:

- 2026-11-08, probe, by \#1166 restatement probe (session youthful-margulis), spark 4.3.0, macOS arm64
  - `select cast(1099511627776 as int)` gives `[CAST_OVERFLOW] The value 1099511627776L of the type "BIGINT" cannot be cast to "INT" due to an overflow.`


## spark-cast-string: Casts from and to strings: trimmed, lenient parsing; Java's double text


Engine: spark 4.3.0; area: casts; status: open; evidence: fuzz.


Verdict: parse: trims, `1.5` → `INT` raises (ANSI) or truncates; doubles accept `inf`, `nan`, `1.5d`, hex; text: `1.0E20`

Parsing trims whitespace (spaces, tabs, newlines) and takes a sign. To integers: `'1e3'`, `'0x10'`, `'12abc'`, `''`, `'1_000'` fail; `'1.5'` fails under ANSI and truncates to 1 without it. To doubles: `'nan'`, `'inf'`, `'Infinity'`, `'-infinity'`, `'+Inf'` (any case), `'1.5d'`, `'1.5f'`, `'0x1p3'` (Java's hex floats), `'.5'`, `'5.'` parse, `'-nan'` fails; `'1e400'` is +inf and `'1e-400'` 0, `'-10e-400'` -0.0 (a negative below the smallest double keeps its sign). To decimals the value rounds half up (`'1.005'` → 1.01) and an exponent is allowed. To booleans: `t`, `true`, `y`, `yes`, `1` and their opposites, any case. To dates: `2024`, `2024-01`, `2024-1-5` and a trailing time parse; `2024-02-30` fails; `+10000-01-01` parses.

A failure raises `CAST_INVALID_INPUT` under ANSI and is NULL without it; `try_cast` gives NULL in both.

Formatting: doubles print as Java's `Double.toString` (`1.0E20`, `1.0E-5`, `0.001`, `1.0E7`, `1.23456789E8`, `-0.0`, `NaN`, `Infinity`); floats as `Float.toString` (`0.1`). Decimals keep their scale (`1.50`); under ANSI they print plainly (`0.0000001000`), without it in scientific notation (`1.000E-7`). Dates print with a sign past 9999, timestamps without trailing zeros (`10:00:00.12`), arrays as `[1, null]`, structs as `{1, null}`.

Under ANSI the query raises; which row the error names is unspecified, and it varies between runs and between the folded and the generated code paths (F287 T1a, 2026-11-28: six runs of the probe suite on homelab, Spark 4.3.0, Java 21.0.13.1).

The reference: Casts to and from strings follow the reference's `cast` rules; `cast_failure` as the cast states. Spark's parsing is more lenient (trimming, hex floats, `1.5d`) and its double text is Java's, so a writer checks the text before the cast and formats doubles itself.

Options: `cast_parsing`, `cast_formatting`, `cast_failure`.

Rows of the choice tables: `cast_failure` (any).

Constructs: `CAST AS STRING`, `CAST AS INT`, `CAST AS DOUBLE`, `CAST AS DECIMAL`, `CAST AS BOOLEAN`, `CAST AS DATE`, `CAST AS TIMESTAMP`, `date_format`, [to_date](../reference/sql.Dialect.md#sverify.sql.Dialect.to_date).

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

Provenance:

- 2026-11-05, docs, by Spark characterization session (#738): Spark's docs at tag v4.3.0.
  - <https://github.com/apache/spark/blob/v4.3.0/docs/sql-ref-ansi-compliance.md#L100-L198>
- 2026-11-05, source-reading, by Spark characterization session (#738): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/Cast.scala#L1138-L1200> string casts: `UTF8StringUtils.toLongExact` under ANSI, `toLong` returning NULL otherwise
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `cast-string-to-int` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `cast-string-to-double` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `cast-string-to-decimal` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `cast-string-to-bool` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `cast-string-to-date` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `cast-string-to-timestamp` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `try-cast-string-parsing` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `try-cast-string-to-date` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `cast-to-string` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `cast-to-bool` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `date-format` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `to-date-invalid` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `date-format-invalid-input` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/cast.sql.out#L2-L24> `CAST('1.23' AS int)` raises `CAST_INVALID_INPUT` (ANSI on)
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/cast.sql.out#L2-L7> The same with ANSI off is 1: truncated
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/cast.sql.out#L252-L274> `CAST('' AS int)` raises `CAST_INVALID_INPUT` (ANSI on)
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/cast.sql.out#L82-L87> The same with ANSI off is NULL
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/try_cast.sql.out#L2-L7> `TRY_CAST('1.23' AS int)` is NULL
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/cast.sql.out#L910-L915> `cast(' 1\t' as tinyint)` is 1: spaces and tabs trimmed
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/cast.sql.out#L1091-L1098> `cast('\t\t true \n\r ' as boolean)` is true
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/float8.sql.out#L50-L55> `double('10e400')` is `Infinity`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/float8.sql.out#L66-L71> `double('10e-400')` is 0.0
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/float8.sql.out#L114-L119> `double(' -INFINiTY ')` is `-Infinity`: any case, trimmed
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/cast.sql.out#L1437-L1442> An array with a NULL cast to string prints as `[2020-01-01 00:00:00.123456789, null]`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/float8.sql.out#L74-L79> `double('-10e-400')` is -0.0
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 4962 of 4962 results as the fact says.

cast_string\[0\]: 300 rows, `CAST(s AS INT)`, `CAST(s AS DOUBLE)`, `CAST(s AS BOOLEAN)`, `try_cast(s AS INT)`, 3762 of 3762 results as the fact says (raised: CAST_INVALID_INPUT 90); cast_string\[1\]: 300 rows, `CAST(x AS STRING)`, 1200 of 1200 results as the fact says.

Spark 4.3.0, Java 21.0.12.1, Linux amd64, local\[2\], session time zone UTC. - in [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/fuzz.json) cast_string\[0\], cast_string\[1\]


## spark-decimal-to-double: A decimal to a double, natively or through its text, is correctly rounded


Engine: spark 4.3.0; area: casts; status: no-finding; evidence: probe.


Verdict: native

`CAST(CAST(x AS STRING) AS DOUBLE)`, as the writer casts a decimal to a double, gives the nearest double: 0.1, 2.5, 0.0 for `-0.0`, 1e38 for 38 nines, and 0.3 for 0.30000000000000000444089209850062616169 (closer to 0.29999999999999998890 than to 0.30000000000000004441).

Spark's own `CAST(x AS DOUBLE)` of a decimal is correctly rounded too, and the writer now writes it (`SparkDialect.decimal_to_float`).

The reference: `UnFn.dtof`: `FloatCode.ofDecimal`, correctly rounded; one zero.

Constructs: `CAST(CAST(dec AS STRING) AS DOUBLE)`, `CAST(dec AS DOUBLE)`.

Settings: `{"spark.sql.ansi.enabled": ["true", "false"]}`.

See: issues [\#2824](https://github.com/AlexanderNenninger/substrait-lean/issues/2824).

Provenance:

- 2026-11-08, probe, by sverify_dev.probe_spark (session lowerings-271, \#271): `sverify_dev.probe_spark`'s `_writer_probes`, run locally with ANSI on and off, on the folded and the codegen path, which agree on each. pyspark 4.3.0, Java 21.0.13, macOS arm64, session time zone UTC (BASE_CONF); probes.json's header records the earlier homelab run.
  - probe `decimal-to-double-text` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-12-05, probe, by session quantile-2983 (#2824, ruling 314)
  - in [`engines/spark/tests/test_spark_renderings.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/tests/test_spark_renderings.py) test_a_decimal_casts_to_the_nearest_double_natively: at 12 types up to DECIMAL(38, 38), their ends and values beside midpoints between doubles give float's value of the exact decimal.


## spark-double-to-decimal: Double to decimal: the native cast rounds the shortest decimal text, the writer's is the reference's


Engine: spark 4.3.0; area: casts; status: shimmed; evidence: probe.


Verdict: shimmed: the native CAST rounds the double's shortest decimal text half up; the writer rounds the double product half away from zero

Spark's native `CAST(x AS DECIMAL(p,s))` of a double rounds the double's shortest decimal text (`Double.toString`) half up, where DuckDB, Polars and the reference round the double product `x · 10^s`: 1.005 (product 100.49999999999999) is 1.01 and 0.285 is 0.29 at scale 2, where the reference gives 1.00 and 0.28; -2.675 is -2.68 and 8.345 is 8.35 on all. At exact ties it rounds half away from zero, as its decimal rescale (`ROUND_HALF_UP`): 0.125, -0.125 and 0.375 to DECIMAL(3,2) are 0.13, -0.13 and 0.38; 2.5, -2.5 and 3.5 to DECIMAL(2,0) are 3, -3 and 4; ±(2^51 + 0.5) to DECIMAL(17,0) is ±2251799813685249. So the native cast is no tie mode of the product: it lies within one unit at scale s of the product's rounding.

`CAST(CAST(ROUND(x * 10^s) AS BIGINT) AS DECIMAL(p,0)) * 10^-s`, as `SparkDialect.decimal_cast` writes a double to a decimal at scale 2, gives 2.68, −2.68, 0.13 and 1.00 for 2.675, −2.675, 0.125 and 1.005: the product rounds in doubles (2.675 · 100 is 267.5, 1.005 · 100 is 100.49999999999999), then ROUND halves away from zero. sverify's written form avoids the native cast's near-tie rounding.

The reference: `UnFn.ftod`: `FloatCode.toDecimal?`, halves away from zero after the product `x · 10ˢ` rounds (Conversions.lean). `Profile.spark` states the native cast loosely, within one unit at scale `s` of the reference's (`Spark.doubleToDecimal`, `decimal_rescale` loose at `cast.dec`, ruling 278), so the lowering refuses `UnFn.ftod` on Spark; `Profile.sparkWritten` takes the writer's form, the reference's.

Options: `decimal_rescale`.

Rows of the choice tables: `cast.dec` `decimal_rescale` (fp64).

Constructs: `ROUND(x * 10^s)`.

Settings: `{"spark.sql.ansi.enabled": ["true", "false"]}`.

See: upstream ledger [ST-8](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/facts/spec-gaps.md#ST-8); issues [\#2523](https://github.com/AlexanderNenninger/substrait-lean/issues/2523).

Provenance:

- 2026-11-08, probe, by sverify_dev.probe_spark (session lowerings-271, \#271): `sverify_dev.probe_spark`'s `_writer_probes`, run locally with ANSI on and off, on the folded and the codegen path, which agree on each. pyspark 4.3.0, Java 21.0.13, macOS arm64, session time zone UTC (BASE_CONF); probes.json's header records the earlier homelab run.
  - probe `double-to-decimal-round` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-23, probe, by session Types and casts (ruling 278, \#2523), engines/duckdb/probes/double_to_decimal.py and double_to_decimal_near_ties.py: pyspark 4.3.0, spark.sql.ansi.enabled true, local\[1\].
  - in [`engines/duckdb/probes/double_to_decimal.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/double_to_decimal.py) Exact ties, native CAST of a double under ANSI: 0.125, -0.125 and 0.375 to DECIMAL(3,2) are 0.13, -0.13 and 0.38; 2.5, -2.5 and 3.5 to DECIMAL(2,0) are 3, -3 and 4; ±(2^51 + 0.5) to DECIMAL(17,0) is ±2251799813685249. The same values as decimals, rescaled to the same scale, round the same way.
  - in [`engines/duckdb/probes/double_to_decimal_near_ties.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/double_to_decimal_near_ties.py) Near-ties, native CAST: -2.675 to DECIMAL(4,2) is -2.68, 1.005 to DECIMAL(3,2) is 1.01, 0.285 is 0.29, 8.345 to DECIMAL(4,2) is 8.35: consistent with Java's shortest decimal text taken half up, not with the double product.


## spark-struct-cast-by-position: A cast between struct types pairs the fields by position and ignores the names; a different field count is an analysis error


Engine: spark 4.3.0; area: casts; status: open; evidence: probe.


Verdict: Spark pairs struct-cast fields by position; the three engines agree only where the target keeps the source's order and names.

Spark casts a struct to another struct type field by field in position order and takes the target's names. `CAST(named_struct('a', 100000, 'b', 1S) AS STRUCT<b: INT, a: INT>)` is `{b: 100000, a: 1}`, a rename (`STRUCT<x: INT, y: INT>`) keeps the values in order, and a nested struct is paired the same way at every level (`STRUCT<x: INT, y: STRUCT<q, r>>` of `(a, b: (c, d))` is `{x: 1, y: {q: 2, r: 3}}`). A target with another field count (a missing or an extra field) fails at analysis, `DATATYPE_MISMATCH.CAST_WITHOUT_SUGGESTION`, and so does a position whose types cannot be cast (a nested reorder that puts a struct where an INT is). Each field is cast by the scalar cast of its types: an overflow raises `CAST_OVERFLOW` under ANSI, wraps without it (100000 to SMALLINT is -31072), and `TRY_CAST` turns it into NULL for that field. Inside an array it is positional too: `CAST(array(s) AS ARRAY<STRUCT<b: INT, a: INT>>)` is `[{b: 100000, a: 1}]`.

The same SQL gives other values on DuckDB and Polars, which pair by name (`duckdb-struct-cast-by-name`, `polars-struct-cast-by-name`).

The reference: The core's struct kind carries no field names; a struct cast is refused at 1.0 (ruling 186) and a cast of a list of structs between the same field kinds is the identity, refused by \#2376. Substrait's struct type has no field names (names belong to a schema's `NamedStruct`), so a cast between two struct types is positional by construction.

Constructs: `CAST`, `TRY_CAST`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: issues [\#2376](https://github.com/AlexanderNenninger/substrait-lean/issues/2376).

Provenance:

- 2026-11-22, probe, by session for \#2376, pyspark 4.3.0 local\[1\] on macOS arm64, ansi on and off
  - `SELECT CAST(s AS STRUCT<b: INT, a: INT>) FROM t -- s = named_struct('a', 100000, 'b', 1S)` gives `{'b': 100000, 'a': 1}`
  - `SELECT CAST(s AS STRUCT<x: INT, y: INT>) FROM t` gives `{'x': 100000, 'y': 1}`
  - `SELECT CAST(s AS STRUCT<b: SMALLINT, a: SMALLINT>) FROM t` gives `ansi on: CAST_OVERFLOW; ansi off: {'b': -31072, 'a': 1}`
  - `SELECT TRY_CAST(s AS STRUCT<b: SMALLINT, a: SMALLINT>) FROM t` gives `{'b': None, 'a': 1}`
  - `SELECT CAST(s AS STRUCT<a: INT, b: SMALLINT, c: INT>) FROM t` gives `DATATYPE_MISMATCH.CAST_WITHOUT_SUGGESTION`
  - `SELECT CAST(s AS STRUCT<a: INT>) FROM t` gives `DATATYPE_MISMATCH.CAST_WITHOUT_SUGGESTION`
  - `SELECT CAST(s AS STRUCT<x: INT, y: STRUCT<q: INT, r: INT>>) FROM n -- s = (a: 1, b: (c: 2, d: 3))` gives `{'x': 1, 'y': {'q': 2, 'r': 3}}`
  - `SELECT CAST(s AS STRUCT<b: STRUCT<d: INT, c: INT>, a: INT>) FROM n` gives `DATATYPE_MISMATCH.CAST_WITHOUT_SUGGESTION`
  - `SELECT CAST(array(s) AS ARRAY<STRUCT<b: INT, a: INT>>) FROM t` gives `[{'b': 100000, 'a': 1}] (reviewer re-probe, pyspark 4.3.0 local[1])`


# nulls


## spark-concat: `concat` and `||` are NULL with a NULL argument; `concat_ws` skips NULLs


Engine: spark 4.3.0; area: nulls; status: no-finding; evidence: probe.


Verdict: `null_handling: ACCEPT_NULLS` native; `concat_ws` for `IGNORE_NULLS`

`concat('a', NULL)` and `'a' || NULL` are NULL; `concat_ws(',', 'a', NULL, 'b')` is `a,b`, and `concat_ws(',', NULL)` the empty string. `concat()` with no arguments is the empty string. A NULL separator makes `concat_ws` NULL: `concat_ws(NULL, 10, 20, NULL, 30)` is NULL.

The reference: `str_concat` with `null_handling: ACCEPT_NULLS` (NULL in, NULL out); `IGNORE_NULLS` refused. Spark is native, and `concat_ws` gives `IGNORE_NULLS`.

Options: `null_handling`.

Rows of the choice tables: `str.concat` `null_handling` (string).

Constructs: `concat`, `||`, `concat_ws`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

Provenance:

- 2026-11-05, docs, by Spark characterization session (#738): Spark's docs at tag v4.3.0.
  - <https://github.com/apache/spark/blob/v4.3.0/docs/sql-ref-null-semantics.md#L148-L190> Null intolerant expressions return NULL for a NULL argument
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `string-concat-null` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/text.sql.out#L152-L157> `concat_ws(',', 10, 20, null, 30)` is `10,20,30`: the NULL is skipped
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/text.sql.out#L160-L165> `concat_ws('', 10, 20, null, 30)` is `102030`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/text.sql.out#L168-L173> `concat_ws(NULL, 10, 20, null, 30) is null` is true


## spark-is-null: `IS NULL` is true exactly for NULL


Engine: spark 4.3.0; area: nulls; status: no-finding; evidence: probe.


Verdict: native

`IS NULL` of a BIGINT, a DOUBLE and a STRING is true for NULL and false otherwise; NaN, `-0.0`, `''` and `MIN` are not NULL.

The reference: `UnFn.isNull`: true for NULL, false for every other value.

Constructs: `IS NULL`.

Settings: `{"spark.sql.ansi.enabled": ["true", "false"]}`.

Provenance:

- 2026-11-08, probe, by sverify_dev.probe_spark (session lowerings-271, \#271): `sverify_dev.probe_spark`'s `_writer_probes`, run locally with ANSI on and off, on the folded and the codegen path, which agree on each. pyspark 4.3.0, Java 21.0.13, macOS arm64, session time zone UTC (BASE_CONF); probes.json's header records the earlier homelab run.
  - probe `is-null-kinds` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)


## spark-kleene: `AND`, `OR`, `NOT` are Kleene's; `bool_and`, `bool_or` skip NULLs


Engine: spark 4.3.0; area: nulls; status: no-finding; evidence: probe.


Verdict: three-valued logic; boolean aggregates skip NULLs, NULL when all are

`NULL AND false` is false, `NULL OR true` true, `NOT NULL` NULL. `bool_and` and `bool_or` (`every`, `some`) skip NULLs and are NULL over NULLs only. `1 IN (2, NULL)` and `1 NOT IN (2, NULL)` are NULL.

The reference: `and`, `or`, `not` are Kleene's; `bool_and` and `bool_or` skip NULLs as aggregates do. Spark is native.

Options: `three_valued_logic`.

Constructs: `AND`, `OR`, `NOT`, `bool_and`, `bool_or`, `every`, `some`, `any`, `IN`, `NOT IN`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

Provenance:

- 2026-11-05, docs, by Spark characterization session (#738): Spark's docs at tag v4.3.0.
  - <https://github.com/apache/spark/blob/v4.3.0/docs/sql-ref-null-semantics.md#L101-L147> Logical operators: the truth tables
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `kleene` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `bool-aggregates` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `bool-aggregates-null` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `null-in` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `null-functions` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/predicate-functions.sql.out#L18-L23> `not null::boolean` is NULL
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/predicate-functions.sql.out#L66-L71> `false and null::boolean` is false
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/predicate-functions.sql.out#L58-L63> `true and null::boolean` is NULL
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/predicate-functions.sql.out#L130-L135> `true or null::boolean` is true
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/predicate-functions.sql.out#L138-L143> `false or null::boolean` is NULL
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/predicate-functions.sql.out#L659-L664> `1 in ('2', '3', '4', null)` is NULL
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/predicate-functions.sql.out#L723-L728> `1 not in ('2', '3', '4', null)` is NULL
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/group-by.sql.out#L392-L397> `every`, `some`, `any`, `bool_and`, `bool_or` over NULLs only are NULL
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/group-by.sql.out#L400-L405> Over `(NULL, true, false)` they are false, true, true, false, true: NULLs skipped


## spark-nan-is-null: `IS NULL`, `NOT`, `AND` and `OR` of a NaN: value-blind


Engine: spark 4.3.0; area: nulls; status: no-finding; evidence: probe.


Verdict: `NaN IS NULL` is false; `NOT`, `AND` and `OR` over it give the reference's booleans

`x IS NULL` of a NaN is false, as of every other double, and `NOT`, `AND` and `OR` over it read only that boolean: none of them compares, orders or shows the NaN (ruling 331, as ruling 305 for the zero's sign). So the scopes of `nan_equality`, `nan_order` and `nan_kind` leave out these value-blind functions (`Ctor.valueBlind`).

The reference: `UnFn.isNull`: true only of NULL; `not`, `and3`, `or3` on booleans (`core/Sverify/Core/Expr.lean`).

Options: `nan_equality`, `nan_order`, `nan_kind`.

Rows of the choice tables: `cmp` `nan_equality` (fp64); `cmp` `nan_order` (fp64).

See: issues [\#2824](https://github.com/AlexanderNenninger/substrait-lean/issues/2824).

Provenance:

- 2026-11-30, probe, by session parity-2539 (ruling 331, V2): PySpark 4.3.0, local\[1\], Java 21, macOS arm64.
  - `SELECT x, x IS NULL, NOT (x IS NULL), (x IS NULL) AND true, (x IS NULL) OR false FROM VALUES (CAST('NaN' AS DOUBLE)), (CAST(NULL AS DOUBLE)), (1.0D) AS t(x)` gives `[[NaN, false, true, false, false], [None, true, false, true, true], [1.0, false, true, false, false]]`


## spark-null-keys: Joins on `=` skip NULL keys; `<=>` and `IS NOT DISTINCT FROM` match them; grouping puts NULLs together


Engine: spark 4.3.0; area: nulls; status: no-finding; evidence: probe.


Verdict: `=` skips NULL; `<=>`, `IS NOT DISTINCT FROM` match; one NULL group

An equi-join on `x = y` drops NULL keys (1 match out of `{1, NULL}` × `{1, NULL}`); `x <=> y` and `x IS NOT DISTINCT FROM y` match them (2). `GROUP BY` puts NULLs in one group.

The reference: Grouping and `DISTINCT` put NULLs together; an equi-join's `=` does not match NULL, and `IS NOT DISTINCT FROM` keys do. Spark is native and spells the null-safe key `<=>` or `IS NOT DISTINCT FROM`.

Options: `null_join_keys`.

Rows of the choice tables: `null_join_keys` (any).

Constructs: `JOIN ON =`, `<=>`, `IS NOT DISTINCT FROM`, `GROUP BY`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

Provenance:

- 2026-11-05, docs, by Spark characterization session (#738): Spark's docs at tag v4.3.0.
  - <https://github.com/apache/spark/blob/v4.3.0/docs/sql-ref-null-semantics.md#L49-L100> Comparison operators: `<=>` is null-safe
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `null-join-keys` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `null-group-keys` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/join.sql.out#L1767-L1779> `J1_TBL JOIN J2_TBL ON (J1_TBL.i = J2_TBL.i)`: the rows with NULL `i` on either side do not match
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/join.sql.out#L1888-L1909> `FULL OUTER JOIN ... USING (i)`: each NULL key comes out unmatched, on its own row
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/select_distinct.sql.out#L217-L222> `null IS NOT DISTINCT FROM null` is true
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/group-by.sql.out#L47-L55> `GROUP BY a` puts the two NULL `a` rows in one group


# nested


## spark-explode: `explode` drops NULL and empty arrays; `explode_outer` keeps a NULL row


Engine: spark 4.3.0; area: nested; status: no-finding; evidence: probe.


Verdict: `unnest_null_empty`: no row for NULL or `[]`; `OUTER` adds one NULL row

`LATERAL VIEW explode(a)` gives one row per element (a NULL element included) and none for a NULL or empty array; `LATERAL VIEW OUTER explode(a)` (`explode_outer`) gives one row with a NULL element for each. Spark 4.3.0 also has ANSI `UNNEST` in `FROM`: `UNNEST(a)` gives no rows for a NULL or empty array, `WITH ORDINALITY` adds a 1-based `bigint` column, and `UNNEST(a, b)` zips several arrays, padding the shorter ones with NULL (a NULL array counts as empty). `LEFT JOIN LATERAL UNNEST(a) ON true` keeps one row with a NULL element for a NULL or empty array.

The reference: `UNNEST`: one row per element, none for an empty list or NULL. Spark's `explode` is native.

Options: `unnest_null_empty`.

Constructs: `explode`, `LATERAL VIEW`, `LATERAL VIEW OUTER`, `explode_outer`, `posexplode`, `inline`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

Provenance:

- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `unnest` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `unnest-outer` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `unnest-select` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/generators.sql.out#L12-L34> `explode(array(a, b))` over rows with NULLs gives a row for each NULL element
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/generators.sql.out#L183-L187> `explode(cast(null as array<int>))` gives no rows
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/generators.sql.out#L362-L367> `explode_outer(cast(null as array<int>))` gives one NULL row
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/generators.sql.out#L716-L721> `posexplode_outer(cast(null as array<int>))` gives one row `NULL, NULL`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/table-valued-functions.sql.out#L260-L264> `explode(array())` gives no rows
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/table-valued-functions.sql.out#L469-L474> `explode_outer(array())` gives one NULL row
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/unnest.sql.out#L43-L47> `UNNEST(cast(null as array<int>))` gives no rows
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/unnest.sql.out#L35-L39> `UNNEST(array())` gives no rows
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/unnest.sql.out#L51-L58> `UNNEST(array(10, 20, 30)) WITH ORDINALITY` numbers the rows 1 to 3, a `bigint`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/unnest.sql.out#L70-L77> `UNNEST(array(1, 2), array(10, 20, 30))` pads the shorter array with NULL
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/unnest.sql.out#L110-L123> `LATERAL UNNEST(xs, ys) WITH ORDINALITY`: no rows where both are empty; a NULL `xs` beside `array('f')` gives `NULL, f`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/unnest.sql.out#L126-L138> `LEFT JOIN LATERAL UNNEST(xs) ON true` gives one NULL row for an empty and for a NULL array


## spark-list-index: `element_at` is 1-based and counts back from the end; `[]` is 0-based; out of range raises (ANSI)


Engine: spark 4.3.0; area: nested; status: open; evidence: fuzz.


Verdict: `element_at(a, i)`: 1-based, negative from the end, 0 raises; out of range: raise (ANSI) or NULL

`element_at(a, i)` counts from 1 and a negative `i` from the end (`element_at([10, 20, 30], -1)` is 30). An index of 0 raises `INVALID_INDEX_OF_ZERO` in both modes. Past either end it raises `INVALID_ARRAY_INDEX_IN_ELEMENT_AT` under ANSI and is NULL without it; `try_element_at` gives NULL out of range, but raises `INVALID_INDEX_OF_ZERO` at 0 too.

`a[i]` counts from 0 and has no negative indexes: `a[5]` and `a[-1]` raise `INVALID_ARRAY_INDEX` under ANSI and are NULL without it. `get(a, i)` is 0-based and NULL out of range in both modes.

`size(NULL)` and `cardinality(NULL)` are NULL under ANSI and -1 without it (`spark.sql.legacy.sizeOfNull` follows ANSI); `array_size(NULL)` is NULL in both.

The writer's rendering of the reference's list element (`SparkDialect.list_element`) is `try_element_at` at the 1-based offset, or the negative one from the end.

The reference: `list_extract(l, i)` (reference-semantics.md, Nested) counts from 1, as DuckDB's does. `element_at` matches it for positive indexes; a writer guards 0 and out-of-range indexes.

Options: `list_indexing`, `raise_set`, [settings](../reference/types.Route.md#sverify.types.Route.settings).

Constructs: `element_at`, `a[i]`, [get](../reference/engines.Connection.md#sverify.engines.Connection.get), `try_element_at`, `size`, [cardinality](../reference/sql.Dialect.md#sverify.sql.Dialect.cardinality), `array_size`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: issues [\#2824](https://github.com/AlexanderNenninger/substrait-lean/issues/2824).

Provenance:

- 2026-11-05, docs, by Spark characterization session (#738): Spark's docs at tag v4.3.0.
  - <https://github.com/apache/spark/blob/v4.3.0/docs/sql-ref-ansi-compliance.md#L353-L372> `size`, `element_at` and `array_col[index]` under ANSI
- 2026-11-05, source-reading, by Spark characterization session (#738): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/collectionOperations.scala#L123-L150> `Size`: -1 for NULL when `legacySizeOfNull`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/collectionOperations.scala#L2840-L2970> `ElementAt`: index 0 raises `INVALID_INDEX_OF_ZERO`
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `array-index` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `array-index-zero` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `array-element-at-out` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `array-subscript-out` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `array-subscript-negative` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `array-size-null` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/array.sql.out#L178-L198> `element_at(array(1, 2, 3), 5)` raises `INVALID_ARRAY_INDEX_IN_ELEMENT_AT`, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/array.sql.out#L178-L183> the same is NULL with ANSI off
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/array.sql.out#L224-L240> `element_at(array(1, 2, 3), 0)` raises `INVALID_INDEX_OF_ZERO`, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/array.sql.out#L194-L203> and with ANSI off
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/array.sql.out#L413-L433> `array(1, 2, 3)[-1]` raises `INVALID_ARRAY_INDEX`, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/array.sql.out#L286-L291> the same is NULL with ANSI off
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/try_element_at.sql.out#L30-L35> `try_element_at(array(1, 2, 3), 4)` is NULL
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/try_element_at.sql.out#L38-L43> `try_element_at(array(1, 2, 3), -1)` is 3, counted from the end
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/try_element_at.sql.out#L2-L11> `try_element_at(array(1, 2, 3), 0)` raises `INVALID_INDEX_OF_ZERO` too
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/array.sql.out#L566-L571> `get(array(1, 2, 3), -1)` is NULL, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/array.sql.out#L510-L515> `size(arrays_zip(…, null, …))`, the size of a NULL array, is NULL, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/array.sql.out#L368-L373> the same is -1 with ANSI off
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/array.sql.out#L460-L465> `array_size(NULL)` is NULL
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 6326 of 6326 results as the fact says.

list_index\[0\]: 300 rows, `element_at(a, i)`, `a[i]`, `get(a, i)`, `try_element_at(a, i)`, `size(a)`, `array_size(a)`, 6326 of 6326 results as the fact says (raised: INVALID_ARRAY_INDEX 30, INVALID_ARRAY_INDEX_IN_ELEMENT_AT 28, INVALID_INDEX_OF_ZERO 92).

Spark 4.3.0, Java 21.0.12.1, Linux amd64, local\[2\], session time zone UTC. - in [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/fuzz.json) list_index\[0\] - 2026-12-05, probe, by session quantile-2983 (#2824, ruling 314) - in [`engines/spark/tests/test_spark_renderings.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/tests/test_spark_renderings.py) test_a_list_element_past_either_end_is_null: offsets -4 to 3 over NULL, empty and short lists equal the reference.


## spark-list-order: Arrays order element-wise with a NULL element lowest, in `<` and in sorts


Engine: spark 4.3.0; area: nested; status: open; evidence: fuzz.


Verdict: `list_null_order`: NULL element smallest, `[1, NULL] < [1, 2]` true; ascending sorts NULL list first

Arrays compare element by element, a shorter prefix first; a NULL element is smaller than any value and equal to another NULL. So `array(1, NULL) < array(1, 2)` is true (never NULL), `array(NULL) < array(0)` true, and `array(1, NULL) = array(1, NULL)` true. Ascending sorts put a NULL array first, then `[]`, `[NULL]`, `[1]`, `[1, NULL]`, `[1, 2]`; `min` and `max` of arrays follow the same order.

Inside an array, `sort_array` puts NULLs first ascending and last descending; `array_sort` puts them last.

The reference: `list_null_order`: NULL where a NULL element decides `<`, and `GREATEST` in `ORDER BY` (#207). Spark orders the NULL element lowest in both, so a writer refuses or rewrites list comparisons where an element may be NULL.

Options: `list_null_order`.

Rows of the choice tables: `list.order` `list_null_order` (list); `agg.order` `list_null_order` (list; evidence probe).

Constructs: `<`, `ORDER BY`, `min`, `max`, [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest), `sort_array`, `array_sort`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: issues [\#207](https://github.com/AlexanderNenninger/substrait-lean/issues/207).

Provenance:

- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `array-compare` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `array-sort-order` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `array-sort-order-desc` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `array-min-max` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `array-element-functions` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/selectExcept.sql.out#L467-L472> `array(1, 2, NULL, 4, 5) = array(1, 2, NULL, 4, 5)` is true (the row is kept)
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 8400 of 8400 results as the fact says.

list_order\[0\]: 300 rows, `a < b`, `a = b`, `a > b`, `greatest(a, b)`, `sort_array(a)`, `sort_array(a, false)`, `array_sort(a)`, 8400 of 8400 results as the fact says.

Spark 4.3.0, Java 21.0.12.1, Linux amd64, local\[2\], session time zone UTC. - in [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/fuzz.json) list_order\[0\] - 2026-11-29, probe, by session templates-opus (#2545 follow-up): Spark 4.3.0, ANSI, local\[1\]. - in [`engines/spark/probes/minmax_arrays.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/minmax_arrays.py) MIN and MAX of arrays: min(\[1, NULL\], \[1, 2\]) is \[1, NULL\] and max is \[1, 2\], grouped too; min(\[1, NULL\], \[1, 0\]) is \[1, NULL\]. Structs: the one with a NULL field is the MIN. A NULL element or field sorts lowest (LEAST), where the reference's agg.order is GREATEST.


## spark-nested-equality: Structs and arrays compare structurally, NULL fields equal


Engine: spark 4.3.0; area: nested; status: no-finding; evidence: probe.


Verdict: `=` on structs and arrays: structural, NULL fields and elements equal; ordered field by field

`named_struct('x', 1, 'y', NULL) = named_struct('x', 1, 'y', NULL)` is true, not NULL: struct and array equality treat NULL fields and elements as equal (the ordering's comparison). Structs order field by field with a NULL field lowest; grouping puts equal structs, NULL fields included, in one group. NaN fields and elements are equal to NaN.

The reference: Equality is structural, and list equality treats NULLs as equal, as grouping does (reference-semantics.md, "Equality for grouping" and Nested). Spark is native.

Options: `struct_equality`.

Constructs: `=`, `<=>`, `<`, `GROUP BY`, `ORDER BY`, `named_struct`, `array`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

Provenance:

- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `struct-equality` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `struct-group-order` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `array-compare` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `array-equality-nan` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/selectExcept.sql.out#L467-L472> `array(1, 2, NULL, 4, 5) = array(1, 2, NULL, 4, 5)` is true (the row is kept)
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/group-by.sql.out#L156-L164> `GROUP BY struct(a + 0.1 AS aa)`: the two rows whose field is NULL form one group (count 2)


## spark-opaque-carry: A binary or map column is carried unchanged through project, filter, join, sort, UNION ALL and LIMIT


Engine: spark 4.3.0; area: nested; status: decided; evidence: probe.


Verdict: values and types arrive as read; IS NULL is exact

A binary column and a map column read from a table arrive unchanged after a projection, a filter on another column, an inner join on another column, a sort on another column, a UNION ALL and a LIMIT: every value equal, NULL included, for the binary values b'ab', NULL, the empty value, one zero byte and a 1 MiB value, and the maps \[(a, 1)\], NULL, the empty map, \[('z', 0)\] and one of 1,000 entries (map\<string, int64\>). IS NULL is true exactly for the NULL rows.

The output types are binary and map\<string,bigint\>, the input's. PySpark returns a map as a dict, so entries were compared as sets; the order of a map's entries was not checked.

The reference: D67 (ruling 187): a column of a type the model does not read is opaque, carried and never read; the model holds an image of its value, and a well-kinded plan reads nothing from it. This fact is K7's evidence that the engine carries such a column unchanged.

Constructs: `project`, `filter`, `join`, `sort`, `UNION ALL`, `LIMIT`, `IS NULL`.

See: issues [\#1958](https://github.com/AlexanderNenninger/substrait-lean/issues/1958).

Provenance:

- 2026-11-20, probe, by types-casts session (pyspark 4.3.0 local\[1\] in Python 3.12, macOS arm64, a DataFrame of schema 'id long, b binary, m map\<string,long\>'), for ruling 187 K7: Probe: id 1..5 with the binary and map values listed in the description, joined with u(id, x) on id.
  - `SQL as for DuckDB` gives `all six operations: every row equal to the input row (by id); IS NULL true only for id 2`


# aggregates


## spark-avg-double: `AVG` of doubles: plain sum by the count


Engine: spark 4.3.0; area: aggregates; status: open; evidence: fuzz.


Verdict: plain sum / n

`AVG(DOUBLE)` keeps a sum and a count and returns `Divide(sum, count, LEGACY)`, NULL for a count of 0. The sum is spark-sum-double's.

`avg` of 1e16, 1, -1e16, 1 is 0.25 after a shuffle into one partition and 0.5 into three; of `FLOAT` it returns `DOUBLE`.

The reference: `AggFn.avg` is `floatAvgCR` (D25): the exact sum of the doubles divided by the count, rounded once; non-finite values as for `SUM`. NULL without values. An engine's sum divided by n is within the plan's bound (`sum_order`, `StdModel.epsilon_avg_cr`).

Options: `sum_order`.

Constructs: `avg`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: issues [\#54](https://github.com/AlexanderNenninger/substrait-lean/issues/54), [\#85](https://github.com/AlexanderNenninger/substrait-lean/issues/85), [\#1608](https://github.com/AlexanderNenninger/substrait-lean/issues/1608).

Provenance:

- 2026-11-03, source-reading, by coordinator subagent of session local_974f7865 (aggregate-algorithms research): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/aggregate/Average.scala#L102-L126>
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `sum-double-order-1` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `sum-double-order-3` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `sum-float` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `empty-aggregates` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/aggregates_part1.sql.out#L270-L276> `avg` of four doubles near 1e8 is 1.00000005E8, a `double`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/aggregates_part1.sql.out#L210-L215> `avg(CAST(NULL AS DOUBLE))` over three rows is NULL
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/aggregates_part1.sql.out#L226-L231> `avg` of a NaN double is NaN
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/aggregates_part1.sql.out#L320-L325> `regr_avgy` over a `FLOAT` column `b` returns a `double`
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 2880 of 2880 results as the fact says.

It exercises avg of doubles as the target's sum over the count.

aggregates\[0\]: 300 rows, `sum(x)`, `avg(x)`, `max(x)`, `min(x)`, 2880 of 2880 results as the fact says.

Spark 4.3.0, Java 21.0.12.1, Linux amd64, local\[2\], session time zone UTC. - in [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/fuzz.json) aggregates\[0\] - 2026-11-19, manual-repro, by track A's Lean worker (#1608 12b-1, D35 amended 2026-11-19), pyspark local session on homelab (x86-64 Linux), homelab-run 1119-012139-7628ee: Exactness on small integers: where every value is an integer-valued double and the magnitudes sum to at most 2^53, the engine's sum is the exact sum and its mean the exact mean rounded once (python/tests/\_int_sums.py's cases, 18 passed). Spark's sum_order is ANY, which the core proves exact on such values (FloatSums.int_exact); this records the engine's agreement. - in [`engines/spark/tests/test_spark_int_sums.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/tests/test_spark_int_sums.py) avg(x) of DoubleType over the same inputs: the exact mean rounded once in every case


## spark-avg-int: `AVG` of integers is a `DOUBLE`, summed in double


Engine: spark 4.3.0; area: aggregates; status: open; evidence: fuzz.


Verdict: `avg_int_result`: `DOUBLE`; the sum is a double, so 64-bit inputs lose digits

`avg` of any integer type returns `DOUBLE`, and its running sum is a `DOUBLE` too: `avg(9007199254740993, 9007199254740993)` is 9007199254740992.0, and `avg` of two `BIGINT` maxima is 9.223372036854776E18 without an overflow. No values give NULL.

The reference: `avg` of `i64` returns `i64` in Substrait; the reference follows the declared output type (`avg_int_result`, \#209). Spark's double result needs a cast back, which may be off where the sum passes 2⁵³; `sverify_spark.dialect` computes the average exactly from a `DECIMAL(38,0)` sum.

Options: `avg_int_result`, `empty_group_aggregates`.

Rows of the choice tables: `agg.isum` `avg_int_result` (i64); `agg.isum` `avg_int_result` (i8, i16, i32; evidence probe).

Constructs: `avg`, `mean`, `try_avg`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: issues [\#209](https://github.com/AlexanderNenninger/substrait-lean/issues/209).

Provenance:

- 2026-11-05, source-reading, by Spark characterization session (#738): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/aggregate/Average.scala#L72-L84> `resultType` and `sumDataType`: `DoubleType` for every non-decimal input
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `avg-int` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `avg-int-large` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `avg-int-small` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `tinyint-sum-overflow` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `empty-aggregates` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/aggregates_part1.sql.out#L2-L7> `avg` of an `INT` column is the `double` 1.5
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/group-by.sql.out#L167-L173> `AVG(a)` of an `INT` column with NULLs is 2.142857142857143, a `double`; NULLs skipped
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/aggregates_part1.sql.out#L186-L191> `avg` of `INT` NULLs only is NULL, typed `double`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/aggregates_part1.sql.out#L194-L199> `avg` of `BIGINT` NULLs only is NULL, typed `double`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/try_aggregates.sql.out#L242-L247> `try_avg` of the `BIGINT` maximum and 1 is 4.6116860184273879E18, a `double`, with no overflow under ANSI: the running sum is a double
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/try_aggregates.sql.out#L184-L189> the same with ANSI off
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 164 of 164 results as the fact says.

int_sums\[2\]: 300 rows, `avg(x)`, 164 of 164 results as the fact says.

Spark 4.3.0, Java 21.0.12.1, Linux amd64, local\[2\], session time zone UTC. - in [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/fuzz.json) int_sums\[2\]


## spark-collect-empty: `collect_list` and `array_agg` of no values give `[]`, not NULL


Engine: spark 4.3.0; area: aggregates; status: shimmed; evidence: probe.


Verdict: No values (no rows, NULLs only, a FILTER that keeps none, a window frame of NULLs): `[]`; [string_agg](../reference/sql.Dialect.md#sverify.sql.Dialect.string_agg) of none is NULL; NULLs are skipped (`SKIP`, the reference's)

`collect_list(x)` and `array_agg(x)` skip NULLs, and give `[]` where no value is left: over no rows, over NULLs only, grouped (a group of NULLs), under `FILTER (WHERE false)` and as a window over a partition of NULLs. `collect_list(x) IS NULL` is false there and `size` is 0.

`string_agg(s, ',')` of no values is NULL.

The aggregate is `Collect`, whose `defaultResult` is the empty array and which is not nullable; `update` skips a NULL value.

`collect_list` and `array_agg` skip NULLs (`Collect.update` appends only a non-NULL value), as the reference's `array_agg` does (`agg_nulls` SKIP, D78).

The reference: The reference's `array_agg` of no values is NULL (`AggFn.apply`); `ZERO`, the empty fold's value, is Spark's `[]` (ruling 316). Spark's table states `(agg.list, empty_group_aggregates) = ZERO`, and the checker's engine plan writes NULL through a count (`AggShimKind.collect`, row `collect_nulls_empty`), which every route to Spark's writer reads (`writer_plan`, \#2971). \#2824 S5.

Options: `empty_group_aggregates`, `agg_nulls`.

Rows of the choice tables: `agg.list` `empty_group_aggregates` (any); `agg.list` `agg_nulls` (any).

Constructs: `collect_list`, `array_agg`, [string_agg](../reference/sql.Dialect.md#sverify.sql.Dialect.string_agg).

Settings: `{"spark.sql.ansi.enabled": [true]}`.

Provenance:

- 2026-11-30, source-reading, by \#2824 S5 session: Read at tag v4.3.0.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/aggregate/collect.scala#L52-L57> `Collect`: [nullable](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.nullable) is false and `defaultResult` is `Literal.create(Array(), dataType)`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/aggregate/collect.scala#L65-L73> `update` appends only a non-NULL value
- 2026-11-30, probe, by \#2824 S5 session: Observed: no rows \[\], NULLs only \[\], grouped (1, \[\], \[\]) (2, \[5\], \[5\]), FILTER false \[\], IS NULL false and size 0, window \[\] \[\] \[5\], string_agg of none NULL. Run on homelab with pyspark 4.3.0, `local[2]`, `spark.sql.ansi.enabled` true (homelab-run 1130-013137-f68440, at main d4f84099e).
  - in [`engines/spark/probes/collect_empty_and_sorted_pick.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/collect_empty_and_sorted_pick.py)


## spark-corr: `CORR`: shared Welford state; NULL for one pair or zero variance


Engine: spark 4.3.0; area: aggregates; status: open; evidence: fuzz.


Verdict: ck / sqrt(xMk · yMk); NULL as in the reference; no clamp

One shared Welford state (`ck`, `xMk`, `yMk`); the result is `ck / sqrt(xMk * yMk)`. One pair is NULL (NaN under `spark.sql.legacy.statisticalAggregate`); `xMk == 0` or `yMk == 0` is NULL. Not clamped to \[-1, 1\].

If `xMk * yMk` underflows to 0 with neither side 0, the division raises under ANSI mode (the 4.x default) and gives NULL otherwise.

The probes: one pair gives NULL (NaN with `spark.sql.legacy.statisticalAggregate`), a constant side NULL, in both ANSI modes.

Probed: `CORR(x, 2x)` is 1.0 for {4, 7, 13, 16} shifted by up to 1e12; a constant side or one pair is NULL, a NaN input NaN.

The reference: `AggFn.corr` (`corrOf`): NULL for fewer than two pairs, or for a side whose values are all equal; else the co-deviation sum by the square root of the product of the two squared-deviation sums. It is not clamped to \[-1, 1\]. Engines may differ in the last bits (#54) until \#85 bounds the error.

Options: `stat_algo`, `stat_degenerate`.

Rows of the choice tables: `agg.stat` `stat_algo` (fp64); `agg.stat` `stat_algo` (i64, decimal; evidence probe); `agg.stat` `stat_degenerate` (fp64); `agg.stat` `stat_degenerate` (i64, decimal; evidence probe).

Constructs: `corr`.

Settings: `{"spark.sql.ansi.enabled": [true, false], "spark.sql.legacy.statisticalAggregate": [false, true]}`.

See: upstream ledger [ST-3](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/facts/spec-gaps.md#ST-3); issues [\#54](https://github.com/AlexanderNenninger/substrait-lean/issues/54), [\#85](https://github.com/AlexanderNenninger/substrait-lean/issues/85).

Provenance:

- 2026-11-03, source-reading, by coordinator subagent of session local_974f7865 (aggregate-algorithms research): Read at tag v4.3.0 (commit 98bc0212). Inferred, not run: the underflow case, from `DivModLike` in arithmetic.scala.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/aggregate/Corr.scala#L85-L95>
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/aggregate/Corr.scala#L63-L83>
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/aggregate/Corr.scala#L137-L144>
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `var-one` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `var-one-legacy` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `var-types` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `corr-degenerate` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `corr-one-pair` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off. No input file sets spark.sql.legacy.statisticalAggregate, so every case runs with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/aggregates_part1.sql.out#L352-L357> `corr(b, a)` of a `FLOAT` and an `INT` column returns the `double` 0.1396345165178734
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/linear-regression.sql.out#L62-L68> `corr(y, x)` of a group with no complete pair is NULL
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/linear-regression.sql.out#L320-L326> `corr` with a constant x side (1, 1, 1) is NULL
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/linear-regression.sql.out#L329-L335> `corr` with a constant y side is NULL
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/window.sql.out#L519-L568> windowed `corr(val, val_long)`: NULL over one pair (cate b, val 1) and over two pairs with a constant side (cate a, val 1); 1.0 over three pairs
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 204 of 204 results as the fact says.

covar_corr\[1\]: 300 rows, `corr(x, y)`, 204 of 204 results as the fact says.

Spark 4.3.0, Java 21.0.12.1, Linux amd64, local\[2\], session time zone UTC. - in [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/fuzz.json) covar_corr\[1\] - 2026-11-07, probe, by sverify_dev.probe_statistics (statistics evidence session for \#918 Part B and D30), pyspark 4.3.0 local\[2\], Java 21, macOS arm64, `spark.sql.ansi.enabled` true and false (same results): shift-0 … shift-1e+12: {4, 7, 13, 16} + s for s in 0, 1e6, 1e8, 1e9, 1e12, y = 2x. - in [`python/tools/sverify_dev/probe_statistics.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/probe_statistics.py) - `SELECT var_samp(x) AS var_samp, var_pop(x) AS var_pop, stddev_samp(x) AS stddev_samp, stddev_pop(x) AS stddev_pop, covar_samp(x, y) AS covar_samp, covar_pop(x, y) AS covar_pop, corr(x, y) AS corr FROM (VALUES (CAST(1000000000004.0 AS DOUBLE), CAST(2000000000008.0 AS DOUBLE)), (CAST(1000000000007.0 AS DOUBLE), CAST(2000000000014.0 AS DOUBLE)), (CAST(1000000000013.0 AS DOUBLE), CAST(2000000000026.0 AS DOUBLE)), (CAST(1000000000016.0 AS DOUBLE), CAST(2000000000032.0 AS DOUBLE))) AS t(x, y)` gives `corr 1.0` - `SELECT var_samp(x) AS var_samp, var_pop(x) AS var_pop, stddev_samp(x) AS stddev_samp, stddev_pop(x) AS stddev_pop, covar_samp(x, y) AS covar_samp, covar_pop(x, y) AS covar_pop, corr(x, y) AS corr FROM (VALUES (CAST(1.0 AS DOUBLE), CAST(5.0 AS DOUBLE)), (CAST(2.0 AS DOUBLE), CAST(5.0 AS DOUBLE)), (CAST(3.0 AS DOUBLE), CAST(5.0 AS DOUBLE))) AS t(x, y)` gives `NULL` - `SELECT var_samp(x) AS var_samp, var_pop(x) AS var_pop, stddev_samp(x) AS stddev_samp, stddev_pop(x) AS stddev_pop, covar_samp(x, y) AS covar_samp, covar_pop(x, y) AS covar_pop, corr(x, y) AS corr FROM (VALUES (CAST(3.0 AS DOUBLE), CAST(6.0 AS DOUBLE))) AS t(x, y)` gives `NULL` - `SELECT var_samp(x) AS var_samp, var_pop(x) AS var_pop, stddev_samp(x) AS stddev_samp, stddev_pop(x) AS stddev_pop, covar_samp(x, y) AS covar_samp, covar_pop(x, y) AS covar_pop, corr(x, y) AS corr FROM (VALUES (CAST(1.0 AS DOUBLE), CAST(1.0 AS DOUBLE)), (CAST('NaN' AS DOUBLE), CAST(2.0 AS DOUBLE)), (CAST(2.0 AS DOUBLE), CAST(3.0 AS DOUBLE))) AS t(x, y)` gives `NaN`


## spark-covar: `COVAR_*`: Welford co-moment, Chan merge


Engine: spark 4.3.0; area: aggregates; status: open; evidence: fuzz.


Verdict: Welford co-moment; Chan merge

`ck += dx * (y - newYAvg)`; partial states merge as `ck.l + ck.r + dx * dyN * n1 * n2`. No pairs is NULL; the sample covariance of one pair is NULL (NaN under `spark.sql.legacy.statisticalAggregate`).

The probes: one pair gives NULL for `covar_samp` and 0.0 for `covar_pop` (NaN for `covar_samp` with `spark.sql.legacy.statisticalAggregate`); a constant side 0.0; `BIGINT` and decimal inputs are cast to `DOUBLE`.

Probed: `COVAR_SAMP(x, 2x)` 60 and `COVAR_POP` 45 for {4, 7, 13, 16} shifted by up to 1e12.

The writer's rendering of [pair](../reference/sql.Dialect.md#sverify.sql.Dialect.pair) (`SparkDialect.pair`) is `CASE WHEN a IS NULL OR b IS NULL THEN NULL ELSE array(a, b) END`, since `array` keeps a NULL element and the writer counts the pairs and reads a side's `MIN` and `MAX`.

The reference: `AggFn.cov` (`covOf`) is two-pass: the two means, then the products of the deviations added in list order from +0.0, by n or n - 1. No pairs is NULL, and so is a sample of one pair. Engines may differ in the last bits (#54) until \#85 bounds the error.

Options: `stat_algo`.

Rows of the choice tables: `agg.stat` `stat_algo` (fp64); `agg.stat` `stat_algo` (i64, decimal; evidence probe).

Constructs: `covar_samp`, `covar_pop`.

Settings: `{"spark.sql.ansi.enabled": [true, false], "spark.sql.legacy.statisticalAggregate": [false, true]}`.

See: issues [\#54](https://github.com/AlexanderNenninger/substrait-lean/issues/54), [\#85](https://github.com/AlexanderNenninger/substrait-lean/issues/85), [\#2824](https://github.com/AlexanderNenninger/substrait-lean/issues/2824).

Provenance:

- 2026-11-03, source-reading, by coordinator subagent of session local_974f7865 (aggregate-algorithms research): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/aggregate/Covariance.scala#L77-L84>
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `var-one` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `var-one-legacy` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `var-types` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `corr-degenerate` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `corr-one-pair` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off. No input file sets spark.sql.legacy.statisticalAggregate, so every case runs with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/aggregates_part1.sql.out#L344-L349> `covar_pop(b, a)` and `covar_samp(b, a)` of `FLOAT` and `INT` columns return `double`s 653.6289553875104 and 871.5052738500139
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/window.sql.out#L519-L568> windowed `covar_pop(val, val_long)` of `INT` and `BIGINT`: a `double`, 0.0 for one pair or a constant side, NULL with no complete pair (cate b, val 1)
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 408 of 408 results as the fact says.

covar_corr\[0\]: 300 rows, `covar_samp(x, y)`, `covar_pop(x, y)`, 408 of 408 results as the fact says.

Spark 4.3.0, Java 21.0.12.1, Linux amd64, local\[2\], session time zone UTC. - in [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/fuzz.json) covar_corr\[0\] - 2026-11-07, probe, by sverify_dev.probe_statistics (statistics evidence session for \#918 Part B and D30), pyspark 4.3.0 local\[2\], Java 21, macOS arm64, `spark.sql.ansi.enabled` true and false (same results): shift-0 … shift-1e+12: {4, 7, 13, 16} + s for s in 0, 1e6, 1e8, 1e9, 1e12, y = 2x. - in [`python/tools/sverify_dev/probe_statistics.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/probe_statistics.py) - `SELECT var_samp(x) AS var_samp, var_pop(x) AS var_pop, stddev_samp(x) AS stddev_samp, stddev_pop(x) AS stddev_pop, covar_samp(x, y) AS covar_samp, covar_pop(x, y) AS covar_pop, corr(x, y) AS corr FROM (VALUES (CAST(1000000000004.0 AS DOUBLE), CAST(2000000000008.0 AS DOUBLE)), (CAST(1000000000007.0 AS DOUBLE), CAST(2000000000014.0 AS DOUBLE)), (CAST(1000000000013.0 AS DOUBLE), CAST(2000000000026.0 AS DOUBLE)), (CAST(1000000000016.0 AS DOUBLE), CAST(2000000000032.0 AS DOUBLE))) AS t(x, y)` gives `covar_samp 60.0, covar_pop 45.0` - `SELECT var_samp(x) AS var_samp, var_pop(x) AS var_pop, stddev_samp(x) AS stddev_samp, stddev_pop(x) AS stddev_pop, covar_samp(x, y) AS covar_samp, covar_pop(x, y) AS covar_pop, corr(x, y) AS corr FROM (VALUES (CAST(3.0 AS DOUBLE), CAST(6.0 AS DOUBLE))) AS t(x, y)` gives `covar_samp NULL, covar_pop 0.0` - 2026-12-05, probe, by session quantile-2983 (#2824, ruling 314) - in [`engines/spark/tests/test_spark_renderings.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/tests/test_spark_renderings.py) test_a_pair_with_a_null_part_is_left_out: cov and corr equal the reference where a side differs, or is infinite, only beside a NULL.


## spark-first-last: `first`, `last`, `any_value`, [mode](../reference/sql.Dialect.md#sverify.sql.Dialect.mode), `min_by`/`max_by` take a row that depends on the partitioning


Engine: spark 4.3.0; area: aggregates; status: no-finding; evidence: probe.


Verdict: `tie_pick`: input order within a partition, partitions in completion order; [mode](../reference/sql.Dialect.md#sverify.sql.Dialect.mode) any of the tie

`first(x)` and `last(x)` take the first and last row in the order the rows reach the aggregate, NULL included unless `ignoreNulls` is true (`first(x, true)`). Over one partition that is input order; after a shuffle it is the order of the partitions' rows, which Spark documents as non-deterministic (over a 3-partition `range(0, 1000)` they gave 279 and 635). `min_by(v, k)` and `max_by(v, k)` take the row with the least or greatest `k`, among ties the last one seen in the probes (`b` and `d`); they skip NULL keys.

`mode(x)` returns one of the most frequent values, any of a tie (`maxBy` over a hash map); `mode(x, true)` the lowest; `mode() WITHIN GROUP (ORDER BY x DESC)` the highest. NULLs are skipped.

`collect_list`, `array_agg`, [string_agg](../reference/sql.Dialect.md#sverify.sql.Dialect.string_agg) and `listagg` keep the order the rows arrive in, NULLs skipped (3, 1, 2 in input order; a different order after a shuffle); `listagg(...) WITHIN GROUP (ORDER BY ...)` sorts. `collect_set` has no stated order.

The reference: `tie_pick`: any row of the group (each measure may take its own); `tie_order`: any order for [string_agg](../reference/sql.Dialect.md#sverify.sql.Dialect.string_agg) and `array_agg`. Every Spark choice is allowed.

Options: `tie_pick`, `tie_order`, `parallel_nondeterminism`.

Rows of the choice tables: `agg.pick` `tie_pick` (any); `agg.first` `tie_pick` (any); `agg.seq` `tie_order` (any); `agg.list` `tie_order` (any).

Constructs: `first`, `last`, `any_value`, `first_value`, `min_by`, `max_by`, [mode](../reference/sql.Dialect.md#sverify.sql.Dialect.mode), `collect_list`, `array_agg`, [string_agg](../reference/sql.Dialect.md#sverify.sql.Dialect.string_agg), `listagg`, `collect_set`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

Provenance:

- 2026-11-05, source-reading, by Spark characterization session (#738): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/aggregate/Mode.scala#L170-L190> `eval`: `maxBy(_._2)` over the counts, or by `(count, key)` when ordered
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/aggregate/Mode.scala#L236-L240> the docs: any of the tied values unless [deterministic](../reference/types.Route.md#sverify.types.Route.deterministic)
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `first-last` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `first-partitions` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `arg-min-max` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe [mode](../reference/sql.Dialect.md#sverify.sql.Dialect.mode) in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `collect-order` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `collect-partitions` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/group-by.sql.out#L973-L982> `collect_list` and `array_agg` of (1), (2), (1) give \[1,2,1\], the input order of one VALUES partition
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/listagg.sql.out#L20-L27> `listagg(col2)` without WITHIN GROUP: the test checks only lengths and letter counts, not order; NULLs skipped, a group of NULLs gives NULL
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/listagg.sql.out#L112-L117> `listagg(col1) WITHIN GROUP (ORDER BY col2)` sorts: aabb
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/mode.sql.out#L28-L33> `mode(salary)` over 17 distinct salaries returns 10563, one of the tie
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/mode.sql.out#L85-L90> `mode(col, true)` over -10, 0, 10 returns the lowest, -10 (`mode(col)` gives 0)
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/mode.sql.out#L213-L221> `mode() WITHIN GROUP (ORDER BY salary)` gives the lowest of the tie, 5186, and `ORDER BY salary DESC` the highest, 11798
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/mode.sql.out#L190-L198> [mode](../reference/sql.Dialect.md#sverify.sql.Dialect.mode) of NULLs only is NULL


## spark-first-last-rendering: [pick](../reference/sql.Dialect.md#sverify.sql.Dialect.pick): `first(v, true)`, and the sorted list's end without NULLs


Engine: spark 4.3.0; area: aggregates; status: shimmed; evidence: probe.


Verdict: The rendering gives the reference's first and last non-NULL value, and NULL for a group of only NULLs and for no rows, on every case probed

What `SparkDialect.pick` writes for `AggFn.pick`: without a sort, `first(v) FILTER (WHERE keep)` (and `last`); with one, the end of `collect_list(…) FILTER (WHERE keep)` sorted by the keys (`try_element_at` of `array_sort`). `keep` is the measure's filter in the checker's plan, which skips the NULLs (`AggShimKind.nulls`). Spark's `first` and `last` keep a NULL (spark-first-last), so the writer writes the filter as the aggregate's `FILTER`, not as a NULL mask (ruling 347).

The reference: `AggFn.pick`: the first or last of the measure's values in its sort order, NULLs skipped (`Measure.inputs`, D78); NULL for no values.

Options: `agg_nulls`.

Rows of the choice tables: `agg.first` `agg_nulls` (any).

Constructs: `first`, `last`, `ignoreNulls`, `array_sort`, `try_element_at`.

See: issues [\#2824](https://github.com/AlexanderNenninger/substrait-lean/issues/2824), [\#2902](https://github.com/AlexanderNenninger/substrait-lean/issues/2902).

Provenance:

- 2026-11-30, probe, by session parity-2539 (#2824 F3, rulings 329 and 330): Spark 4.3.0 (Python), macOS arm64.
  - in [`engines/spark/tests/test_spark_first_nulls.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/tests/test_spark_first_nulls.py) Groups with NULLs before and after the first value in the order, a group of only NULLs (NULL), a group with one value among NULLs (unordered `first` and `last`), first and last in both directions, and an ungrouped first over no rows (NULL), against the reference (`lean_rows`).
- 2026-12-05, probe, by session suspicious-matsumoto (ruling 347, \#2902; homelab-run 1205-132627-b19cb6): Spark 4.3.0 (Python, uv.lock), Linux x86_64 (homelab).
  - in [`engines/spark/tests/test_spark_first_nulls.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/tests/test_spark_first_nulls.py) As before, plus a user's filter beside the NULLs on ordered and unordered first and last, against the reference (`lean_rows`).


## spark-mode: [mode](../reference/sql.Dialect.md#sverify.sql.Dialect.mode) returns one of the most frequent values


Engine: spark 4.3.0; area: aggregates; status: open; evidence: fuzz.


Verdict: a most frequent value, NULLs skipped, NaN one value and ±0 one value; of tied values any one, or the lowest with `mode(v, true)` (spark-first-last)

`mode(v)` gives one of the group's most frequent non-NULL values, and NULL without values. NaN counts as one value and -0.0 and 0.0 as one, as in grouping (spark-nan-equality); the sign of the zero it returns is not checked.

Of values that tie for most frequent, `mode(v)` returns any one: Spark counts the values in a map per partition and merges the maps, so the pick may depend on the partitioning. `mode(v, true)` returns the lowest of the tied values and `mode() WITHIN GROUP (ORDER BY v DESC)` the highest (spark-first-last, from the source and Spark's own `mode.sql` tests: -10 of -10, 0, 10); sverify writes `mode(v, true)` for a `MODE` sorted by its own value.

The reference: `MODE` (#53): the most frequent value, and of the values that tie, the first in the measure's sort order; without a sort every value ties on order, so the pick among tied values is open.

Options: `tie_pick`.

Constructs: [mode](../reference/sql.Dialect.md#sverify.sql.Dialect.mode).

Settings: `{"spark.sql.ansi.enabled": [true]}`.

Provenance:

- 2026-11-29, fuzz, by Claude session for \#2540 (S3b/P3), quantile_probe.py on homelab, job 1129-143935-daa15a: 400 random groups per type (double, int64, string), each of 0, 1, 2, 3, 4, 5, 7, 10, 26 or 50 rows plus one NULL, about 10 % NULLs; the doubles draw from NaN, ±0.0, ±inf, ±1.0, 2.5, ±1e308, 5e-324 and the integers −5 to 5. Twelve fractions q: 0, 0.001, 0.1, 0.25, 0.3, 0.333, 0.5, 0.6, 0.75, 0.9, 0.999, 1. Each result is compared with a Python model of the reference (core/Sverify/Core/Aggregate.lean): `discIndex` (the value at ⌈n·q⌉, at least the first, of the sorted non-NULL values, NaN greatest, one zero), `contAllowed` (the value at the exact position or any double between its neighbours) and the modes (the most frequent values, NaN one value, ±0 one value).
  - Spark 4.3.0, local session (SPARK_CONF: ANSI on), the table repartitioned over 3 partitions, `SELECT g, mode(v) FROM t GROUP BY g`: 0 of 400 groups each of doubles, int64 and strings returns a value that is not one of the modes (NULL for a group without values).


## spark-nonfinite-aggregates: Aggregates of ±inf and NaN: IEEE results, no raise


Engine: spark 4.3.0; area: aggregates; status: open; evidence: fuzz.


Verdict: `sum(inf, -inf)` NaN; `variance(inf, 1)` NaN; `sum(1e308, 1e308)` +inf; NaN propagates

`sum` and `avg` of inf and -inf are NaN; `variance` and `stddev` of a set with an infinity are NaN; `sum(1e308, 1e308)` and `avg` are +inf, while `variance(1e308, 1e308)` is 0.0. A NaN input makes `sum`, `avg`, `variance` NaN; `min` skips it (it sorts last) and `max` returns it. None of this raises under ANSI.

`COVAR_*` and `CORR` follow `variance`: a NaN or ±inf input makes them NaN, under ANSI too.

`var_samp`, `var_pop`, `stddev_*`, `covar_*` and `corr` of values holding `+inf` or `-inf` in `x` are NaN, with `spark.sql.ansi.enabled` true and false: the NaN is `nan_creation`'s (the reference raises, D37). An infinity only in `y` leaves `var_samp(x)` finite and makes `covar_*` and `corr` NaN; a single `inf` alone gives a null sample moment and `corr`. Grouped, only the group holding the infinity is NaN.

`quantile_cont` and `median` over values holding both `-inf` and `+inf` give NaN at a fraction between the two infinite neighbours: the NaN is `nan_creation`'s (the reference raises, D37).

A variance, deviation or covariance of finite doubles whose correctly rounded value overflows is `+inf` (`var_pop`, `var_samp`, `stddev_pop`, `covar_pop`, `covar_samp` of \[1e200, -1e200\], ungrouped and grouped), where the reference raises (`AggFn.infAgg`, \#1601). `corr` of the same values is NaN, `inf / inf`: its exact value, 1, is finite, so `float_overflow` does not apply to it, and outside `Stat.fits` (values above 2³⁹⁸) `StatProps` allows any double.

The reference: `nan_creation`: raise (#257); a statistical aggregate of ±inf raises (`nan_creation`); a sum past the largest double raises (#575). ST-3 and ST-5 record that Substrait leaves both open. Spark needs guards.

Options: `nonfinite_aggregates`, `nan_creation`, `float_overflow`.

Rows of the choice tables: `agg.fsum` `nan_creation` (fp64); `agg.fsum` `nan_creation` (fp32; evidence probe); `agg.fsum` `float_overflow` (fp64); `agg.fsum` `float_overflow` (fp32; evidence probe); `agg.var` `nan_creation` (fp64; evidence probe); `agg.stat` `nan_creation` (fp64; evidence probe); `agg.quant` `nan_creation` (fp64; evidence probe); `agg.var` `float_overflow` (fp64); `agg.stat` `float_overflow` (fp64).

Constructs: `sum`, `avg`, `variance`, `stddev`, `min`, `max`, `median`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: issues [\#257](https://github.com/AlexanderNenninger/substrait-lean/issues/257), [\#575](https://github.com/AlexanderNenninger/substrait-lean/issues/575).

Provenance:

- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `sum-double-nonfinite` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `sum-double-inf` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `sum-double-nan` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `sum-double-overflow` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/aggregates_part1.sql.out#L218-L223> `sum` of NaN is NaN, no error under ANSI
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/aggregates_part1.sql.out#L226-L231> `avg` of NaN is NaN
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/aggregates_part1.sql.out#L234-L240> `avg(1, Infinity)` is Infinity and `var_pop` NaN
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/aggregates_part1.sql.out#L252-L258> `avg(Infinity, Infinity)` is Infinity and `var_pop` NaN
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/aggregates_part1.sql.out#L261-L267> `avg(-Infinity, Infinity)` is NaN and `var_pop` NaN
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 820 of 820 results as the fact says.

nonfinite\[0\]: 300 rows, `sum(x)`, `avg(x)`, `max(x)`, `min(x)`, `var_samp(x)`, 820 of 820 results as the fact says.

 and corr null, the population moments NaN - 2026-11-15, manual-repro, by session optimistic-hopper-2d1785 (±∞ aggregate cleanup, PR 2), probe scripts pq.py, pq2.py (Polars), spq3.py (Spark on homelab-run) - Spark 4.3.0 local\[2\], ANSI on: `percentile_cont(p) WITHIN GROUP (ORDER BY x)` of \[-inf, +inf\] at p = 0.25, 0.5, 0.75 is NaN (-inf at 0.0, +inf at 1.0); of \[-inf, 1\] NaN at 0.25, 0.5, 0.75 and 1 at 1.0; of \[-inf, 1, +inf\]: NaN at 0.25, 1 at 0.5, +inf at 0.75; of \[-inf, 0, +inf, 5\]: NaN, 2.5, +inf; of \[1, +inf\]: +inf. The same `lo + (hi − lo)·w` as Polars (Spark 4.0.1 gives -inf, not NaN, at \[-inf, 1\], so the interpolation changed between 4.0 and 4.3). - 2026-11-23, probe, by lean-c session (#1601), pyspark 4.3.0 local session, Java 21, macOS arm64: Probed for the agg.var and agg.stat float_overflow rows (#1601). - `SELECT var_pop(x), var_samp(x), stddev_pop(x), covar_pop(x, x), covar_samp(x, x), corr(x, x) FROM VALUES (CAST(1e200 AS DOUBLE)), (CAST(-1e200 AS DOUBLE)) AS t(x), and GROUP BY a constant key` gives `(inf, inf, inf, inf, inf, NaN); grouped: (1, inf, inf, NaN)`


## spark-quantile: `percentile_cont` and `median` interpolate linearly; `percentile_disc` takes the lower value, as a double


Engine: spark 4.3.0; area: aggregates; status: open; evidence: fuzz.


Verdict: `quantile_interp`: `cont` linear at (n - 1)·p; `disc` the value at ⌈n·p⌉, returned as `DOUBLE`

`median`, `percentile(x, p)` and `percentile_cont(p) WITHIN GROUP (ORDER BY x)` interpolate linearly at position (n - 1)·p: over 1, 2, 3, 10 the median is 2.5 and `p = 0.25` 1.75. `percentile_disc(p)` takes the first value whose cumulative share reaches p (1 at 0.25, 2 at 0.26 over 1, 2, 3, 4). All three return `DOUBLE`, for integer and decimal inputs too (`median` of two `DECIMAL(10,2)` is 1.675 as a double). `percentile_approx` is approximate and returns the input type.

NULLs are skipped; NaN sorts last (spark-nan-order). The fraction must be a constant. Under `spark.sql.legacy.percentileDiscCalculation` (off by default) `percentile_disc` picks other values.

The interpolation is `lo + (position − ⌊position⌋)·(hi − lo)` in doubles (`getPercentile`): of 0.4 and 1.697 at 0.3, `percentile_cont` is 0.7891000000000001, an ulp above the exact interpolation rounded once (0.7891). `hi − lo` can overflow for neighbours of opposite sign near the double's range.

With an infinite or overflowing difference, `lo + (hi − lo)·w` is NaN where `lo` is -inf and `hi` is greater (`hi − lo` is +inf, and `-inf + inf·w` is NaN), and +inf where `hi − lo` overflows to +inf (`[-1e308, 1e308]` gives +inf at 0.25, 0.5 and 0.75): neither is a double between the neighbours, so the engine's behaviour is `LINEAR_DIFF`, a value between them, a NaN or +inf, each only on neighbours that make it (`contDiffExtra`).

Like DuckDB, the position `(n − 1)·q` is computed in doubles, so where the exact position is whole and its double is not (n = 26, q = 0.28), the engine interpolates toward the next value with a weight near 1e-15: with neighbours 1.0 and 1e300 the result is 8.9e284 where the exact position holds 1.0. The result then lies between the group's minimum and maximum but not between the model's neighbours; `LINEAR_DIFF` takes the neighbours of the double position (`contNeighboursD`), which admits it.

The reference: `quantile_disc` takes a value of the input, of its type; `quantile_cont` any double between the neighbours (`contAllowed`). Spark's positions match; `percentile_disc` of integers and decimals needs a cast back to the input type, exact for integers below 2⁵³.

Options: `quantile_interp`.

Rows of the choice tables: `agg.quant` `quantile_interp` (i64); `agg.quant` `quantile_interp` (fp64, decimal; evidence probe).

Constructs: `median`, `percentile`, `percentile_cont`, `percentile_disc`, `percentile_approx`.

Settings: `{"spark.sql.ansi.enabled": [true, false], "spark.sql.legacy.percentileDiscCalculation": false}`.

Provenance:

- 2026-11-05, source-reading, by Spark characterization session (#738): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/aggregate/percentiles.scala#L60-L80> `dataType`: `DoubleType`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/aggregate/percentiles.scala#L196-L230> `getPercentile`: position (n - 1)·p, floor and ceil, linear interpolation unless `discrete`
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `quantiles` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `quantiles-decimal` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `quantiles-double` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `quantiles-disc-position` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/percentiles.sql.out#L51-L68> `percentile_cont(0.25)` per group: 12.5 over 10, 20 and 17.5 over 10, 20, 25, 30 (linear at (n - 1)·p); a NULL-only group is NULL; `double` for `INT` input
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/percentiles.sql.out#L84-L101> `percentile_disc(0.25)` of `INT` values returns a `double` (10.0 over 10, 20, 25, 30)
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/percentiles.sql.out#L419-L435> `median`, `percentile(v, 0.5)` and `percentile_cont(0.5)` agree: 22.5 over 10, 20, 25, 30, NULL for a NULL-only group
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/percentiles.sql.out#L1110-L1127> `percentile_disc` at 0.0 to 1.0 over 0..4 gives 0, 0, 0, 1, 1, 2, 2, 3, 3, 4, 4 (the value at ⌈n·p⌉)
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/percentiles.sql.out#L1158-L1182> a column as the fraction of `percentile_cont` raises `DATATYPE_MISMATCH.NON_FOLDABLE_INPUT`
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 2244 of 2244 results as the fact says.

quantile\[0\]: 300 rows, `percentile_cont(0.0) WITHIN GROUP (ORDER BY x)`, `percentile_disc(0.0) WITHIN GROUP (ORDER BY x)`, `percentile_cont(0.25) WITHIN GROUP (ORDER BY x)`, `percentile_disc(0.25) WITHIN GROUP (ORDER BY x)`, `percentile_cont(0.5) WITHIN GROUP (ORDER BY x)`, `percentile_disc(0.5) WITHIN GROUP (ORDER BY x)`,\`, 2244 of 2244 results as the fact says.

Spark 4.3.0, Java 21.0.12.1, Linux amd64, local\[2\], session time zone UTC. - in [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/fuzz.json) quantile\[0\] - 2026-11-07, source-reading, by sverify_dev.probe_statistics (statistics evidence session for \#918 Part B and D30) - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/aggregate/percentiles.scala#L196-L233> position = (n − 1)·p; lower + (position − ⌊position⌋)·(higher − lower) in doubles - 2026-11-07, probe, by sverify_dev.probe_statistics (statistics evidence session for \#918 Part B and D30), pyspark 4.3.0 local\[2\], Java 21, macOS arm64, `spark.sql.ansi.enabled` true and false (same results): x = 0.4, 1.697. - in [`python/tools/sverify_dev/probe_statistics.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/probe_statistics.py) - `SELECT percentile_cont(0.3) WITHIN GROUP (ORDER BY x) AS q FROM (VALUES (CAST(0.4 AS DOUBLE)), (CAST(1.697 AS DOUBLE))) AS t(x)` gives `0.7891000000000001` - 2026-11-15, manual-repro, by session optimistic-hopper-2d1785 (±∞ aggregate cleanup, PR 2), probe scripts pq.py, pq2.py (Polars), spq3.py (Spark on homelab-run) - Spark 4.3.0 local\[2\], ANSI on: `percentile_cont(p) WITHIN GROUP (ORDER BY x)` of \[-inf, +inf\] at p = 0.25, 0.5, 0.75 is NaN (-inf at 0.0, +inf at 1.0); of \[-inf, 1\] NaN at 0.25, 0.5, 0.75 and 1 at 1.0; of \[-inf, 1, +inf\]: NaN at 0.25, 1 at 0.5, +inf at 0.75; of \[-inf, 0, +inf, 5\]: NaN, 2.5, +inf; of \[1, +inf\]: +inf. The same `lo + (hi − lo)·w` as Polars (Spark 4.0.1 gives -inf, not NaN, at \[-inf, 1\], so the interpolation changed between 4.0 and 4.3). - 2026-11-16, manual-repro, by session optimistic-hopper-2d1785 (#1475 review, Fable's required change), homelab-run - Spark 4.3.0 local\[2\], ANSI on: `percentile_cont(p) WITHIN GROUP (ORDER BY x)` of \[-1e308, 1e308\] is -1e308 at 0, +inf at 0.25, 0.5 and 0.75, 1e308 at 1; of \[-1.7e308, 0, 1.7e308\]: -1.7e308, -8.5e307, 0, 8.5e307, 1.7e308 at 0, 0.25, 0.5, 0.75, 1 (between the neighbours). - 2026-11-16, manual-repro, by session optimistic-hopper-2d1785 (#1475 reviewer's probe), homelab-run - Spark 4.3.0 local\[2\], `percentile_cont(q) WITHIN GROUP (ORDER BY x)`: the same four cases: n = 26, q = 0.28: 1.0-then-1e300 gives 8.881784197001253e+284 and `x = i` 7.000000000000001; n = 51, q = 0.58: `x = i` gives 28.999999999999996, the 1.0-then-1e300 shape 1.0. - 2026-11-29, fuzz, by Claude session for \#2540 (S3b/P3), quantile_probe.py on homelab, job 1129-143935-daa15a: 400 random groups per type (double, int64, string), each of 0, 1, 2, 3, 4, 5, 7, 10, 26 or 50 rows plus one NULL, about 10 % NULLs; the doubles draw from NaN, ±0.0, ±inf, ±1.0, 2.5, ±1e308, 5e-324 and the integers −5 to 5. Twelve fractions q: 0, 0.001, 0.1, 0.25, 0.3, 0.333, 0.5, 0.6, 0.75, 0.9, 0.999, 1. Each result is compared with a Python model of the reference (core/Sverify/Core/Aggregate.lean): `discIndex` (the value at ⌈n·q⌉, at least the first, of the sorted non-NULL values, NaN greatest, one zero), `contAllowed` (the value at the exact position or any double between its neighbours) and the modes (the most frequent values, NaN one value, ±0 one value). - Spark 4.3.0, local session (SPARK_CONF: ANSI on), the table repartitioned over 3 partitions, `percentile_disc(q) WITHIN GROUP (ORDER BY v)` and `percentile_cont(q) ...` per group. percentile_disc: 0 of 4800 doubles and 0 of 4800 int64 groups differ from `discIndex`. percentile_cont: 0 of 4800 int64 groups and 177 of 4800 double groups fall outside `contAllowed`, every one at a −inf lower neighbour with a greater upper one, where Spark gives NaN (as this fact's LINEAR_DIFF says); the overflowing ±1e308 pair did not occur in the groups. - A STRING measure is cast to DOUBLE: `percentile_disc(0) WITHIN GROUP (ORDER BY v)` over strings raises CAST_INVALID_INPUT ('b' cannot be cast to DOUBLE).


## spark-string-agg: [string_agg](../reference/sql.Dialect.md#sverify.sql.Dialect.string_agg) skips NULLs, is NULL without values, and sorts by `WITHIN GROUP`; over a window it takes the frame's order


Engine: spark 4.3.0; area: aggregates; status: no-finding; evidence: probe.


Verdict: native: `string_agg(v, sep) WITHIN GROUP (ORDER BY …)`, and `string_agg(v, sep) OVER (…)` over a window

[string_agg](../reference/sql.Dialect.md#sverify.sql.Dialect.string_agg) (an alias of `listagg`) joins a group's non-NULL strings with its separator: `string_agg(s, ', ')` of `'b', NULL, 'a'` is `b, a`, of only NULLs or of no rows NULL, and of two empty strings the separator alone. `WITHIN GROUP (ORDER BY o ASC NULLS FIRST)` sorts the inputs, NULL keys and later keys included (`listagg(s, '|') WITHIN GROUP (ORDER BY o DESC NULLS LAST, s)`). Without it the order is the input's. Over a window Spark refuses `WITHIN GROUP` (INVALID_WINDOW_SPEC_FOR_AGGREGATION_FUNC), and `string_agg(s, '|') OVER (PARTITION BY k ORDER BY o <frame>)` joins the frame's strings in the window's order: equal to `array_join(collect_list(s) OVER (same), '|')` on 3000 rows in 7 partitions over eight input partitions, for ROWS frames 2 PRECEDING..1 FOLLOWING, UNBOUNDED PRECEDING..CURRENT ROW, CURRENT ROW..UNBOUNDED FOLLOWING, 3 PRECEDING..3 FOLLOWING and the whole partition. Grouped with `WITHIN GROUP (ORDER BY o)` it equals the strings of `array_sort` of the (o, s) structs on the same rows. Rows tied in the order come in an order of Spark's own.

The reference: `AggFn.concat` ([string_agg](../reference/sql.Dialect.md#sverify.sql.Dialect.string_agg), group `agg.seq`): the non-NULL strings in the measure's order, joined by the separator, NULL without values; ties in the order are open (`tie_order`). Spark is native: sverify writes `WITHIN GROUP` for a grouped aggregate and the plain call over a window, whose sort keys are the order.

Options: `tie_order`.

Rows of the choice tables: `agg.seq` `tie_order` (any).

Constructs: [string_agg](../reference/sql.Dialect.md#sverify.sql.Dialect.string_agg), `listagg`, `WITHIN GROUP`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

Provenance:

- 2026-11-28, probe, by \#2540 Spark string_agg session (types-casts-caff57), pyspark 4.3.0 local\[2\] and local\[4\] on macOS, both ANSI settings: Both ANSI settings gave the same results.
  - `SELECT k, string_agg(s, ', ') WITHIN GROUP (ORDER BY o ASC NULLS FIRST) AS c FROM VALUES (1, 'b', 2), (1, NULL, 1), (1, 'a', 3), (2, NULL, 1), (3, '', 1), (3, '', 2), (4, 'x', NULL), (4, 'y', 1) AS v(k, s, o) GROUP BY k ORDER BY k` gives `(1, 'b, a'), (2, NULL), (3, ', '), (4, 'x, y')`
  - `SELECT k, listagg(s, '|') WITHIN GROUP (ORDER BY o DESC NULLS LAST, s) AS c FROM <the same VALUES> GROUP BY k ORDER BY k` gives `(1, 'a|b'), (2, NULL), (3, '|'), (4, 'y|x')`
  - `SELECT string_agg(s, ', ') FROM VALUES ('a'), ('b') AS v(s) WHERE s = 'zz'` gives `NULL`
  - `SELECT k, string_agg(s, '|') WITHIN GROUP (ORDER BY o) OVER (PARTITION BY k ORDER BY o ROWS BETWEEN CURRENT ROW AND UNBOUNDED FOLLOWING) FROM <the same VALUES>` gives `AnalysisException INVALID_WINDOW_SPEC_FOR_AGGREGATION_FUNC`
  - `SELECT k, string_agg(s, '|') OVER (PARTITION BY k ORDER BY o ROWS BETWEEN CURRENT ROW AND UNBOUNDED FOLLOWING) FROM <the same VALUES>` gives `(1, 'b|a'), (1, 'b|a'), (1, 'a'), (2, NULL), (3, '|'), (3, ''), (4, 'x|y'), (4, 'y')`
  - `spark.range(0, 3000, numPartitions=8) as k = id % 7, s = CAST(id AS STRING), o = (id * 7919) % 3001; count of rows where string_agg(s, '|') OVER w <> array_join(collect_list(s) OVER w, '|'), for five ROWS frames` gives `0 of 3000 for each frame; grouped WITHIN GROUP vs array_sort of structs: 0 of 7`
  - test `engines/spark/tests/test_spark_string_agg.py`


## spark-sum-double: `SUM` of doubles: plain, order by partitioning


Engine: spark 4.3.0; area: aggregates; status: open; evidence: fuzz.


Verdict: plain recursive summation; order depends on partitioning

`SUM(DOUBLE)` adds with a plain `Add` and no overflow check; partial sums merge plainly. The order of the additions depends on the partitioning.

The probes show the order at work: 1e16, 1, -1e16, 1 summed in input order on one partition is 0.0; after a shuffle into one partition 1.0, into three partitions 2.0. A `FLOAT` column sums in `DOUBLE` (`sum` returns `DOUBLE`). No values, or NULLs only, give NULL.

The reference: `AggFn.fsum` is `floatSumCR` (D25): the exact sum of the doubles, rounded once to nearest with ties to even; a NaN, or `+∞` with `-∞`, gives NaN, and one kind of infinity gives it. NULL without values. An engine's own order of additions is within the plan's bound (`sum_order`, `StdModel.epsilon_sum_cr`).

Options: `sum_order`, `rounding`, `empty_group_aggregates`, `parallel_nondeterminism`.

Rows of the choice tables: `agg.fsum` `sum_order` (fp64); `agg.fsum` `sum_order` (fp32; evidence probe); `agg.fsum` `rounding` (fp64); `agg.fsum` `rounding` (fp32; evidence probe); `agg.fsum` `empty_group_aggregates` (fp64); `agg.fsum` `empty_group_aggregates` (fp32; evidence probe).

Constructs: `sum`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: issues [\#54](https://github.com/AlexanderNenninger/substrait-lean/issues/54), [\#85](https://github.com/AlexanderNenninger/substrait-lean/issues/85), [\#1608](https://github.com/AlexanderNenninger/substrait-lean/issues/1608).

Provenance:

- 2026-11-03, source-reading, by coordinator subagent of session local_974f7865 (aggregate-algorithms research): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/aggregate/Sum.scala#L94-L97>
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `sum-double-order-1` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `sum-double-order-3` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `sum-double-order-values` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `sum-float` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `empty-aggregates` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `null-aggregates` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/aggregates_part1.sql.out#L42-L47> `sum(b)` of a `FLOAT` column returns the `double` 431.77260909229517
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/aggregates_part1.sql.out#L178-L183> `sum(CAST(NULL AS DOUBLE))` over three rows is NULL
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 2880 of 2880 results as the fact says.

aggregates\[0\]: 300 rows, `sum(x)`, `avg(x)`, `max(x)`, `min(x)`, 2880 of 2880 results as the fact says.

Spark 4.3.0, Java 21.0.12.1, Linux amd64, local\[2\], session time zone UTC. - in [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/fuzz.json) aggregates\[0\] - 2026-11-19, manual-repro, by track A's Lean worker (#1608 12b-1, D35 amended 2026-11-19), pyspark local session on homelab (x86-64 Linux), homelab-run 1119-012139-7628ee: Exactness on small integers: where every value is an integer-valued double and the magnitudes sum to at most 2^53, the engine's sum is the exact sum and its mean the exact mean rounded once (python/tests/\_int_sums.py's cases, 18 passed). Spark's sum_order is ANY, which the core proves exact on such values (FloatSums.int_exact); this records the engine's agreement. - in [`engines/spark/tests/test_spark_int_sums.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/tests/test_spark_int_sums.py) sum(x) of DoubleType over eight partitions, lengths 1 to 100,000 and constant runs: the exact sum in every case


## spark-sum-int: `SUM` of integers returns `BIGINT`; 64-bit partial sums raise (ANSI) or wrap


Engine: spark 4.3.0; area: aggregates; status: open; evidence: fuzz.


Verdict: `i8`…`i32` widen to `BIGINT`; `i64`: [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) on a partial sum (ANSI), order-dependent; no values NULL

`sum` of `TINYINT`, `SMALLINT`, `INT` and `BIGINT` returns `BIGINT`, so the narrow widths cannot overflow (two `INT` maxima sum to 4294967294). A `BIGINT` sum adds in `BIGINT` with the `+` of the mode: under ANSI it raises `ARITHMETIC_OVERFLOW` as soon as a partial sum passes 64 bits, without ANSI it wraps. Whether a partial sum overflows depends on the order and the partitioning: 2⁶³ - 1, 1, -2 in one partition in that order raises, in the reverse order (or split over two partitions) it gives 2⁶³ - 2.

`sum` of no rows, or of NULLs only, is NULL; `count(x)` skips NULLs and is 0 there. `try_sum` gives NULL on overflow.

The reference: `sum` of integers returns the input type, with `overflow: ERROR` on the true total (an inferred precondition checked on the data, \#316, \#437), and NULL for no values. Spark widens `i8`…`i32` (a cast back to the width raises where the reference does), and for `i64` raises on partial sums: `sverify_spark.dialect` adds `DECIMAL(38,0)` values instead and checks the total.

Options: `overflow`, `empty_group_aggregates`, `parallel_nondeterminism`.

Rows of the choice tables: `agg.isum` `overflow` (i32, i64); `agg.isum` `overflow` (i8, i16; evidence probe); `agg.isum` `empty_group_aggregates` (i32, i64); `agg.isum` `empty_group_aggregates` (i8, i16; evidence probe).

Constructs: `sum`, `try_sum`, `count`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: issues [\#316](https://github.com/AlexanderNenninger/substrait-lean/issues/316), [\#437](https://github.com/AlexanderNenninger/substrait-lean/issues/437).

Provenance:

- 2026-11-05, source-reading, by Spark characterization session (#738): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/aggregate/Sum.scala#L59-L90> `resultType`: `LongType` for integral inputs
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/aggregate/Sum.scala#L113-L196> update and merge with `Add(…, evalMode)`
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `tinyint-sum-overflow` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `smallint-sum-overflow` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `int-sum-overflow` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `bigint-sum-overflow` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `bigint-sum-partial-overflow` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `bigint-sum-order` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `bigint-sum-order-reversed` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `empty-aggregates` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `null-aggregates` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `empty-group-by` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `try-aggregates` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/aggregates_part1.sql.out#L26-L31> `sum` of an `INT` column returns `bigint`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/group-by.sql.out#L167-L173> `SUM(a)` of an `INT` column with NULLs is 15, a `bigint`; `COUNT(a)` skips NULLs
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/aggregates_part1.sql.out#L154-L159> `sum` of `INT` NULLs only is NULL, typed `bigint`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/aggregates_part1.sql.out#L162-L167> `sum` of `BIGINT` NULLs only is NULL, typed `bigint`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/group-by.sql.out#L74-L82> `COUNT(a)` of the group whose `a` is NULL is 0
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/try_aggregates.sql.out#L34-L39> `try_sum` of the `BIGINT` maximum and 1 is NULL under ANSI
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/try_aggregates.sql.out#L34-L39> the same with ANSI off
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 1022 of 1022 results as the fact says.

int_sums\[0\]: 300 rows, `sum(x)`, `try_sum(x)`, 858 of 858 results as the fact says (raised: ARITHMETIC_OVERFLOW 18); int_sums\[1\]: 300 rows, `sum(x)`, 164 of 164 results as the fact says.

Spark 4.3.0, Java 21.0.12.1, Linux amd64, local\[2\], session time zone UTC. - in [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/fuzz.json) int_sums\[0\], int_sums\[1\]


## spark-sum-negative-zero: SUM and AVG of only `-0.0` give `+0.0`


Engine: spark 4.3.0; area: aggregates; status: no-finding; evidence: probe.


Verdict: +0.0 in every case

`SUM` and `AVG` of `{-0.0}` and `{-0.0, -0.0}`, ungrouped, grouped, over a partition and as a running window, under ANSI, all give `+0.0`, the reference's value.

The reference: The reference's SUM is D25's exact sum rounded once (`floatSumCR`), so a sum of only -0.0 is the exact zero, +0.0; AVG divides it, +0.0 (ruling 285, F285). `agg.fsum` reads no `zero_sign`.

Constructs: `SUM`, `AVG`, `SUM OVER`, `AVG OVER`.

Settings: `{"platform": "macOS arm64", "spark.sql.ansi.enabled": "true"}`.

See: issues [\#2587](https://github.com/AlexanderNenninger/substrait-lean/issues/2587).

Provenance:

- 2026-11-24, probe, by session types-casts (#2587, ruling 285 F2), engines/polars/probes/negzero_sum.py: spark 4.3.0 Python package, macOS arm64, Python 3.12.
  - `SUM and AVG of a double column holding {-0.0} and {-0.0, -0.0}: ungrouped, GROUP BY, a PARTITION window and a running window` gives `+0.0 in all 14 cases` in [`engines/polars/probes/negzero_sum.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/negzero_sum.py)


## spark-var-pop-one-nan: `var_pop` and `stddev_pop` of one NaN are NaN


Engine: spark 4.3.0; area: aggregates; status: no-finding; evidence: probe.


Verdict: NaN for one NaN and for a NaN among other values, as the reference; DuckDB's DD-3 does not occur

`CentralMomentAgg`'s update is Welford's: `delta = x - avg`, `newM2 = m2 + delta * (delta - delta / n)`, from `m2 = 0` and `avg = 0`. A first value of NaN makes `delta` NaN and so `m2` NaN, and `VariancePop` and `StddevPop` finalize to `If(n === 0.0, null, m2 / n)` and its square root: NaN. There is no special case for one value, so the population variance of one finite value is 0.0 (spark-var-stddev) and of one NaN NaN.

The merge forces `delta` to 0 only where one side is empty (`isEmptyLeft || isEmptyRight`), so a partition holding the NaN keeps it through the merge. A NaN among other values is NaN (spark-nonfinite-aggregates). Spark needs no NaN guard on `VAR_*`/`STDDEV_*`: the written plan's own `var_pop` gives the reference's NaN.

The reference: `varOf` (`core/Sverify/Core/Aggregate.lean`, D30): NaN for a NaN among the values. Spark agrees: Profile.spark's `agg.var` `stat_algo` row cites this fact and names no shim, so the SQL writer leaves out DD-3's NaN guard on Spark ([Dialect.var_nan](../reference/sql.Dialect.md#sverify.sql.Dialect.var_nan) reads the row).

Options: `stat_degenerate`.

Rows of the choice tables: `agg.var` `stat_degenerate` (fp64).

Constructs: `var_pop`, `stddev_pop`.

See: issues [\#54](https://github.com/AlexanderNenninger/substrait-lean/issues/54), [\#758](https://github.com/AlexanderNenninger/substrait-lean/issues/758).

Provenance:

- 2026-11-08, source-reading, by engine-leaks session (DD-3 guard as a dialect hook), started by session local_974f7865: Read at tag v4.3.0 through the GitHub API.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/aggregate/CentralMomentAgg.scala#L122-L127> update: `delta = child - avg; deltaN = delta / newN; newAvg = avg + deltaN; newM2 = m2 + delta * (delta - deltaN)`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/aggregate/CentralMomentAgg.scala#L242-L253> VariancePop: `If(n === 0.0, Literal.create(null, DoubleType), m2 / n)`; StddevPop (L170-L181) the same with `sqrt`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/aggregate/CentralMomentAgg.scala#L89-L101> merge: `delta` is 0 only where one side is empty
- 2026-11-08, probe, by engine-leaks session, pyspark 4.3.0 local session (tests/spark_session.py), Python 3.12, macOS arm64
  - `SELECT g, var_pop(x) AS v, stddev_pop(x) AS s FROM t GROUP BY g, t = (1, NaN), (2, NaN), (2, 1.0), through sverify's written plan without the NaN guard` gives `(1, NaN, NaN), (2, NaN, NaN)`
  - in [`engines/spark/tests/test_sql_spark.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/tests/test_sql_spark.py) test_variance_of_one_nan


## spark-var-stddev: `VAR_*` and `STDDEV_*`: Welford/West, Chan merge


Engine: spark 4.3.0; area: aggregates; status: open; evidence: fuzz.


Verdict: Welford/West; Chan merge; no clamp

All state is `DoubleType`, the count too. The update is Welford/West: `delta = x - avg`, `deltaN = delta / (n + 1)`, `avg += deltaN`, `m2 += delta * (delta - deltaN)`. Partial states merge as `m2.l + m2.r + delta * deltaN * n1 * n2`, with `delta` forced to 0 when a side is empty.

No values is NULL; the sample variance of one value is NULL (NaN under `spark.sql.legacy.statisticalAggregate`). No clamp.

`var_samp`/`variance`/`stddev_samp`/`stddev`/`std` take the sample (`distribution: SAMPLE`), `var_pop`/`stddev_pop` the population. Every input type, `BIGINT` and decimals included, is cast to `DOUBLE`, and the result is `DOUBLE`. The probes: one value gives NULL for the sample forms and 0.0 for the population ones (NaN for the sample forms with `spark.sql.legacy.statisticalAggregate`); 1e9 + {4, 7, 13, 16} gives exactly 30 and 22.5, Welford's update cancelling no digits there.

Probed (`sverify_dev.probe_statistics`): `VAR_SAMP` 30 and `VAR_POP` 22.5 of {4, 7, 13, 16} shifted by 0, 1e6, 1e8, 1e9 and 1e12; values whose textbook variance in doubles is negative give 0.0.

Of \[1e308, 1e308\] `var_*`, `stddev_*` and `covar_*` are 0.0 (the exact value), ANSI on or off, grouped or not; `corr` is null.

The reference: `AggFn.var` (`varOf`, `core/Sverify/Core/Aggregate.lean`) is two-pass with native doubles in list order: the mean (`floatSum` / n), then the squared deviations from it, added from +0.0, by n or n - 1, and never below 0. A sample of one value is NULL. Only NULL and the sign are exact; engines may differ in the last bits (#54) until \#85 bounds the error.

Options: `stat_algo`, `stat_degenerate`, `rounding`.

Rows of the choice tables: `agg.var` `distribution` (fp64); `agg.var` `distribution` (i64, decimal; evidence probe); `agg.var` `rounding` (fp64); `agg.var` `rounding` (i64, decimal; evidence probe); `agg.var` `stat_algo` (fp64); `agg.var` `stat_algo` (i64, decimal; evidence probe); `agg.var` `stat_degenerate` (fp64); `agg.var` `stat_degenerate` (i64, decimal; evidence probe).

Constructs: `var_samp`, `var_pop`, `stddev_samp`, `stddev_pop`, `variance`, `stddev`.

Settings: `{"spark.sql.ansi.enabled": [true, false], "spark.sql.legacy.statisticalAggregate": [false, true]}`.

See: issues [\#54](https://github.com/AlexanderNenninger/substrait-lean/issues/54), [\#85](https://github.com/AlexanderNenninger/substrait-lean/issues/85).

Provenance:

- 2026-11-03, source-reading, by coordinator subagent of session local_974f7865 (aggregate-algorithms research): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/aggregate/CentralMomentAgg.scala#L122-L127>
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/aggregate/CentralMomentAgg.scala#L83-L101>
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `var-one` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `var-one-legacy` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `var-types` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `var-cancellation` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `sum-double-nonfinite` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `decimal-aggregates` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off. No input file sets spark.sql.legacy.statisticalAggregate, so every case runs with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/aggregates_part1.sql.out#L138-L143> `var_pop(1.0)` is 0.0 and `var_samp(2.0)` NULL: one value
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/aggregates_part1.sql.out#L146-L151> `stddev_pop` and `stddev_samp` of one `DECIMAL(38,0)` value: 0.0 and NULL, as `double`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/aggregates_part1.sql.out#L270-L276> `var_pop` of 100000003, 100000004, 100000006, 100000007 as doubles is exactly 2.5
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/aggregates_part1.sql.out#L279-L285> `var_pop` of 7000000000005 and 7000000000007 as doubles is exactly 1.0
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/group-by.sql.out#L167-L173> `VARIANCE` and `STDDEV` of an `INT` column return `double` (sample: 0.8095238095238094, 0.8997354108424372)
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/window.sql.out#L519-L568> windowed `var_samp` and `stddev_samp` over one value are NULL, `var_pop` and `stddev_pop` 0.0
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 1440 of 1440 results as the fact says.

aggregates\[1\]: 300 rows, `var_samp(x)`, `var_pop(x)`, `stddev_samp(x)`, 1440 of 1440 results as the fact says.

Spark 4.3.0, Java 21.0.12.1, Linux amd64, local\[2\], session time zone UTC. - in [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/fuzz.json) aggregates\[1\] - 2026-11-07, probe, by sverify_dev.probe_statistics (statistics evidence session for \#918 Part B and D30), pyspark 4.3.0 local\[2\], Java 21, macOS arm64, `spark.sql.ansi.enabled` true and false (same results): shift-0 … shift-1e+12: {4, 7, 13, 16} + s for s in 0, 1e6, 1e8, 1e9, 1e12. - in [`python/tools/sverify_dev/probe_statistics.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/probe_statistics.py) - `SELECT var_samp(x) AS var_samp, var_pop(x) AS var_pop, stddev_samp(x) AS stddev_samp, stddev_pop(x) AS stddev_pop, covar_samp(x, y) AS covar_samp, covar_pop(x, y) AS covar_pop, corr(x, y) AS corr FROM (VALUES (CAST(1000000000004.0 AS DOUBLE), CAST(2000000000008.0 AS DOUBLE)), (CAST(1000000000007.0 AS DOUBLE), CAST(2000000000014.0 AS DOUBLE)), (CAST(1000000000013.0 AS DOUBLE), CAST(2000000000026.0 AS DOUBLE)), (CAST(1000000000016.0 AS DOUBLE), CAST(2000000000032.0 AS DOUBLE))) AS t(x, y)` gives `var_samp 30.0, var_pop 22.5, stddev_samp 5.477225575051661` - `SELECT var_samp(x) AS var_samp, var_pop(x) AS var_pop, stddev_samp(x) AS stddev_samp, stddev_pop(x) AS stddev_pop, covar_samp(x, y) AS covar_samp, covar_pop(x, y) AS covar_pop, corr(x, y) AS corr FROM (VALUES (CAST(100000000.1 AS DOUBLE), CAST(100000000.1 AS DOUBLE)), (CAST(100000000.1 AS DOUBLE), CAST(100000000.1 AS DOUBLE)), (CAST(100000000.1 AS DOUBLE), CAST(100000000.1 AS DOUBLE)), (CAST(100000000.1 AS DOUBLE), CAST(100000000.1 AS DOUBLE)), (CAST(100000000.1 AS DOUBLE), CAST(100000000.1 AS DOUBLE))) AS t(x, y)` gives `var_samp 0.0, var_pop 0.0` - `SELECT var_samp(x) AS var_samp, var_pop(x) AS var_pop, stddev_samp(x) AS stddev_samp, stddev_pop(x) AS stddev_pop, covar_samp(x, y) AS covar_samp, covar_pop(x, y) AS covar_pop, corr(x, y) AS corr FROM (VALUES (CAST(3.0 AS DOUBLE), CAST(6.0 AS DOUBLE))) AS t(x, y)` gives `var_samp NULL, var_pop 0.0` - `SELECT var_samp(x) AS var_samp, var_pop(x) AS var_pop, stddev_samp(x) AS stddev_samp, stddev_pop(x) AS stddev_pop, covar_samp(x, y) AS covar_samp, covar_pop(x, y) AS covar_pop, corr(x, y) AS corr FROM (VALUES (CAST(1.0 AS DOUBLE), CAST(1.0 AS DOUBLE)), (CAST('Infinity' AS DOUBLE), CAST(2.0 AS DOUBLE)), (CAST(2.0 AS DOUBLE), CAST(3.0 AS DOUBLE))) AS t(x, y)` gives `NaN` - 2026-11-16, manual-repro, by session optimistic-hopper-2d1785 (probes from the orchestrator's backlog), scripts ov.py, dq.py, dq2.py, dq3.py, dq4.py, spo.py - Spark 4.3.0 local\[2\], `spark.sql.ansi.enabled` true and false: `var_samp`, `var_pop`, `stddev_samp`, `stddev_pop`, `covar_samp`, `covar_pop` of x = y = \[1e308, 1e308\]: 0.0; `corr`: null; grouped, a group \[1e308, 1e308\] gives var_samp 0.0 and covar_pop 0.0.


# windows


## spark-rank: Ranking windows: SQL's `rank`, `ntile` spreads the remainder to the first buckets


Engine: spark 4.3.0; area: windows; status: no-finding; evidence: probe.


Verdict: SQL ranks, NULLs ranked first ascending; `ntile` front-loads; ties in arrival order

`rank`, `dense_rank`, `percent_rank` and `cume_dist` follow SQL: NULL keys are ranked, first in ascending order (two NULLs share rank 1). `row_number` numbers ties in the order the rows arrive, which after a shuffle varies (spark-window-values).

`ntile(n)` gives the first `rows mod n` buckets one row more: 7 rows into 3 buckets are 3, 2, 2; `ntile(10)` over 7 rows numbers them 1 to 7. `ntile(0)` is rejected when the query is analysed.

The reference: `rank`, `dense_rank`, `row_number` over the window's order, NULLs placed by the key's direction; `percent_rank`, `cume_dist`, `ntile` as SQL; ties in any order (`tie_order`). Spark is native.

Options: `ntile_spread`, `tie_order`, `default_window_frame`.

Rows of the choice tables: `win.rank` `tie_order` (any); `win.ntile` `ntile_spread` (any); `win.ntile` `tie_order` (any).

Constructs: `row_number`, `rank`, `dense_rank`, `percent_rank`, `cume_dist`, `ntile`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

Provenance:

- 2026-11-05, source-reading, by Spark characterization session (#738): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/windowExpressions.scala#L871-L935> `NTile`: `bucketSize = n / buckets`, the first `n % buckets` buckets one larger
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `rank-ties-nulls` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `ntile` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `ntile-zero` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `window-tie-order` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/window_part1.sql.out#L114-L128> `rank()` per partition: ten 1, 1, 7, 9 rank 1, 1, 3, 4: ties share a rank, the next skips
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/window_part1.sql.out#L131-L145> `dense_rank()` of the same is 1, 1, 2, 3
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/window_part1.sql.out#L148-L162> `percent_rank()`: 0.0 for the first peers, 0.6666666666666666 for rank 3 of 4
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/window_part1.sql.out#L165-L179> `cume_dist()` counts peers: 0.6666666666666666 for two of three tied rows
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/window_part1.sql.out#L182-L196> `ntile(3)` over 10 rows gives buckets of 4, 3, 3
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/window_part3.sql.out#L460-L482> `ntile(0)` raises `DATATYPE_MISMATCH.VALUE_OUT_OF_RANGE` at analysis
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/window.sql.out#L519-L568> the NULL key ranks first ascending (rank 1, cume_dist 0.25), two tied 1s share rank 2 and get row_number 2 and 3


## spark-window-agg: Windowed `SUM`/`AVG` of doubles: each frame anew, a running sum, or a segment tree


Engine: spark 4.3.0; area: windows; status: no-finding; evidence: probe.


Verdict: a sum of the frame's own values: the whole partition once, a running sum as a frame grows, any other frame anew (a segment tree only with spark.sql.window.segmentTree.enabled)

Spark picks a frame class by the frame's bounds, the same for ROWS and RANGE (`WindowEvaluatorFactoryBase`). UNBOUNDED PRECEDING to UNBOUNDED FOLLOWING: `UnboundedWindowFunctionFrame` aggregates the partition once. UNBOUNDED PRECEDING to a later bound: `UnboundedPrecedingWindowFunctionFrame` initializes once and updates with each row that enters, never removing one. A bound to UNBOUNDED FOLLOWING: `UnboundedFollowingWindowFunctionFrame` re-initializes and updates over the rows from the lower bound to the end. Any other frame: `SlidingWindowFunctionFrame` keeps the frame's rows in a deque and, whenever it changes, re-initializes and updates over the whole deque.

With `spark.sql.window.segmentTree.enabled` (default false, since 4.2.0), moving and shrinking frames of `Sum` and `Average` use a block segment tree built from the aggregates' update and merge expressions, falling back to the frames above for partitions under 64 rows.

`Sum` of doubles updates by `Add`, `Average` by adding to its sum and count; `AggregateProcessor` has initialize, update and evaluate, and no retraction. No frame subtracts a leaving row's value.

Order class: RECOMPUTE (whole partition, shrinking and sliding frames), RUNNING_ADD (growing frames), TREE (the segment tree): each a sum of the frame's own values in some order, within the plan's bound of `floatSumCR` for the input's row cap (`StdModel.epsilon_sum_cr`).

The reference: `WinFn.valueIn` sums each frame's values anew (`window_sum_algo = RECOMPUTE`); the frame's `SUM` and `AVG` are `floatSumCR` and `floatAvgCR` (D25).

Options: `window_sum_algo`.

Rows of the choice tables: `win.agg` `window_sum_algo` (any).

Constructs: `sum OVER`, `avg OVER`.

See: issues [\#1032](https://github.com/AlexanderNenninger/substrait-lean/issues/1032).

Provenance:

- 2026-11-07, source-reading, by session local_974f7865 side session (#1032 window-sum research subagent): Read at tag v4.3.0. The analyzer's default frames (ORDER BY without a frame: RANGE UNBOUNDED PRECEDING to CURRENT ROW) are the documented ones, not read in source.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/main/scala/org/apache/spark/sql/execution/window/WindowEvaluatorFactoryBase.scala#L243-L392> frame class by bounds
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/main/scala/org/apache/spark/sql/execution/window/WindowFunctionFrame.scala#L542-L574> UnboundedWindowFunctionFrame: the partition once
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/main/scala/org/apache/spark/sql/execution/window/WindowFunctionFrame.scala#L594-L655> UnboundedPrecedingWindowFunctionFrame: update per entering row
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/main/scala/org/apache/spark/sql/execution/window/WindowFunctionFrame.scala#L676-L731> UnboundedFollowingWindowFunctionFrame: recompute from the lower bound
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/main/scala/org/apache/spark/sql/execution/window/WindowFunctionFrame.scala#L444-L527> SlidingWindowFunctionFrame: recompute over the deque
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/main/scala/org/apache/spark/sql/execution/window/AggregateProcessor.scala#L148-L183> initialize, update, evaluate; no retraction
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/internal/SQLConf.scala#L4758-L4765> spark.sql.window.segmentTree.enabled, default false
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/main/scala/org/apache/spark/sql/execution/window/WindowSegmentTree.scala#L86-L95> tree from update and merge expressions
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/aggregate/Sum.scala#L94-L141> Sum: Add
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/aggregate/Average.scala#L102-L135> Average: sum and count, merged by addition
- 2026-11-07, probe, by session local_974f7865 side session (#1032): pyspark 4.3.0 local\[1\], Java 21, with spark.sql.window.segmentTree.enabled false (the default) and true: the same values. A sliding accumulator (add the entering row, subtract the leaving one) would carry 1e16 and give 0.0 for the frames \[1, 1\]; summing the frame's own values gives 2.0.
  - in [`python/tools/sverify_dev/probe_window_sums.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/probe_window_sums.py) python -m sverify_dev.probe_window_sums -spark
  - `SELECT i, sum(v) OVER (ORDER BY i ROWS BETWEEN 1 PRECEDING AND CURRENT ROW) AS s FROM (VALUES (0, 1e16), (1, 1.0), (2, 1.0), (3, 1.0), (4, 1.0)) AS t(i, v) ORDER BY i` gives `1e16, 1e16, 2.0, 2.0, 2.0 (default and segment tree)`


## spark-window-values: Window frames: `RANGE … CURRENT ROW` with an order, the whole partition without


Engine: spark 4.3.0; area: windows; status: no-finding; evidence: probe.


Verdict: `default_window_frame`: SQL's; `lag`, `lead`, `nth_value` as SQL; ties in arrival order

Without a frame, a window with `ORDER BY` uses `RANGE BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW`, so peers are included (`sum` over keys 1, 2, 2, 3 gives 10, 60, 60, 100, and `last_value` is the last peer); without `ORDER BY` the frame is the whole partition. `lag`, `lead` take a default; `nth_value(x, 2)` is NULL until the frame has two rows and takes `IGNORE NULLS`. A `RANGE` frame over doubles treats NaN as a peer of NaN only.

Ties in the window order get the order the rows arrive in: `row_number() OVER (ORDER BY g)` after a 3-way shuffle numbered ids 2, 10, 4, 8, 6, 0 for `g = 0`.

The reference: `lag`, `lead`, `first_value` and windowed aggregates over the window's order and frame; ties in any order (`tie_order`). Spark is native.

Options: `default_window_frame`, `tie_order`, `parallel_nondeterminism`.

Rows of the choice tables: `win.value` `tie_order` (any).

Constructs: `sum OVER`, `count OVER`, `first_value`, `last_value`, `lag`, `lead`, `nth_value`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

Provenance:

- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `default-frame` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `window-values` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `window-tie-order` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `window-range-double` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/window_part1.sql.out#L470-L497> with `ORDER BY` and no frame the plan shows `RANGE BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW`; running `sum` and `last` per partition
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/window_part1.sql.out#L284-L298> `last(four) OVER (ORDER BY ten)` gives 2 on all three rows with ten = 0: the frame includes peers
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/window_part1.sql.out#L10-L35> without `ORDER BY` the frame is `ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING`, the whole partition
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/window_part1.sql.out#L250-L264> `lead(ten * 2, 1, -1)` gives the default -1 past the partition's end
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/window.sql.out#L781-L811> `nth_value(employee_name, 2)` is NULL on the first row, then the second-highest
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/window.sql.out#L1186-L1212> `nth_value(v, n) IGNORE NULLS` over a `RANGE` frame skips NULLs: NULL until n non-NULL values
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/window.sql.out#L519-L568> two tied rows (cate a, val 1) both get count 2 and sum 2 under the default frame


# relations


## spark-clustered: `DISTRIBUTE BY`, `SORT BY`, `CLUSTER BY`: equal keys in one partition, sorted within it


Engine: spark 4.3.0; area: relations; status: no-finding; evidence: probe.


Verdict: `clustered`: `DISTRIBUTE BY k` puts equal keys together; `SORT BY` sorts each partition

`DISTRIBUTE BY k` hash-partitions so equal keys share a partition; `SORT BY k` sorts within each partition; `CLUSTER BY k` is both. The output keeps equal keys adjacent with no global order.

The reference: `SORT_DIRECTION_CLUSTERED`: equal keys adjacent, groups in any order; the parser refuses it for now. `CLUSTER BY` gives it, as does a full sort.

Options: `clustered`.

Rows of the choice tables: `clustered` (any).

Constructs: `DISTRIBUTE BY`, `SORT BY`, `CLUSTER BY`, `REPARTITION`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

Provenance:

- 2026-11-05, docs, by Spark characterization session (#738): Spark's docs at tag v4.3.0.
  - <https://github.com/apache/spark/blob/v4.3.0/docs/sql-ref-syntax-qry-select-clusterby.md> `CLUSTER BY`: `DISTRIBUTE BY` and `SORT BY` together
  - <https://github.com/apache/spark/blob/v4.3.0/docs/sql-ref-syntax-qry-select-distribute-by.md>
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `sort-within-partitions` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)


## spark-null-order: NULLs first ascending, last descending


Engine: spark 4.3.0; area: relations; status: no-finding; evidence: probe.


Verdict: `null_order`: `NULLS FIRST` for `ASC`, `NULLS LAST` for `DESC`

Without `NULLS FIRST` or `NULLS LAST`, an ascending key puts NULLs first and a descending one last. Both clauses are honoured.

A window's `ORDER BY` follows the same default: `ROW_NUMBER` and `LAG` over `ORDER BY k` put the NULL key first, over `ORDER BY k DESC` last (`sverify_dev.probe_statistics`, window-null-order, \#1032).

The reference: The key's direction states the NULL placement; `SORT_DIRECTION_UNSPECIFIED` is `NULLS_LAST` (D8). Spark is native for every stated direction; its default ascending placement differs from DuckDB's.

Options: `null_order`.

Rows of the choice tables: `null_order` (any).

Constructs: `ORDER BY`, `NULLS FIRST`, `NULLS LAST`, `sort_array`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

Provenance:

- 2026-11-05, docs, by Spark characterization session (#738): Spark's docs at tag v4.3.0.
  - <https://github.com/apache/spark/blob/v4.3.0/docs/sql-ref-syntax-qry-select-orderby.md#L40-L62> the default: `NULLS FIRST` ascending, `NULLS LAST` descending
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `null-order` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `null-order-rows` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-sort` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-sort-desc` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/order-by.sql.out#L12-L25> `ORDER BY a` puts the NULLs first
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/select.sql.out#L384-L395> `ORDER BY f1 ASC` puts the NULLs first
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/select.sql.out#L412-L423> `ORDER BY f1 DESC` puts the NULLs last
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/order-by-nulls-ordering.sql.out#L115-L128> `ORDER BY COL3 NULLS LAST, COL2` puts them last
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/order-by-nulls-ordering.sql.out#L131-L144> `ORDER BY COL3 DESC NULLS FIRST, COL2` puts them first
- 2026-11-07, probe, by sverify_dev.probe_statistics (statistics evidence session for \#918 Part B and D30), pyspark 4.3.0 local\[2\], Java 21, macOS arm64, `spark.sql.ansi.enabled` true and false (same results): k = 1, NULL, 2 in rows i = 0, 1, 2; ORDER BY k, i and ORDER BY k DESC, i.
  - in [`python/tools/sverify_dev/probe_statistics.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/probe_statistics.py)
  - `SELECT i, k, lag(k) OVER (ORDER BY k, i) AS lag_asc, row_number() OVER (ORDER BY k, i) AS rn_asc, lag(k) OVER (ORDER BY k DESC, i) AS lag_desc, row_number() OVER (ORDER BY k DESC, i) AS rn_desc FROM (VALUES (CAST(1.0 AS DOUBLE), CAST(0.0 AS DOUBLE)), (CAST(NULL AS DOUBLE), CAST(1.0 AS DOUBLE)), (CAST(2.0 AS DOUBLE), CAST(2.0 AS DOUBLE))) AS t(k, i) ORDER BY i` gives `ascending: row_number of k = NULL 1, lag over it NULL, lag over k = 1 NULL; descending: row_number of k = NULL 3, lag over it 1.0`


## spark-set-operations: `UNION`, `INTERSECT`, `EXCEPT`, with and without `ALL`: NULLs equal


Engine: spark 4.3.0; area: relations; status: no-finding; evidence: probe.


Verdict: SQL's set operations; NULLs (and NaN, ±0.0) equal; no order

`UNION` deduplicates and `UNION ALL` keeps every row; `INTERSECT` and `EXCEPT` deduplicate; `INTERSECT ALL` keeps min(m, n) copies and `EXCEPT ALL` max(m - n, 0). NULLs compare equal, so do NaN and the two zeros. `UNION ALL` of two small inputs came back in input order; nothing guarantees it.

The reference: `UNION ALL` is bag union and `UNION DISTINCT` its `distinct`; `INTERSECT` and `EXCEPT` are semi and anti joins with NULLs equal, then `DISTINCT`, and the `ALL` forms number equal rows (#344). Spark is native.

Options: `set_operations`, `null_join_keys`.

Constructs: `UNION`, `UNION ALL`, `INTERSECT`, `INTERSECT ALL`, `EXCEPT`, `EXCEPT ALL`, `MINUS`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: issues [\#344](https://github.com/AlexanderNenninger/substrait-lean/issues/344).

Provenance:

- 2026-11-05, docs, by Spark characterization session (#738): Spark's docs at tag v4.3.0.
  - <https://github.com/apache/spark/blob/v4.3.0/docs/sql-ref-null-semantics.md#L469-L526> Set operators compare NULLs as equal
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `set-operations` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `set-operations-nan-zero` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `union-order` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/union.sql.out#L83-L89> `SELECT 1 UNION SELECT 2 UNION SELECT 2` gives 1, 2
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/union.sql.out#L92-L99> `… UNION ALL SELECT 2` keeps the duplicate: 1, 2, 2
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/union.sql.out#L282-L288> `INTERSECT` gives each common value once
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/intersect-all.sql.out#L33-L44> `INTERSECT ALL` keeps min(m, n) copies, `(NULL, NULL)` twice
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/except-all.sql.out#L48-L58> `EXCEPT ALL` of `0, 1, 2×4, 3, NULL×2` and `1, 2×2, 3, 5×2, NULL` is `0, 2, 2, NULL`: max(m - n, 0), NULLs equal
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/except-all.sql.out#L61-L71> `MINUS ALL` is the same
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/except.sql.out#L29-L35> `EXCEPT` removes `('one', NULL)`, present on both sides


## spark-sort-stability: Sorts are not stable across partitions; ties come in partition order


Engine: spark 4.3.0; area: relations; status: no-finding; evidence: probe.


Verdict: `tie_order`: ties in an order that changes with the partitioning and between runs

A global sort range-partitions the rows and sorts each partition; equal keys keep the order they arrive in from the shuffle, which depends on the partitioning and on task timing. On one partition the sort keeps input order (`b`, `d` before `a`, `c`, `e`). After a 3-way shuffle the same query gave its ties in different orders on the folded and the codegen paths and between two runs of the probes, so a `LIMIT` on ties picks different rows.

The reference: `tie_order`: any order of the ties, and any rows of a tie for a `fetch`. Every behaviour is allowed; sverify's Spark engine refuses plans that need a table's row order unless `tie_free=True`.

Options: `tie_order`, `parallel_nondeterminism`.

Rows of the choice tables: `tie_order` (any).

Constructs: `ORDER BY`, `LIMIT`, `sort`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

Provenance:

- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `sort-ties` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `sort-ties-one-partition` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `union-order` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)


# errors


## spark-raise-set: Where Spark raises beyond the reference, and where it errors without an error class


Engine: spark 4.3.0; area: errors; status: open; evidence: fuzz.


Verdict: extra raises: `INT` positions, ANSI string casts, `element_at(…, 0)`, regexes, week patterns; bare Java exceptions (SP-3, SP-4)

Under ANSI Spark raises where the reference computes in these places: a [substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring) position or length from 2³¹ to 2³² (`CAST_OVERFLOW`, spark-substring-range); an implicit cast of a string in arithmetic or a comparison (`1 + '1.5'`, `1 = '1.0'`: `CAST_INVALID_INPUT`, spark-implicit-casts); `a[i]` out of range. In both modes: `element_at(a, 0)`, an invalid regex or group index, `date_format` week letters, `ntile(0)`, a `DECIMAL(39,…)` type, and `-x` of a 38-digit decimal (SP-1).

Most errors carry an error class and SQLSTATE. Two do not: timestamp arithmetic past the microsecond range raises `java.lang.ArithmeticException: long overflow` (SP-3), and an invalid constant regex on the codegen path raises `java.util.regex.PatternSyntaxException` (SP-4). Two more raise without a class in both modes: `to_timestamp('294248', 'y')`, a year past the microsecond range, raises `java.lang.ArithmeticException: long overflow` (SP-6), and `TIMESTAMP_SECONDS(0.1234567)`, a decimal with more than six fractional digits, raises `java.lang.ArithmeticException: Rounding necessary` (SP-7), where a double truncates to microseconds. Planning errors (`DATATYPE_MISMATCH`, `UNSUPPORTED_TIME_TYPE`) come when the query is analysed, before any row is read.

Silent wrong results, the opposite case: `date_add` wraps (SP-2), decimal negation rounds (SP-1), `floor(NaN)` is 0 under ANSI (SP-5).

The reference: The reference raises only where its options say (D2); an engine's extra raises are allowed where they happen only on rows the reference would also reject, and otherwise make a plan that verifies fail at run time. A writer avoids each listed form or guards it.

Options: `raise_set`.

Constructs: [substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring), `element_at`, `a[i]`, `CAST`, `+`, `=`, `RLIKE`, `regexp_extract`, `date_format`, `make_date`, `ntile`, `-x`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: upstream ledger [SP-6](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/facts/upstream-bugs.md#SP-6), [SP-7](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/facts/upstream-bugs.md#SP-7).

Provenance:

- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `string-substring-bigint` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `implicit-cast-string-fraction` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `implicit-cast-int-equals-fraction` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `array-subscript-out` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `array-index-zero` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `string-regex-invalid` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `string-regex-group-out-of-range` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `date-format-legacy-pattern` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `ntile-zero` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `decimal-too-wide` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `decimal-negate-max` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `timestamp-overflow` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `time-type` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/array.sql.out#L224-L240> `element_at(array(1, 2, 3), 0)` raises `INVALID_INDEX_OF_ZERO`, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/array.sql.out#L194-L203> the same raises with ANSI off
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/array.sql.out#L390-L410> `array(1, 2, 3)[5]` raises `INVALID_ARRAY_INDEX`, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/array.sql.out#L278-L283> the same is NULL with ANSI off
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/regexp-functions.sql.out#L182-L196> `regexp_extract('1a 2b 14m', '(?l)')` raises `INVALID_PARAMETER_VALUE.PATTERN`, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/regexp-functions.sql.out#L130-L145> `regexp_extract(…, 3)` with two groups raises `INVALID_PARAMETER_VALUE.REGEX_GROUP_INDEX`, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/datetime-formatting-invalid.sql.out#L483-L497> `date_format(…, 'w')` raises `INCONSISTENT_BEHAVIOR_CROSS_VERSION.DATETIME_PATTERN_RECOGNITION`, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/window_part3.sql.out#L460-L482> `ntile(0)` fails analysis with `DATATYPE_MISMATCH.VALUE_OUT_OF_RANGE`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/datetime-parsing-invalid.sql.out#L2-L8> `to_timestamp('294248', 'y')` raises a bare `java.lang.ArithmeticException: long overflow`, no error class, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/datetime-parsing-invalid.sql.out#L2-L8> the same with ANSI off
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/timestamp.sql.out#L675-L681> `TIMESTAMP_SECONDS(0.1234567)` (a decimal) raises a bare `java.lang.ArithmeticException: Rounding necessary`, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/timestamp.sql.out#L647-L653> the same with ANSI off
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/timestamp.sql.out#L684-L689> `TIMESTAMP_SECONDS(0.1234567d)` of a double truncates to `1969-12-31 16:00:00.123456`
- 2026-11-05, source-reading, by Spark evidence session: Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/api/src/main/scala/org/apache/spark/sql/catalyst/util/TimestampFormatter.scala#L315-L322> `extractMicros` turns the parsed date-time into microseconds with `Math.multiplyExact`, which throws `ArithmeticException: long overflow` past the range
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/java/org/apache/spark/sql/catalyst/expressions/DateTimeExpressionUtils.java#L153-L168> under ANSI, `parseToTimestampExact` wraps only `DateTimeException` and `ParseException` in an error class; the `ArithmeticException` propagates
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/datetimeExpressions.scala#L2145-L2150> without ANSI, `isParseError` turns only the same parse errors into NULL, so the overflow raises there too
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/datetimeExpressions.scala#L944-L956> `decimalToMicros` calls `longValueExact()` on seconds × 10⁶ and rethrows a bare `ArithmeticException` unless the value is outside the long range
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/datetimeExpressions.scala#L983-L988> the codegen path does the same: `throw e`
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 25384 of 25384 results as the fact says; Spark's value differs from Rel.eval's (sverify's lift, reference profile) on 435 of 1754 rows compared.

It exercises the raising rows: substring positions past 32 bits, element_at at 0 and out of range, a 38-digit decimal negated, floor of ±inf, timestamps past the microsecond range, and `n + s` with a string.

raise_set\[0\]: 300 rows, `n + s`, `element_at(a, i)`, 1812 of 1812 results as the fact says (raised: CAST_INVALID_INPUT 30, INVALID_ARRAY_INDEX_IN_ELEMENT_AT 21, INVALID_INDEX_OF_ZERO 39); substring_range\[0\]: 300 rows, `substring(s, p, l)`, 794 of 794 results as the fact says (raised: CAST_OVERFLOW 30); list_index\[0\]: 300 rows, `element_at(a, i)`, `a[i]`, `get(a, i)`, `try_element_at(a, i)`, `size(a)`, `array_size(a)`, 6326 of 6326 results as the fact says (raised: INVALID_ARRAY_INDEX 30, INVALID_ARRAY_INDEX_IN_ELEMENT_AT 28, INVALID_INDEX_OF_ZERO 92); decimal_negate\[0\]: 300 rows, `-x`, `abs(x)`, `0 - x`, 3536 of 3536 results as the fact says (raised: NUMERIC_VALUE_OUT_OF_RANGE.WITHOUT_SUGGESTION 120); Spark differs from Rel.eval on 394 of 554; round\[0\]: 300 rows, `round(x, 0)`, `bround(x, 0)`, `round(x, 1)`, `bround(x, 1)`, `round(x, 2)`, `bround(x, 2)`, `round(x, -2)`, `bround(x, -2)`, `floor(x)`, `ceil(x)`, 11956 of 11956 results as the fact says (raised: ARITHMETIC_OVERFLOW 60); Spark differs from Rel.eval on 41 of 1200; date_range\[1\]: 300 rows, `unix_micros(CAST(timestamp_micros(us) AS TIMESTAMP_NTZ) + make_dt_interval(n, 0, 0, 0))`, 960 of 960 results as the fact says (raised: java.lang.ArithmeticException 60).

Spark 4.3.0, Java 21.0.12.1, Linux amd64, local\[2\], session time zone UTC. - in [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/fuzz.json) raise_set\[0\], substring_range\[0\], list_index\[0\], decimal_negate\[0\], round\[0\], date_range\[1\]


# execution


## spark-exec-cte-inlined: A deterministic CTE read twice is inlined and computed per reference


Engine: spark 4.3.0; area: execution; status: open; evidence: probe.


Verdict: inlined: one aggregate and one scan per reference; a non-deterministic CTE is kept once

WITH c AS (SELECT k, sum(x) AS v FROM t GROUP BY k) SELECT … FROM c a JOIN c b ON a.k = b.k has two HashAggregate(sum) nodes in the executed plan, each over its own scan of t: the CTE is inlined and the sum computed per reference, in an order the partitioning sets per scan (spark-sum-double).

A CTE with rand() is not inlined: joined with itself, no row's two reads differ (three runs). SUM counts as deterministic, so a double SUM's CTE is inlined. A check root and a sink root over one CTE may read two evaluations of the sum, which a margin of 2ε covers; whether the two scans of a table read one version (a Delta or Iceberg source) is not characterized.

The reference: The reference evaluates a shared subplan once (Rel.eval).

Options: `parallel_nondeterminism`.

Constructs: `WITH`, `CTE`.

Settings: `{"spark.sql.shuffle.partitions": "2 (sverify's session)"}`.

See: issues [\#929](https://github.com/AlexanderNenninger/substrait-lean/issues/929).

Provenance:

- 2026-11-08, probe, by \#929 margin check design (session tolerance-step-a)
  - `WITH c AS (SELECT k, sum(x) AS v FROM t GROUP BY k) SELECT a.k, a.v, b.v FROM c a JOIN c b ON a.k = b.k` gives `executedPlan: two HashAggregate(keys=[k], functions=[sum(x)]), each over Exchange and its own Scan ExistingRDD`
  - `WITH c AS (SELECT id, rand() AS r FROM t) SELECT count(*) FROM c a JOIN c b ON a.id = b.id WHERE a.r <> b.r` gives `0, 0, 0`


## spark-exec-evaluation-order: `CASE`, `IF`, `COALESCE` are lazy; `AND`, `OR` short-circuit left to right; filters can move below projections


Engine: spark 4.3.0; area: execution; status: no-finding; evidence: probe.


Verdict: a guarded branch never raises; `b <> 0 AND a div b > 1` is safe, the reverse raises; pushdown only removes raises

`CASE WHEN b <> 0 THEN a div b END`, `if(b = 0, NULL, a div b)` and `CASE WHEN c RLIKE '^[0-9]+$' THEN CAST(c AS INT) END` evaluate the guarded expression only on the rows that reach it, under ANSI too, also when the same subexpression appears twice in a branch or in two `CASE`s (common subexpression elimination keeps conditional ones lazy). `COALESCE` stops at the first non-NULL argument.

`AND` and `OR` evaluate left to right and short-circuit: `WHERE b <> 0 AND a div b > 1` runs, `WHERE a div b > 1 AND b <> 0` raises `DIVIDE_BY_ZERO` under ANSI. Stacked filters stay in order when the optimizer combines them (`CombineFilters` puts the lower condition first): a filter on `CAST(c AS INT)` above one on `c RLIKE …` runs, and so does a join filter above a guard.

The optimizer pushes a filter below a projection, so `SELECT * FROM (SELECT a div b AS q, b …) WHERE b <> 0` raises on the folded path (the projection runs first on the driver) and runs on the codegen path (the filter moved below the division). That removes raises and adds none.

The reference: The reference evaluates an expression only on the rows its operator sees: a `CASE` branch on the rows that reach it, a filter's condition on the rows below it. Its issue analysis trusts that `CASE` is lazy and `AND`/`OR` are not (ST-12). Spark keeps each guard the reference's analysis relies on; its `AND` is lazier than the model assumes.

Options: `evaluation_order`.

Constructs: `CASE`, `IF`, `COALESCE`, `AND`, `OR`, `WHERE`, `JOIN`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

Provenance:

- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `case-guard` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `if-guard` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `and-guard` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `and-guard-reversed` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `coalesce-guard` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `case-guard-cast` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `case-guard-cse` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `case-guard-cse-both` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `stacked-filter-cast` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `stacked-filter-divide` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `projection-under-filter` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `aggregate-guard` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `join-filter-order` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/conditional-functions.sql.out#L43-L50> `if(c2 >= 0, 1-0, 1/0)` over a table with `c2 = 0` rows runs under ANSI: the `1/0` branch is never evaluated
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/conditional-functions.sql.out#L70-L78> `coalesce(c2, 1/0)` with non-NULL `c2` runs under ANSI: `1/0` is never evaluated
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/conditional-functions.sql.out#L89-L94> `coalesce(null, 1, 1/0)` is 1.0 under ANSI: evaluation stops at the first non-NULL
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/conditional-functions.sql.out#L97-L105> `CASE WHEN c2 >= 0 THEN 1 ELSE 1/0 END` over the table runs under ANSI
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/case.sql.out#L189-L197> `CASE WHEN i > 100 THEN 1/0 ELSE 0 END FROM case_tbl` is 0.0 on every row under ANSI


## spark-exec-parallel: Results that change with partitioning and timing


Engine: spark 4.3.0; area: execution; status: open; evidence: fuzz.


Verdict: double `SUM`/`AVG`, `BIGINT` sum overflow, `first`/`last`, `collect_list`, sort and window ties

Spark runs each partition's partial aggregate in a task and merges them in the order the tasks finish, so these depend on the partitioning and can change from run to run: the order of a double `sum` and `avg` (spark-sum-double), whether a `BIGINT` partial sum overflows (spark-sum-int), the row `first`, `last`, `any_value` take and the order `collect_list` and [string_agg](../reference/sql.Dialect.md#sverify.sql.Dialect.string_agg) keep (spark-first-last), and the order of ties in sorts and windows (spark-sort-stability, spark-window-values). The probes caught a sort's ties in a different order on two runs.

The reference: The reference compares results as bags, so row order outside a sort is free; `sum_order` is open and allowed within the plan's bound; `tie_pick` and `tie_order` allow any choice. Every Spark behaviour here is allowed but for the `BIGINT` sum, which `sverify_spark.dialect` computes in decimals.

Options: `parallel_nondeterminism`.

Constructs: `sum`, `avg`, `first`, `last`, `collect_list`, [string_agg](../reference/sql.Dialect.md#sverify.sql.Dialect.string_agg), `ORDER BY`, `row_number`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

Provenance:

- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `sum-double-order-1` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `sum-double-order-3` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `first-partitions` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `collect-partitions` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `sort-ties` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `window-tie-order` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `bigint-sum-order` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `bigint-sum-order-reversed` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 3902 of 3902 results as the fact says.

It exercises the sums and averages with spark.sql.leafNodeDefaultParallelism at 1, 2 and 3, each scan slice summed in input order and the partials merged in either order.

aggregates\[0\]: 300 rows, `sum(x)`, `avg(x)`, `max(x)`, `min(x)`, 2880 of 2880 results as the fact says; int_sums\[0\]: 300 rows, `sum(x)`, `try_sum(x)`, 858 of 858 results as the fact says (raised: ARITHMETIC_OVERFLOW 18); int_sums\[2\]: 300 rows, `avg(x)`, 164 of 164 results as the fact says.

Spark 4.3.0, Java 21.0.12.1, Linux amd64, local\[2\], session time zone UTC. - in [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/fuzz.json) aggregates\[0\], int_sums\[0\], int_sums\[2\]


## spark-exec-parser-cache: The SQL parser's DFA cache is unbounded unless Spark manages it


Engine: spark 4.3.0; area: execution; status: shimmed; evidence: probe.


Verdict: A large statement pins hundreds of MB of driver heap until `spark.sql.parser.manageParserCaches` is on

Spark parses SQL with ANTLR, whose DFA cache is static: it lives as long as the driver JVM and grows with every statement, the more for deeply nested ones. Spark 4.1 added its own cache management behind `spark.sql.parser.manageParserCaches` (internal, default false): with it on, `parserDfaCacheFlushThreshold` (a number of DFA states) or `parserDfaCacheFlushRatio` (a percentage of the driver's memory, about 9,700 bytes per state) flushes the cache after a parse that exceeds it. Both are -1, off, by default.

With the defaults, parsing the 51 kB statement sverify wrote for the coverage case `month end` (`ts.date().truncate("M") + 1 month - 1 day`, \#821) took the live heap after a full GC from 469 MB to 863 MB of a 1 GB driver. It stayed there for the rest of the session: later queries failed with `[AGGREGATE_OUT_OF_MEMORY]` or "Not enough memory to build and broadcast the table", and the JVM ended in GC thrash. With `manageParserCaches=true` and `parserDfaCacheFlushRatio=10`, the same session stayed at about 100 MB, at most 154 MB over about 1,000 queries.

Results do not change: the failure is the query's, not a wrong answer. It shows only when one JVM parses many statements, as a long-lived session or a single-process test run does.

The reference: The reference has no notion of a parser or of driver memory; a plan's result does not depend on the statements parsed before it.

Options: [settings](../reference/types.Route.md#sverify.types.Route.settings), `size_limits`.

Constructs: `spark.sql`, `spark.sql.parser.manageParserCaches`, `spark.sql.parser.parserDfaCacheFlushRatio`, `spark.sql.parser.parserDfaCacheFlushThreshold`.

Settings: `{"spark.driver.memory": ["1g"], "spark.sql.parser.manageParserCaches": [false, true], "spark.sql.parser.parserDfaCacheFlushRatio": [-1, 10]}`.

See: issues [\#783](https://github.com/AlexanderNenninger/substrait-lean/issues/783), [\#821](https://github.com/AlexanderNenninger/substrait-lean/issues/821); pull requests [\#816](https://github.com/AlexanderNenninger/substrait-lean/pull/816).

Provenance:

- 2026-11-05, source-reading, by Spark OOM investigation for the 0.5.0 release (#816): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/internal/SQLConf.scala#L1702-L1757> `parserDfaCacheFlushRatio`, `parserDfaCacheFlushThreshold` (both default -1) and `manageParserCaches` (default false); the threshold's doc says the cache has no limit and that large statements cause high GC overhead and eventually OOMs
  - <https://github.com/apache/spark/blob/v4.3.0/sql/api/src/main/scala/org/apache/spark/sql/catalyst/parser/parsers.scala#L85-L100> the flush after a parse when the cache exceeds the threshold
  - <https://github.com/apache/spark/blob/v4.3.0/sql/api/src/main/scala/org/apache/spark/sql/catalyst/parser/parsers.scala#L445-L531> `BYTES_PER_DFA_STATE = 9700`; Spark installs its own caches only when `manageParserCaches` is on
- 2026-11-05, manual-repro, by Spark OOM investigation for the 0.5.0 release (#816), on homelab: Spark 4.3.0 (pyspark 4.3.0), OpenJDK 21.0.12, Linux x86_64 (homelab), `local[2]`, default 1 GB driver. Open: the macOS jobs of the same Wheels run (macos-15, Python 3.13 and 3.15) and a macOS arm64 laptop (OpenJDK 21.0.13) ran the same tests in one process and passed; why the parse pinned less memory there is not known.
  - test `python/tests/test_backends.py::test_spark_agrees_with_duckdb` Run with the `ci` profile in one process together with the Spark tests of `test_nodes.py` and `test_sql_spark.py`, as the Wheels `test-pythons` job runs them. Live heap after `System.gc()` before each query: 333 MB at query 129, 469 MB at 137, then 863 MB from 138 on: query 137 was the `month end` statement. Lowering `spark.sql.ui.retainedExecutions` to 10 or `spark.sql.codegen.cache.maxEntries` to 1, or a Python `gc.collect()`, left it at 860 MB; `manageParserCaches=true` with `parserDfaCacheFlushRatio=10` kept it near 100 MB.
  - test `engines/spark/tests/test_sql_spark.py::test_matches_lean` Failed with `[AGGREGATE_OUT_OF_MEMORY]` in every Linux job of the v0.5.0 Wheels run (https://github.com/AlexanderNenninger/substrait-lean/actions/runs/42027728771) after `test_spark_agrees_with_duckdb` had parsed the statement in the same JVM.
  - in [`engines/spark/src/sverify_spark/engine.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/src/sverify_spark/engine.py) `LOCAL_CONF` turns the management on for sverify's local session (#816).


## spark-exec-parser-depth: Parser: a deeply nested statement is refused as too complex


Engine: spark 4.3.0; area: execution; status: open; evidence: probe.


Verdict: `FAILED_TO_PARSE_TOO_COMPLEX` (SQLSTATE 54001) for a nest of about 80 levels; 70 parse

Spark's SQL parser is recursive, so its depth is bounded by the JVM thread's stack. A statement nested past what the stack takes makes `spark.sql` raise a `ParseException` with the condition `FAILED_TO_PARSE_TOO_COMPLEX` (SQLSTATE 54001) and run nothing; the driver also logs the whole statement, 299 KB at the depth below.

The probe (`python -m sverify_dev.spark_parser_depth`) filters 3,000 rows on a guarded column nested to n levels of `(z > 0) | e` and `(z > 0) & e`, the SQL sverify writes for a nest of bound guards (#2030). The statement grows by about 3 KB per level on average: 9.7 KB at 10 levels, 26 KB at 20, 231 KB at 70, 299 KB at 80. At 70 levels every run parsed it; at 80 levels two runs on a fresh JVM were refused and a run that had parsed the smaller levels first accepted it, so the depth is not a fixed number: it moves with how the JVM has compiled the parser (compiled frames are smaller than interpreted ones). The fact claims no threshold, and a plan near 80 levels may or may not parse.

Time is in the optimizer, not the parser: at 10 levels parse and analysis took 0.6 s and the optimizer 0.3 s; at 20 levels 0.2 s and 0.6 s, under 1 s each; at 70 levels parse and analysis 0.6 to 1.7 s and the optimizer 5 to 15 s of the 6 to 17 s the statement took, with execution under 0.5 s. A run that seemed to hang at 80 levels was the probe's own child process, whose undrained stderr pipe filled while Spark logged the statement; read to the end, the child exits in 12 s.

The reference: The reference has no limit on nesting.

Options: `size_limits`.

Constructs: `spark.sql`, `FAILED_TO_PARSE_TOO_COMPLEX`, `AND`, `OR`.

Provenance:

- 2026-11-21, probe, by sverify_dev.spark_parser_depth on homelab (#2030, ruling 224 E3): Spark 4.3.0 (PySpark 4.3.0), local\[2\], one process per row of `cold`; the refusal is `ParseException` with `getCondition()` = FAILED_TO_PARSE_TOO_COMPLEX, which `sverify_spark.engine.parse_sql` raises as [Unsupported](../reference/sql.Unsupported.md#sverify.sql.Unsupported) naming this fact (E1, E2).
  - in [`engines/spark/probes/parser-depth.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/parser-depth.json) rows for 10, 20, 70 and 80 levels with the SQL's size and each phase's time, and the cold-JVM runs at 70 and 80


## spark-exec-platform: Platform dependence: `java.lang.Math` intrinsics, the NaN sign, the JVM locale


Engine: spark 4.3.0; area: execution; status: open; evidence: fuzz.


Verdict: last bits of `sqrt`… `atan2` may vary; created NaN negative on x86-64; probes on Linux x86-64, Java 21

The probes ran on Linux x86-64 with OpenJDK 21.0.12. `exp`, the logarithms and `power` use `StrictMath` (fdlibm), the same on every JVM and CPU; the trigonometric functions, `cbrt` and the hyperbolic ones use `java.lang.Math`, which a JVM may compute with CPU intrinsics within 1 ulp, so their last bit may differ between x86-64 and aarch64 or between JVMs (spark-elem-rounding). A NaN created by arithmetic has the sign bit set on x86-64 and clear on aarch64 (spark-nan-sign). [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper) and [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower) follow the JVM's default locale (spark-case). Integer and decimal arithmetic, casts and `round` are the same everywhere. A double's text depends on the JVM: `Double.toString` gives the shortest digits that round-trip since JDK 19 and sometimes longer ones before. Spark turns a double into a DECIMAL through that text, so a `POWER` result stored in a `DECIMAL(38,10)` is 107511333880051872 on older JVMs and 107511333880051870 on JDK 21, and postgreSQL/numeric.sql keeps a second golden file for JDK 21.

The reference: The reference treats the elementary functions as black boxes with stated laws, so a last-bit difference is allowed; it has one NaN.

Options: `platform`.

Constructs: `sin`, `cos`, `tan`, `asin`, `acos`, `atan`, `atan2`, `cbrt`, `NaN`, [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper), [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower).

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

Provenance:

- 2026-11-05, source-reading, by Spark characterization session (#738): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/mathExpressions.scala#L66-L87>
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/mathExpressions.scala#L779-L846>
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `double-math-domain` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-nan-sign` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `string-case` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/numeric.sql.out#L4200-L4213> id 9: `POWER(10, LN(…))` stored as `decimal(38,10)` is 107511333880051872.0000000000
- 2026-11-05, source-reading, by Spark evidence session: Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/postgreSQL/numeric.sql.out.java21#L4200-L4213> the JDK 21 golden file: the same row is 107511333880051870.0000000000; the two files differ only in this line
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/Cast.scala#L1400-L1403> a double cast to DECIMAL goes through `Decimal(d)`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/api/src/main/scala/org/apache/spark/sql/types/Decimal.scala#L614> `Decimal(value: Double)` converts the double with Scala's `BigDecimal(d)`, which reads `Double.toString`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/Cast.scala#L1945> the codegen path uses `scala.math.BigDecimal.valueOf((double) c)`, the same text
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 16800 of 16800 results as the fact says; Spark's value differs from Rel.eval's (sverify's lift, reference profile) on 92 of 1500 rows compared.

It exercises the last bits of the Math and StrictMath functions against the C library's, and the sign of a created NaN, on Linux x86-64.

elem_rounding\[0\]: 300 rows, `exp(x)`, `sqrt(x)`, `sin(x)`, `cos(x)`, `tan(x)`, `atan(x)`, `cbrt(x)`, 8400 of 8400 results as the fact says; Spark differs from Rel.eval on 92 of 1500; elem_rounding\[1\]: 300 rows, `ln(x)`, `log10(x)`, `log2(x)`, 3600 of 3600 results as the fact says; nan_sign\[0\]: 300 rows, `-a`, `abs(a)`, `a * -1.0D`, `b - b`, 4800 of 4800 results as the fact says.

Spark 4.3.0, Java 21.0.12.1, Linux amd64, local\[2\], session time zone UTC. - in [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/fuzz.json) elem_rounding\[0\], elem_rounding\[1\], nan_sign\[0\]


## spark-exec-settings: The session settings that change results


Engine: spark 4.3.0; area: execution; status: open; evidence: fuzz.


Verdict: `ansi.enabled`, `timestampType`, `session.timeZone`, `legacy.statisticalAggregate`, `decimalOperations.allowPrecisionLoss`, `timeType.enabled`, the JVM locale

`spark.sql.ansi.enabled` (true by default since 4.0) switches overflow, division by zero, casts, indexes and string coercion between raising and NULL or wrapping, and changes type coercion (`FLOAT + INT`, `'1' + 1`); it also sets `size(NULL)` (`spark.sql.legacy.sizeOfNull`) and the text of decimals cast to strings. `spark.sql.timestampType` decides what `TIMESTAMP` means, `spark.sql.session.timeZone` how `TIMESTAMP_LTZ` reads and prints. `spark.sql.legacy.statisticalAggregate` turns the NULLs of degenerate `var_samp`, `covar_samp`, `corr` into NaN. `spark.sql.decimalOperations.allowPrecisionLoss` decides the result scale past 38 digits. `spark.sql.timeType.enabled` enables `TIME`. `spark.sql.shuffle.partitions` and the cluster's parallelism change the order of double sums, `first`, `collect_list` and ties (spark-exec-parallel). Outside Spark's configuration, the JVM's default locale changes [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper) and [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower) (spark-case).

sverify's Spark session sets ANSI on, UTC, `TIMESTAMP_NTZ`, case-sensitive names and unescaped string literals (`sverify_spark.dialect.SPARK_CONF`); the probes ran with those, and each fact records the settings it was checked under.

`spark.sql.timeType.enabled` changes the outcome of no probe but the one that reads `TIME` (F287 T1). Of the 291 probes that do not set it themselves, run on homelab with it off and on alternately, six runs in one job (off, on, off, on, off, on), each gives the same outcome per probe whatever the setting: it raises with the same error class and SQLSTATE, or gives the same rows up to open ties. `time-type` changes as the setting means: `UNSUPPORTED_TIME_TYPE` off, `DATETIME_OVERFLOW` for `TIME'12:00:00' + INTERVAL 13 HOUR` on. Five probes vary from run to run under either setting: the ANSI casts `cast-double-to-int`, `cast-int-narrow`, `cast-string-to-int` and `cast-string-to-double` in which row their error names, and `sort-ties` in the order of its ties.

The reference: The reference has no settings. A profile's facts hold under the settings they record (`sverify._engine_settings`, \#444); the Spark row needs ANSI on and the settings of `SPARK_CONF`.

Options: [settings](../reference/types.Route.md#sverify.types.Route.settings).

Constructs: `spark.sql.ansi.enabled`, `spark.sql.timestampType`, `spark.sql.session.timeZone`, `spark.sql.legacy.statisticalAggregate`, `spark.sql.decimalOperations.allowPrecisionLoss`, `spark.sql.timeType.enabled`, `spark.sql.legacy.sizeOfNull`, `spark.sql.shuffle.partitions`, `spark.sql.caseSensitive`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: issues [\#444](https://github.com/AlexanderNenninger/substrait-lean/issues/444).

Provenance:

- 2026-11-05, docs, by Spark characterization session (#738): Spark's docs at tag v4.3.0.
  - <https://github.com/apache/spark/blob/v4.3.0/docs/sql-ref-ansi-compliance.md#L28-L66> `spark.sql.ansi.enabled` and `spark.sql.storeAssignmentPolicy`
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `var-one-legacy` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `decimal-precision-loss-off` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `time-type-enabled` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `type-names-ltz-default` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `array-size-null` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `cast-to-string` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `float-arith` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `implicit-casts-string` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/try_arithmetic.sql.out#L58-L79> `try_add(1, (2147483647 + 1))`: the inner `+` raises `ARITHMETIC_OVERFLOW` with ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/try_arithmetic.sql.out#L58-L63> the same query with ANSI off: the inner `+` wraps, result -2147483647
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/array.sql.out#L510-L515> `size(arrays_zip(..., null, ...))` is NULL with ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/array.sql.out#L368-L373> the same query with ANSI off is -1 (`spark.sql.legacy.sizeOfNull` follows ANSI)
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/decimalArithmeticOperations.sql.out#L304-L309> `12345678912345.123456789123 / 0.000000012345678` is a `decimal(38,9)` with `allowPrecisionLoss` on (default), ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/decimalArithmeticOperations.sql.out#L673-L695> the same division after `set spark.sql.decimalOperations.allowPrecisionLoss=false` is typed `decimal(38,18)` and raises `NUMERIC_VALUE_OUT_OF_RANGE.WITH_SUGGESTION` with ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/decimalArithmeticOperations.sql.out#L396-L401> with precision loss off and ANSI off it is NULL, a `decimal(38,18)`
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 17942 of 17942 results as the fact says; Spark's value differs from Rel.eval's (sverify's lift, reference profile) on 0 of 283 rows compared.

It exercises spark.sql.ansi.enabled on and off throughout; size(NULL) under each; spark.sql.legacy.statisticalAggregate on and off for var_samp.

list_index\[0\]: 300 rows, `element_at(a, i)`, `a[i]`, `get(a, i)`, `try_element_at(a, i)`, `size(a)`, `array_size(a)`, 6326 of 6326 results as the fact says (raised: INVALID_ARRAY_INDEX 30, INVALID_ARRAY_INDEX_IN_ELEMENT_AT 28, INVALID_INDEX_OF_ZERO 92); aggregates\[1\]: 300 rows, `var_samp(x)`, `var_pop(x)`, `stddev_samp(x)`, 1440 of 1440 results as the fact says; int_divide\[3\]: 300 rows, `a div b`, `a / b`, 2394 of 2394 results as the fact says (raised: ARITHMETIC_OVERFLOW 2, DIVIDE_BY_ZERO 58); Spark differs from Rel.eval on 0 of 283; fp32\[0\]: 300 rows, `a + b`, `a * b`, `a / b`, `a + i`, `sqrt(a)`, 5970 of 5970 results as the fact says (raised: DIVIDE_BY_ZERO 30); raise_set\[0\]: 300 rows, `n + s`, `element_at(a, i)`, 1812 of 1812 results as the fact says (raised: CAST_INVALID_INPUT 30, INVALID_ARRAY_INDEX_IN_ELEMENT_AT 21, INVALID_INDEX_OF_ZERO 39).

Spark 4.3.0, Java 21.0.12.1, Linux amd64, local\[2\], session time zone UTC. - in [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/fuzz.json) list_index\[0\], aggregates\[1\], int_divide\[3\], fp32\[0\], raise_set\[0\] - 2026-11-28, probe, by F287 T1 (session types-casts-caff57): sverify_dev.probe_spark.probe() on homelab, Spark 4.3.0, Java 21.0.13.1, Linux x86_64; main at f94d82abd (T1) and eafe3f6e8 (T1a): The recorded probes.json ran on Java 21.0.12.1; these runs on Java 21.0.13.1. No outcome differs between them. - in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json) T1: 291 probes with the setting off and on against the recorded run (Java 21.0.12.1); the four that differed were the TIME probe and three run-to-run variations - in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json) T1a: off, on, off, on, off, on in one job; outcome per ANSI mode and path (error class and SQLSTATE, or rows) tracks the setting only for time-type


## spark-exec-size-limits: Limits: decimals at 38 digits, strings and arrays below 2 GB


Engine: spark 4.3.0; area: execution; status: open; evidence: fuzz.


Verdict: `DECIMAL(39)` refused; strings, binaries and arrays under 2³¹ bytes or elements

`DECIMAL` precision is at most 38; `DECIMAL(39,0)` raises `DECIMAL_PRECISION_EXCEEDS_MAX_PRECISION` when the query is analysed, and a value past its precision raises (ANSI) or is NULL (spark-decimal-arith): `NUMERIC_VALUE_OUT_OF_RANGE` when it fits 38 digits but not the type, `NUMERIC_OUT_OF_SUPPORTED_RANGE` when its text has more than 38 digits before the point (a long fraction is rounded to the type first). A string or binary is a byte array indexed by `int`, so it holds less than 2 GB; an array holds at most `Integer.MAX_VALUE - 15` elements; a row must fit a task's memory. Past those, Spark raises (e.g. `COLLECTION_SIZE_LIMIT_EXCEEDED`).

The reference: The reference caps decimals at 38 digits and raises past them, and raises when [repeat](../reference/sql.Dialect.md#sverify.sql.Dialect.repeat) would write more than `Text.repeatMax` = 2³¹ − 1 bytes (ruling 267); it has no other limit on string, blob or list lengths.

Options: `size_limits`.

Constructs: `DECIMAL`, `STRING`, `BINARY`, `ARRAY`, [repeat](../reference/sql.Dialect.md#sverify.sql.Dialect.repeat), `concat`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

Provenance:

- 2026-11-05, docs, by Spark characterization session (#738): Spark's docs at tag v4.3.0.
  - <https://github.com/apache/spark/blob/v4.3.0/docs/sql-ref-datatypes.md#L22-L80> `DecimalType`: precision up to 38
- 2026-11-05, source-reading, by Spark characterization session (#738): Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/common/utils-java/src/main/java/org/apache/spark/unsafe/array/ByteArrayUtils.java> `MAX_ROUNDED_ARRAY_LENGTH = Integer.MAX_VALUE - 15`
  - <https://github.com/apache/spark/blob/v4.3.0/common/unsafe/src/main/java/org/apache/spark/unsafe/types/UTF8String.java#L287> a string's length is an `int` of bytes
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `decimal-too-wide` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/literals.sql.out#L173-L186> a 40-digit integer literal raises `DECIMAL_PRECISION_EXCEEDS_MAX_PRECISION` (`maxPrecision` 38)
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/decimalArithmeticOperations.sql.out#L163-L185> `(5e36BD + 0.1) + 5e36BD` past `decimal(38,1)` raises `NUMERIC_VALUE_OUT_OF_RANGE.WITH_SUGGESTION` with ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/decimalArithmeticOperations.sql.out#L121-L126> the same query with ANSI off is NULL, a `decimal(38,1)`
- 2026-11-05, source-reading, by Spark evidence session: Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/api/src/main/scala/org/apache/spark/sql/types/Decimal.scala#L669-L680> text with more than 38 digits in its integral part is no decimal (`null`, then `NUMERIC_OUT_OF_SUPPORTED_RANGE` under ANSI)
  - <https://github.com/apache/spark/blob/v4.3.0/sql/api/src/main/scala/org/apache/spark/sql/types/Decimal.scala#L694-L703> `fromStringANSI` raises `outOfDecimalTypeRangeError` for it
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 964 of 964 results as the fact says.

size_limits\[0\]: 300 rows, `CAST(x AS DECIMAL(38,2))`, 964 of 964 results as the fact says (raised: NUMERIC_OUT_OF_SUPPORTED_RANGE 8, NUMERIC_VALUE_OUT_OF_RANGE.WITH_SUGGESTION 22).

Spark 4.3.0, Java 21.0.12.1, Linux amd64, local\[2\], session time zone UTC. - in [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/fuzz.json) size_limits\[0\] - 2026-11-22, source-reading, by the \#2081 cleanup session (ruling 267, R2): Read at tag v4.3.0 (commit 98bc0212). [repeat](../reference/sql.Dialect.md#sverify.sql.Dialect.repeat)'s result is one Java byte array, at most 2³¹ − 1 bytes, which a JVM may refuse a few bytes below that (OutOfMemoryError); its product of length and count is checked. So the reference's 2³¹ − 1 lies at or above Spark's limit by a few bytes at most, and the writers' guard raises first everywhere else (ruling 267). - <https://github.com/apache/spark/blob/v4.3.0/common/unsafe/src/main/java/org/apache/spark/unsafe/types/UTF8String.java#L1190-L1215> `UTF8String.repeat(int times)`: `new byte[Math.multiplyExact(numBytes, times)]`, so a byte count past `Integer.MAX_VALUE` raises `ArithmeticException` and never wraps; a one-byte string allocates `new byte[times]` - <https://github.com/apache/spark/blob/v4.3.0/common/unsafe/src/main/java/org/apache/spark/unsafe/array/ByteArrayMethods.java#L45> `MAX_ROUNDED_ARRAY_LENGTH` is `ByteArrayUtils.MAX_ROUNDED_ARRAY_LENGTH`, `Integer.MAX_VALUE - 15`; [repeat](../reference/sql.Dialect.md#sverify.sql.Dialect.repeat) does not use it


## spark-exec-streaming-fallback: No streaming fallback: sverify runs Spark batch queries


Engine: spark 4.3.0; area: execution; status: no-finding; evidence: source.


Verdict: not applicable: batch execution only

sverify runs plans as batch SQL on a Spark session (`sverify_spark.engine`). Spark has no streaming engine that hands operations to another one: Structured Streaming is a separate API with its own incremental execution, and sverify does not use it.

The reference: The reference has no engines; a fact holds for the engine it was probed on. Spark's batch engine is the only one in question.

Options: `streaming_fallback`.

Constructs: `spark.sql`, `Structured Streaming`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

Provenance:

- 2026-11-05, docs, by Spark characterization session (#738): Spark's docs at tag v4.3.0.
  - <https://github.com/apache/spark/blob/v4.3.0/docs/streaming/index.md> Structured Streaming: a separate API on the same engine
- 2026-11-05, source-reading, by Spark evidence session: Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/main/scala/org/apache/spark/sql/classic/SparkSession.scala#L838-L842> [read](../reference/odcs.read.md#sverify.odcs.read) returns a `DataFrameReader`, `readStream` a separate `DataStreamReader`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/main/scala/org/apache/spark/sql/classic/DataStreamReader.scala#L79-L91> `DataStreamReader.load` builds its relation with `isStreaming = true`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/plans/logical/LogicalPlan.scala#L80-L82> a plan is streaming only if a child is, down to a streaming relation
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/main/scala/org/apache/spark/sql/classic/Dataset.scala#L561-L562> `Dataset.isStreaming` is the logical plan's flag, false for a batch query
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/analysis/UnsupportedOperationChecker.scala#L49-L56> `checkForBatch` refuses a streaming source in a batch query: it must run with `writeStream.start()` or in a Declarative Pipeline


## spark-guarded-chain-no-inlining: Stacked guarded levels are not inlined into a 2^k tree


Engine: spark 4.3.0; area: execution; status: no-finding; evidence: probe.


Verdict: plan and run stay small at 40 levels

Forty stacked projections, each appending a reach and a guarded column that read the previous reach twice (so an optimizer that merges projections by substitution would build a tree of 2^40 copies), plan and run in well under a second of engine time and under 100 MB of extra memory. Optimized plan text by levels (5, 10, 20, 40): 850, 2,017, 5,239 and 11,963 characters (the optimized logical plan); planning 0.25 s to 0.82 s; running 1.7 s to 2.1 s (a local\[2\] session; most of it is the session's start); process peak including the JVM 723 MB to 821 MB. The plan text grows about linearly. The result matches the reference at every level.

The reference: No reference counterpart: the reference has no plan size. D50-d needs the plan of a chain of k guarded levels to cost time and memory linear in k.

Constructs: `CASE WHEN`, `project`.

Settings: `{"optimizer": "default on"}`.

See: issues [\#1719](https://github.com/AlexanderNenninger/substrait-lean/issues/1719).

Provenance:

- 2026-11-19, probe, by sverify_dev.guarded_columns (worker 4), on homelab, branch claude/d50d-probes: Issue \#1719 (D50-d). Probe rows: 3000, every third one the text `bad`, which a strict cast rejects.
  - in [`python/tools/sverify_dev/guarded_columns.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/guarded_columns.py) `python -m sverify_dev.guarded_columns p2 --engine spark`: PySpark 4.3.0, local\[2\], ANSI on, Linux x86_64 (homelab); the P1 cases also ran on macOS arm64 for DuckDB and Polars with the same result.


## spark-guarded-column-lazy: A guarded column is lazy over stacked projections


Engine: spark 4.3.0; area: execution; status: no-finding; evidence: probe.


Verdict: raises on no row its reach excludes

`c_i := CASE WHEN r_i THEN p_i END` with `r_i := r_(i-1) AND (c_(i-1) IS NULL OR c_(i-1))`, stacked as one projection per level, with the optimizer on: `p_i` (a strict cast of the text `bad`) raises on no row where `r_i` is FALSE. Probed: a stacked chain of 4 levels read plainly, under a selective filter on `id`, under a filter on the chain's value, under an aggregate, a reach folded from a constant (`1 = 0`), a reach false on every row only by data (`s IS NULL AND s IS NOT NULL`), a constant raising operand `CAST('bad' AS INT)` under a column reach and under a false reach, and one inside a column-reading operand (`id > CAST('bad' AS INT)`). All ten cases give the expected rows and none raises. An unguarded `CAST('bad' AS INT)` raises, so the probe sees a raise.

The reference: `CASE WHEN r THEN p END` evaluates `p` only where `r` holds, also over stacked projections (`Expr.issues`: an `ifThen` raises what its taken branch raises). A guarded column of the D50-d chain therefore raises on no row whose reach is FALSE.

Constructs: `CASE WHEN`, `project`.

Settings: `{"optimizer": "default on"}`.

See: issues [\#1719](https://github.com/AlexanderNenninger/substrait-lean/issues/1719).

Provenance:

- 2026-11-19, probe, by sverify_dev.guarded_columns (worker 4), on homelab, branch claude/d50d-probes: Issue \#1719 (D50-d). Probe rows: 3000, every third one the text `bad`, which a strict cast rejects.
  - in [`python/tools/sverify_dev/guarded_columns.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/guarded_columns.py) `python -m sverify_dev.guarded_columns p1 --engine spark`: PySpark 4.3.0, local\[2\], ANSI on, Linux x86_64 (homelab); the P1 cases also ran on macOS arm64 for DuckDB and Polars with the same result.


## spark-try-variants: `try_*` functions give NULL for their own errors only


Engine: spark 4.3.0; area: execution; status: open; evidence: fuzz.


Verdict: `try_cast`, `try_add`, `try_divide`, `try_sum`, … : NULL on their errors, in both modes

`try_cast`, `try_add`, `try_subtract`, `try_multiply`, `try_divide`, `try_mod`, `try_sum`, `try_avg`, `try_element_at`, `try_to_number`, `try_to_timestamp` and `try_to_date` return NULL where their raising form raises (overflow, a zero divisor, malformed text, an index out of range), whatever `spark.sql.ansi.enabled` says. `try_avg` of `BIGINT` sums in double and never overflows. Two exceptions raise anyway: `try_element_at(a, 0)` raises `INVALID_INDEX_OF_ZERO` in both modes, as `element_at` does, and `try_to_timestamp` with a pattern Spark 3.0 changed raises `INCONSISTENT_BEHAVIOR_CROSS_VERSION.DATETIME_PATTERN_RECOGNITION` (a `SparkUpgradeException`).

They cover only their own operation: `try_cast(regexp_extract('a', '(', 0) AS INT)` still raises the pattern's error, and `try_divide(1, 0) + (1 div 0)` still raises under ANSI from the `div`. There is no `TRY(expr)` that covers a whole expression in SQL.

The reference: Substrait's cast has `failure_behavior: RETURN_NULL`; the reference honours it on DuckDB only, and other engines refuse it until \#271. `try_cast` is Spark's `RETURN_NULL`.

Options: `try_variants`.

Constructs: `try_cast`, `try_add`, `try_subtract`, `try_multiply`, `try_divide`, `try_mod`, `try_sum`, `try_avg`, `try_element_at`, `try_to_number`, `try_to_timestamp`, `try_to_date`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

See: issues [\#271](https://github.com/AlexanderNenninger/substrait-lean/issues/271).

Provenance:

- 2026-11-05, docs, by Spark characterization session (#738): Spark's docs at tag v4.3.0.
  - <https://github.com/apache/spark/blob/v4.3.0/docs/sql-ref-ansi-compliance.md#L374-L394> Useful Functions for ANSI Mode: the `try_*` functions
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `try-variants` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `try-aggregates` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `try-still-raises` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `try-regex-still-raises` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `try-cast-string-parsing` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `try-cast-numeric` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/try_arithmetic.sql.out#L10-L15> `try_add(2147483647, 1)` is NULL, an `int`, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/try_arithmetic.sql.out#L10-L15> the same with ANSI off
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/try_arithmetic.sql.out#L330-L335> `try_divide(1, 0)` is NULL, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/try_cast.sql.out#L34-L39> `TRY_CAST('abc' AS int)` is NULL, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/try_aggregates.sql.out#L34-L39> `try_sum` of 9223372036854775807 and 1 is NULL, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/try_aggregates.sql.out#L242-L247> `try_avg` of 9223372036854775807 and 1 is about 4.61E18, a `double`: no overflow
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/try_element_at.sql.out#L30-L35> `try_element_at(array(1, 2, 3), 4)` is NULL, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/try_datetime_functions.sql.out#L18-L23> `try_to_timestamp('2016-12-31 abc')` is NULL
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/try_arithmetic.sql.out#L58-L79> `try_add(1, (2147483647 + 1))` raises `ARITHMETIC_OVERFLOW` from the inner `+`, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/try_aggregates.sql.out#L82-L101> `try_sum(col / 0)` raises `DIVIDE_BY_ZERO` from the `/`, ANSI on
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/try_element_at.sql.out#L2-L11> `try_element_at(array(1, 2, 3), 0)` raises `INVALID_INDEX_OF_ZERO` under ANSI
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/try_element_at.sql.out#L2-L11> and without it
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/try_datetime_functions.sql.out#L42-L56> `try_to_timestamp('22 05 2020 Friday', 'dd MM yyyy EEEEEE')` raises `INCONSISTENT_BEHAVIOR_CROSS_VERSION.DATETIME_PATTERN_RECOGNITION`
- 2026-11-05, fuzz, by sverify_dev.spark_fuzz on homelab (Spark evidence session): `python -m sverify_dev.spark_fuzz --rows 300 --seed 738`: random rows leaning on the fact's edges, each construct run with spark.sql.ansi.enabled on and off, on the folded and the codegen path, and compared with a model of this fact (value, result type, error class). 7200 of 7200 results as the fact says.

try_variants\[0\]: 300 rows, `try_add(a, b)`, `try_subtract(a, b)`, `try_multiply(a, b)`, `try_mod(a, b)`, `try_divide(a, b)`, `try_cast(s AS INT)`, 7200 of 7200 results as the fact says.

Spark 4.3.0, Java 21.0.12.1, Linux amd64, local\[2\], session time zone UTC. - in [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/fuzz.json) try_variants\[0\]


## spark-unread-raise-skipped: An expression the result does not need is not evaluated, and its error does not raise


Engine: spark 4.3.0; area: execution; status: workaround; evidence: probe.


Verdict: deviation: an error in an expression the result does not need does not raise; checked by a plan of its own

A projection `g = CASE WHEN b = 0 THEN`raise_error()`ELSE b END` over a table with one row where `b = 0` raises only where the query needs `g` on that row. It returns rows without raising where the column is not read, where a filter above it drops the row (pushed below the projection), where it is joined to an empty input, and under `count(*)`; it raises where the output reads `g` on every row. Under a `LIMIT` it raises only where the rows the limit keeps include that row.

So a guard inside a plan is a side effect the engine may never take: it evaluates lazily, where the reference evaluates every expression of a projection on every row of its input (`Rel.HasIssue`, `Rel.Raises`). A table built from `VALUES` is a local relation, which Spark's optimizer evaluates while it plans (`ConvertToLocalRelation`), so there it raises in every shape: the probe reads a `range`.

The reference: The reference raises wherever the plan as written evaluates an operation that raises, whatever sits above it: a project raises when any expression raises on any row of its input. A report's assumed issues (an integer `SUM` that leaves 64 bits, an operation on finite doubles that gives `±∞`) are preconditions the run checks on the data.

Workaround (#2018, ruling 195): `Report._check_assumed` runs a check plan of its own (`assumedCheck`, `analysis/Sverify/Analysis/AssumedCheck.lean`), one row whose values are the verdicts, aggregates without groups at the root, which every engine computes. The in-plan guards stay as a defence.

See: issues [\#2018](https://github.com/AlexanderNenninger/substrait-lean/issues/2018).

Provenance:

- 2026-11-20, probe, by optimizer session, \#2018 (the five shapes of ruling 195, default settings)
  - `SELECT a FROM (SELECT a, CASE WHEN b = 0 THEN CAST(raise_error('boom') AS BIGINT) ELSE b END AS g FROM t) AS q` gives `2 row(s), no error` unused-column
  - `SELECT a, g FROM (SELECT a, CASE WHEN b = 0 THEN CAST(raise_error('boom') AS BIGINT) ELSE b END AS g FROM t) AS q WHERE a > 0` gives `1 row(s), no error` filter-above
  - `SELECT a, g FROM (SELECT * FROM (SELECT a, CASE WHEN b = 0 THEN CAST(raise_error('boom') AS BIGINT) ELSE b END AS g FROM t) AS q ORDER BY a DESC) AS r LIMIT 1` gives `raises: [USER_RAISED_EXCEPTION] boom SQLSTATE: P0001` limit-above
  - `SELECT x.a, x.g FROM (SELECT a, CASE WHEN b = 0 THEN CAST(raise_error('boom') AS BIGINT) ELSE b END AS g FROM t) AS x JOIN (SELECT a FROM t WHERE a > 100) AS e ON x.a = e.a` gives `0 row(s), no error` empty-join
  - `SELECT count(*) AS n FROM (SELECT a, CASE WHEN b = 0 THEN CAST(raise_error('boom') AS BIGINT) ELSE b END AS g FROM t) AS q` gives `1 row(s), no error` count-above
  - `SELECT a, g FROM (SELECT a, CASE WHEN b = 0 THEN CAST(raise_error('boom') AS BIGINT) ELSE b END AS g FROM t) AS q` gives `raises: [USER_RAISED_EXCEPTION] boom SQLSTATE: P0001` all-read


# frontend


## spark-implicit-casts: Implicit casts: ANSI promotes by precedence and parses strings strictly; legacy goes through double


Engine: spark 4.3.0; area: frontend; status: no-finding; evidence: probe.


Verdict: ANSI: `1 + '2'` is `BIGINT` 3, `'1.5' + 1` raises; legacy: double; `INT + 1.5` is decimal

Under ANSI, types widen by the precedence list: `1 + 1.5` (a decimal literal) is `decimal(3,1)`, `INT + DOUBLE` `double`, `BIGINT + FLOAT` `double`, `TINYINT + SMALLINT` `smallint`, `DECIMAL(20,0) + DOUBLE` `double`. A string next to an integer is cast to `BIGINT`, next to a `FLOAT`, `DOUBLE` or decimal to `DOUBLE` (`'1' + CAST(1 AS FLOAT)` and `1.1 + '2'` are doubles), and a lone string argument of [abs](../reference/types.Within.md#sverify.types.Within.abs) or unary `-` is read as `DOUBLE`: `1 + '2'` is 3 as `BIGINT`, `1 = '1'` true, but `'1.5' + 1` and `1 = '1.0'` raise `CAST_INVALID_INPUT`, and `1 + 'x'` too. Without ANSI the string goes to `DOUBLE` (`1 + '2'` is 3.0, `'1.5' + 1` 2.5, `1 + 'x'` NULL) and `FLOAT + INT` stays `FLOAT`.

`/` always divides as `DOUBLE` for integers (`typeof(1 / 2)` is `double`) and as a decimal for decimals. Comparing `BIGINT` with `DOUBLE` casts to `DOUBLE`: `9007199254740993L = 9007199254740992.0D` is true. `DATE = '2024-01-01'` casts the string to a date.

The reference: A Substrait call takes the types its plan declares; casts are explicit. The SQL writer casts every operand and literal (`sverify_spark.dialect`), so no implicit cast decides a result.

Options: `implicit_casts`.

Constructs: `+`, `=`, `/`, `coalesce`, `concat`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

Provenance:

- 2026-11-05, docs, by Spark characterization session (#738): Spark's docs at tag v4.3.0.
  - <https://github.com/apache/spark/blob/v4.3.0/docs/sql-ref-ansi-compliance.md#L229-L321> Type coercion: type precedence and least common type resolution
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `implicit-casts-numeric` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `implicit-casts-string` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `implicit-cast-string-fraction` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `implicit-cast-int-equals-fraction` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `implicit-cast-bad-string` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `implicit-cast-compare-bad-string` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `float-arith` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/typeCoercion/native/implicitTypeCasts.sql.out#L10-L15> `1 + '2'` is 3, a `bigint` (ANSI on)
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/typeCoercion/native/promoteStrings.sql.out#L10-L15> `'1' + cast(1 as tinyint)` is a `bigint` (ANSI on)
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/typeCoercion/native/implicitTypeCasts.sql.out#L34-L39> `4 / '2'` is 2.0, a `double`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/predicate-functions.sql.out#L178-L183> `1 = '1'` is true (ANSI on)
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/typeCoercion/native/decimalPrecision.sql.out#L90-L95> `cast(1 as int) + cast(1 as decimal(10, 0))` is `decimal(11,0)`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/typeCoercion/native/decimalPrecision.sql.out#L714-L719> `cast(1 as decimal(20, 0)) + cast(1 as double)` is a `double`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/typeCoercion/native/division.sql.out#L10-L15> `tinyint / tinyint` is a `double`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/typeCoercion/native/promoteStrings.sql.out#L42-L47> `'1' + cast(1 as float)` is a `double` under ANSI
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/typeCoercion/native/promoteStrings.sql.out#L58-L63> `'1' + cast(1 as decimal(10,0))` is a `double` under ANSI
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/typeCoercion/native/implicitTypeCasts.sql.out#L42-L47> `1.1 + '2'` is the double 3.1
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/operators.sql.out#L546-L559> `abs('-2.19')` and `negative('-1.11')` read the string as a `double`


## spark-literal-types: Literals: `INT`, then `BIGINT`, then `DECIMAL`; `1.5` is a decimal, `1e0` a double


Engine: spark 4.3.0; area: frontend; status: no-finding; evidence: probe.


Verdict: `1` int; `2147483648` bigint; `1.5` decimal(2,1); `1e0`, `1.5D` double; suffixes `Y S L F D BD`

An integer literal is the narrowest of `INT`, `BIGINT` and `DECIMAL(p,0)` that holds it (`2147483648` is `bigint`, `9223372036854775808` `decimal(19,0)`). A literal with a point is a decimal (`1.5` is `decimal(2,1)`, `-0.0` `decimal(1,1)`), one with an exponent a `double` (`1e0`). Suffixes pick the type: `1Y` tinyint, `1S` smallint, `1L` bigint, `1.5F` float, `1.5D` double, `1BD` decimal. `NULL` is `void`; `array(1, 2L)` is `array<bigint>`.

So `2147483647 + 1` is `INT` arithmetic and raises under ANSI.

The reference: Substrait literals carry their type; the frontends (the SQL lift, the Ibis producer) choose it, and the Spark writer casts each literal to its declared type.

Options: `literal_types`.

Constructs: `literals`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

Provenance:

- 2026-11-05, docs, by Spark characterization session (#738): Spark's docs at tag v4.3.0.
  - <https://github.com/apache/spark/blob/v4.3.0/docs/sql-ref-literals.md> numeric literals and their suffixes
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `literal-types` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `integer-literal-overflow` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `double-zero-literal` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `float-literal` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/literals.sql.out#L149-L154> `2147483647`, `-2147483648` are `int`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/literals.sql.out#L157-L162> `9223372036854775807` without a suffix is a `bigint`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/literals.sql.out#L165-L170> `9223372036854775808` is `decimal(19,0)`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/literals.sql.out#L303-L308> `0.3` is `decimal(1,1)`, `-0.18` `decimal(2,2)`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/literals.sql.out#L782-L787> `-0` is an `int`, `-0.0` `decimal(1,1)`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/literals.sql.out#L246-L251> `1D` and `1e10` are `double`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/literals.sql.out#L205-L210> `1F`, `1.2F` are `float`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/literals.sql.out#L18-L23> `1Y` is a `tinyint`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/literals.sql.out#L2-L7> `null` is `void`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/try_arithmetic.sql.out#L58-L79> `2147483647 + 1` inside `try_add(1, …)` raises `ARITHMETIC_OVERFLOW`: `INT` arithmetic, ANSI on


## spark-type-names: Type names: Spark's (`tinyint` … `bigint`, `float`, `double`, `decimal(p,s)`, `timestamp_ntz`)


Engine: spark 4.3.0; area: frontend; status: no-finding; evidence: probe.


Verdict: `typeof` gives Spark's names; `TIMESTAMP` is `timestamp` (LTZ) or `timestamp_ntz` by setting

`typeof` names `tinyint`, `smallint`, `int`, `bigint`, `float`, `double`, `decimal(p,s)`, `string`, `binary`, `boolean`, `date`, `timestamp` (with a local time zone), `timestamp_ntz`, `interval day`, `interval month`, `array<…>`, `map<…>`, `variant`, `void` for NULL. Aliases parse: `BYTE`, `SHORT`, `INTEGER`, `LONG`, `REAL`, `DEC` (`decimal(10,0)`), `NUMERIC`. `VARCHAR(n)` and `CHAR(n)` in a cast are plain `string` and keep every character (`CAST('abcd' AS VARCHAR(3))` is `abcd`). `TIMESTAMP` means `timestamp_ntz` under `spark.sql.timestampType=TIMESTAMP_NTZ`.

The reference: `typeof` folds to DuckDB's names whichever engine runs the plan (duckdb-typeof-names). The SQL writer names Spark's types itself (`sverify_spark.dialect`).

Options: `type_names`.

Constructs: `typeof`, `CAST`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

Provenance:

- 2026-11-05, docs, by Spark characterization session (#738): Spark's docs at tag v4.3.0.
  - <https://github.com/apache/spark/blob/v4.3.0/docs/sql-ref-datatypes.md#L22-L80>
- 2026-11-05, probe, by sverify_dev.probe_spark on homelab (Spark characterization session, \#738): `sverify_dev.probe_spark` runs each query four times on one local session: with `spark.sql.ansi.enabled` true and false, on the folded path (the optimizer evaluates a query over `VALUES` on the driver) and on the codegen path (`ConvertToLocalRelation` and `ConstantFolding` excluded, so the query runs as a job with whole-stage code generation). probes.json keeps one result per ANSI setting where the two paths agree. Spark 4.3.0 (pyspark 4.3.0), Java 21.0.12, Linux x86_64, `local[2]`, session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`.
  - probe `type-names` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `type-names-ltz-default` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `varchar-length` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
  - probe `literal-types` in [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/spark/probes/probes.json)
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/misc-functions.sql.out#L2-L7> `typeof(null)` is `void`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/misc-functions.sql.out#L18-L23> `typeof` of `1Y`, `1S`, `1`, `1L`: `tinyint`, `smallint`, `int`, `bigint`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/misc-functions.sql.out#L26-L31> `float`, `double`, `decimal(2,1)`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/misc-functions.sql.out#L34-L39> `date`, `timestamp`, `interval day`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/misc-functions.sql.out#L50-L55> `array<int>`, `map<int,int>`, `struct<a:int,b:string>`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/execute-immediate.sql.out#L1102-L1107> `typeof` of a `TIMESTAMP_NTZ` literal is `timestamp_ntz`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/cast.sql.out#L958-L963> `cast('1.0 ' as DEC)` is `decimal(10,0)`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/cast.sql.out#L360-L365> `CAST(NULL AS long)` is a `bigint`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/charvarchar.sql.out#L1171-L1184> `cast(v as varchar(1))` is a `string` and keeps every character (`Spark-`)


# io


## spark-io: I/O: Parquet, ORC, CSV, JSON, XML, text and Avro; Hadoop file systems; catalogs by configuration


Engine: spark 4.3.0; area: io; status: no-finding; evidence: engine_test.


Verdict: data sources by [format](../reference/io.Contract.md#sverify.io.Contract.format); `s3a://`, `abfss://`, `gs://` through Hadoop connectors; `spark.sql.catalog.*`

Spark reads and writes Parquet, ORC, CSV, JSON, XML, text and binary files with its built-in sources, and Avro with the bundled `spark-avro` module. Object stores go through Hadoop's file system connectors (`s3a://`, `abfss://`, `gs://`), which need their jars and credentials in the Hadoop configuration (`spark.hadoop.*`). Catalogs other than the session's are plugins named by `spark.sql.catalog.<name>` (Iceberg's `SparkCatalog`, Delta's `DeltaCatalog`, Unity Catalog's), each from its own package. Parquet keeps `TIMESTAMP_NTZ` and `TIMESTAMP_LTZ` apart and stores decimals by precision. Written and read back without a header or schema, a CSV column comes back as a `string` named `_c0`, and a JSON integer as a `bigint`; Parquet and ORC keep `int`.

The reference: I/O is outside what a plan computes; sverify's `io` modules read and write the formats, and `sverify_spark.engine` hands Spark tables as temporary views.

Options: `io_formats`, `object_stores`, `catalogs`.

Constructs: `spark.read`, `DataFrameWriter`, `CREATE TABLE USING`, `spark.sql.catalog`.

Settings: `{"spark.sql.ansi.enabled": [true, false]}`.

Provenance:

- 2026-11-05, docs, by Spark characterization session (#738): Spark's docs at tag v4.3.0.
  - <https://github.com/apache/spark/blob/v4.3.0/docs/sql-data-sources.md> the built-in data sources
  - <https://github.com/apache/spark/blob/v4.3.0/docs/cloud-integration.md> object stores through Hadoop connectors
  - <https://github.com/apache/spark/blob/v4.3.0/docs/sql-ref-syntax-ddl-create-table-datasource.md> `CREATE TABLE … USING`
- 2026-11-05, engine-test, by sverify_dev.spark_tests (Spark evidence session): Spark's SQL query tests at tag v4.3.0: the golden files under results/ run with ANSI on, those under results/nonansi/ with it off.
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/sql-on-files.sql.out#L55-L60> `SELECT * FROM parquet.<dir>` reads back a table written `USING PARQUET`: `1`, an `int`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/sql-on-files.sql.out#L116-L121> the same for ORC: `1`, an `int`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/sql-on-files.sql.out#L177-L182> the same for CSV: `1` as `_c0`, a `string` (no header, no schema inference)
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/sql-on-files.sql.out#L238-L243> the same for JSON: `1`, a `bigint`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/sql-on-files.sql.out#L262-L283> a JSON read from an `https://` path fails with `FAILED_READ_FILE.UNSUPPORTED_FILE_SYSTEM` from Hadoop's `HttpsFileSystem`: paths go through Hadoop file systems
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/to_from_avro.sql.out#L101-L113> without the `spark-avro` module, `to_avro` raises `AVRO_NOT_LOADED_SQL_FUNCTIONS_UNUSABLE`
- 2026-11-05, source-reading, by Spark evidence session: Read at tag v4.3.0 (commit 98bc0212).
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/main/resources/META-INF/services/org.apache.spark.sql.sources.DataSourceRegister#L18-L29> the built-in sources registered by short name: CSV, JDBC, JSON, noop, ORC, Parquet, text, XML, binary files, and the streaming ones
  - <https://github.com/apache/spark/blob/v4.3.0/connector/avro/src/main/resources/META-INF/services/org.apache.spark.sql.sources.DataSourceRegister#L18> Avro is registered by the separate `connector/avro` module
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/main/scala/org/apache/spark/sql/execution/datasources/DataSource.scala#L687-L720> `lookupDataSource` finds a format by its short name through `ServiceLoader`, else by class name; a missing Avro raises `failedToFindAvroDataSourceError`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/core/src/main/scala/org/apache/spark/sql/execution/datasources/DataSource.scala#L821-L834> file paths are qualified through Hadoop's `Path.getFileSystem(hadoopConf)`
  - <https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/connector/catalog/Catalogs.scala#L46-L67> `Catalogs.load` reads the plugin class from `spark.sql.catalog.<name>` and instantiates it as a `CatalogPlugin`
