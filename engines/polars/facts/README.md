# Polars characterization

What Polars does at each of the core's options
([core-semantics.md](../../../docs/core-semantics.md)), recorded as facts, one
JSON document each in [facts/](./), in the format of
[fact.schema.json](../../fact.schema.json) (`python -m sverify_dev.facts` checks
them). They are the evidence `Profile.polars`
(`engines/polars/Sverify/Polars/Profile.lean`, the profile
`verify(semantics="polars")` will check under, #2545; [Polars as a
profile](../../../docs/engine-profiles.md#polars-as-a-profile)) and its row of the
realizability table are built from.

Polars here is version 2.2.0, the version `uv.lock` pins: the Python
package `polars` 2.2.0 and its Rust crates at tag
[`py-2.2.0`](https://github.com/pola-rs/polars/tree/py-2.2.0) (commit
`08b2814c`). Each fact has a `py-2.2.0` provenance entry, and a fact that
changed from `py-2.1.0` has a successor whose `engine_version` is `py-2.2.0`
(`superseded_by`); the 2.1.0 facts stay as history. What is probed is
Polars's expression API (`pl.col(...)`, `DataFrame.select`, `group_by`,
`sort`, `join`), which `sverify_polars.engine` writes plans to; Polars's
SQL interface (`pl.SQLContext`) is out of scope.

Each fact names the items of the characterization checklist
([areas.json](../../areas.json)) it settles; `python -m sverify_dev.facts
--coverage polars` lists them, and the items no fact settles yet.

## How the facts are judged

The facts are judged as every engine's are
([../README.md](../../README.md#how-the-facts-are-judged)). A fact's `status` is `open` where Polars differs from the reference
and the profile has not decided how to bridge it, and `no-finding` where
Polars gives the reference natively.

## The probes

`python -m sverify_dev.probe_polars` (`python/tools/sverify_dev/probe_polars.py`)
writes [probes.json](../probes/probes.json), which `engines/polars/tests/test_probe_polars.py` checks is
current. It holds two kinds of entry:

- A probe runs a Polars expression on edge cases (0, ±1, ±2, 3, ±7, the
  bounds of each integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one
  row at a time, and compares each row with Lean's outcome of the Substrait
  call under each candidate value of its option (`substrait-check
  --outcomes`), as `sverify_dev.probe` does for DuckDB. `matching` lists the
  candidates that agree on every row; `candidates` gives, for each, the
  number of rows that differ and up to four of them.
- An observation is a short Polars program whose result no single Substrait
  call describes (a sort, a grouping, a cast that fails, a date), with its
  `observed` result.

Facts cite both by their `construct`. Rerun after a Polars or model change:

```bash
cd python && uv run python -m sverify_dev.probe_polars --write
```

The probes ran on macOS arm64. The elementary functions are Rust's `f64`
functions, which call the platform's libm, and the sign of a NaN that
arithmetic creates is the platform's, so no observation depends on either.

## Polars's own tests

`python -m sverify_dev.polars_tests` (`python/tools/sverify_dev/polars_tests.py`, #2615)
replays a slice of Polars's Python unit tests at `py-2.2.0` (MIT,
[LICENSE-polars](../replay/LICENSE-polars)): each query a passing test collects is
translated to Ibis, verified under `semantics="polars"`, and compared three ways: the
model, sverify's run on Polars, and Polars's own result on its developers' inputs. A
collect where the model and the run agree with each other but not with Polars is triaged
in [triage.json](../replay/triage.json), into a translation gap, a fact or a bug. The
ledgers are [../replay/](../replay/), one per module, and the run belongs on homelab:

```bash
cd python && uv run python -m sverify_dev.polars_tests --write
```

CI's `polars-replay` job replays six modules on a pull request and every module in a
merge batch, on main and on release branches, and fails on a new disagreement, an
untriaged collect or a test that no longer agrees, as `duckdb-replay` does for DuckDB. The table
below is rewritten on main from the ledgers (`--write-summary`).

<!-- replay:start -->
Totals over 14804 tests of Polars's `py-2.2.0` suite: 1715 agree, 0 disagree, 6 unattributed, 1161 refused, 250 unproved, 11672 skipped.

| Module | Agree | Disagree | Unattributed | Refused | Unproved | Skipped |
|---|---:|---:|---:|---:|---:|---:|
| [expr/test_arity](../replay/expr__test_arity.json) | 3 | 0 | 0 | 1 | 0 | 8 |
| [expr/test_binary](../replay/expr__test_binary.json) | 0 | 0 | 0 | 0 | 0 | 24 |
| [expr/test_dtype_of](../replay/expr__test_dtype_of.json) | 0 | 0 | 0 | 0 | 0 | 1 |
| [expr/test_dunders](../replay/expr__test_dunders.json) | 2 | 0 | 0 | 0 | 0 | 0 |
| [expr/test_expr_apply_eval](../replay/expr__test_expr_apply_eval.json) | 1 | 0 | 0 | 0 | 0 | 0 |
| [expr/test_expr_multi_cols](../replay/expr__test_expr_multi_cols.json) | 0 | 0 | 0 | 0 | 0 | 5 |
| [expr/test_exprs](../replay/expr__test_exprs.json) | 7 | 0 | 0 | 1 | 1 | 192 |
| [expr/test_is_sorted](../replay/expr__test_is_sorted.json) | 0 | 0 | 0 | 0 | 0 | 17 |
| [expr/test_literal](../replay/expr__test_literal.json) | 0 | 0 | 0 | 0 | 0 | 47 |
| [expr/test_meta](../replay/expr__test_meta.json) | 0 | 0 | 0 | 0 | 0 | 27 |
| [expr/test_pipe_with_dtype](../replay/expr__test_pipe_with_dtype.json) | 0 | 0 | 0 | 0 | 0 | 14 |
| [expr/test_scalar_arguments](../replay/expr__test_scalar_arguments.json) | 0 | 0 | 0 | 0 | 0 | 249 |
| [expr/test_serde](../replay/expr__test_serde.json) | 0 | 0 | 0 | 0 | 0 | 13 |
| [expr/test_udfs](../replay/expr__test_udfs.json) | 0 | 0 | 0 | 0 | 0 | 8 |
| [functions/as_datatype/test_concat_arr](../replay/functions__as_datatype__test_concat_arr.json) | 1 | 0 | 0 | 0 | 0 | 9 |
| [functions/as_datatype/test_concat_list](../replay/functions__as_datatype__test_concat_list.json) | 1 | 0 | 0 | 0 | 0 | 33 |
| [functions/as_datatype/test_concat_str](../replay/functions__as_datatype__test_concat_str.json) | 0 | 0 | 0 | 0 | 0 | 16 |
| [functions/as_datatype/test_datetime](../replay/functions__as_datatype__test_datetime.json) | 0 | 0 | 0 | 0 | 0 | 23 |
| [functions/as_datatype/test_duration](../replay/functions__as_datatype__test_duration.json) | 0 | 0 | 0 | 0 | 0 | 15 |
| [functions/as_datatype/test_format](../replay/functions__as_datatype__test_format.json) | 0 | 0 | 0 | 0 | 0 | 61 |
| [functions/as_datatype/test_struct](../replay/functions__as_datatype__test_struct.json) | 0 | 0 | 0 | 128 | 0 | 43 |
| [functions/as_datatype/test_time](../replay/functions__as_datatype__test_time.json) | 0 | 0 | 0 | 0 | 0 | 1 |
| [functions/range/test_date_range](../replay/functions__range__test_date_range.json) | 0 | 0 | 0 | 0 | 0 | 15 |
| [functions/range/test_date_ranges](../replay/functions__range__test_date_ranges.json) | 0 | 0 | 0 | 0 | 0 | 13 |
| [functions/range/test_datetime_range](../replay/functions__range__test_datetime_range.json) | 0 | 0 | 0 | 1 | 0 | 37 |
| [functions/range/test_datetime_ranges](../replay/functions__range__test_datetime_ranges.json) | 0 | 0 | 0 | 0 | 0 | 94 |
| [functions/range/test_int_range](../replay/functions__range__test_int_range.json) | 1 | 0 | 0 | 0 | 0 | 32 |
| [functions/range/test_linear_space](../replay/functions__range__test_linear_space.json) | 10 | 0 | 0 | 0 | 120 | 212 |
| [functions/range/test_time_range](../replay/functions__range__test_time_range.json) | 0 | 0 | 0 | 0 | 0 | 18 |
| [functions/test_business_day_count](../replay/functions__test_business_day_count.json) | 0 | 0 | 0 | 0 | 0 | 16 |
| [functions/test_col](../replay/functions__test_col.json) | 3 | 0 | 0 | 0 | 0 | 3 |
| [functions/test_concat](../replay/functions__test_concat.json) | 24 | 0 | 0 | 0 | 0 | 33 |
| [functions/test_cum_count](../replay/functions__test_cum_count.json) | 0 | 0 | 0 | 0 | 0 | 6 |
| [functions/test_cumulative_eval](../replay/functions__test_cumulative_eval.json) | 0 | 0 | 0 | 0 | 0 | 15 |
| [functions/test_date_diff](../replay/functions__test_date_diff.json) | 0 | 0 | 0 | 0 | 0 | 9 |
| [functions/test_ewm_by](../replay/functions__test_ewm_by.json) | 0 | 0 | 0 | 0 | 0 | 3 |
| [functions/test_functions](../replay/functions__test_functions.json) | 14 | 0 | 0 | 0 | 3 | 61 |
| [functions/test_horizontal](../replay/functions__test_horizontal.json) | 0 | 0 | 0 | 0 | 0 | 5 |
| [functions/test_lit](../replay/functions__test_lit.json) | 0 | 0 | 0 | 0 | 0 | 43 |
| [functions/test_nth](../replay/functions__test_nth.json) | 4 | 0 | 0 | 0 | 0 | 1 |
| [functions/test_repeat](../replay/functions__test_repeat.json) | 0 | 0 | 0 | 0 | 0 | 68 |
| [functions/test_union](../replay/functions__test_union.json) | 19 | 0 | 0 | 0 | 0 | 14 |
| [functions/test_when_then](../replay/functions__test_when_then.json) | 282 | 0 | 0 | 22 | 10 | 434 |
| [functions/test_wildcard_expansion](../replay/functions__test_wildcard_expansion.json) | 4 | 0 | 0 | 0 | 1 | 5 |
| [operations/aggregation/test_aggregations](../replay/operations__aggregation__test_aggregations.json) | 284 | 0 | 0 | 96 | 58 | 815 |
| [operations/aggregation/test_folds](../replay/operations__aggregation__test_folds.json) | 0 | 0 | 0 | 0 | 0 | 4 |
| [operations/aggregation/test_horizontal](../replay/operations__aggregation__test_horizontal.json) | 26 | 0 | 0 | 2 | 2 | 66 |
| [operations/aggregation/test_implode](../replay/operations__aggregation__test_implode.json) | 1 | 0 | 0 | 1 | 0 | 3 |
| [operations/aggregation/test_quantile](../replay/operations__aggregation__test_quantile.json) | 24 | 0 | 0 | 0 | 0 | 108 |
| [operations/aggregation/test_vertical](../replay/operations__aggregation__test_vertical.json) | 7 | 0 | 0 | 1 | 0 | 8 |
| [operations/arithmetic/test_arithmetic](../replay/operations__arithmetic__test_arithmetic.json) | 49 | 0 | 0 | 84 | 5 | 326 |
| [operations/arithmetic/test_array](../replay/operations__arithmetic__test_array.json) | 0 | 0 | 0 | 1 | 0 | 116 |
| [operations/arithmetic/test_list](../replay/operations__arithmetic__test_list.json) | 0 | 0 | 0 | 7 | 0 | 153 |
| [operations/arithmetic/test_neg](../replay/operations__arithmetic__test_neg.json) | 8 | 0 | 0 | 2 | 1 | 2 |
| [operations/arithmetic/test_pos](../replay/operations__arithmetic__test_pos.json) | 1 | 0 | 0 | 0 | 0 | 2 |
| [operations/arithmetic/test_pow](../replay/operations__arithmetic__test_pow.json) | 0 | 0 | 0 | 0 | 0 | 1 |
| [operations/namespaces/string/test_string](../replay/operations__namespaces__string__test_string.json) | 11 | 0 | 0 | 1 | 1 | 208 |
| [operations/namespaces/temporal/test_datetime](../replay/operations__namespaces__temporal__test_datetime.json) | 1 | 0 | 0 | 2 | 0 | 349 |
| [operations/namespaces/temporal/test_truncate](../replay/operations__namespaces__temporal__test_truncate.json) | 0 | 0 | 0 | 0 | 0 | 35 |
| [operations/rolling/test_rolling](../replay/operations__rolling__test_rolling.json) | 31 | 0 | 0 | 30 | 1 | 288 |
| [operations/test_abs](../replay/operations__test_abs.json) | 11 | 0 | 0 | 3 | 1 | 5 |
| [operations/test_bitwise](../replay/operations__test_bitwise.json) | 3 | 0 | 0 | 0 | 0 | 132 |
| [operations/test_cast](../replay/operations__test_cast.json) | 82 | 0 | 0 | 190 | 10 | 683 |
| [operations/test_clip](../replay/operations__test_clip.json) | 4 | 0 | 0 | 0 | 0 | 9 |
| [operations/test_comparison](../replay/operations__test_comparison.json) | 217 | 0 | 0 | 146 | 1 | 590 |
| [operations/test_cross_join](../replay/operations__test_cross_join.json) | 5 | 0 | 0 | 0 | 0 | 4 |
| [operations/test_diff](../replay/operations__test_diff.json) | 0 | 0 | 0 | 0 | 0 | 2 |
| [operations/test_drop](../replay/operations__test_drop.json) | 6 | 0 | 0 | 0 | 0 | 11 |
| [operations/test_drop_nulls](../replay/operations__test_drop_nulls.json) | 0 | 0 | 0 | 0 | 0 | 6 |
| [operations/test_fill_null](../replay/operations__test_fill_null.json) | 2 | 0 | 0 | 0 | 0 | 16 |
| [operations/test_filter](../replay/operations__test_filter.json) | 9 | 0 | 0 | 2 | 1 | 2832 |
| [operations/test_group_by](../replay/operations__test_group_by.json) | 119 | 0 | 2 | 31 | 15 | 523 |
| [operations/test_has_nulls](../replay/operations__test_has_nulls.json) | 6 | 0 | 0 | 0 | 0 | 5 |
| [operations/test_inequality_join](../replay/operations__test_inequality_join.json) | 87 | 0 | 0 | 302 | 0 | 231 |
| [operations/test_is_in](../replay/operations__test_is_in.json) | 14 | 0 | 1 | 1 | 1 | 673 |
| [operations/test_is_null](../replay/operations__test_is_null.json) | 1 | 0 | 0 | 0 | 1 | 1 |
| [operations/test_join](../replay/operations__test_join.json) | 122 | 0 | 0 | 48 | 6 | 420 |
| [operations/test_join_asof](../replay/operations__test_join_asof.json) | 17 | 0 | 0 | 1 | 0 | 203 |
| [operations/test_join_right](../replay/operations__test_join_right.json) | 0 | 0 | 0 | 0 | 0 | 5 |
| [operations/test_over](../replay/operations__test_over.json) | 2 | 0 | 0 | 2 | 0 | 40 |
| [operations/test_queries](../replay/operations__test_queries.json) | 7 | 0 | 0 | 9 | 0 | 14 |
| [operations/test_rank](../replay/operations__test_rank.json) | 2 | 0 | 0 | 0 | 0 | 6 |
| [operations/test_rename](../replay/operations__test_rename.json) | 6 | 0 | 0 | 0 | 1 | 4 |
| [operations/test_replace](../replay/operations__test_replace.json) | 4 | 0 | 0 | 0 | 0 | 38 |
| [operations/test_rolling](../replay/operations__test_rolling.json) | 9 | 0 | 0 | 10 | 0 | 82 |
| [operations/test_scalar](../replay/operations__test_scalar.json) | 27 | 0 | 0 | 0 | 2 | 31 |
| [operations/test_select](../replay/operations__test_select.json) | 2 | 0 | 0 | 0 | 0 | 6 |
| [operations/test_sets](../replay/operations__test_sets.json) | 0 | 0 | 0 | 1 | 0 | 17 |
| [operations/test_shift](../replay/operations__test_shift.json) | 0 | 0 | 0 | 0 | 0 | 33 |
| [operations/test_slice](../replay/operations__test_slice.json) | 5 | 0 | 0 | 0 | 1 | 223 |
| [operations/test_sort](../replay/operations__test_sort.json) | 87 | 0 | 2 | 28 | 1 | 155 |
| [operations/test_statistics](../replay/operations__test_statistics.json) | 3 | 0 | 0 | 2 | 0 | 43 |
| [operations/test_top_k](../replay/operations__test_top_k.json) | 19 | 0 | 0 | 0 | 0 | 22 |
| [operations/test_window](../replay/operations__test_window.json) | 7 | 0 | 1 | 5 | 3 | 115 |
| [operations/test_with_columns](../replay/operations__test_with_columns.json) | 3 | 0 | 0 | 0 | 0 | 5 |
| [operations/unique/test_is_unique](../replay/operations__unique__test_is_unique.json) | 1 | 0 | 0 | 0 | 0 | 11 |
| [operations/unique/test_n_unique](../replay/operations__unique__test_n_unique.json) | 1 | 0 | 0 | 0 | 1 | 9 |
| [operations/unique/test_unique](../replay/operations__unique__test_unique.json) | 6 | 0 | 0 | 0 | 2 | 35 |
| [operations/unique/test_unique_counts](../replay/operations__unique__test_unique_counts.json) | 0 | 0 | 0 | 0 | 0 | 5 |
<!-- replay:end -->

## The Polars diff

How each Substrait option is answered on Polars 2.2.0, native or by a shim,
is the Polars section of the generated
[realizability table](../../../docs/realizability.md#polars-220), with the
facts each row rests on. A fact's `description` holds what Polars does and
how sverify writes around it.
