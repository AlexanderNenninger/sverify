# Spark characterization

What open-source Spark does at each of the core's options
([core-semantics.md](../../../docs/core-semantics.md)), recorded as facts, one
JSON document each in [facts/](./), in the format of
[fact.schema.json](../../fact.schema.json) (`python -m sverify_dev.facts` checks
them). They are the evidence `Profile.spark`
(`engines/spark/Sverify/Spark/Profile.lean`, the profile `verify(semantics="spark")`
checks under; [Spark as a
profile](../../../docs/engine-profiles.md#spark-as-a-profile), #739) and its row
of the realizability table are built from. Databricks and Photon are out of scope.

Spark here is 4.3.0: the Python package `pyspark` 4.3.0, the version
`uv.lock` pins, and its sources at tag
[`v4.3.0`](https://github.com/apache/spark/tree/v4.3.0) (commit `98bc0212`).
The facts' `engine_version` is `4.3.0`. What is probed is Spark SQL, which
`sverify_spark.engine` writes plans to (`sverify_spark.dialect`), on a local
session.

Each fact names the items of the characterization checklist
([areas.json](../../areas.json)) it settles; `python -m sverify_dev.facts
--coverage spark` lists them, and the rows of the engine choice tables each
fact settles. Every row and item is settled.

## How the facts are judged

The facts are judged as every engine's are
([../README.md](../../README.md#how-the-facts-are-judged)). A fact's `status` is `open` where Spark differs from the reference and
the profile has not decided how to bridge it, and `no-finding` where Spark
gives the reference natively under the settings it records.

Spark's behaviour turns on one setting above all: `spark.sql.ansi.enabled`,
on by default since 4.0 and in sverify's session (`SPARK_CONF` in
`sverify_spark.dialect`). With it on, integer overflow, division by zero, bad
casts and indexes out of range raise, as the reference's defaults do. With
it off they wrap or give NULL. Every probe runs under both, and each fact
says what each gives; its `status` judges the ANSI behaviour, the one the
profile targets. The other settings that change results are in
[exec-settings](spark-exec-settings.json).

## The probes

`python -m sverify_dev.probe_spark` (`python/tools/sverify_dev/probe_spark.py`)
writes [probes.json](../probes/probes.json): 273 SQL queries, each with its result.
Every query runs four times on one local session, with ANSI on and off, and
on each of Spark's two paths for a small query:

- folded: the optimizer evaluates a query over a `VALUES` table on the
  driver with the interpreted expressions (`ConvertToLocalRelation`,
  `ConstantFolding`), as it does for the small tables sverify hands Spark;
- codegen: those two rules are excluded, so the query runs as a job with
  whole-stage code generation, as it does over a real table.

Where the two paths agree, an entry keeps one result per ANSI setting
(`ansi=true`, `ansi=false`); where they differ, both
(`ansi=true folded`, `ansi=true codegen`). Facts cite the entries by their
`construct`. A JVM is too heavy for the test suite, so no test checks the
file is current; rerun it after a Spark upgrade, on homelab under
CLAUDE.md's rules:

```bash
cd python && uv run python -m sverify_dev.probe_spark --write
```

The probes ran on homelab: Linux x86-64, OpenJDK 21.0.12, `local[2]`,
session time zone UTC, `spark.sql.timestampType=TIMESTAMP_NTZ`. The order of
ties after a shuffle varies between runs (`sort-ties`), so a rerun can change
those entries. The trigonometric functions use `java.lang.Math` and a NaN
that arithmetic creates takes the CPU's sign, so their last bit and that sign
are the platform's ([exec-platform](spark-exec-platform.json)).

Most facts also cite Spark's docs or its source at `v4.3.0`. Seven findings are upstream bugs, SP-1 to SP-7 in
[upstream/bugs](../../../docs/upstream/bugs/), and one a spec gap,
[ST-16](../../../docs/upstream/bugs/ST-16.json).

## Spark's tests

Spark ships its SQL tests with their expected output at each release tag:
the queries in `sql/core/src/test/resources/sql-tests/inputs/` and the golden
files `results/*.sql.out` that `SQLQueryTestSuite` checks. Those under
`results/` run with ANSI on, those under `results/nonansi/` with it off, in
the time zone America/Los_Angeles. A fact's `engine-test` check links each
case that pins its behaviour at `v4.3.0`, from its `-- !query` line to its
last line of output, with a note on what it shows.

`python -m sverify_dev.spark_tests` (`python/tools/sverify_dev/spark_tests.py`)
clones the tests at the tag into `~/.cache/sverify/spark-tests` (a sparse
clone, about 20 MB) and searches them; `check` checks that every link names a
case of a golden file at the tag, and `replay` runs a golden file on the
local `pyspark` and compares the output (it needs a JVM):

```bash
cd python
uv run python -m sverify_dev.spark_tests search 'try_add\(' --file nonansi
uv run python -m sverify_dev.spark_tests check
```

`python -m sverify_dev.spark_replay` (`python/tools/sverify_dev/spark_replay.py`, #2615)
replays the golden files against `Rel.eval`, as `sverify_dev.slt` does for DuckDB's
sqllogictests. It reads each file's setup into tables, lifts each query with the Spark
SQL front end (#866), and compares the model's rows with the golden output, parsed by
type. A query enters the gate only where sverify's own Spark session, under
`SPARK_CONF`, reproduces the golden output (the control, `--control` on homelab,
[control.json](../replay/control.json)). The ledgers are in [../replay/](../replay/),
one per golden file:

<!-- replay:start -->
Totals over 16290 queries of Spark's `v4.3.0` golden files: 978 agree, 0 disagree, 8964 refused, 6348 skipped; skipped by reason: settings 4299, setup 1858, nondeterministic 120, ties 54, unparsed 17; refused by what each waits on: #3499 6887, design 1677, #813 107, #27 93, SP-12 89, #320 45, SG-12 30, SG-15 18, #345 11, #319 6, #1725 1. 4 of the agreements rest on a cell whose text is ambiguous (a string `NULL`). Spark, running the lowered plan, gives the golden rows for 934 of the 974 agreements on rows ([engine.json](../replay/engine.json)); refused 40.

| File | Agree | Disagree | Refused | Skipped | Refused by |
|---|---:|---:|---:|---:|---|
| [alias-resolution-edge-cases](../replay/alias-resolution-edge-cases.json) | 1 | 0 | 5 | 0 | #3499 4, design 1 |
| [cast](../replay/cast.json) | 13 | 0 | 157 | 100 | #3499 144, design 12, #1725 1 |
| [column-resolution-aggregate](../replay/column-resolution-aggregate.json) | 2 | 0 | 7 | 0 | design 6, #3499 1 |
| [column-resolution-sort](../replay/column-resolution-sort.json) | 1 | 0 | 2 | 0 | design 1, #3499 1 |
| [columnresolution-views](../replay/columnresolution-views.json) | 6 | 0 | 0 | 7 |  |
| [comments](../replay/comments.json) | 9 | 0 | 0 | 0 |  |
| [conditional-functions](../replay/conditional-functions.json) | 6 | 0 | 4 | 6 | #3499 4 |
| [cte](../replay/cte.json) | 9 | 0 | 22 | 16 | design 16, #3499 4, SP-12 1, #813 1 |
| [cte-command](../replay/cte-command.json) | 2 | 0 | 0 | 4 |  |
| [cte-legacy](../replay/cte-legacy.json) | 8 | 0 | 5 | 11 | #3499 3, design 2 |
| [cte-nested](../replay/cte-nested.json) | 17 | 0 | 5 | 2 | #3499 3, design 2 |
| [cte-nonlegacy](../replay/cte-nonlegacy.json) | 11 | 0 | 5 | 8 | #3499 3, design 2 |
| [cte-with-multi-children-operators](../replay/cte-with-multi-children-operators.json) | 6 | 0 | 8 | 0 | design 8 |
| [decimalArithmeticOperations](../replay/decimalArithmeticOperations.json) | 9 | 0 | 15 | 26 | #27 7, #3499 7, SG-12 1 |
| [double-quoted-identifiers](../replay/double-quoted-identifiers.json) | 2 | 0 | 6 | 8 | #3499 5, design 1 |
| [double-quoted-identifiers-enabled](../replay/double-quoted-identifiers-enabled.json) | 1 | 0 | 3 | 12 | #3499 3 |
| [except](../replay/except.json) | 6 | 0 | 1 | 2 | #3499 1 |
| [except-all](../replay/except-all.json) | 17 | 0 | 2 | 0 | #3499 1, design 1 |
| [group-by](../replay/group-by.json) | 7 | 0 | 9 | 79 | design 5, #3499 4 |
| [group-by-alias](../replay/group-by-alias.json) | 5 | 0 | 20 | 9 | design 10, #3499 8, SP-12 2 |
| [group-by-all](../replay/group-by-all.json) | 11 | 0 | 17 | 0 | design 11, #3499 4, #27 1, #813 1 |
| [group-by-all-duckdb](../replay/group-by-all-duckdb.json) | 6 | 0 | 3 | 0 | #3499 2, design 1 |
| [group-by-ordinal](../replay/group-by-ordinal.json) | 10 | 0 | 21 | 2 | #3499 13, design 8 |
| [having](../replay/having.json) | 7 | 0 | 39 | 3 | #3499 34, design 5 |
| [inner-join](../replay/inner-join.json) | 1 | 0 | 0 | 0 |  |
| [intersect-all](../replay/intersect-all.json) | 8 | 0 | 2 | 7 | #3499 1, design 1 |
| [literals](../replay/literals.json) | 15 | 0 | 44 | 2 | #3499 20, design 17, SG-12 7 |
| [name-precedence-in-order-by-and-having-with-conflicting-attributes](../replay/name-precedence-in-order-by-and-having-with-conflicting-attributes.json) | 1 | 0 | 11 | 30 | design 11 |
| [natural-join](../replay/natural-join.json) | 13 | 0 | 16 | 1 | SG-15 9, design 6, #3499 1 |
| [operators](../replay/operators.json) | 13 | 0 | 57 | 7 | #3499 52, SG-12 4, design 1 |
| [order-by](../replay/order-by.json) | 2 | 0 | 23 | 10 | #3499 17, design 6 |
| [order-by-alias](../replay/order-by-alias.json) | 3 | 0 | 10 | 4 | #3499 5, design 4, SP-12 1 |
| [order-by-and-having-on-top-of-aggregate-with-join](../replay/order-by-and-having-on-top-of-aggregate-with-join.json) | 18 | 0 | 96 | 30 | design 96 |
| [order-by-ordinal](../replay/order-by-ordinal.json) | 3 | 0 | 20 | 1 | design 18, #3499 2 |
| [outer-join](../replay/outer-join.json) | 1 | 0 | 1 | 0 | #3499 1 |
| [parse-query-correctness](../replay/parse-query-correctness.json) | 21 | 0 | 10 | 0 | design 10 |
| [pipe-operators](../replay/pipe-operators.json) | 1 | 0 | 248 | 35 | design 219, #3499 29 |
| [postgreSQL__boolean](../replay/postgreSQL__boolean.json) | 3 | 0 | 37 | 31 | #3499 37 |
| [postgreSQL__case](../replay/postgreSQL__case.json) | 8 | 0 | 0 | 13 |  |
| [postgreSQL__comments](../replay/postgreSQL__comments.json) | 5 | 0 | 0 | 1 |  |
| [postgreSQL__create_view](../replay/postgreSQL__create_view.json) | 2 | 0 | 0 | 2 |  |
| [postgreSQL__int4](../replay/postgreSQL__int4.json) | 9 | 0 | 8 | 29 | #3499 8 |
| [postgreSQL__join](../replay/postgreSQL__join.json) | 19 | 0 | 19 | 84 | design 10, #3499 9 |
| [postgreSQL__numeric](../replay/postgreSQL__numeric.json) | 4 | 0 | 58 | 23 | #3499 53, design 4, #27 1 |
| [postgreSQL__select](../replay/postgreSQL__select.json) | 9 | 0 | 2 | 20 | #3499 2 |
| [postgreSQL__select_distinct](../replay/postgreSQL__select_distinct.json) | 12 | 0 | 0 | 5 |  |
| [postgreSQL__select_having](../replay/postgreSQL__select_having.json) | 5 | 0 | 5 | 0 | #3499 3, design 2 |
| [postgreSQL__select_implicit](../replay/postgreSQL__select_implicit.json) | 2 | 0 | 13 | 11 | design 7, #3499 6 |
| [postgreSQL__strings](../replay/postgreSQL__strings.json) | 1 | 0 | 112 | 5 | #3499 112 |
| [postgreSQL__text](../replay/postgreSQL__text.json) | 1 | 0 | 32 | 5 | #3499 31, design 1 |
| [postgreSQL__union](../replay/postgreSQL__union.json) | 13 | 0 | 23 | 32 | #3499 23 |
| [postgreSQL__with](../replay/postgreSQL__with.json) | 8 | 0 | 36 | 21 | #3499 17, #320 14, design 5 |
| [predicate-functions](../replay/predicate-functions.json) | 31 | 0 | 60 | 2 | #3499 44, design 16 |
| [query_regex_column](../replay/query_regex_column.json) | 2 | 0 | 14 | 12 | design 14 |
| [selectExcept](../replay/selectExcept.json) | 1 | 0 | 1 | 35 | #3499 1 |
| [sql-compatibility-functions](../replay/sql-compatibility-functions.json) | 2 | 0 | 11 | 1 | #3499 10, design 1 |
| [string-functions](../replay/string-functions.json) | 1 | 0 | 282 | 2 | #3499 278, design 4 |
| [subquery__in-subquery__in-count-bug](../replay/subquery__in-subquery__in-count-bug.json) | 4 | 0 | 12 | 0 | SP-12 4, #345 4, design 3, #813 1 |
| [subquery__in-subquery__in-nullability](../replay/subquery__in-subquery__in-nullability.json) | 2 | 0 | 4 | 0 | SP-12 4 |
| [subquery__in-subquery__not-in-unit-tests-single-column](../replay/subquery__in-subquery__not-in-unit-tests-single-column.json) | 8 | 0 | 0 | 0 |  |
| [subquery__in-subquery__not-in-unit-tests-single-column-literal](../replay/subquery__in-subquery__not-in-unit-tests-single-column-literal.json) | 4 | 0 | 0 | 0 |  |
| [subquery__in-subquery__simple-in](../replay/subquery__in-subquery__simple-in.json) | 2 | 0 | 0 | 7 |  |
| [subquery__scalar-subquery__scalar-subquery-count-bug](../replay/subquery__scalar-subquery__scalar-subquery-count-bug.json) | 3 | 0 | 7 | 6 | #813 7 |
| [subquery__scalar-subquery__scalar-subquery-predicate](../replay/subquery__scalar-subquery__scalar-subquery-predicate.json) | 2 | 0 | 18 | 32 | #813 14, #3499 3, design 1 |
| [table-aliases](../replay/table-aliases.json) | 6 | 0 | 7 | 0 | design 5, #3499 2 |
| [timestamp-ntz](../replay/timestamp-ntz.json) | 3 | 0 | 22 | 5 | #3499 19, design 3 |
| [typeCoercion__native__binaryComparison](../replay/typeCoercion__native__binaryComparison.json) | 2 | 0 | 262 | 0 | #3499 218, design 44 |
| [typeCoercion__native__caseWhenCoercion](../replay/typeCoercion__native__caseWhenCoercion.json) | 4 | 0 | 140 | 0 | #3499 117, design 23 |
| [typeCoercion__native__decimalPrecision](../replay/typeCoercion__native__decimalPrecision.json) | 440 | 0 | 704 | 0 | #3499 536, design 104, #27 64 |
| [typeCoercion__native__division](../replay/typeCoercion__native__division.json) | 4 | 0 | 140 | 0 | #3499 102, design 23, #27 15 |
| [typeCoercion__native__ifCoercion](../replay/typeCoercion__native__ifCoercion.json) | 4 | 0 | 140 | 0 | #3499 117, design 23 |
| [typeCoercion__native__implicitTypeCasts](../replay/typeCoercion__native__implicitTypeCasts.json) | 3 | 0 | 40 | 3 | #3499 23, design 15, #27 2 |
| [typeCoercion__native__inConversion](../replay/typeCoercion__native__inConversion.json) | 22 | 0 | 266 | 0 | #3499 215, design 51 |
| [typeCoercion__native__promoteStrings](../replay/typeCoercion__native__promoteStrings.json) | 4 | 0 | 311 | 0 | #3499 195, design 113, #27 2, SG-12 1 |
| [typeCoercion__native__widenSetOperationTypes](../replay/typeCoercion__native__widenSetOperationTypes.json) | 5 | 0 | 139 | 0 | #3499 116, design 23 |
| [typeCoercion__native__windowFrameCoercion](../replay/typeCoercion__native__windowFrameCoercion.json) | 9 | 0 | 15 | 0 | #3499 12, design 3 |
| [union](../replay/union.json) | 2 | 0 | 4 | 3 | #3499 3, design 1 |
| [union-per-child-output-deduplication](../replay/union-per-child-output-deduplication.json) | 8 | 0 | 0 | 0 |  |
| [using-join](../replay/using-join.json) | 15 | 0 | 25 | 0 | design 13, #3499 7, SG-15 5 |
| [view-schema-binding](../replay/view-schema-binding.json) | 3 | 0 | 0 | 3 |  |
| [view-schema-binding-config](../replay/view-schema-binding-config.json) | 1 | 0 | 0 | 11 |  |
| [view-schema-evolution](../replay/view-schema-evolution.json) | 5 | 0 | 0 | 12 |  |
| [view-schema-type-evolution](../replay/view-schema-type-evolution.json) | 2 | 0 | 0 | 8 |  |
| [window](../replay/window.json) | 1 | 0 | 25 | 41 | #3499 22, design 2, SG-12 1 |
<!-- replay:end -->

The golden files run each query once and sort the rows of a query without an
`ORDER BY`, so they cannot show what varies between runs or partitionings
(ties, the order of a sum); the [evidence table](#evidence-fact-by-fact) gives
the reason for each fact with no case.

Reading the tests corrected four facts: `FLOAT / FLOAT` is a `DOUBLE`
([fp32](spark-fp32.json)); under ANSI a string next to a `FLOAT`,
`DOUBLE` or decimal is read as `DOUBLE`
([implicit-casts](spark-implicit-casts.json));
`try_element_at(a, 0)` raises like `element_at`
([try-variants](spark-try-variants.json),
[list-index](spark-list-index.json)); and XML is a built-in source
([io](spark-io.json)).

## Fuzzing the open deviations

`python -m sverify_dev.spark_fuzz` (`python/tools/sverify_dev/spark_fuzz.py`)
runs each open deviation's constructs on random rows that lean on the edges
the fact names (bounds, zeros, NaN, ±inf, NULL, long decimals), under ANSI on
and off, on both paths, and compares each result (its value, its type, or its
error class) with a model of what the fact says. Aggregates run over many
groups with `spark.sql.leafNodeDefaultParallelism` at 1, 2 and 3: Spark scans
a local table in slices of consecutive rows, and the models of the sums,
`avg`, the variances and the covariances follow the fact's algorithm slice by
slice, then merge the partial results in any order. Where the construct has
a DuckDB form, `Rel.eval` (the portable profile of sverify's lift) runs on
the same rows, and the run counts the rows where Spark's value differs from
it. The run writes [fuzz.json](../probes/fuzz.json): per target, the seed, the rows,
the settings, the counts and any findings. It ran on homelab:

```bash
cd python && uv run python -m sverify_dev.spark_fuzz --rows 300 --seed 738
```

The run of 2026-11-05 (Spark 4.3.0, Java 21.0.12, Linux x86-64) checked
145,610 results over 44 targets, which cover the 36 open deviations, and
every one came out as its fact says. `--dry` runs the models alone, without
Spark. The fuzzing corrected four facts first:

- `-x` of a decimal past 34 digits rounds half to even (`DECIMAL128`), and
  `abs` rounds only a negative value
  ([decimal-negate](spark-decimal-negate.json),
  [SP-1](../../../docs/upstream/bugs/SP-1.json)); `0 - x` keeps the scale only up to
  6, so the workaround SP-1 proposes loses a digit past it;
- `pmod` on doubles adds the divisor only to a negative remainder
  ([double-modulus](spark-double-modulus.json));
- `power(±1, ±inf)` and `power(1, NaN)` are NaN, `StrictMath.pow`'s rule
  ([math-domain](spark-math-domain.json));
- decimal text with more than 38 integer digits raises
  `NUMERIC_OUT_OF_SUPPORTED_RANGE` ([exec-size-limits](spark-exec-size-limits.json)).

A fact's `fuzz` check names its targets in [fuzz.json](../probes/fuzz.json). Where a
target covers only some of a row's types (`DOUBLE` and not `FLOAT`, `BIGINT`
and not the narrower integers), the row keeps `probe` for the others.

## The Spark diff

How each Substrait option is answered on Spark 4.3.0, native or by a shim, is
the Spark section of the generated
[realizability table](../../../docs/realizability.md#spark-430), with the
facts each row rests on. A fact's `description` holds what Spark does, under
ANSI mode and with it off, and how sverify writes around it. The table marks 17
options "not characterized": they are outside the prototype slice, and the
profile allows every core behaviour there, as the DuckDB and Polars profiles
do for the same options. A current Spark fact lists each of them in its
`options`, except `distribution`, which no Spark fact lists.

## Evidence, fact by fact

The strongest check behind each fact (`evidence`, in the order docs < source
< engine_test < probe < fuzz < proof), the cases of Spark's tests it links,
and for an open deviation the fuzzed results that came out as it says. The table
is written from the facts and from [fuzz.json](../probes/fuzz.json) on main.

<!-- evidence:start -->
Of the 150 facts, 110 on probe, 37 on fuzz, 2 on source, 1 on engine_test; 61 link cases of Spark's tests.

| Fact | Status | Evidence | Spark's tests | Fuzz |
|---|---|---|---|---|
| [alias-hidden-by-column](spark-alias-hidden-by-column.json) | no-finding | probe | none | — |
| [asof-join](spark-asof-join.json) | no-finding | probe | 2 cases | — |
| [asof-join-scan](spark-asof-join-scan.json) | decided | probe | none | — |
| [asof-union-window](spark-asof-union-window.json) | no-finding | probe | none | — |
| [avg-double](spark-avg-double.json) | open | fuzz | 4 cases | 2880 of 2880 |
| [avg-int](spark-avg-int.json) | shimmed | fuzz | 6 cases | 164 of 164 |
| [bigint-to-double](spark-bigint-to-double.json) | no-finding | probe | none | — |
| [calendar-range](spark-calendar-range.json) | shimmed | probe | none | — |
| [case](spark-case.json) | no-finding | probe | 2 cases | — |
| [case-collated](spark-case-collated.json) | workaround | probe | none | — |
| [cast-decimal](spark-cast-decimal.json) | no-finding | probe | none | — |
| [cast-double-to-int](spark-cast-double-to-int.json) | no-finding | probe | 7 cases | — |
| [cast-int-narrow](spark-cast-int-narrow.json) | no-finding | probe | none | — |
| [cast-string](spark-cast-string.json) | open | fuzz | 12 cases | 4962 of 4962 |
| [clustered](spark-clustered.json) | no-finding | probe | none | — |
| [collect-empty](spark-collect-empty.json) | shimmed | probe | none | — |
| [column-collation](spark-column-collation.json) | workaround | probe | none | — |
| [concat](spark-concat.json) | no-finding | probe | 3 cases | — |
| [corr](spark-corr.json) | decided | fuzz | 5 cases | 204 of 204 |
| [corr-underflow](spark-corr-underflow.json) | shimmed | probe | none | — |
| [covar](spark-covar.json) | decided | fuzz | 2 cases | 408 of 408 |
| [covar-zero-sign](spark-covar-zero-sign.json) | decided | probe | none | — |
| [current-timestamp-per-query](spark-current-timestamp-per-query.json) | no-finding | probe | none | — |
| [date-range](spark-date-range.json) | decided | fuzz | 8 cases | 3360 of 3360 |
| [decimal-arith](spark-decimal-arith.json) | no-finding | probe | 10 cases | — |
| [decimal-compare-scale](spark-decimal-compare-scale.json) | shimmed | probe | none | — |
| [decimal-div-rendering](spark-decimal-div-rendering.json) | shimmed | probe | none | — |
| [decimal-int-literal-digits](spark-decimal-int-literal-digits.json) | decided | probe | none | — |
| [decimal-modulus](spark-decimal-modulus.json) | no-finding | probe | none | — |
| [decimal-negate](spark-decimal-negate.json) | shimmed | fuzz | none | 7084 of 7084 |
| [decimal-to-double](spark-decimal-to-double.json) | no-finding | probe | none | — |
| [decimal-trunc-wide](spark-decimal-trunc-wide.json) | shimmed | probe | none | — |
| [derived-table](spark-derived-table.json) | no-finding | probe | none | — |
| [digests](spark-digests.json) | no-finding | probe | none | — |
| [double-arith](spark-double-arith.json) | decided | fuzz | 3 cases | 3600 of 3600 |
| [double-divide](spark-double-divide.json) | decided | fuzz | 7 cases | 1200 of 1200 |
| [double-modulus](spark-double-modulus.json) | decided | fuzz | none | 2380 of 2380 |
| [double-to-decimal](spark-double-to-decimal.json) | shimmed | probe | none | — |
| [elem-rounding](spark-elem-rounding.json) | decided | fuzz | 5 cases | 12000 of 12000 |
| [exec-cte-inlined](spark-exec-cte-inlined.json) | open | probe | none | — |
| [exec-evaluation-order](spark-exec-evaluation-order.json) | no-finding | probe | 5 cases | — |
| [exec-parallel](spark-exec-parallel.json) | open | fuzz | none | 3902 of 3902 |
| [exec-parser-cache](spark-exec-parser-cache.json) | shimmed | probe | none | — |
| [exec-parser-depth](spark-exec-parser-depth.json) | open | probe | none | — |
| [exec-platform](spark-exec-platform.json) | open | fuzz | 1 cases | 16800 of 16800 |
| [exec-settings](spark-exec-settings.json) | open | fuzz | 7 cases | 17942 of 17942 |
| [exec-size-limits](spark-exec-size-limits.json) | open | fuzz | 3 cases | 964 of 964 |
| [exec-streaming-fallback](spark-exec-streaming-fallback.json) | no-finding | source | none | — |
| [explode](spark-explode.json) | no-finding | probe | 12 cases | — |
| [filter-argument](spark-filter-argument.json) | shimmed | probe | none | — |
| [first-last](spark-first-last.json) | no-finding | probe | 7 cases | — |
| [first-last-rendering](spark-first-last-rendering.json) | shimmed | probe | none | — |
| [float-keys](spark-float-keys.json) | no-finding | probe | none | — |
| [float-power-atan2](spark-float-power-atan2.json) | no-finding | probe | none | — |
| [float-round-floor](spark-float-round-floor.json) | shimmed | probe | none | — |
| [floor-ceil-bigint](spark-floor-ceil-bigint.json) | shimmed | probe | none | — |
| [floor-remainder](spark-floor-remainder.json) | no-finding | probe | none | — |
| [fp32](spark-fp32.json) | open | fuzz | 6 cases | 5970 of 5970 |
| [guarded-chain-no-inlining](spark-guarded-chain-no-inlining.json) | no-finding | probe | none | — |
| [guarded-column-lazy](spark-guarded-column-lazy.json) | no-finding | probe | none | — |
| [ieee-arith-linux-x86-64](spark-ieee-arith-linux-x86-64.json) | no-finding | probe | none | — |
| [ieee-arith-macos-arm64](spark-ieee-arith-macos-arm64.json) | no-finding | probe | none | — |
| [ilike-past-ascii](spark-ilike-past-ascii.json) | shimmed | probe | none | — |
| [implicit-casts](spark-implicit-casts.json) | no-finding | probe | 11 cases | — |
| [in-subquery](spark-in-subquery.json) | decided | probe | none | — |
| [int-abs](spark-int-abs.json) | no-finding | probe | 1 cases | — |
| [int-arith](spark-int-arith.json) | no-finding | probe | 8 cases | — |
| [int-divide](spark-int-divide.json) | decided | fuzz | 8 cases | 9594 of 9594 |
| [int-modulus](spark-int-modulus.json) | no-finding | probe | 6 cases | — |
| [int-pow](spark-int-pow.json) | decided | fuzz | none | 1200 of 1200 |
| [int-shift](spark-int-shift.json) | decided | fuzz | 5 cases | 14400 of 14400 |
| [io](spark-io.json) | no-finding | engine_test | 6 cases | — |
| [is-null](spark-is-null.json) | no-finding | probe | none | — |
| [kleene](spark-kleene.json) | no-finding | probe | 9 cases | — |
| [limb-split](spark-limb-split.json) | no-finding | probe | none | — |
| [list-constructor](spark-list-constructor.json) | no-finding | probe | none | — |
| [list-index](spark-list-index.json) | open | fuzz | 13 cases | 6326 of 6326 |
| [list-order](spark-list-order.json) | decided | fuzz | 1 cases | 8400 of 8400 |
| [literal-sign](spark-literal-sign.json) | no-finding | probe | none | — |
| [literal-types](spark-literal-types.json) | no-finding | probe | 10 cases | — |
| [match-functions](spark-match-functions.json) | no-finding | probe | 6 cases | — |
| [math-domain](spark-math-domain.json) | decided | fuzz | none | 10800 of 10800 |
| [mode](spark-mode.json) | open | fuzz | none | — |
| [nan-equality](spark-nan-equality.json) | no-finding | probe | 3 cases | — |
| [nan-is-null](spark-nan-is-null.json) | no-finding | probe | none | — |
| [nan-order](spark-nan-order.json) | no-finding | probe | 3 cases | — |
| [nan-sign](spark-nan-sign.json) | decided | fuzz | none | 4800 of 4800 |
| [negated-nan-literal](spark-negated-nan-literal.json) | no-finding | probe | none | — |
| [nested-equality](spark-nested-equality.json) | no-finding | probe | 2 cases | — |
| [nested-float-compare](spark-nested-float-compare.json) | no-finding | probe | none | — |
| [nonfinite-aggregates](spark-nonfinite-aggregates.json) | decided | fuzz | 5 cases | 820 of 820 |
| [null-keys](spark-null-keys.json) | no-finding | probe | 4 cases | — |
| [null-order](spark-null-order.json) | no-finding | probe | 5 cases | — |
| [opaque-carry](spark-opaque-carry.json) | decided | probe | none | — |
| [parquet-field-ids](spark-parquet-field-ids.json) | workaround | probe | none | — |
| [parquet-read-widths](spark-parquet-read-widths.json) | workaround | probe | none | — |
| [parquet-writer](spark-parquet-writer.json) | workaround | probe | none | — |
| [quantile](spark-quantile.json) | shimmed | fuzz | 5 cases | 2244 of 2244 |
| [raise-set](spark-raise-set.json) | open | fuzz | 13 cases | 25384 of 25384 |
| [range-offset-cast](spark-range-offset-cast.json) | no-finding | probe | none | — |
| [rank](spark-rank.json) | no-finding | probe | 7 cases | — |
| [rank-row-counter](spark-rank-row-counter.json) | decided | source | none | — |
| [regex](spark-regex.json) | shimmed | fuzz | 6 cases | 3600 of 3600 |
| [repeat-count](spark-repeat-count.json) | open | probe | none | — |
| [repeat-nonpositive](spark-repeat-nonpositive.json) | no-finding | probe | none | — |
| [round](spark-round.json) | decided | fuzz | 7 cases | 11956 of 11956 |
| [scalar-subquery](spark-scalar-subquery.json) | no-finding | probe | none | — |
| [set-operations](spark-set-operations.json) | no-finding | probe | 7 cases | — |
| [sign](spark-sign.json) | no-finding | probe | none | — |
| [sort-stability](spark-sort-stability.json) | no-finding | probe | none | — |
| [sorted-pick-rendering](spark-sorted-pick-rendering.json) | shimmed | probe | none | — |
| [stat-degenerate-pairs](spark-stat-degenerate-pairs.json) | no-finding | probe | none | — |
| [stat-merge-depth](spark-stat-merge-depth.json) | decided | probe | none | — |
| [string-agg](spark-string-agg.json) | no-finding | probe | none | — |
| [string-order](spark-string-order.json) | no-finding | probe | none | — |
| [string-plain](spark-string-plain.json) | no-finding | probe | 5 cases | — |
| [strpos](spark-strpos.json) | no-finding | probe | 14 cases | — |
| [struct-cast-by-position](spark-struct-cast-by-position.json) | open | probe | none | — |
| [substring](spark-substring.json) | decided | fuzz | 4 cases | 1200 of 1200 |
| [substring-range](spark-substring-range.json) | decided | fuzz | 2 cases | 794 of 794 |
| [sum-decimal](spark-sum-decimal.json) | open | probe | none | — |
| [sum-double](spark-sum-double.json) | decided | fuzz | 2 cases | 2880 of 2880 |
| [sum-int](spark-sum-int.json) | shimmed | fuzz | 7 cases | 1022 of 1022 |
| [sum-negative-zero](spark-sum-negative-zero.json) | no-finding | probe | none | — |
| [sum-partial-overflow](spark-sum-partial-overflow.json) | shimmed | probe | none | — |
| [temporal-literals](spark-temporal-literals.json) | decided | probe | none | — |
| [temporal-micros](spark-temporal-micros.json) | no-finding | probe | none | — |
| [temporal-order](spark-temporal-order.json) | no-finding | probe | none | — |
| [temporal-renderings](spark-temporal-renderings.json) | shimmed | probe | none | — |
| [time-type](spark-time-type.json) | no-finding | probe | 2 cases | — |
| [time-zones](spark-time-zones.json) | no-finding | probe | 4 cases | — |
| [timestamp-precision](spark-timestamp-precision.json) | no-finding | probe | 10 cases | — |
| [timestamp-session-zone](spark-timestamp-session-zone.json) | no-finding | probe | none | — |
| [try-variants](spark-try-variants.json) | open | fuzz | 13 cases | 7200 of 7200 |
| [type-names](spark-type-names.json) | no-finding | probe | 9 cases | — |
| [ulp-libm](spark-ulp-libm.json) | decided | probe | none | — |
| [unary-zero-sign](spark-unary-zero-sign.json) | no-finding | probe | none | — |
| [unread-raise-skipped](spark-unread-raise-skipped.json) | workaround | probe | none | — |
| [using-key-type](spark-using-key-type.json) | no-finding | probe | none | — |
| [var-pop-one-nan](spark-var-pop-one-nan.json) | no-finding | probe | none | — |
| [var-stddev](spark-var-stddev.json) | decided | fuzz | 6 cases | 1440 of 1440 |
| [void-equality](spark-void-equality.json) | decided | probe | none | — |
| [week-parts](spark-week-parts.json) | no-finding | probe | 10 cases | — |
| [window-agg](spark-window-agg.json) | no-finding | probe | none | — |
| [window-analysis](spark-window-analysis.json) | decided | probe | none | — |
| [window-range](spark-window-range.json) | no-finding | probe | 1 cases | — |
| [window-unread-argument](spark-window-unread-argument.json) | no-finding | probe | none | — |
| [window-values](spark-window-values.json) | no-finding | probe | 7 cases | — |
| [zero-order](spark-zero-order.json) | decided | fuzz | none | 5784 of 5784 |
| [zero-sign](spark-zero-sign.json) | decided | fuzz | 2 cases | 7042 of 7042 |
<!-- evidence:end -->
