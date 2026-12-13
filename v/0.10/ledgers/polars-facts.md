# Polars facts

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


## polars-bitwise: Integer `&`, `|`, `^` are 64-bit two's complement, as the reference's


Engine: polars py-2.2.0; area: integers; status: no-finding; evidence: probe.


Verdict: native

`&`, `|` and `^` of Int64 columns are the bitwise operations on two's complement, at the bounds of the width included; NULL in, NULL out.

The reference: `BinFn.bit .and/.or/.xor`: the operation on the 64-bit two's complement (`BitOp.apply`).

Constructs: `&`, `|`, `^`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-08, probe, by sverify_dev.probe_polars (session lowerings-271, \#271): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; the probe strings; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python) on macOS arm64.
  - probe `Int64 & Int64` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Int64 | Int64` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Int64 ^ Int64` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-08, probe, by sverify_dev.probe_polars -diff (session lowerings-271, \#271): `--diff`: the streaming engine gives what the in-memory one gives, one row at a time and on a column of several morsels.
  - probe `Int64 & Int64` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json)
  - probe `Int64 | Int64` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json)
  - probe `Int64 ^ Int64` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json)
- 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions.
  - probe `Int64 & Int64` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `Int64 & Int64` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)
  - probe `Int64 ^ Int64` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `Int64 ^ Int64` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)
  - probe `Int64 | Int64` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `Int64 | Int64` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-int-abs: [abs](../reference/types.Within.md#sverify.types.Within.abs) of an integer: `abs(MIN)` is `MIN`


Engine: polars py-2.2.0; area: integers; status: open; evidence: probe.


Verdict: wraps at `MIN`; the model's [abs](../reference/types.Within.md#sverify.types.Within.abs) takes `overflow: ERROR` only

[abs](../reference/types.Within.md#sverify.types.Within.abs) is `wrapping_abs`: `abs(MIN)` is `MIN` at every width. Every other value is exact.

The docs are silent on `abs(MIN)`: a docs gap.

The reference: [abs](../reference/types.Within.md#sverify.types.Within.abs) with `overflow: ERROR`, the only value the model accepts for it (`SILENT` and `SATURATE` are refused), so `abs(MIN)` is an overflow issue.

Options: `overflow`.

Rows of the choice tables: `int.abs` `overflow` (i8, i16, i32, i64).

Constructs: [abs](../reference/types.Within.md#sverify.types.Within.abs).

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `Int8.abs()` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Int16.abs()` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Int32.abs()` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Int64.abs()` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, source-reading, by session brave-borg-41f7cc: Read at tag py-2.1.0 (commit 7f902bd3).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/signed.rs#L15-L17>
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `Int8.abs()` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `Int16.abs()` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `Int32.abs()` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `Int64.abs()` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, docs, by characterization pipeline reverse pass - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.abs.html> silent on abs(MIN) - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/test_abs.py#L80-L83> `test_abs_overflow_wrapping`: Int8 abs(-128) = -128 (eager, in memory) - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `Int16.abs()` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Int16.abs()` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Int32.abs()` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Int32.abs()` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Int64.abs()` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Int64.abs()` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Int8.abs()` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Int8.abs()` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-int-arith: Integer `+ - *`, unary `-` and `**`: wrap at the column's width


Engine: polars py-2.2.0; area: integers; status: open; evidence: probe.


Verdict: matches `overflow: SILENT` at every width

Integer arithmetic wraps at the operands' width (two's complement, Rust's `wrapping_add`, `wrapping_sub`, `wrapping_mul`, `wrapping_neg`): `Int8` 127 + 1 is -128, `-MIN` is `MIN`. No setting makes it raise or saturate. Polars keeps the width of the operands; a literal takes the column's type.

`**` on integers wraps too (`2 ** 63` is `-2⁶³` in `Int64`); a negative integer exponent raises (`InvalidOperationError`, the exponent is cast to `u32`).

The docs are silent on integer overflow: a docs gap.

`Int128` is the same: `*`, `+` and `-` wrap past `2¹²⁷` and are exact below it, so a product whose size is at most `2¹²⁶ - 1` is the exact one (ruling 282's T1; `Polars.dmul_bound` proves it of `Polars.dmulTemplate`).

The reference: `add`, `subtract`, `multiply`, `negate` with `overflow: ERROR` when the plan omits it (#202); `SILENT` when the plan asks. Polars gives `SILENT` natively; [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) needs a guard, at each width.

Options: `overflow`.

Rows of the choice tables: `int.arith` `overflow` (i8, i16, i32, i64); `int.pow` `overflow` (i64); `int.pow` `overflow` (i8, i16, i32; evidence probe).

Constructs: `+`, `-`, `*`, `unary -`, `**`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: upstream ledger [ST-11](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/spec-gaps.md#ST-11); issues [\#202](https://github.com/AlexanderNenninger/substrait-lean/issues/202).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `Int8 + Int8` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Int8 - Int8` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Int8 * Int8` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Int16 + Int16` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Int16 - Int16` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Int16 * Int16` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Int32 + Int32` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Int32 - Int32` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Int32 * Int32` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Int64 + Int64` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Int64 - Int64` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Int64 * Int64` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `-Int8` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `-Int16` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `-Int32` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `-Int64` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `int-pow` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `int-pow-negative` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, source-reading, by session brave-borg-41f7cc: Read at tag py-2.1.0 (commit 7f902bd3).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/signed.rs#L15-L32>
- 2026-11-04, source-reading, by characterization pipeline round 2 (integers): Integer `**` with an integer exponent is one generic function, `pow_to_uint_dtype`, instantiated for each width by `with_match_physical_integer_type!`. An exponent literal from 2 to 10 multiplies the column by itself with the `*` kernel, which wraps (`wrapping_mul`, the same macro for i8 to i64); any other exponent calls num-traits's `Pow<u32>`, the primitive `i8::pow` to `i64::pow`. The wheels build with the `dist-release` profile, which inherits `release` and leaves `overflow-checks` off, so the primitive `pow` wraps too. So `Int8`, `Int16` and `Int32` wrap as the `Int64` probe does, and the result keeps the base's type (`pow_dtype`).

Read at tag py-2.1.0 (commit 7f902bd3). The streaming engine evaluates expressions through polars-expr on each morsel (crates/polars-stream/src/expression.rs), so these kernels serve both engines. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/dispatch/pow.rs#L72-L106> `pow_to_uint_dtype`: an exponent literal of 2 to 10 multiplies the column by itself, any other calls `Pow::pow`. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/dispatch/pow.rs#L108-L150> `pow_on_series`: an integer base with an integer exponent, for every width by `with_match_physical_integer_type!`. - <https://github.com/rust-num/num-traits/blob/num-traits-0.2.19/src/pow.rs#L73-L99> num-traits 0.2.19 (Polars's Cargo.lock): `Pow<u32>` for i8, i16, i32, i64 is the primitive `pow`. - <https://github.com/pola-rs/polars/blob/py-2.1.0/Cargo.toml#L210-L238> Release profiles: none turns `overflow-checks` on. - <https://github.com/pola-rs/polars/blob/py-2.1.0/.github/workflows/release-python.yml#L293> Wheels build with `--profile dist-release`. - 2026-11-04, engine-test, by characterization pipeline round 3 (integers): The tests pin wrapping `+ - *` and negation at `Int8`. For `**` they pin that the result keeps the base's width at every signed width, but no input overflows, so the `int.pow` overflow rows for `i8` to `i32` stay at the source reading.

Polars's CI runs the unit tests by default, where a lazy [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) without [engine](../reference/io.Stored.md#sverify.io.Stored.engine) runs the streaming engine (also once with `POLARS_IDEAL_MORSEL_SIZE=4`), and again with `POLARS_ENGINE_AFFINITY=in-memory` (.github/workflows/test-python.yml#L55-L78, \#L168-L178); eager `Series` and `DataFrame` calls run in memory. Read at tag py-2.1.0 (commit 7f902bd3), not run. - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/arithmetic/test_list.py#L109-L118> `test_list_arithmetic_values` (Int8): -5 - 127 is 124 and -5 \* 127 is -123 (wrapped), on columns, broadcasts and lists, eager and lazy - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/arithmetic/test_neg.py#L49-L52> `test_neg_overflow_wrapping`: `-(-128)` in `Int8` is -128 (eager `DataFrame.select`, in memory) - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/arithmetic/test_arithmetic.py#L696-L761> `test_power_series`: `Int8 ** UInt8`, `Int16 ** UInt8`, `Int32 ** UInt8` and `Int64 ** UInt8` keep the base's type (1, 4); `Int64 ** UInt64(2**33)` raises `conversion from u64 to u32 failed` (eager) - 2026-11-04, docs, by characterization pipeline reverse pass - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.add.html> add/sub/mul/neg docstrings silent on integer overflow - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/src/polars/expr/expr.py#L6963-L7000> Expr.pow: an integer to a positive integer is an integer; cast to float for a negative exponent - 2026-11-15, probe, by session \#746 (Polars evidence), sverify_dev.probe_polars observations, Polars 2.1.0, streaming engine with POLARS_MAX_THREADS=1 (the observations that depend on it set it; each equals the in-memory result, probes-streaming.json): `2 ** (bits - 1)` wraps to MIN at Int8, Int16, Int32 and Int64. - in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json) construct int-pow-wraps-widths: {8: -128, 16: -32768, 32: -2147483648, 64: -9223372036854775808} - 2026-11-24, probe, by session lean-d (#2586, ruling 282 S1) - test `engines/polars/tests/test_lowering_agrees.py::test_int128_product_exact_below_2_127` - `pl.DataFrame({'a': [2**100, 2**100], 'b': [2**27, -(2**26)]}, schema={'a': pl.Int128, 'b': pl.Int128}).select(pl.col('a') * pl.col('b'))` gives `[-2**127, -2**126]: 2**127 wraps to -2**127, -2**126 is exact` - 2026-11-30, probe, by Claude session for \#2641 (ruling 290, dmul's P6), Polars 2.1.0 on macOS arm64: The Int128 product returns a value past 2^127 (it wraps, as Rust's wrapping_mul), with no raise or panic: ruling 290's P6 for `Polars.dmulExcepted`. - `pl.DataFrame({'a': [2**64, 2**126 - 1, -(2**63), 2**63], 'b': [2**63, 1, 2**64, 2**63]}, schema={'a': pl.Int128, 'b': pl.Int128}).select(pl.col('a') * pl.col('b')) # in-memory and streaming` gives `-170141183460469231731687303715884105728 (2^127 wrapped to -2^127, no error), 85070591730234615865843651857942052863, -170141183460469231731687303715884105728 (exact), 85070591730234615865843651857942052864 (exact)` - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `-Int16` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `-Int16` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `-Int32` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `-Int32` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `-Int64` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `-Int64` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `-Int8` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `-Int8` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Int16 * Int16` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Int16 * Int16` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Int16 + Int16` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Int16 + Int16` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Int16 - Int16` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Int16 - Int16` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Int32 * Int32` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Int32 * Int32` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Int32 + Int32` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Int32 + Int32` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Int32 - Int32` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Int32 - Int32` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Int64 * Int64` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Int64 * Int64` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Int64 + Int64` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Int64 + Int64` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Int64 - Int64` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Int64 - Int64` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Int8 * Int8` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Int8 * Int8` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Int8 + Int8` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Int8 + Int8` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Int8 - Int8` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Int8 - Int8` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `int-pow` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `int-pow` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `int-pow-negative` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `int-pow-negative` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `int-pow-wraps-widths` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `int-pow-wraps-widths` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - test `engines/polars/tests` sverify's Polars tests on 2.2.0, sverify's version gate lifted for the run: 568 of 570 pass, the 2 others being test_probe_polars's checks that probes.json and probes-streaming.json are 2.1.0's; all 570 pass on 2.1.0 - `pl.DataFrame({'a': [2**64, 2**126 - 1, -(2**63), 2**63], 'b': [2**63, 1, 2**64, 2**63]}, schema={'a': pl.Int128, 'b': pl.Int128}).select(pl.col('a') * pl.col('b')) # in-memory and streaming` gives `2.2.0 as 2.1.0, both engines: -170141183460469231731687303715884105728 (2^127 wrapped), 85070591730234615865843651857942052863, -170141183460469231731687303715884105728, 85070591730234615865843651857942052864`


## polars-int-div-domain: Integer `//` has no domain error


Engine: polars py-2.2.0; area: integers; status: no-finding; evidence: probe.


Verdict: every input is in the domain; zero divisors and `MIN // -1` are other options

Integer floor division gives a quotient for every pair of operands but two kinds: a zero divisor is NULL (`on_division_by_zero`) and `MIN // -1` wraps to `MIN` (`overflow`), both in polars-int-divide. No input raises or gives a value of its own. The kernels are one macro for `Int8` to `Int64`. `/` on integers divides doubles (polars-int-true-divide).

The reference: `divide` on integers: `on_domain_error` never applies (`int.div` in docs/core-semantics.md, `Choice.any`).

Options: `on_domain_error`.

Rows of the choice tables: `int.div` `on_domain_error` (i8); `int.div` `on_domain_error` (i16, i32, i64; evidence probe).

Constructs: `//`, `floordiv`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-04, source-reading, by characterization pipeline round 2 (integers): One macro instantiates the integer kernels for i8 to i64, so the reading covers every width. Each path handles a zero divisor and `MIN // -1` and returns a quotient for every other input.

Read at tag py-2.1.0 (commit 7f902bd3). The streaming engine evaluates expressions through polars-expr on each morsel (crates/polars-stream/src/expression.rs), so these kernels serve both engines. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/signed.rs#L35-L45> Column by column: a zero divisor is masked to NULL, the rest is `wrapping_floor_div_mod`. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/signed.rs#L103-L140> A literal divisor: 0 gives NULL, -1 negates (wrapping), others divide the absolute values. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-utils/src/floor_divmod.rs#L39-L68> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/signed.rs#L230-L234> - 2026-11-04, engine-test, by characterization pipeline round 3 (integers): The Rust test shows the floor-division kernel gives a value for every `Int8` pair (the zero divisor's (0, 0) is masked to NULL by the caller), so no `Int8` input raises. `test_floordiv_mod` pins NULL for a zero divisor at `Int8` and `Int32`. `i16` and `i64` rest on the source reading of the shared macro.

Polars's CI runs the unit tests by default, where a lazy [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) without [engine](../reference/io.Stored.md#sverify.io.Stored.engine) runs the streaming engine (also once with `POLARS_IDEAL_MORSEL_SIZE=4`), and again with `POLARS_ENGINE_AFFINITY=in-memory` (.github/workflows/test-python.yml#L55-L78, \#L168-L178); eager `Series` and `DataFrame` calls run in memory. Read at tag py-2.1.0 (commit 7f902bd3), not run. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-utils/src/floor_divmod.rs#L86-L109> Rust `test_signed_wrapping_div_mod`: for every `i8` pair, `wrapping_floor_div_mod` equals the floor quotient and remainder of the doubles, wrapped to `i8` (`(x as i32) as i8`), and (0, 0) for a zero divisor. So `-128 // -1` is -128, `-128 % -1` is 0, and no pair panics. - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/expr/test_literal.py#L142-L188> `test_floordiv_mod`: `lit(1, Int8) // lit(0, Int8)` and `%` are NULL, as for the default `Int32` literals; 10 // 3 is 3. Eager `pl.select`, in memory - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/arithmetic/test_arithmetic.py#L247-L259> `test_truncdiv_int` (Int8, lazy [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect)): `truncdiv` gives -128 for -128 / -1 and NULL for 5 / 0; its comment says `floordiv` does the same - 2026-11-15, probe, by session \#746 (Polars evidence), sverify_dev.probe_polars observations, Polars 2.1.0, streaming engine with POLARS_MAX_THREADS=1 (the observations that depend on it set it; each equals the in-memory result, probes-streaming.json): `-7 // 2`, `7 // -2`, `MIN // -1`, `5 // 0` at every width: no domain error, a zero divisor is NULL. - in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json) construct int-floordiv-widths: {8: \[-4, -4, -128, None\], 16: \[-4, -4, -32768, None\], 32: \[-4, -4, -2147483648, None\], 64: \[-4, -4, -9223372036854775808, None\]} - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `int-floordiv-widths` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `int-floordiv-widths` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-int-divide: Integer `//` floors, `truncdiv` truncates; NULL for a zero divisor


Engine: polars py-2.2.0; area: integers; status: open; evidence: probe.


Verdict: `//` floors, `truncdiv` truncates; `x // 0` is NULL; `MIN // -1` wraps

`//` on integers is floor division (`wrapping_floor_div_mod`): `-7 // 2` is -4, `1 // -2` is -1. A zero divisor gives NULL (the result's validity masks it), and `MIN // -1` wraps to `MIN`.

`Expr.truncdiv` divides rounding toward zero (`Operator::TruncDivide`, the kernel `prim_wrapping_trunc_div`), on both engines: `-7 truncdiv 2` is -3. It shares the rest with `//`: a zero divisor gives NULL and `MIN truncdiv -1` wraps to `MIN`. The result type is that of `//`.

So sverify could translate Substrait's integer `divide` to `truncdiv` in place of its floor-division shim (`int_div_trunc` in `_polars_shims.py`), keeping the guards for a zero divisor and `MIN / -1`. `/` on integers is a division of doubles (polars-int-true-divide).

The docs are silent on a zero divisor giving NULL and on `MIN // -1` wrapping: a docs gap.

`Int128` `//` floors too, and gives `NULL` for a zero divisor without failing the query (`Polars.dmulQuot`'s quotients).

The reference: `divide` on integers truncates toward zero, with `on_division_by_zero: ERROR` when the plan omits it (`NULL` when asked) and `overflow: ERROR` at `MIN / -1`. Polars's `//` differs on every quotient of operands of opposite signs that is not exact (26 of the 121 rows of the `NULL` candidate).

Options: `division_type`, `on_division_by_zero`, `overflow`.

Rows of the choice tables: `int.div` `overflow` (i8, i16, i32, i64); `int.div` `on_division_by_zero` (i8, i16, i32, i64); `int.div` `division_type` (i8, i16, i32, i64).

Constructs: `//`, `floordiv`, `truncdiv`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `Int8 // Int8` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Int16 // Int16` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Int32 // Int32` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Int64 // Int64` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, source-reading, by session brave-borg-41f7cc: Read at tag py-2.1.0 (commit 7f902bd3).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/signed.rs#L34-L57>
- 2026-11-04, engine-test, by characterization pipeline round 3 (integers): Contradicts the description's second paragraph: Polars 2.1.0 has a truncating integer division in Python, `Expr.truncdiv` (`Operator::TruncDivide`), on both engines. Its tests pin truncation toward zero, `MIN truncdiv -1` wrapping to `MIN` and NULL for a zero divisor, which matches Substrait's `divide` on integers except for the overflow and division-by-zero options. The description is left as it is for review.

Polars's CI runs the unit tests by default, where a lazy [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) without [engine](../reference/io.Stored.md#sverify.io.Stored.engine) runs the streaming engine (also once with `POLARS_IDEAL_MORSEL_SIZE=4`), and again with `POLARS_ENGINE_AFFINITY=in-memory` (.github/workflows/test-python.yml#L55-L78, \#L168-L178); eager `Series` and `DataFrame` calls run in memory. Read at tag py-2.1.0 (commit 7f902bd3), not run. - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/arithmetic/test_arithmetic.py#L247-L259> `test_truncdiv_int`: `Int8` `a.truncdiv(b)` of 7, -7, 7, -7, -128, -128, 5, NULL by 2, 2, -2, -2, 2, -1, 0, 1 is 3, -3, -3, 3, -64, -128, NULL, NULL (lazy [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect)) - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/arithmetic/test_arithmetic.py#L262-L269> `test_truncdiv_signed_min`: `Int64` MIN truncdiv 2 and 3 truncate toward zero - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/src/polars/expr/expr.py#L6756-L6795> `Expr.truncdiv`: divides, rounding toward zero; engine support in-memory, streaming, distributed; same result type as `floordiv` - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/expr/test_literal.py#L142-L188> `test_floordiv_mod`: `//` and `%` of `Int8` and `Int32` literals, a zero divisor gives NULL (eager, in memory) - 2026-11-04, manual-repro, by characterization pipeline round 4 (streaming probes): Corrected the description, title, verdict, constructs and settings. Round 1 said the Python API has no truncating integer division; Polars 2.1.0 has `Expr.truncdiv` (`Operator::TruncDivide`), documented for in-memory, streaming and distributed, and its tests (`test_truncdiv_int`, `test_truncdiv_signed_min`, round 3) pin truncation toward zero, `MIN truncdiv -1` wrapping to `MIN` and NULL for a zero divisor. The repro above confirms both engines, with a column and a literal divisor. The rows are unchanged: `//` and `truncdiv` share the overflow and division-by-zero behaviour.

Polars 2.1.0 (Python), macOS arm64. - `pl.LazyFrame({'a': [7, -7, 7, -7, -128, 5, None], 'b': [2, 2, -2, -2, -1, 0, 1]}, schema={'a': pl.Int8, 'b': pl.Int8}).select(pl.col('a').truncdiv(pl.col('b')), pl.col('a').truncdiv(2).alias('lit')).collect(engine=e).rows() for e in ('in-memory', 'streaming')` gives `both engines: [(3, 3), (-3, -3), (-3, 3), (3, -3), (-128, -64), (None, 2), (None, None)]` - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/arithmetic/test_arithmetic.py#L247-L269> `test_truncdiv_int` and `test_truncdiv_signed_min` - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/src/polars/expr/expr.py#L6756-L6795> `Expr.truncdiv` - 2026-11-04, source-reading, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/expressions/binary.rs#L160-L186> FloorDivide/TruncDivide dispatch to floor_div_series/trunc_div_series - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/series/ops/int_divide.rs#L32-L98> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-utils/src/floor_divmod.rs#L39-L68> wrapping_div then -1 on a nonzero remainder of the other sign - 2026-11-04, docs, by characterization pipeline reverse pass - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.truncdiv.html> states floordiv rounds down by contrast; silent on a zero divisor (NULL) and MIN // -1 - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-utils/src/floor_divmod.rs#L86-L109> \#\[test\] test_signed_wrapping_div_mod: all i8 pairs, floored and wrapped (-128 // -1 = -128) - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/arithmetic/test_list.py#L121-L122> Int8 -5 // 3 = -2 (eager and lazy, both engines; slow) - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/arithmetic/test_arithmetic.py#L238-L243> Int32 // 5 matches numpy's floor (eager) - 2026-11-24, probe, by session lean-d (#2586, ruling 282) - test `engines/polars/tests/test_lowering_agrees.py::test_int128_product_exact_below_2_127` - `pl.select(pl.lit(2**126 - 1, pl.Int128) // pl.Series([7, -7, 2**63, -(2**63) - 5, 0], dtype=pl.Int128))` gives `Python's floor division of each, and NULL for 0` - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `Int16 // Int16` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Int16 // Int16` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Int32 // Int32` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Int32 // Int32` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Int64 // Int64` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Int64 // Int64` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Int8 // Int8` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Int8 // Int8` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - test `engines/polars/tests` sverify's Polars tests on 2.2.0, sverify's version gate lifted for the run: 568 of 570 pass, the 2 others being test_probe_polars's checks that probes.json and probes-streaming.json are 2.1.0's; all 570 pass on 2.1.0


## polars-int-mod-overflow: Integer `%` never overflows


Engine: polars py-2.2.0; area: integers; status: no-finding; evidence: probe.


Verdict: no overflow at any width; `MIN % -1` is 0

`%` on integers has no overflowing input. The kernel takes `wrapping_rem` and, when the remainder is nonzero and its sign differs from the divisor's, adds the divisor: the sum lies strictly between 0 and the divisor, so it fits. `MIN % -1` is 0 (`wrapping_rem`), and a literal divisor of ±1 fills 0. One macro instantiates the kernels for `Int8` to `Int64`, so every width behaves the same. The floor remainder and NULL for a zero divisor are in polars-int-modulus.

The reference: `modulus` on integers is the truncated remainder (`Int.tmod`), which never overflows either; `MIN % -1` is 0 (`min_mod_neg_one`).

Options: `overflow`.

Rows of the choice tables: `int.mod` `overflow` (i8); `int.mod` `overflow` (i16, i32, i64; evidence probe).

Constructs: `%`, `mod`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-04, source-reading, by characterization pipeline round 2 (integers): The kernels are one generic macro, so the reading covers i8 to i64. The adjustment `mod_ += other` only runs when the remainder and the divisor have opposite signs, where the sum cannot overflow. The wheels build without `overflow-checks` (polars-int-arith), so the wrapping operations cannot panic either.

Read at tag py-2.1.0 (commit 7f902bd3). The streaming engine evaluates expressions through polars-expr on each morsel (crates/polars-stream/src/expression.rs), so these kernels serve both engines. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-utils/src/floor_divmod.rs#L39-L68> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-utils/src/floor_divmod.rs#L76-L80> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/signed.rs#L60-L70> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/signed.rs#L174-L208> A literal divisor: the remainder of the absolute values, below \|divisor\|, with the divisor's sign. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/signed.rs#L230-L234> `impl_signed_arith_kernel!` for i8, i16, i32, i64, i128. - 2026-11-04, engine-test, by characterization pipeline round 3 (integers): The Rust unit test runs `wrapping_floor_div_mod`, the kernel of `%` and `//` between two integer columns, on all 65 536 `Int8` pairs: `MIN % -1` is 0 and every remainder fits. It is a test of the kernel, below either engine; both engines call it. It covers `i8` only (its comment says the result should transfer to other widths), so `i16` to `i64` stay at the source reading of the macro. The path of a literal divisor (`prim_wrapping_mod_scalar`, strength reduction) is not covered by it.

Polars's CI runs the unit tests by default, where a lazy [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) without [engine](../reference/io.Stored.md#sverify.io.Stored.engine) runs the streaming engine (also once with `POLARS_IDEAL_MORSEL_SIZE=4`), and again with `POLARS_ENGINE_AFFINITY=in-memory` (.github/workflows/test-python.yml#L55-L78, \#L168-L178); eager `Series` and `DataFrame` calls run in memory. Read at tag py-2.1.0 (commit 7f902bd3), not run. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-utils/src/floor_divmod.rs#L86-L109> Rust `test_signed_wrapping_div_mod`: for every `i8` pair, `wrapping_floor_div_mod` equals the floor quotient and remainder of the doubles, wrapped to `i8` (`(x as i32) as i8`), and (0, 0) for a zero divisor. So `-128 // -1` is -128, `-128 % -1` is 0, and no pair panics. - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/arithmetic/test_list.py#L109-L124> `test_list_arithmetic_values` (Int8): -5 // 3 is -2, -5 % 3 is 1, through the column, broadcast and list paths - 2026-11-15, probe, by session \#746 (Polars evidence), sverify_dev.probe_polars observations, Polars 2.1.0, streaming engine with POLARS_MAX_THREADS=1 (the observations that depend on it set it; each equals the in-memory result, probes-streaming.json): `%` at every width: `MIN % -1` is 0, no overflowing input. - in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json) construct int-modulus-widths: {8: \[1, -1, 0, None\], 16: \[1, -1, 0, None\], 32: \[1, -1, 0, None\], 64: \[1, -1, 0, None\]} - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `int-modulus-widths` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `int-modulus-widths` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-int-modulus: Integer `%`: the floor remainder, NULL for a zero divisor


Engine: polars py-2.2.0; area: integers; status: open; evidence: probe.


Verdict: `division_type: FLOOR`; `x % 0` is NULL; `MIN % -1` is 0

`%` on integers is the remainder of floor division, with the sign of the divisor (`-1 % 2` is 1, `1 % -7` is -6). A zero divisor gives NULL, and `MIN % -1` is 0.

The docs are silent on the remainder's sign, a zero divisor and `MIN % -1`: a docs gap.

The reference: `modulus` with `division_type: TRUNCATE` (the remainder has the dividend's sign); `FLOOR` is refused by the model. `on_division_by_zero: ERROR` when omitted. So the reference matches Polars only where the operands have the same sign or the remainder is 0.

Options: `division_type`, `on_division_by_zero`, `min_mod_neg_one`.

Rows of the choice tables: `int.mod` `on_division_by_zero` (i8, i16, i32, i64); `int.mod` `division_type` (i8, i16, i32, i64); `int.mod` `min_mod_neg_one` (i8, i16, i32, i64).

Constructs: `%`, `mod`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `Int8 % Int8` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Int16 % Int16` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Int32 % Int32` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Int64 % Int64` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Int8.mod(Int8)` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Int16.mod(Int16)` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Int32.mod(Int32)` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Int64.mod(Int64)` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, source-reading, by session brave-borg-41f7cc: Read at tag py-2.1.0 (commit 7f902bd3).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/signed.rs#L59-L70>
- 2026-11-04, source-reading, by characterization pipeline round 2 (integers): Confirms the probes for every width: one macro (`impl_signed_arith_kernel!`) instantiates the kernels for i8, i16, i32, i64 and i128. The remainder is `wrapping_rem` moved into the divisor's sign class, so it is a floor remainder; `MIN % -1` is 0 because `wrapping_rem` gives 0 there (and a literal `-1` divisor fills 0).

Read at tag py-2.1.0 (commit 7f902bd3). The streaming engine evaluates expressions through polars-expr on each morsel (crates/polars-stream/src/expression.rs), so these kernels serve both engines. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-utils/src/floor_divmod.rs#L39-L68> `wrapping_floor_div_mod`: `wrapping_div` and `wrapping_rem`, then the divisor is added to a nonzero remainder whose sign differs from it. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-utils/src/floor_divmod.rs#L76-L80> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/signed.rs#L60-L70> Column by column: a zero divisor is masked to NULL. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/signed.rs#L174-L208> A literal divisor: 0 gives an all-NULL column, ±1 fills 0, any other a strength-reduced unsigned remainder with the divisor's sign. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/signed.rs#L230-L234> - 2026-11-04, docs, by characterization pipeline reverse pass - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.mod.html> silent on the remainder's sign, x % 0 (NULL) and MIN % -1 - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-utils/src/floor_divmod.rs#L86-L109> \#\[test\] test_signed_wrapping_div_mod: all i8 pairs, remainder with the divisor's sign, -128 % -1 = 0 - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/arithmetic/test_list.py#L124-L125> Int8 -5 % 3 = 1 (eager and lazy, both engines; slow) - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/expr/test_literal.py#L142-L188> test_floordiv_mod: 1 % 0 is NULL (eager, in memory) - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `Int16 % Int16` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Int16 % Int16` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Int16.mod(Int16)` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Int16.mod(Int16)` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Int32 % Int32` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Int32 % Int32` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Int32.mod(Int32)` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Int32.mod(Int32)` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Int64 % Int64` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Int64 % Int64` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Int64.mod(Int64)` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Int64.mod(Int64)` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Int8 % Int8` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Int8 % Int8` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Int8.mod(Int8)` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Int8.mod(Int8)` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-int-pow-exponent: Integer `**`: a negative exponent fails the query


Engine: polars py-2.2.0; area: integers; status: no-finding; evidence: probe.


Verdict: raises `InvalidOperationError` for a negative exponent

With an integer base and an integer exponent, `**` first casts the whole exponent column to `UInt32` with `strict_cast`. A negative exponent anywhere in it, or one above 2³² − 1, fails the query with `InvalidOperationError` and a hint to cast to float first. The cast does not depend on the base's width. Every other input gives a value (`0 ** 0` is 1); overflow wraps (polars-int-arith).

A float exponent turns the base into the exponent's float type, and the result is that type.

Rendering of `BinFn.ipow` (#2824 P3, ruling 314): `_ipow` in Int128 with the exponent clipped so the power cannot wrap, the sign of a negative base by the exponent's parity, and bases 0, 1 and -1 exact at any exponent; a result outside 64 bits is NULL with the overflow issue, and a negative exponent raises (`negative exponent`), as the reference does. `Rel.eval`'s value, or its raise, at bases 0, ±1, ±2, 3, ±10, ±2³¹, 2⁶², -2⁶³ and exponents 0, 1, 2, 31, 32, 62-65, 200 and -1.

The reference: `power` on integers: a negative exponent raises (`negExponent` in `Safety.lean`), and `on_domain_error` never applies (`int.pow` in docs/core-semantics.md). An exponent above 64 with `|base| > 1` is an overflow, which raises; with `|base| ≤ 1` the reference computes it, where Polars raises from 2³² on.

Options: `on_domain_error`.

Rows of the choice tables: `int.pow` `on_domain_error` (i64); `int.pow` `on_domain_error` (i8, i16, i32; evidence probe).

Constructs: `**`, `pow`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `Int64` base, `** -1`: `InvalidOperationError: conversion from i32 to u32 failed`.
  - probe `int-pow-negative` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, source-reading, by characterization pipeline round 2 (integers): The exponent's cast runs before the base's type is looked at (`with_match_physical_integer_type!` dispatches the base, for every width), so the `Int64` probe holds for `Int8`, `Int16` and `Int32`.

Read at tag py-2.1.0 (commit 7f902bd3). The streaming engine evaluates expressions through polars-expr on each morsel (crates/polars-stream/src/expression.rs), so these kernels serve both engines. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/dispatch/pow.rs#L108-L150> An integer exponent is `strict_cast` to `UInt32`, with the hint in the error. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/dispatch/pow.rs#L72-L106> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-plan/src/plans/aexpr/function_expr/schema.rs#L909-L918> `pow_dtype`: an integer base keeps its type unless the exponent is a float. - 2026-11-04, engine-test, by characterization pipeline round 3 (integers): The test pins the strict cast of the exponent to `UInt32` for an `Int64` base only, and has no negative exponent. The `i8` to `i32` rows stay at the source reading.

Polars's CI runs the unit tests by default, where a lazy [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) without [engine](../reference/io.Stored.md#sverify.io.Stored.engine) runs the streaming engine (also once with `POLARS_IDEAL_MORSEL_SIZE=4`), and again with `POLARS_ENGINE_AFFINITY=in-memory` (.github/workflows/test-python.yml#L55-L78, \#L168-L178); eager `Series` and `DataFrame` calls run in memory. Read at tag py-2.1.0 (commit 7f902bd3), not run. - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/arithmetic/test_arithmetic.py#L696-L761> `test_power_series`: `Int64 ** UInt64` with 2\*\*33 raises `InvalidOperationError` `conversion from u64 to u32 failed`; an exponent that fits succeeds; `a ** lit(None)` raises (null exponent dtype). Eager `Series` - 2026-11-15, probe, by session \#746 (Polars evidence), sverify_dev.probe_polars observations, Polars 2.1.0, streaming engine with POLARS_MAX_THREADS=1 (the observations that depend on it set it; each equals the in-memory result, probes-streaming.json): A negative exponent raises InvalidOperationError at every width. - in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json) construct int-pow-negative-widths: {8: "error InvalidOperationError: conversion from `i32` to `u32` failed in column 'literal' for 1 out of 1 values: \[-1\]", 16: "error InvalidOperationError: conversion from `i32` to `u32` failed in column 'literal' for 1 out of 1 values: \[-1\]", 32: "error InvalidOperationError: conversion from `i32` to `u32` failed in column 'literal' for 1 out of 1 values: \[-1\]", 64: "error InvalidOperationError: - 2026-11-21, probe, by D71 session (power is strict), Polars 2.1.0, in-memory and streaming engines - `pl.DataFrame({'f':[None],'i':[None]}, schema={'f':pl.Float64,'i':pl.Int64}).select(pl.col('f').pow(0), pl.col('i').pow(0))` gives `(null, null) on the in-memory and the streaming engine: a null base with a zero exponent is null, not 1 (D71)` - 2026-11-29, probe, by Claude session for \#2824 (Polars R3, ruling 314), Polars 2.1.0 against Rel.eval - test `engines/polars/tests/test_polars_renderings.py::test_p3_integer_power` - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `int-pow-negative` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `int-pow-negative` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `int-pow-negative-widths` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `int-pow-negative-widths` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - test `engines/polars/tests` sverify's Polars tests on 2.2.0, sverify's version gate lifted for the run: 568 of 570 pass, the 2 others being test_probe_polars's checks that probes.json and probes-streaming.json are 2.1.0's; all 570 pass on 2.1.0


## polars-int-shift: No bit-shift expressions


Engine: polars py-2.2.0; area: integers; status: open; evidence: probe.


Verdict: no `<<` or `>>` on expressions

Polars's Python expressions have no bit shift: `pl.Expr` has no `__lshift__` or `__rshift__`, and its `bitwise_*` methods are `and`, `or`, `xor` and bit counts. `shift` moves rows.

The reference: `shift_left` and `shift_right` (`functions_arithmetic.yaml`), with the range open (ST-1). A plan with them is refused on Polars or written as a multiplication or floor division by a power of two.

Options: `shift_range`.

Rows of the choice tables: `int.shift` `shift_range` (i8, i16, i32, i64; evidence probe).

Constructs: `shift_left`, `shift_right`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: upstream ledger [ST-1](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/spec-gaps.md#ST-1).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `int-shift` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, docs, by characterization pipeline round 1 (integers): The API reference's expression operators list `&`, `|`, `^` and `~` as the bitwise operators, with no shift; the `bitwise_*` methods are `and`, `or`, `xor` and bit counts, and `Expr.shift` moves rows. The same holds for every integer type, so the shift rows are settled: Polars has no shift to characterize.
  - <https://docs.pola.rs/api/python/version/2/reference/expressions/operators.html> Expression operators (API reference, version 2): bitwise `&`, `|`, `^`, `~` and no shift.
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/src/polars/expr/expr.py#L382-L500> `Expr`'s operator dunders at tag py-2.1.0: `__and__`, `__invert__`, `__or__`, `__xor__`, no `__lshift__` or `__rshift__`.
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

The observation reads the Python API (`dir(pl.Expr)`), which both engines share.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `int-shift` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, source-reading, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-plan/src/dsl/expr/mod.rs#L747-L773> Operator: no shift; polars-sql has none either - 2026-11-15, probe, by session \#746 (Polars evidence), sverify_dev.probe_polars observations, Polars 2.1.0, streaming engine with POLARS_MAX_THREADS=1 (the observations that depend on it set it; each equals the in-memory result, probes-streaming.json): `pl.Expr` has no `__lshift__` or `__rshift__`; `shift` is the only name with `shift`. - in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json) construct int-shift-operators: \[False, False, \['shift'\]\] - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `int-shift` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `int-shift` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `int-shift-operators` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `int-shift-operators` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-int-true-divide: Integer `/`: a division of doubles


Engine: polars py-2.2.0; area: integers; status: open; evidence: probe.


Verdict: `Int64 / Int64` is `Float64`; `/ 0` is ±inf or NaN; a literal divisor multiplies by its reciprocal

`/` on integers casts both operands to `Float64` and divides: `7 / 2` is 3.5, `x / 0` is ±inf, `0 / 0` is NaN. Integers above 2⁵³ round on the way.

The cast happens before the division (binary.rs#L151-L158), so the float kernels run, and a literal or one-row divisor multiplies by its reciprocal (polars-double-scalar-divisor, PL-3): on a frame of two rows or more `49 / 49` is 0.9999999999999999 and `5 / 3` is 1.6666666666666665, and so is `x / x.max()` for `x = 49`.

The docs are silent on the rounding above 2⁵³: a docs gap. The `truediv` docs call the division IEEE 754, which the reciprocal contradicts: PL-8.

No upstream test pins quotients above 2⁵³ or an inexact quotient by a literal; they may change between versions.

The reference: Substrait's `divide` on integers returns the integer type and truncates. A plan that divides integers to a double casts first, and the double division's options apply (polars-double-divide).

Options: `implicit_casts`, `on_division_by_zero`.

Constructs: `/`, `truediv`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: upstream ledger [PL-8](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/upstream-bugs.md#PL-8).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `int-true-divide` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, source-reading, by session brave-borg-41f7cc: Read at tag py-2.1.0 (commit 7f902bd3).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/signed.rs#L214-L226>
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

The observations' frames hold a few rows, which streaming runs as one-row morsels; the probes' 6000-row columns cover morsels of many rows.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `int-true-divide` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, source-reading, by characterization pipeline reverse pass: Corrected the route: an earlier check cited `prim_true_div` of signed.rs, which `Expr /` does not reach. binary.rs#L151-L158 casts both sides to Float64 first, so a literal divisor takes the float reciprocal kernel; added to the description and the verdict. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/expressions/binary.rs#L151-L158> integer / integer: both cast to Float64, then the float kernel; signed.rs's prim_true_div is not on this route - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/float.rs#L109-L119> a length-1 divisor multiplies by its reciprocal - 2026-11-04, manual-repro, by characterization pipeline reverse pass - `pl.DataFrame({'a': [49, 5, 0]}).select(pl.col('a') / 49, pl.col('a') / 3, pl.col('a') / 0)` gives `49/49 = 0.9999999999999999, 5/3 = 1.6666666666666665, 49/0 = inf, 0/0 = nan (Polars 2.1.0, macOS arm64)` - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/arithmetic/test_list.py#L190-L196> UInt8 1 / 0 = inf, 0 / 0 = NaN (eager and lazy, both engines; slow) - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/series/test_series.py#L1218-L1229> \[1, 2\] / 2 = \[0.5, 1.0\] (eager) - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `int-true-divide` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `int-true-divide` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-int128-remainder: Int128 `%` by a positive constant is the floor remainder


Engine: polars py-2.2.0; area: integers; status: no-finding; evidence: probe.


Verdict: native

`%` of an Int128 by a positive constant takes the divisor's sign (`-1 % 86400000000` is 86399999999, `-7 % 5` is 3, `MIN_i64 % 86400000000` is 71945224192), as Lean's `%` does for a positive divisor. So `x - (x - origin) % k`, as `polars_engine` writes `date_bin`, is `Time.bucket`, and `x % 86400000000` the time of day of `CAST(ts AS TIME)`.

The reference: `Time.bucket k o ts` is `floorTo k (ts - o) + o`; `Time.timeOfDay ts` is `ts % usPerDay` (Lean's Euclidean `%`).

Constructs: `%`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-08, probe, by sverify_dev.probe_polars (session lowerings-271, \#271): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; the probe strings; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python) on macOS arm64.
  - probe `int128-remainder` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-08, probe, by sverify_dev.probe_polars -diff (session lowerings-271, \#271): `--diff`: the streaming engine gives what the in-memory one gives, one row at a time and on a column of several morsels.
  - probe `int128-remainder` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json)
- 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions.
  - probe `int128-remainder` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `int128-remainder` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


# decimals


## polars-decimal-arith: Decimals: 38 digits, the larger scale, half to even


Engine: polars py-2.2.0; area: decimals; status: shimmed; evidence: probe.


Verdict: `Decimal(38, max(s₁, s₂))`; rounds half to even; raises on overflow and on `/ 0`

Arithmetic on decimals returns `Decimal(38, max(s₁, s₂))` for `+`, `-`, `*` and `/` (an integer operand counts as scale 0), and `sum` returns `Decimal(38, s)`: the result's precision is always 38, so `Decimal(6, 2) * 1000` gives 9999990.00 and overflows only past 38 digits, where it raises (`ComputeError`).

A result with more digits than the scale rounds half to even: `0.05 * 0.5` is 0.02, `1.00 / 8` is 0.12, a cast from scale 3 to scale 1 makes 1.050 into 1.0 and 1.150 into 1.2, and a double cast to a decimal rounds half to even on its exact value (0.625 is 0.62). Division by zero raises. `mean` of decimals is a `Float64`.

The docs are silent on the result's precision and scale and on the half-to-even rounding: a docs gap.

The reference: `functions_arithmetic_decimal.yaml` gives the result types (multiply: scale s₁ + s₂, divide: max(6, s₁ + p₂ + 1), precision capped at 38 by borrowing scale) and no rounding; the reference rounds half away from zero (`decimal_rescale`). Decimal division is refused until \#27. ST-8 records the open rounding. The translation computes a product on the unscaled values at scale s₁ + s₂ and checks each result against the plan's precision (`fit_decimal`); `AVG` and `sverify_decimal_div` divide half away from zero (`decimal_div_half_away`, `Polars.decimal_div_half_away`); an empty `SUM` is NULL (`sum_empty_null`).

Options: `overflow`, `decimal_rescale`, `decimal_result_type`, `raise_set`.

Rows of the choice tables: `dec.arith` `overflow` (decimal); `dec.arith` `decimal_rescale` (decimal).

Constructs: `+`, `-`, `*`, `/`, `sum`, `mean`, `cast`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: upstream ledger [ST-8](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/spec-gaps.md#ST-8); issues [\#27](https://github.com/AlexanderNenninger/substrait-lean/issues/27).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `decimal-result-types` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `decimal-rounding` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `decimal-overflow` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `decimal-precision-38` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `decimal-divide-by-zero` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `decimal-mean` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, source-reading, by session brave-borg-41f7cc: Read at tag py-2.1.0 (commit 7f902bd3).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-plan/src/plans/aexpr/schema.rs#L683-L690>
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/decimal.rs#L269-L300>
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/decimal.rs#L813-L840>
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/series/ops/round.rs#L155-L195>
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

The observations' frames hold a few rows, which streaming runs as one-row morsels; the probes' 6000-row columns cover morsels of many rows.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `decimal-result-types` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `decimal-rounding` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `decimal-overflow` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `decimal-precision-38` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `decimal-divide-by-zero` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `decimal-mean` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, source-reading, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/sum.rs#L134-L215> streaming decimal sum: i128 checked_add with a sticky overflow sentinel; finish() raises 'overflow in decimal addition in sum' past 38 digits. - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/datatypes/test_decimal.py#L333-L357> `test_decimal_arithmetic`: Decimal(20, 10) + - \* / all give Decimal(38, 10); 0.1 / 20.1 == 0.0049751244, 10.1 \* 10.19 == 102.919; eager, in memory. - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/datatypes/test_decimal.py#L1221-L1230> `test_decimal_mul_rounds_half_even`: \[0.25, 0.35, -0.25, -0.35\] \* 0.5 == \[0.12, 0.18, -0.12, -0.18\] as Decimal(38, 2), eager. - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/datatypes/test_decimal.py#L784-L794> `test_decimal_arithmetic_schema_int`: an integer operand counts as scale 0, result Decimal(38, 6); s / 3 == 0.333333. - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/datatypes/test_decimal.py#L1104-L1135> sum to Decimal(38, s), overflow past 38 digits raises ComputeError, partial sums past 38 digits allowed; parametrized engine in \['streaming', 'in-memory'\]. - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/datatypes/test_decimal.py#L1438-L1446> `test_decimal_div_by_zero_mixed_scale`: 1.5 / 0.000 raises ComputeError 'division by zero'. - 2026-11-04, docs, by characterization pipeline reverse pass - <https://docs.pola.rs/api/python/stable/reference/api/polars.datatypes.Decimal.html> Precision 38 is the default and the maximum (SRC py-polars/src/polars/datatypes/classes.py L447-L459); silent on result precision and scale of arithmetic and on its rounding. - 2026-11-05, source-reading, by session polars-decimals: Read at tag py-2.1.0 (commit 7f902bd3). `engines/polars/tests/test_polars_decimal.py` runs each decimal operation's written plan on Polars and DuckDB against `Rel.eval`. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/decimal.rs#L813-L831> dec128_mul_scaled: the product of the unscaled values on 256 bits (i64 × i64 on 128), then rounded to the result's scale half to even: no intermediate overflow. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/decimal.rs#L489-L493> dec128_fits: the precision check against 10^p. - 2026-11-19, manual-repro, by session claude/duckdb-coercions (polars 2.1.0, macOS arm64; \#1484, ruling 131): The cancelling sum of an operand that DuckDB cannot cast to the result type (`duckdb-decimal-addsub-operand-cast`): Polars gives the exact value, as the reference does today. A value where the reference raises is sound. - `pl.DataFrame({'a':[Decimal(10**28)],'b':[Decimal('-0.0000000001')]}, schema={'a':pl.Decimal(38,0),'b':pl.Decimal(38,10)}).lazy().select((pl.col('a')+pl.col('b')).alias('x')).collect(engine=...)` gives `in-memory and streaming, both operand orders: Decimal(precision=38, scale=10), 9999999999999999999999999999.9999999999 (the exact sum; no raise)` - 2026-11-29, probe, by session de-critic-2 (#2545, ruling 311), engines/polars/probes/decimal_sum_past_i64.py: Polars 2.1.0 Python wheel, macOS arm64, Python 3.12. A decimal `SUM` is exact past 64 bits up to 38 digits, so `agg.isum`'s `overflow` row holds for decimals within the reference's sum type (`Measure.sumDigits`, at most 38 digits): there Polars gives the exact sum, and past it the reference raises. - `pl.LazyFrame(d: Decimal(15, 2), 40,000 × 9999999999999.99 and -0.01).select(d.sum()) and .group_by(i % 2).agg(d.sum()), collect(engine='in-memory') and collect(engine='streaming')` gives `on both engines: Decimal(precision=38, scale=2), the exact sum 399999999999999599.99 (39999999999999959999 unscaled, past 2^63) ungrouped, and the exact sums 199999999999999799.99 and 199999999999999800.00 per group (each past 2^63 unscaled); no raise` in [`engines/polars/probes/decimal_sum_past_i64.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/decimal_sum_past_i64.py) - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `decimal-divide-by-zero` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `decimal-divide-by-zero` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `decimal-mean` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `decimal-mean` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `decimal-overflow` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `decimal-overflow` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `decimal-precision-38` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `decimal-precision-38` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `decimal-result-types` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `decimal-result-types` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `decimal-rounding` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `decimal-rounding` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - test `engines/polars/tests` sverify's Polars tests on 2.2.0, sverify's version gate lifted for the run: 568 of 570 pass, the 2 others being test_probe_polars's checks that probes.json and probes-streaming.json are 2.1.0's; all 570 pass on 2.1.0 - in [`engines/polars/probes/decimal_sum_past_i64.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/decimal_sum_past_i64.py) run on 2.1.0 and 2.2.0: the same exact sums past 2^63, Decimal(38, 2), on both engines, but the version line


## polars-decimal-casts: Decimal casts: half to even, correctly rounded to double, truncated to integer


Engine: polars py-2.2.0; area: decimals; status: shimmed; evidence: probe.


Verdict: a smaller scale and a double round half to even; to a double correctly rounded; to an integer truncates; past the precision raises

A decimal cast to a smaller scale rounds half to even (1.050 at scale 1 is 1.0, 1.150 is 1.2). A double cast to `Decimal(p, s)` is `x · 10ˢ` in doubles, rounded half to even (0.625 is 0.62, 0.125 is 0.12, -0.375 is -0.38; at scale 0, 2.5 is 2, -2.5 is -2, 3.5 is 4, and ±(2⁵¹ + 0.5) is ±2251799813685248), as its decimal rescale rounds the same values, with the double `10ˢ` exact only up to `s = 22`; NaN and ±∞ raise. The value rounded is the double product, not the double's decimal text: 1.005 (product 100.49999999999999) is 1.00, 0.285 is 0.28, 8.345 is 8.35 and -2.675 (product -267.5, a tie) is -2.68.

A decimal cast to `Float64` is correctly rounded: one division where the unscaled value and `10ˢ` are exact doubles, else the decimal's text through Rust's float parser. A decimal cast to an integer truncates toward zero, and raises outside the integer's range (strict) or is NULL (`strict=False`).

A cast to a smaller precision raises where the value does not fit (strict) or is NULL. `to_physical` gives the unscaled value as an `Int128` (1.25 at scale 2 is 125), and `Int128` arithmetic wraps silently (2¹²⁶ · 2 is -2¹²⁷).

Rendering of a double to a decimal (#2824 P11, ruling 314): `x · 10ˢ` as a double, rounded half away from zero (`round_half_away`, where Polars's own cast rounds half to even), then to Int128 and the decimal; NaN and ±∞ raise (`badCast`), a value past the precision raises, and a scale above 22 is refused (the double `10ˢ` is inexact). A proved plan reaches it: the Polars route of `CAST(x AS DECIMAL(10, 2))` under a filter `|x| < 10⁶` is the translation's shim (`decimal_round_half_away`), not a generated entry, so ruling 278 does not apply. `Rel.eval`'s value at scales 0, 1, 2, 3, 9, 18 and 22 for ±0.0, ±0.5, 1.5, ±2.5, 0.125, 1.005, 2.675, 123.456, -0.004, 1e-9 and 99999.99.

The reference: `decimal_rescale: TIE_AWAY_FROM_ZERO` (`roundDiv10`, `UnFn.dround`); a double to a decimal is `x · 10ˢ` rounded once to a double, then half away from zero (`FloatCode.toDecimal?`); a decimal to a double is correctly rounded (`FloatCode.ofDecimal`); to an integer truncates (`UnFn.dtrunc`). The translation shims the halves (`decimal_round_half_away`, `round_half_away` on the double product) and refuses a double cast to more than 22 decimal places. `Profile.polars` states Polars's own cast, the product rounded half to even (`Polars.ftodEvenT`, ruling 278), and the lowering refuses `UnFn.ftod` on Polars; the translation's `double_to_decimal` writes the reference's.

Options: `decimal_rescale`, [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int), `cast_failure`.

Rows of the choice tables: `dec.arith` `decimal_rescale` (decimal); `cast.dec` `decimal_rescale` (decimal, fp64).

Constructs: `cast`, `to_physical`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: upstream ledger [ST-8](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/spec-gaps.md#ST-8); issues [\#27](https://github.com/AlexanderNenninger/substrait-lean/issues/27).

Provenance:

- 2026-11-05, probe, by sverify_dev.probe_polars (session polars-decimals): Polars 2.1.0 (Python), macOS arm64. `decimal-to-double` takes values whose unscaled value, as a double, divided by 10²⁰ rounds twice; Polars gives the nearest double for each.
  - probe `decimal-rounding` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `decimal-from-double` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `decimal-to-double` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `cast-decimal-to-int` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `decimal-narrow-precision` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `decimal-unscaled` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `int128-wrap` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-05, probe, by sverify_dev.probe_polars -diff (session polars-decimals): Streaming gives what in memory gives on each observation.
  - probe `decimal-rounding` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json)
  - probe `decimal-from-double` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json)
  - probe `decimal-to-double` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json)
  - probe `decimal-narrow-precision` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json)
  - probe `decimal-unscaled` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json)
  - probe `int128-wrap` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json)
- 2026-11-05, source-reading, by session polars-decimals: Read at tag py-2.1.0 (commit 7f902bd3).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/decimal.rs#L557-L566> dec128_to_f64: x as f64 / 10^s where both are exact (\|x\| ≤ 2^53, s ≤ 22), else parse_dec128, the decimal's text through Rust's float parser.
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/decimal.rs#L597-L608> f64_to_dec128: (x \* POW10_F64\[s\]).round_ties_even(); 'TODO: correctly rounded result. This rounds multiple times.'
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/decimal.rs#L613-L626> dec128_rescale: div_128_pow10_round to a smaller scale (half to even), checked multiplication to a larger one, then the precision check.
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/decimal.rs#L545-L547> dec128_to_i128: div_128_pow10_trunc, truncation toward zero.
- 2026-11-23, probe, by session Types and casts (ruling 278, \#2523), engines/duckdb/probes/double_to_decimal.py and double_to_decimal_near_ties.py: Polars 2.1.0 (Python), macOS arm64, collect(engine='streaming').
  - in [`engines/duckdb/probes/double_to_decimal.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/double_to_decimal.py) Exact ties under the streaming engine: 0.125, -0.125 and 0.375 to Decimal(3, 2) are 0.12, -0.12 and 0.38; 2.5, -2.5 and 3.5 to Decimal(2, 0) are 2, -2 and 4; ±(2⁵¹ + 0.5) to Decimal(17, 0) is ±2251799813685248. The same values as decimals, rescaled to the same scale, round the same way.
  - in [`engines/duckdb/probes/double_to_decimal_near_ties.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/double_to_decimal_near_ties.py) Near-ties: -2.675 and 2.675 to Decimal(4, 2) are -2.68 and 2.68 (the product is the tie 267.5); 1.005 and 0.285 to Decimal(3, 2) are 1.00 and 0.28; 8.345 to Decimal(4, 2) is 8.35: the double product is rounded.
- 2026-11-29, probe, by Claude session for \#2824 (Polars R3, ruling 314), Polars 2.1.0 against Rel.eval
  - test `engines/polars/tests/test_polars_renderings.py::test_p11_double_to_decimal`
  - test `engines/polars/tests/test_polars_renderings.py::test_p11_nan_and_a_decimal_too_small_raise`
- 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions.
  - probe `cast-decimal-to-int` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `cast-decimal-to-int` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)
  - probe `decimal-from-double` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `decimal-from-double` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)
  - probe `decimal-narrow-precision` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `decimal-narrow-precision` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)
  - probe `decimal-rounding` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `decimal-rounding` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)
  - probe `decimal-to-double` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `decimal-to-double` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)
  - probe `decimal-unscaled` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `decimal-unscaled` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)
  - probe `int128-wrap` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `int128-wrap` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)
  - test `engines/polars/tests` sverify's Polars tests on 2.2.0, sverify's version gate lifted for the run: 568 of 570 pass, the 2 others being test_probe_polars's checks that probes.json and probes-streaming.json are 2.1.0's; all 570 pass on 2.1.0


## polars-decimal-compare: Decimal comparisons: exact across scales and with integers


Engine: polars py-2.2.0; area: decimals; status: no-finding; evidence: probe.


Verdict: exact

`==` and `<` compare decimals of different scales, and a decimal with an integer, by value: 12.35 at scale 2 equals 12.350 at scale 3, and -0.05 \< -0.051 is false. A rescale that would overflow decides by the sign instead.

`sum` of no decimals, or only NULLs, is 0 at the column's scale (as for integers, polars-sum-int); `min` of only NULLs is NULL.

The reference: Comparisons at the larger scale, exactly (`docs/reference-semantics.md`, Decimals); `SUM` of no values is NULL (`empty_group_aggregates`), which `sum_empty_null` gives.

Constructs: `==`, `<`, `>`, `min`, `max`, `sum`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: issues [\#27](https://github.com/AlexanderNenninger/substrait-lean/issues/27).

Provenance:

- 2026-11-05, probe, by sverify_dev.probe_polars (session polars-decimals): Polars 2.1.0 (Python), macOS arm64.
  - probe `decimal-compare` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `decimal-sum-empty` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-05, probe, by sverify_dev.probe_polars -diff (session polars-decimals): Streaming gives what in memory gives.
  - probe `decimal-compare` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json)
  - probe `decimal-sum-empty` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json)
- 2026-11-05, source-reading, by session polars-decimals: Read at tag py-2.1.0 (commit 7f902bd3).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/decimal.rs#L1006-L1052> dec128_eq and dec128_cmp rescale to the larger scale; an overflowing rescale is unequal, or ordered by its sign.
- 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions.
  - probe `decimal-compare` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `decimal-compare` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)
  - probe `decimal-sum-empty` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `decimal-sum-empty` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-decimal-int-literal-digits: Decimal arithmetic with an integer literal is Decimal(38, s): Polars counts no literal digits


Engine: polars py-2.2.0; area: decimals; status: decided; evidence: probe.


Verdict: every decimal `+`, `-`, `*` result is Decimal(38, max scale); a float literal makes it Float64

For `d Decimal(15,2)`, `pl.lit(1) - d`, `pl.lit(100) * d`, `d - pl.lit(Decimal('1.5'))`, `d + pl.lit(2147483648)` and `pl.lit(1, pl.Int8) - d` are all Decimal(38,2), on the in-memory and the streaming engine alike: the result precision is 38 whatever the operands' digits, so how many digits the literal has makes no difference to the type.

`d * (1 - d)` is Decimal(38,2) too, the larger scale (its rounding is polars-decimal-arith's), and holds the 27-digit product of d = -9999999999999.99. `e * e` for `e Decimal(5,2)` is Decimal(38,2).

A Python float literal makes the result Float64: `d - pl.lit(1.5)` is a double.

The reference: D79 (ruling 336): the reference types a decimal `+`, `-`, `*` and `%` with an integer literal counted at its own digits, DECIMAL(max(1, digits \|v\|), 0), and any other integer operand as DECIMAL(19,0). For `d DECIMAL(15,2)`, `1 - d` is DECIMAL(16,2), `100 * d` DECIMAL(19,2), `d * (1 - d)` DECIMAL(32,4) and `d - 1.5` DECIMAL(16,2), from the Ibis producer and the SQL lift alike. Each writer casts to the plan's type, so the values agree where the plan's type holds them. Spark's writer casts every integer constant to BIGINT, a DECIMAL(20,0) there (`CAST(1 AS BIGINT) - d`), and its refusals read that type.

Options: `decimal_result_type`.

Constructs: `+`, `-`, `*`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-29, probe, by lift audit session (polars 2.1.0, Python, macOS arm64; LazyFrame.collect)
  - in [`engines/polars/probes/decimal_int_literal_digits.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/decimal_int_literal_digits.py)
  - `1 - d [in-memory]` gives `Decimal(precision=38, scale=2) [Decimal('-11.34'), Decimal('10000000000000.99')]`
  - `1 - d [streaming]` gives `Decimal(precision=38, scale=2) [Decimal('-11.34'), Decimal('10000000000000.99')]`
  - `d * (1 - d) [in-memory]` gives `Decimal(precision=38, scale=2) [Decimal('-139.94'), Decimal('-100000000000009799999999999.99')]`
  - `d * (1 - d) [streaming]` gives `Decimal(precision=38, scale=2) [Decimal('-139.94'), Decimal('-100000000000009799999999999.99')]`
  - `100 * d [in-memory]` gives `Decimal(precision=38, scale=2) [Decimal('1234.00'), Decimal('-999999999999999.00')]`
  - `100 * d [streaming]` gives `Decimal(precision=38, scale=2) [Decimal('1234.00'), Decimal('-999999999999999.00')]`
  - `d - 1.5 (a decimal literal) [in-memory]` gives `Decimal(precision=38, scale=2) [Decimal('10.84'), Decimal('-10000000000001.49')]`
  - `d - 1.5 (a decimal literal) [streaming]` gives `Decimal(precision=38, scale=2) [Decimal('10.84'), Decimal('-10000000000001.49')]`
  - `d - 1.5 (a float literal) [in-memory]` gives `Float64 [10.84, -10000000000001.49]`
  - `d - 1.5 (a float literal) [streaming]` gives `Float64 [10.84, -10000000000001.49]`
  - `1 - e [in-memory]` gives `Decimal(precision=38, scale=2) [Decimal('-0.50'), None]`
  - `1 - e [streaming]` gives `Decimal(precision=38, scale=2) [Decimal('-0.50'), None]`
  - `e * 100 [in-memory]` gives `Decimal(precision=38, scale=2) [Decimal('150.00'), None]`
  - `e * 100 [streaming]` gives `Decimal(precision=38, scale=2) [Decimal('150.00'), None]`
  - `e - 1.5 (a decimal literal) [in-memory]` gives `Decimal(precision=38, scale=2) [Decimal('0.00'), None]`
  - `e - 1.5 (a decimal literal) [streaming]` gives `Decimal(precision=38, scale=2) [Decimal('0.00'), None]`
  - `e * e [in-memory]` gives `Decimal(precision=38, scale=2) [Decimal('2.25'), None]`
  - `e * e [streaming]` gives `Decimal(precision=38, scale=2) [Decimal('2.25'), None]`
  - `d + 2147483648 [in-memory]` gives `Decimal(precision=38, scale=2) [Decimal('2147483660.34'), Decimal('-9997852516351.99')]`
  - `d + 2147483648 [streaming]` gives `Decimal(precision=38, scale=2) [Decimal('2147483660.34'), Decimal('-9997852516351.99')]`
  - `1 (Int8) - d [in-memory]` gives `Decimal(precision=38, scale=2) [Decimal('-11.34'), Decimal('10000000000000.99')]`
  - `1 (Int8) - d [streaming]` gives `Decimal(precision=38, scale=2) [Decimal('-11.34'), Decimal('10000000000000.99')]`
- 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions.
  - in [`engines/polars/probes/decimal_int_literal_digits.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/decimal_int_literal_digits.py) run on 2.1.0 and 2.2.0: the same output but the version line


## polars-decimal-modulus: Decimal `%`: floored (the divisor's sign), `Decimal(38, max(s₁, s₂))`, exact past 38 digits; raises by zero


Engine: polars py-2.2.0; area: decimals; status: shimmed; evidence: probe.


Verdict: the remainder takes the divisor's sign: shimmed as `imod`'s; result type 38 digits

`a % b` of two decimals is the floored remainder, with the divisor's sign: `-7.50 % 2.0` is 0.50, `7.50 % -2.0` is -0.50, `-7.5 % -2` is -1.5, and `6 % -3` is 0. The reference truncates, so the translation needs `imod`'s sign shim.

The result is `Decimal(38, max(s₁, s₂))`, and it is exact where an operand upscaled to the common scale needs more than 38 digits (`99999999999999999999999999999999999999 % 7.0000000001` is 1.6880508122, as Python's `Decimal` gives). A zero divisor raises `ComputeError: division by zero Decimal`; a NULL operand gives NULL.

The reference: D62 (ruling 181): `a % b` on decimals is the truncated remainder of the two values at scale max(s₁, s₂): it takes the dividend's sign, its type is DECIMAL(min(p₁−s₁, p₂−s₂) + max(s₁, s₂), max(s₁, s₂)), a NULL operand gives NULL, and a zero divisor raises (`Issue.divByZero`, as `imod`).

Options: `decimal_result_type`, `division_type`, `on_division_by_zero`.

Rows of the choice tables: `dec.mod` `on_division_by_zero` (decimal); `dec.mod` `division_type` (decimal).

Constructs: `%`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-20, manual-repro, by lift-dates session (polars 2.1.0, Python, macOS arm64; DataFrame.select)
  - `pl.DataFrame({'a':[D('7.50')],'b':[D('2.0')]}, schema={'a':pl.Decimal(10,2),'b':pl.Decimal(5,1)}).select(a % b)` gives `Decimal(38, 2): 1.50`
  - `-7.50 % 2.0; 7.50 % -2.0 (same types)` gives `0.50; -0.50`
  - `D('-7.5') % D('-2') as Decimal(10,1) % Decimal(5,0)` gives `Decimal(38, 1): -1.5`
  - `-6 % 3; 6 % -3 as Decimal(10,0) % Decimal(5,0)` gives `0; 0`
  - `7.50 % 0.0` gives `ComputeError: division by zero Decimal`
  - `NULL % 2.0; 7.5 % NULL` gives `None; None (Decimal(38, 2))`
  - `1234567.123 (10,3) % 3.7 (3,1)` gives `Decimal(38, 3): 2.923`
  - `99999999999999999999999999999999999999 (38,0) % 7 (38,0)` gives `Decimal(38, 0): 1`
  - `1.123456789012345678901234567890123456 (38,36) % 3 (38,0)` gives `Decimal(38, 36): 1.123456789012345678901234567890123456`
  - `99999999999999999999999999999999999999 (38,0) % 7.0000000001 (38,10)` gives `Decimal(38, 10): 1.6880508122`
  - `12345678901234567890123456789012 (38,0) % 0.0000000007 (38,10)` gives `Decimal(38, 10): 6E-10`
  - `12345.678901 (28,6) % 7.5 (28,6)` gives `Decimal(38, 6): 0.678901`
- 2026-11-20, manual-repro, by lift-dates session (polars 2.1.0, collect(engine='streaming'))
  - `-7.50 % 2.0 (10,2)%(5,1); 7.50 % -2.0` gives `Decimal(38, 2): 0.50; -0.50`
  - `7.50 % 0.0` gives `ComputeError: division by zero Decimal`
  - `NULL % 2.0` gives `None`
  - `99999999999999999999999999999999999999 (38,0) % 7.0000000001 (38,10)` gives `Decimal(38, 10): 1.6880508122`
  - `1234567.123 (10,3) % 3.7 (3,1)` gives `Decimal(38, 3): 2.923`
- 2026-11-22, probe, by session types-casts (#1941, ruling 188 X5), engines/polars/probes/decimal_modulus_streaming.py: Polars 2.1.0 Python wheel, macOS arm64, Python 3.12, streaming engine.
  - `pl.LazyFrame(a, b).select(a % b).collect(engine='streaming') over 13 pairs of decimal types: signs, mixed scales, 38-digit operands, the 38/39-digit common type, NULLs, and a zero divisor` gives `the same as in memory: floored (-7.50 % 2.0 is 0.50, 7.50 % -2.0 is -0.50, -1 (38,9) % 0.3 (10,10) is 0.2000000000), Decimal(38, max(s1, s2)), exact past 38 digits at the common scale (99999999999999999999999999999999999999 % 7.0000000001 is 1.6880508122), NULL for a NULL operand, ComputeError for a zero divisor` in [`engines/polars/probes/decimal_modulus_streaming.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/decimal_modulus_streaming.py)
- 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions.
  - in [`engines/polars/probes/decimal_modulus_streaming.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/decimal_modulus_streaming.py) run on 2.1.0 and 2.2.0: the same output but the version line


# doubles


## polars-abs-zero: [abs](../reference/types.Within.md#sverify.types.Within.abs) of a double gives +0.0 for -0.0 and clears a NaN's sign


Engine: polars py-2.2.0; area: doubles; status: no-finding; evidence: probe.


Verdict: IEEE `fabs`: the sign bit cleared, where the reference's [abs](../reference/types.Within.md#sverify.types.Within.abs) keeps `-0.0`

`pl.col('x').abs()` clears the sign bit: `-0.0` becomes `0x0000000000000000` and a NaN with its sign set `0x7ff8000000000000`, on both engines. The reference's [abs](../reference/types.Within.md#sverify.types.Within.abs) of a double is `if x < 0 then -x else x`, which keeps `-0.0` and a NaN as they are.

Rendering of [abs](../reference/types.Within.md#sverify.types.Within.abs) of a double (#2824 P12, ruling 314): `pl.when(x < 0.0).then(-x).otherwise(x)`, the reference's definition, so `-0.0` stays `-0.0`, as in the written SQL. The reference's value, bit for bit, at NULL, ±NaN, ±0.0, ±inf, ±1.0 and 2.5.

The reference: [abs](../reference/types.Within.md#sverify.types.Within.abs) of a double: `if x < 0 then -x else x` (one zero and one NaN in the reference's classes, D47; the rendering keeps the member).

Options: `zero_sign`, `nan_kind`.

Constructs: [abs](../reference/types.Within.md#sverify.types.Within.abs).

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-29, probe, by Claude session for \#2824 (Polars R3, ruling 314), Polars 2.1.0: Each test runs the plan through `Rel.eval` (`lean_values`) and Polars's streaming engine and compares column by column; doubles by value and sign.
  - `pl.DataFrame({'x': [-0.0, 0.0, nan, -nan, -1.5, None]}).select(pl.col('x').abs()) # in-memory and streaming` gives `0000000000000000, 0000000000000000, 7ff8000000000000, 7ff8000000000000, 3ff8000000000000, NULL`
  - test `engines/polars/tests/test_polars_renderings.py::test_p12_abs_of_a_double`
- 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions.
  - test `engines/polars/tests` sverify's Polars tests on 2.2.0, sverify's version gate lifted for the run: 568 of 570 pass, the 2 others being test_probe_polars's checks that probes.json and probes-streaming.json are 2.1.0's; all 570 pass on 2.1.0
- 2026-11-30, manual-repro, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: The same output on 2.2.0 as on 2.1.0.
  - the repros of this fact's earlier provenance, rerun on 2.1.0 and on 2.2.0 by one script, in memory and streaming where the fact says so


## polars-atan2: `arctan2(0, 0)` is 0


Engine: polars py-2.2.0; area: doubles; status: open; evidence: probe.


Verdict: 0, where the reference raises

`pl.arctan2(y, x)` is Rust's `atan2`: `atan2(0, 0)` is 0 and the infinities give the IEEE angles. It is the only edge case that differs.

A zero `y` with a negative `x`, `-inf` included, gives `±π` by `y`'s sign, where the reference raises (D76); a NaN `x` gives NaN.

The docs are silent on `atan2(0, 0)` and the infinities: a docs gap.

No upstream test pins this; it may change between versions.

The reference: `atan2` with `on_domain_error: ERROR`, which raises at `(0, 0)`; Substrait leaves its domain open (ST-2).

Options: `on_domain_error`, `round_zero_sign`.

Rows of the choice tables: `fp.atan2` `on_domain_error` (fp64); `fp.atan2` `on_domain_error` (fp32; evidence probe); `fp.atan2` `round_zero_sign` (fp64, fp32; evidence probe).

Constructs: `arctan2`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: upstream ledger [ST-2](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/spec-gaps.md#ST-2).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `pl.arctan2(Float64, Float64)` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, source-reading, by characterization pipeline round 2 (doubles): `atan2` is generic over the float type: a `Float32` `y` computes `f32::atan2` and returns `Float32`, so `atan2(0, 0)` is 0 there too.

64, Float64)` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `pl.arctan2(Float64, Float64)` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-double-arith: Double `+ - *`: IEEE, NaN for `inf - inf` and `0 * inf`


Engine: polars py-2.2.0; area: doubles; status: open; evidence: probe.


Verdict: IEEE: NaN where the reference raises

Double arithmetic is IEEE 754: `inf - inf`, `inf + (-inf)` and `0 * inf` are NaN. Every other edge case agrees with the reference.

An operation on finite values whose result overflows gives `±inf` without raising, in `Float64` and in `Float32`: `1e308 + 1e308` and `1e308 * 10` are inf, `-1e308 - 1e308` is -inf; `Float32` overflows at its own range (`3e38 + 3e38` is inf). Same on both engines.

A literal `±0.0` addend or subtrahend returns the column unchanged, and `0.0 - x` is `-x` (the literal kernels' shortcuts, float.rs#L45-L65): `-0.0 + 0.0` is -0.0 and `0.0 - 0.0` is -0.0, where IEEE gives +0.0. Two columns give +0.0, and so does a one-row morsel of the streaming engine (polars-zero-sign-streaming). The NaN cases above are unaffected.

No upstream test pins `inf - inf`, `inf + (-inf)`, `0 * inf` or the `±0.0` shortcuts; they may change between versions.

The reference: `add`, `subtract`, `multiply` raise a domain issue for `inf - inf` and `0 · inf` (`nan_creation`: raise, \#257).

Options: `nan_creation`, `float_overflow`.

Rows of the choice tables: `fp.arith` `nan_creation` (fp64); `fp.arith` `nan_creation` (fp32; evidence probe); `fp.arith` `float_overflow` (fp32, fp64).

Constructs: `+`, `-`, `*`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: upstream ledger [PL-15](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/upstream-bugs.md#PL-15), [ST-5](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/spec-gaps.md#ST-5), [ST-9](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/spec-gaps.md#ST-9); issues [\#257](https://github.com/AlexanderNenninger/substrait-lean/issues/257).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `Float64 + Float64` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Float64 - Float64` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Float64 * Float64` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, docs, by characterization pipeline round 1 (doubles): Polars's user guide says it generally follows IEEE 754 for `Float32` and `Float64`, with two exceptions: any NaN equals any other NaN and is greater than every non-NaN value, and operations guarantee nothing about the sign of zero or NaN or a NaN's payload (a sort or group by may make every zero +0 and every NaN a positive NaN). It promises no error bound unless a function says otherwise. The user guide is not versioned; the section reads the same at tag py-2.1.0. So `inf - inf` and `0 * inf` are NaN in `Float32` as in `Float64` (IEEE 754's invalid operation). Settles the `Float32` row at docs level; the probes cover `Float64`.
  - <https://docs.pola.rs/user-guide/concepts/data-types-and-structures/#floating-point-numbers> User guide, Floating point numbers (stable).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/docs/source/user-guide/concepts/data-types-and-structures.md#L176-L190> The same section at tag py-2.1.0.
- 2026-11-04, source-reading, by characterization pipeline round 2 (doubles): `impl_float_arith_kernel!` is one macro instantiated for `pf16`, `f32` and `f64`, so `Float32` and `Float64` run the same operations. The streaming engine evaluates expressions through polars-expr on each morsel (`StreamExpr` in crates/polars-stream/src/expression.rs), so it shares these kernels with the in-memory engine. `+ - *` are the IEEE operations, so `inf - inf` and `0 * inf` are NaN in `Float32` as in `Float64`. The literal shortcuts (`x + 0`, `x * 1`) return `x`, which changes no NaN.

Read at tag py-2.1.0 (commit 7f902bd3). The streaming engine evaluates expressions through polars-expr on each morsel (crates/polars-stream/src/expression.rs), so these kernels serve both engines. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/float.rs#L8-L31> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/float.rs#L45-L76> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/float.rs#L124-L126> - 2026-11-04, probe, by characterization pipeline session (float_overflow rows), polars 2.1.0 - lf = pl.LazyFrame({'a': \[big, -big\], 'b': \[big, big\], 'c': \[10.0, small\]}) with all three Float64 (big 1e308, small 1e-10) and Float32 (big 3e38, small 1e-3); select a + b, a - b, a \* c, a / c; pl.LazyFrame(…).collect(engine=e) for e in ('in-memory', 'streaming'), polars 2.1.0 → Float64: \[(inf, 0.0, inf, 1e+307), (0.0, -inf, -1.0000000000000001e+298, -inf)\]; Float32: \[(inf, 0.0, inf, 3.000000106909804e+37), (0.0, -inf, -3.0000001227554363e+35, -inf)\]; streaming the same - 2026-11-04, source-reading, by characterization pipeline reverse pass: Added to the description: the ±0 literal shortcuts (`-0.0 + 0.0` is -0.0), which polars-zero-sign-streaming recorded and this fact lacked. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/float.rs#L45-L65> a ±0 literal addend or subtrahend returns lhs unchanged, and 0 - x is neg(x): -0.0 + 0.0 and 0.0 - 0.0 give -0.0 (IEEE: +0.0) - 2026-11-04, manual-repro, by characterization pipeline reverse pass - `pl.DataFrame({'z': [-0.0, 0.0, -0.0]}).select(a=pl.col('z') + 0.0, b=pl.col('z') - (-0.0), c=0.0 - pl.col('z'), d=pl.col('z') + pl.lit(pl.Series([0.0, 0.0, 0.0])))` gives `signs a: -,+,-; b: -,+,-; c: +,-,+; d: +,+,+ (Polars 2.1.0, macOS arm64)` - 2026-11-04, engine-test, by characterization pipeline reverse pass - no upstream test pins inf - inf, inf + (-inf) or 0 \* inf (searched py-polars/tests/unit/operations/arithmetic, expr, series, dataframe at py-2.1.0) - 2026-11-15, probe, by session \#746 (Polars evidence), sverify_dev.probe_polars observations, Polars 2.1.0, streaming engine with POLARS_MAX_THREADS=1 (the observations that depend on it set it; each equals the in-memory result, probes-streaming.json): Float32: `inf - inf`, `inf + -inf`, `0 * inf` are NaN, no error. - in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json) construct float32-nan-creation: \[(nan, inf, inf, nan, nan), (inf, nan, -inf, nan, nan), (-inf, inf, nan, 0.0, nan), (-1.0, 3.0, 2.0, 0.5, 1.0)\] - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `Float64 * Float64` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Float64 * Float64` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Float64 + Float64` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Float64 + Float64` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Float64 - Float64` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Float64 - Float64` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `float32-nan-creation` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `float32-nan-creation` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-double-divide: Double `/` between columns: IEEE


Engine: polars py-2.2.0; area: doubles; status: open; evidence: probe.


Verdict: `on_division_by_zero: IEEE`, but `±inf / ±inf` is NaN

`/` between two double columns is IEEE 754: `x / 0` is ±inf, `0 / 0` is NaN, `±inf / ±inf` is NaN. No setting changes it. With the `IEEE` candidate, only the four `±inf / ±inf` rows differ, as for DuckDB (duckdb-R15-double-arith).

A length-1 divisor against a longer column (a literal on a frame of two rows or more) is a multiplication by its reciprocal. Zero and infinite divisors give the same results there, but a subnormal divisor's reciprocal is inf, so `0.0 / 1e-310` is NaN and `1e-300 / 1e-310` is inf (polars-double-scalar-divisor, PL-3).

A quotient of finite values too large for the type is `±inf`: `-1e308 / 1e-10` is -inf in `Float64`, `-3e38 / 1e-3` is -inf in `Float32`, on both engines.

On the streaming engine the kernel is chosen per morsel, so a morsel of one row divides exactly; which rows land in one depends on the thread count and `POLARS_IDEAL_MORSEL_SIZE` (polars-double-scalar-divisor). A division by an aggregate (`x / x.max()`) has a length-1 divisor too.

The `truediv` docs and the user guide call float division IEEE 754, which the reciprocal kernel contradicts: PL-8.

The reference: `divide` with `on_division_by_zero: ERROR` when omitted; `IEEE`, `NULL`, `LIMIT` when asked. `±inf / ±inf` is a domain issue (#257).

Options: `on_division_by_zero`, `nan_creation`, `on_domain_error`, `float_overflow`.

Rows of the choice tables: `fp.div` `on_division_by_zero` (fp64); `fp.div` `on_division_by_zero` (fp32; evidence engine_test); `fp.div` `nan_creation` (fp64); `fp.div` `nan_creation` (fp32; evidence engine_test); `fp.div` `on_domain_error` (fp64); `fp.div` `on_domain_error` (fp32; evidence probe); `fp.div` `float_overflow` (fp32, fp64).

Constructs: `/`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: upstream ledger [PL-3](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/upstream-bugs.md#PL-3), [PL-8](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/upstream-bugs.md#PL-8); issues [\#204](https://github.com/AlexanderNenninger/substrait-lean/issues/204), [\#257](https://github.com/AlexanderNenninger/substrait-lean/issues/257).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `Float64 / Float64` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, docs, by characterization pipeline round 1 (doubles): `Expr.truediv`'s notes say zero division follows IEEE-754: `0/0` is an invalid operation and returns NaN, `n/0` on finite operands is ±infinity. The note is not tied to a float type, and the user guide says `Float32` and `Float64` both follow IEEE 754, so `Float32` division behaves the same (and `±inf / ±inf` is NaN, IEEE's invalid operation). Settles the `Float32` rows and `on_domain_error` (NaN for `0/0` and `±inf / ±inf`) at docs level; the probes cover `Float64`.
  - <https://docs.pola.rs/api/python/version/2/reference/expressions/api/polars.Expr.truediv.html> Expr.truediv, Notes (API reference, version 2).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/src/polars/expr/expr.py#L6930-L6933>
  - <https://docs.pola.rs/user-guide/concepts/data-types-and-structures/#floating-point-numbers> User guide, Floating point numbers (stable).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/docs/source/user-guide/concepts/data-types-and-structures.md#L176-L190> The same section at tag py-2.1.0.
- 2026-11-04, source-reading, by characterization pipeline round 2 (doubles): `impl_float_arith_kernel!` is one macro instantiated for `pf16`, `f32` and `f64`, so `Float32` and `Float64` run the same operations. The streaming engine evaluates expressions through polars-expr on each morsel (`StreamExpr` in crates/polars-stream/src/expression.rs), so it shares these kernels with the in-memory engine. Column by column `/` is `l / r`, so `x / 0` is ±inf and `0 / 0` and `inf / inf` are NaN in `Float32`; with a literal divisor `x * (1 / c)` gives the same at `c = ±0` and `c = ±inf`.

The literal path creates NaN where IEEE does not: `0.0 / c` for a subnormal `c` is `0 * inf`, NaN (polars-double-scalar-divisor). So the `nan_creation` row's "IEEE" holds column by column only, and its `Float32` entry stays at the docs.

Read at tag py-2.1.0 (commit 7f902bd3). The streaming engine evaluates expressions through polars-expr on each morsel (crates/polars-stream/src/expression.rs), so these kernels serve both engines. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/float.rs#L109-L126> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/mod.rs#L40-L63> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/arithmetic/numeric.rs#L105-L163> `+ - * // %` on two ChunkedArrays: equal lengths take the array kernel, a length-1 side the scalar kernel. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/arity.rs#L894-L942> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/frame/column/mod.rs#L1816-L1839> A literal is a scalar column, passed to the operation as a one-value Series. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/expression.rs#L10-L38> The streaming engine evaluates each expression with polars-expr's `PhysicalExpr` on every morsel, so it runs the same kernels. - 2026-11-04, source-reading, by characterization pipeline round 2 (doubles): Corrects the description: the IEEE claim now covers `/` between two columns, and a second paragraph gives the literal path's NaN and inf for a subnormal divisor, with links to polars-double-scalar-divisor and PL-3. The `nan_creation` rows hold column by column; the `Float32` entry stays at the docs.

Read at tag py-2.1.0 (commit 7f902bd3). - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/float.rs#L109-L119> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/arithmetic/numeric.rs#L105-L163> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/arity.rs#L894-L942> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/expression.rs#L10-L38> - 2026-11-04, engine-test, by characterization pipeline round 3 (doubles): Pins the `Float32` results of a zero divisor: `x / 0` is inf and `0 / 0` NaN. The test runs each case on one-row operands and, through `BROADCAST_SERIES_COMBINATIONS`, with the left side broadcast to three rows against a one-row right side, which takes the reciprocal-divisor kernel (PL-3); `EXEC_OP_COMBINATIONS` runs it on `Series` (in memory) and as a lazy [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select) with [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect). These inputs give the same results on the IEEE and the reciprocal path. Marked `slow`, which CI still runs. `±inf / ±inf` is not tested, so the `on_domain_error` row for `fp32` stays at the source.

Polars's CI runs the unit tests by default, where a lazy [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) without [engine](../reference/io.Stored.md#sverify.io.Stored.engine) runs the streaming engine (also once with `POLARS_IDEAL_MORSEL_SIZE=4`), and again with `POLARS_ENGINE_AFFINITY=in-memory` (.github/workflows/test-python.yml#L55-L78, \#L168-L178); eager `Series` and `DataFrame` calls run in memory. Read at tag py-2.1.0 (commit 7f902bd3), not run. - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/arithmetic/test_list.py#L198-L218> `test_list_arithmetic_values`, `Float32`: 1 // 0 is inf, 1 % 0 NaN, 1 / 0 inf, 0 // 0 NaN, 0 % 0 NaN, 0 / 0 NaN - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/arithmetic/test_list.py#L153-L172> `test_list_arithmetic_values`, `Float32` (picked so nothing upcasts to `Float64`): 7 // 3 is 2, -5 % 3 is 1, 2 / 128 is 0.015625 - 2026-11-04, probe, by characterization pipeline session (float_overflow rows), polars 2.1.0 - pl.LazyFrame({'a': \[big, -big\], 'c': \[10.0, small\]}) with Float64 (big 1e308, small 1e-10) and Float32 (big 3e38, small 1e-3); select a / c; pl.LazyFrame(…).collect(engine=e) for e in ('in-memory', 'streaming'), polars 2.1.0 → Float64: 1e+307, -inf; Float32: 3.000000106909804e+37, -inf; streaming the same - 2026-11-04, source-reading, by characterization pipeline reverse pass: Added to the description: the streaming engine picks the kernel by morsel length, and `x / x.max()` takes the reciprocal; the docs contradiction is PL-8. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/nodes/in_memory_source.rs#L118-L122> streaming: morsels of len.div_ceil(k \* num_pipelines) rows; a frame shorter than the thread count streams as one-row morsels, which take the equal-length IEEE kernel - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/arity.rs#L894-L942> equal lengths: array kernel; a length-1 side: scalar (reciprocal) kernel - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/dataframe/test_df.py#L2982-L3016> `test_floordiv_truediv`: DataFrame / scalar equals Python exactly (eager, in memory); DataFrame.\_div materializes the scalar to full height, so this pins the column kernel, not pl.col / literal - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/src/polars/dataframe/frame.py#L1121-L1138> - 2026-11-15, probe, by session \#746 (Polars evidence), sverify_dev.probe_polars observations, Polars 2.1.0, streaming engine with POLARS_MAX_THREADS=1 (the observations that depend on it set it; each equals the in-memory result, probes-streaming.json): Float32 `/`: `inf / inf` NaN, `0 / inf` 0.0, no error (fp.div on_domain_error). - in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json) construct float32-nan-creation: \[(nan, inf, inf, nan, nan), (inf, nan, -inf, nan, nan), (-inf, inf, nan, 0.0, nan), (-1.0, 3.0, 2.0, 0.5, 1.0)\] - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `Float64 / Float64` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Float64 / Float64` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `float32-nan-creation` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `float32-nan-creation` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-double-modulus: Double `%`: `x - y·floor(x / y)`


Engine: polars py-2.2.0; area: doubles; status: open; evidence: probe.


Verdict: floor remainder; NaN for `x % 0` and for finite `x % ±inf`

`%` on doubles computes `x - y * floor(x / y)`: the remainder has the divisor's sign (`5.5 % -2` is -0.5), `x % 0` is NaN, and a finite `x % ±inf` is NaN too (`x / inf` is 0, and `inf * 0` is NaN), where C's `fmod` and Python's `%` give `x`. The formula also loses the exactness of `fmod` for large quotients.

The remainder is exactly `x - y * floor(x / y)` over Polars's own `/`, each operation rounded, whichever kernel `/` takes: it is not the correctly rounded floored remainder. `1e20 % 3.0` is `0.0` and `-1e-100 % 1.0` is `1.0`; an intermediate that overflows gives `-inf` (`1e308 % 1e-10`, `2.0 % 5e-324`). Comparing `x % d` with `x - d * (x / d).floor()` gave 0 of 40,000 rows different for each of nine divisor shapes (a column, a literal, `when`/`otherwise` of literals, `coalesce(lit, y)`, `y.max()`, `y.first()`, `y * 2`, `abs(y)`, a cast), in memory and on streaming, with 1 and 4 threads.

`//` on doubles is `floor(x / y)`.

A zero remainder is always 0.0: `x - y * q` with equal terms is +0.0 under round to nearest, and for `x = -0.0` the product `y * q` is -0.0, so `-0.0 % y` is 0.0 too (`fmod` gives -0.0 for `-4 % 2` and `-0.0 % y`).

The docs are silent on `%` of doubles (the floored remainder, `x % 0`, `x % ±inf`): a docs gap.

No upstream test pins `x % ±inf`; it may change between versions.

The reference: `modulus` on doubles (sverify's `sverify_fmod`): the truncated remainder (`fmod`), with a zero divisor an error as on integers, and `fmod(x, ±inf) = x`. 60 of the 144 rows differ.

Options: `division_type`, `on_division_by_zero`, `nan_creation`, `zero_sign`.

Rows of the choice tables: `fp.mod` `division_type` (fp64); `fp.mod` `on_division_by_zero` (fp64); `fp.mod` `nan_creation` (fp64); `fp.mod` `division_type` (fp32; evidence engine_test); `fp.mod` `on_division_by_zero` (fp32; evidence engine_test); `fp.mod` `nan_creation` (fp32; evidence engine_test); `fp.mod` `zero_sign` (fp32, fp64; evidence probe).

Constructs: `%`, `//`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: upstream ledger [PL-1](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/upstream-bugs.md#PL-1), [PL-3](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/upstream-bugs.md#PL-3).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `Float64 % Float64` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `double-modulus-sign` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `double-floordiv` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, source-reading, by session brave-borg-41f7cc: Read at tag py-2.1.0 (commit 7f902bd3).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/float.rs#L33-L43>
- 2026-11-04, source-reading, by characterization pipeline round 2 (doubles): `impl_float_arith_kernel!` is one macro instantiated for `pf16`, `f32` and `f64`, so `Float32` and `Float64` run the same operations. The streaming engine evaluates expressions through polars-expr on each morsel (`StreamExpr` in crates/polars-stream/src/expression.rs), so it shares these kernels with the in-memory engine. So the floor remainder, NaN for a zero divisor and NaN for a finite `x % ±inf` hold for `Float32` as the `Float64` probes show.

With a literal divisor on a frame of two rows or more, the kernel multiplies by the reciprocal: where `x * (1 / y)` rounds below an integer that `x / y` reaches, the floor is one less and the remainder is `y` itself (`49.0 % 49.0` is 49.0), and a subnormal divisor makes the reciprocal infinite. That path is polars-double-scalar-divisor.

Read at tag py-2.1.0 (commit 7f902bd3). The streaming engine evaluates expressions through polars-expr on each morsel (crates/polars-stream/src/expression.rs), so these kernels serve both engines. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/float.rs#L41-L43> Column by column: `l - r * (l / r).floor()`. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/float.rs#L96-L103> A literal divisor: `x - rhs * (x * (1 / rhs)).floor()`; a literal dividend: `lhs - x * (lhs / x).floor()`. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/float.rs#L124-L126> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-utils/src/floor_divmod.rs#L11-L22> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/arithmetic/numeric.rs#L105-L163> `+ - * // %` on two ChunkedArrays: equal lengths take the array kernel, a length-1 side the scalar kernel. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/arity.rs#L894-L942> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/frame/column/mod.rs#L1816-L1839> A literal is a scalar column, passed to the operation as a one-value Series. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/expression.rs#L10-L38> The streaming engine evaluates each expression with polars-expr's `PhysicalExpr` on every morsel, so it runs the same kernels. - 2026-11-04, engine-test, by characterization pipeline round 3 (doubles): Pins the `Float32` floor remainder (-5 % 3 is 1, the divisor's sign) and NaN for a zero divisor (`1 % 0`, `0 % 0`). The test runs each case on one-row operands and, through `BROADCAST_SERIES_COMBINATIONS`, with the left side broadcast to three rows against a one-row right side, which takes the reciprocal-divisor kernel (PL-3); `EXEC_OP_COMBINATIONS` runs it on `Series` (in memory) and as a lazy [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select) with [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect). These inputs give the same results on the IEEE and the reciprocal path. Marked `slow`, which CI still runs. No test checks the sign of a zero remainder, so `zero_sign` stays at the source.

Polars's CI runs the unit tests by default, where a lazy [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) without [engine](../reference/io.Stored.md#sverify.io.Stored.engine) runs the streaming engine (also once with `POLARS_IDEAL_MORSEL_SIZE=4`), and again with `POLARS_ENGINE_AFFINITY=in-memory` (.github/workflows/test-python.yml#L55-L78, \#L168-L178); eager `Series` and `DataFrame` calls run in memory. Read at tag py-2.1.0 (commit 7f902bd3), not run. - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/arithmetic/test_list.py#L198-L218> `test_list_arithmetic_values`, `Float32`: 1 // 0 is inf, 1 % 0 NaN, 1 / 0 inf, 0 // 0 NaN, 0 % 0 NaN, 0 / 0 NaN - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/arithmetic/test_list.py#L153-L172> `test_list_arithmetic_values`, `Float32` (picked so nothing upcasts to `Float64`): 7 // 3 is 2, -5 % 3 is 1, 2 / 128 is 0.015625 - 2026-11-04, docs, by characterization pipeline reverse pass - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.mod.html> silent on float semantics (floored remainder, x % 0, x % inf) - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/src/polars/expr/expr.py#L6797-L6825> - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/sql/test_numeric.py#L777-L829> SQL % truncates (-7.5 % 2 = -1.5); the comment says the expression API floors instead (eager, in memory). No upstream test of x % ±inf - 2026-11-04, source-reading, by characterization pipeline reverse pass: From the reverse pass's check of PL-1, which this fact records. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-utils/src/floor_divmod.rs#L4-L5> source comment: the same division / modulo combination as Python - 2026-11-04, engine-test, by characterization pipeline reverse pass: From the reverse pass's check of PL-1, which this fact records. - no upstream test of x % ±inf at py-2.1.0; test_list.py#L169-L170 and \#L210-L217 pin only finite and zero divisors - 2026-11-15, probe, by Claude session (#1270 PR 4); Fable's identity probes: Polars py-2.1.0 on macOS arm64. - `pl.DataFrame({'x': [1e20, -1e-100, 1e308, 2.0], 'y': [3.0, 1.0, 1e-10, 5e-324]}).lazy().select(pl.col('x') % pl.col('y')).collect(engine=eng)` gives `[0.0, 1.0, -inf, -inf] for eng in ('in-memory', 'streaming')` - 2026-11-15, probe, by session \#746 (Polars evidence), sverify_dev.probe_polars observations, Polars 2.1.0, streaming engine with POLARS_MAX_THREADS=1 (the observations that depend on it set it; each equals the in-memory result, probes-streaming.json): Float32 and Float64: `-4 % 2`, `4 % -2` and `-0.0 % 3` are 0.0. - in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json) construct float-modulus-zero-sign: \[\[0.0, 0.0, 0.0\], \[0.0, 0.0, 0.0\]\] - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `Float64 % Float64` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Float64 % Float64` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `double-floordiv` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `double-floordiv` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `double-modulus-sign` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `double-modulus-sign` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `float-modulus-zero-sign` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `float-modulus-zero-sign` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-double-scalar-divisor: Dividing by a literal multiplies by its reciprocal


Engine: polars py-2.2.0; area: doubles; status: open; evidence: probe.


Verdict: `x / c` is `x * (1 / c)`: not correctly rounded, NaN or inf for a subnormal `c`; `49.0 % 49.0` is 49.0

When one operand of `/`, `//` or `%` on floats has length 1 and the other more (a literal, `pl.lit`, or a one-row column against a longer one), Polars computes the reciprocal of the divisor once and multiplies: `x / c` is `x * (1 / c)`, `x // c` is `floor(x * (1 / c))`, `x % c` is `x - c * floor(x * (1 / c))`. Two roundings replace one, so `x / c` can miss the IEEE quotient by an ulp: `49.0 / 49.0` is 0.9999999999999999, and then `49.0 // 49.0` is 0.0 and `49.0 % 49.0` is 49.0. Recorded as PL-3.

For a subnormal `c` the reciprocal overflows to inf: `0.0 / 1e-310` is NaN where IEEE gives 0.0, and `1e-300 / 1e-310` is inf where IEEE gives 1e10 (`%` gives -inf). The same holds for `Float32` below about 2.9e-39.

On a one-row frame both sides have length 1 and the IEEE kernel runs, so the one-row probes do not show it. Two columns of equal length use `l / r`. Both engines share the kernels, but the streaming engine picks one per morsel: its in-memory source cuts a frame into morsels of `len.div_ceil(k · threads)` rows, so a frame shorter than the thread count streams as one-row morsels and divides exactly, and a frame a little longer mixes both results in one column. With `POLARS_MAX_THREADS=10`, `49.0 / 49.0` on 4 or 10 rows gave 1.0, on 11 rows both 1.0 and 0.9999999999999999, on 40 rows 0.9999999999999999. With one thread a 4-row frame gives 0.9999999999999999, and `% 49.0` gives 49.0. So the result depends on `POLARS_MAX_THREADS` and `POLARS_IDEAL_MORSEL_SIZE`.

polars-scalar-divisor records the same finding from \#590's probe and is the id the engine tables cite.

Integer `/` casts both sides to `Float64` and runs the same kernel, so a literal integer divisor takes the reciprocal too: `Int64` `49 / 49` is 0.9999999999999999 and `5 / 3` is 1.6666666666666665 (polars-int-true-divide). A division by an aggregate (`x / x.max()`) has a length-1 divisor as well. `DataFrame / 3` repeats the scalar to the frame's height and divides exactly.

The `truediv` docs and the user guide call float division IEEE 754, which this contradicts: PL-8. No upstream test pins this; it may change between versions.

Which plans give Polars a length-1 divisor (ruling 157's F3, probed on 2,000 rows of 49.0 with POLARS_MAX_THREADS=4, \#1849): a literal (`x / 49.0`), a cast literal and a constant expression (`x / (7.0 * 7.0)`) take the reciprocal, and the checker states the reciprocal's bound for every divisor without a column (`rule_div_recip`); a window aggregate, partitioned or not, and a scalar subquery reach the division as a full column (the writer materializes them first) and divide exactly, as the checker's exact bound says; `%` of doubles is refused (polars-double-modulus); a filter on the quotient is refused by the threshold rule, and so, since ruling 275, is a projection that floors, casts or compares it (`x // 49.0` gave 0 and `x / 49.0 == 1.0` false before). No `nan_creation` row is needed: a divisor below 2⁻¹⁰²² has no bound (ruling 157's F1), so the reciprocal cannot overflow into a NaN where the plan is bounded.

The reference: `divide` on doubles is the IEEE quotient, rounded once (`rounding: TIE_TO_EVEN`), and creates no NaN from non-NaN inputs other than `0/0` and `inf/inf`, which raise. `sverify_fmod` is the truncated remainder, smaller than the divisor in magnitude.

Options: `rounding`, `nan_creation`, `division_type`.

Rows of the choice tables: `fp.div` `rounding` (fp64); `fp.div` `rounding` (fp32; evidence source); `fp.div` `nan_creation` (fp64); `fp.div` `nan_creation` (fp32; evidence source); `fp.mod` `division_type` (fp64); `fp.mod` `division_type` (fp32; evidence source).

Constructs: `/`, `//`, `%`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: upstream ledger [PL-3](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/upstream-bugs.md#PL-3), [PL-8](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/upstream-bugs.md#PL-8).

Provenance:

- 2026-11-04, source-reading, by characterization pipeline round 2 (doubles): `impl_float_arith_kernel!` is one macro instantiated for `pf16`, `f32` and `f64`, so `Float32` and `Float64` run the same operations. The streaming engine evaluates expressions through polars-expr on each morsel (`StreamExpr` in crates/polars-stream/src/expression.rs), so it shares these kernels with the in-memory engine. The broadcast in `apply_binary_kernel_broadcast_owned` sends a length-1 right side to the scalar kernel, and a literal reaches it as a one-value Series.

Read at tag py-2.1.0 (commit 7f902bd3). The streaming engine evaluates expressions through polars-expr on each morsel (crates/polars-stream/src/expression.rs), so these kernels serve both engines. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/float.rs#L78-L103> `floor_div`, [trunc_div](../reference/sql.Dialect.md#sverify.sql.Dialect.trunc_div) and `mod` with a literal divisor use `inv = 1 / rhs`. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/float.rs#L109-L119> `prim_true_div_scalar` is `prim_wrapping_mul_scalar(lhs, 1 / rhs)`. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/float.rs#L124-L126> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/mod.rs#L52-L63> `legacy_div_scalar`, which `ChunkedArray / ChunkedArray` reaches for floats, is `true_div_scalar`. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/expressions/binary.rs#L134-L144> `/` on floats is `left / right` on the columns. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/arithmetic/numeric.rs#L105-L163> `+ - * // %` on two ChunkedArrays: equal lengths take the array kernel, a length-1 side the scalar kernel. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/arity.rs#L894-L942> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/frame/column/mod.rs#L1816-L1839> A literal is a scalar column, passed to the operation as a one-value Series. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/expression.rs#L10-L38> The streaming engine evaluates each expression with polars-expr's `PhysicalExpr` on every morsel, so it runs the same kernels. - 2026-11-04, manual-repro, by characterization pipeline round 2 (doubles): Polars 2.1.0, macOS arm64. Streaming splits a small frame into one-row morsels, where both sides have length 1 and the IEEE kernel runs; morsels of two rows or more take the literal path, as the in-memory engine does. - pl.DataFrame({'x': \[49.0, 3.0, -0.0, 0.0, 0.5\]}).select(pl.col('x') / 49.0, pl.col('x') % 49.0, pl.col('x') // 49.0): 0.9999999999999999, 49.0 and 0.0 for x = 49.0. The same on pl.DataFrame({'x': \[49.0\]}): 1.0 and 0.0. - pl.DataFrame({'x': \[0.0, 1e-300, 2.0\]}).select(pl.col('x') / 1e-310, pl.col('x') % 1e-310, pl.col('x') // 1e-310): \[nan, inf, inf\], \[nan, -inf, -inf\], \[nan, inf, inf\]. On pl.DataFrame({'x': \[0.0\]}): 0.0. - pl.DataFrame({'x': \[0.0, 1.0, 0.5\]}, schema={'x': pl.Float32}).select(pl.col('x') / pl.lit(1e-40, dtype=pl.Float32)): \[nan, inf, inf\]. - pl.LazyFrame({'x': \[49.0\] \* 5000 + \[0.0\]}).select(pl.col('x') / 49.0, pl.col('x') % 49.0).collect(engine='streaming'): 0.9999999999999999 and 49.0 for x = 49.0. The same query on a 4-row LazyFrame gave the IEEE results (1.0, 0.0, and 1e-300 / 1e-310 = 10000000000.00003) under streaming and the deviations under engine='in-memory'. - 2026-11-04, engine-test, by characterization pipeline round 3 (doubles): The broadcast cases of the test run `x / c`, `x // c` and `x % c` with a one-row `c` against three rows, the reciprocal path, in `Float32`: 1 / 0 is inf, 0 / 0 NaN, 7 // 3 is 2, -5 % 3 is 1. Each of these agrees with the IEEE quotient too, so the test neither confirms nor contradicts PL-3; no Polars test at py-2.1.0 asserts an inexact quotient of a broadcast divisor (searched `py-polars/tests/unit` for float divisions by literals and scalar aggregates). The rows stay at the source.

Polars's CI runs the unit tests by default, where a lazy [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) without [engine](../reference/io.Stored.md#sverify.io.Stored.engine) runs the streaming engine (also once with `POLARS_IDEAL_MORSEL_SIZE=4`), and again with `POLARS_ENGINE_AFFINITY=in-memory` (.github/workflows/test-python.yml#L55-L78, \#L168-L178); eager `Series` and `DataFrame` calls run in memory. Read at tag py-2.1.0 (commit 7f902bd3), not run. - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/arithmetic/test_list.py#L198-L218> `test_list_arithmetic_values`, `Float32`: 1 // 0 is inf, 1 % 0 NaN, 1 / 0 inf, 0 // 0 NaN, 0 % 0 NaN, 0 / 0 NaN - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/arithmetic/test_list.py#L153-L172> `test_list_arithmetic_values`, `Float32` (picked so nothing upcasts to `Float64`): 7 // 3 is 2, -5 % 3 is 1, 2 / 128 is 0.015625 - 2026-11-04, probe, by characterization pipeline round 4 (streaming probes): Streaming agrees with memory on 9 000 rows: `49.0 % 49.0` is 49.0, `49.0 // 49.0` 0.0, `0.0 / 1e-310` NaN, `1e-300 / 1e-310` inf. So PL-3 holds on the streaming engine when the morsels hold more than one row.

`python -m sverify_dev.probe_polars --diff --write` runs each observation (`STREAMING_OBSERVATIONS`, python/tools/sverify_dev/probe_polars.py) with `collect(engine='in-memory')` and `collect(engine='streaming')` and records both results. Polars 2.1.0 (Python), macOS arm64. - probe `s-scalar-divisor` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, probe, by characterization pipeline (merging duplicates after \#636): polars-scalar-divisor records the same finding from \#590's probe and is the id the engine tables cite. - probe `s-scalar-divisor` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, source-reading, by characterization pipeline reverse pass: Corrected the description: it said a small frame under streaming gives the IEEE results; that holds only while the frame is shorter than the thread count (in_memory_source.rs#L118-L122). Added integer `/` and division by an aggregate, which take the reciprocal too. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/nodes/in_memory_source.rs#L118-L122> morsel length = len.div_ceil(k \* num_pipelines): which kernel runs depends on threads and POLARS_IDEAL_MORSEL_SIZE - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/morsel.rs#L12-L14> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/expressions/binary.rs#L151-L158> integer / integer casts both sides to Float64 first, so a literal integer divisor takes the float reciprocal kernel too - 2026-11-04, manual-repro, by characterization pipeline reverse pass - `POLARS_MAX_THREADS=10 POLARS_IDEAL_MORSEL_SIZE=64: pl.LazyFrame({'x': [49.0] * n}).select(pl.col('x') / 49.0).collect(engine='streaming') for n in (4, 10, 11, 40)` gives `4: [1.0]; 10: [1.0]; 11: [0.9999999999999999, 1.0]; 40: [0.9999999999999999] (Polars 2.1.0, macOS arm64)` - `POLARS_MAX_THREADS=1 vs 10: pl.LazyFrame({'x': [49.0, 0.0, 1e-300, 49.0]}).select(pl.col('x') / 49.0, pl.col('x') % 49.0).collect(engine='streaming')` gives `1 thread: (0.9999999999999999, 49.0) for x = 49.0; 10 threads: (1.0, 0.0); in-memory: (0.9999999999999999, 49.0) either way` - `pl.DataFrame({'a': [49, 5, 0]}).select(pl.col('a') / 49, pl.col('a') / 3, pl.col('a') / pl.col('a').max())` gives `49/49 = 0.9999999999999999, 5/3 = 1.6666666666666665 (IEEE 1.6666666666666667), a / a.max() = 0.9999999999999999 for a = 49` - `pl.DataFrame({'y': [5.0, -7.0]}) / 3 vs .select(pl.col('y') / 3)` gives `DataFrame / 3: 1.6666666666666667, -2.3333333333333335 (IEEE); pl.col('y') / 3: 1.6666666666666665, -2.333333333333333` - 2026-11-04, engine-test, by characterization pipeline reverse pass - no upstream test pins pl.col(x) / literal on two rows or more; test_df.py#L2982-L3016 checks DataFrame / scalar, which materializes the scalar and runs the column kernel - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/dataframe/test_df.py#L2982-L3016> - 2026-11-04, manual-repro, by characterization pipeline reverse pass: From the reverse pass's check of PL-3, which this fact records. - `POLARS_MAX_THREADS=10 POLARS_IDEAL_MORSEL_SIZE=64: pl.LazyFrame({'x': [49.0] * n}).select(pl.col('x') / 49.0).collect(engine='streaming')` gives `n=4: [1.0]; n=11: [0.9999999999999999, 1.0]; n=40: [0.9999999999999999]` - 2026-11-29, probe, by session templates-opus (#2586): Polars 2.1.0 (Python), macOS arm64. A divisor computed from a column, `x * 0 + m`, is not folded to a scalar, so Polars divides; it is NaN where x is ±inf or NaN. - in [`engines/polars/probes/round_digits_range.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/round_digits_range.py) x / m on 3,287 doubles for m = 10, 1e5, 1e22, 1e100, 1e308, in-memory and streaming: pl.lit(m), pl.when(…).then(pl.lit(m)).otherwise(pl.lit(m)) and pl.repeat(m, pl.len()) differ from IEEE's x / m on 671 to 1,692 inputs; pl.col('x') \* 0 + m differs on none. - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `s-scalar-divisor` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - in [`engines/polars/probes/round_digits_range.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/round_digits_range.py) run on 2.1.0 and 2.2.0: the same output but the version line


## polars-elem-rounding: Elementary functions: Rust's libm calls, in the column's float type


Engine: polars py-2.2.0; area: doubles; status: open; evidence: probe.


Verdict: `sqrt` correctly rounded; the rest is the platform's libm; `x ** n` for a literal n from 2 to 9 multiplies

`sqrt`, `exp`, `sin`, `cos`, `tan`, `arcsin`, `arccos`, `arctan`, `arctan2` and `**` are generic over the float type and call Rust's `f32` or `f64` method: `Float32` computes in single precision and returns `Float32`, `Float64` in double. `sqrt` is IEEE's correctly rounded square root; the others go to the platform's libm (`sinf`, `exp`, `pow`, …), which promises no correct rounding, so their last bits can differ between macOS and Linux. Integer inputs are cast to `Float64` first.

`x ** y` with a literal exponent takes shortcuts: 1 returns `x`, 0.5 is `sqrt(x)`, and an integer from 2 to 9 multiplies `x` by itself that many times, rounding after each product, where `powf` rounds once (PL-17). With a column exponent it is `powf`, except that a one-row exponent of 2 is `x * x`.

The docs are silent on the rounding of these functions and on `Float32` staying single precision: a docs gap.

No upstream test pins their last bits or `Float32`'s precision; they may change between versions.

The reference: The reference computes these with Lean's `Float` (the platform's libm); only NULL, the sign and the domain are exact, the last bits are each engine's (#54).

Options: `rounding`.

Rows of the choice tables: `fp.elem` `rounding` (fp32, fp64); `fp.pow` `rounding` (fp32, fp64); `fp.atan2` `rounding` (fp32, fp64).

Constructs: `sqrt`, `exp`, `sin`, `cos`, `tan`, `arcsin`, `arccos`, `arctan`, `arctan2`, `**`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: upstream ledger [PL-17](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/upstream-bugs.md#PL-17).

Provenance:

- 2026-11-04, source-reading, by characterization pipeline round 2 (doubles): Each function matches `Float32` and `Float64` and calls one generic body with `num_traits::Float`, so `Float32` never goes through `f64`. The output type is the input's float type (`map_to_float_dtype`, `pow_dtype`). Rust's `f32::sqrt` and `f64::sqrt` compile to the hardware instruction; the others call the platform's libm.

Read at tag py-2.1.0 (commit 7f902bd3). The streaming engine evaluates expressions through polars-expr on each morsel (crates/polars-stream/src/expression.rs), so these kernels serve both engines. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/dispatch/trigonometry.rs#L7-L32> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/dispatch/trigonometry.rs#L90-L178> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/dispatch/trigonometry.rs#L52-L88> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/dispatch/pow.rs#L37-L70> `pow_on_floats`: the literal shortcuts, then `Pow::pow` (`powf`). - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/dispatch/pow.rs#L11-L35> `pow_on_chunked_arrays`: a one-row exponent of 2 is `base * base`. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/dispatch/pow.rs#L191-L221> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/series/ops/log.rs#L102-L123> `exp` on `Float32` is `f32::exp`. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-plan/src/plans/aexpr/function_expr/schema.rs#L41-L44> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-plan/src/plans/aexpr/function_expr/schema.rs#L69-L71> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-plan/src/plans/aexpr/function_expr/schema.rs#L329-L331> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-plan/src/plans/aexpr/function_expr/schema.rs#L721-L728> - 2026-11-04, manual-repro, by characterization pipeline round 2 (doubles): `Float32` stays in single precision. - pl.DataFrame({'x': \[49.0, 1.0, 0.5, 2.0, -0.0\]}, schema={'x': pl.Float32}).select(sqrt, sin, exp, \*\* 0.3): every column Float32; sqrt(0.5) = 0.70710677, sin(1) = 0.84147096, exp(1) = 2.7182817, the correctly rounded single-precision values (Polars 2.1.0, macOS arm64). - 2026-11-04, docs, by characterization pipeline reverse pass - <https://docs.pola.rs/user-guide/concepts/data-types-and-structures/#floating-point-numbers> no error bound promised; silent on libm and Float32 precision - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/src/polars/expr/expr.py#L6963-L7000> Expr.pow: the result dtype rule only - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/expr/test_exprs.py#L270-L297> `test_exp_log1p`: Float32 → Float32, integers → Float64 (lazy, both engines); values compared with tolerance - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/series/test_series.py#L1872-L1900> `test_trigonometric` against numpy with tolerance (eager) - 2026-11-30, manual-repro, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: The same on both versions. Not covered by the fact, on both versions: `x ** pl.col('n')` with a column exponent is `powf` in memory (`1.7975193975534105 ** 7` gives 60.63384367862501) and the repeated product on the streaming engine (60.63384367862499); on a 4-row frame the in-memory engine gave the product too when the exponent column was the constant 7.0. - the repros of this fact's earlier provenance, rerun on 2.1.0 and on 2.2.0 by one script, in memory and streaming where the fact says so


## polars-float-round-floor-elem: `round`, `floor`, `ceil`, `arctan2`, `sqrt` and `pow` on Float32 and Float64: zero signs, types and `pow(1, ±inf)`


Engine: polars py-2.2.0; area: doubles; status: no-finding; evidence: probe.


Verdict: as the profile: `round_zero_sign` = `IEEE`, `zero_sign` = `IEEE`, `pow_one_inf` = `ONE`; no integer conversion ([float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) does not arise)

`round(0)`, `ceil` and `floor` keep the column's type (Float32 stays Float32, Float64 Float64) and never return an integer: [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) does not arise for them (`round(1e30)` stays 1e30). A negative value that reaches zero gives `-0.0` (`round(-0.4)`, `ceil(-0.4)`, `ceil(-0.6)`), and `-0.0` stays `-0.0` through all three, on both widths. NaN and ±inf come back unchanged.

`pl.arctan2` and `sqrt` keep the sign of a zero argument: `arctan2(-0.0, 1)` and `sqrt(-0.0)` are `-0.0`, `arctan2(0.0, -1)` is π and `arctan2(±0.0, -0.0)` is -π, in the column's own width (Float32 π is 3.141592502593994).

`pow(1, ±inf)`, `pow(-1, ±inf)`, `pow(1, NaN)` and `pow(NaN, 0)` are 1.0 on Float32 as on Float64 (polars-pow-one-inf).

The reference: The sign of a zero result of `round`, `floor` and `ceil` is `round_zero_sign`, left open by the reference (`eval` gives `+0.0`; the ruling of 2026-11-09 in duckdb-R15-round); `zero_sign` = `ONE_ZERO`; `pow_one_inf` = `ONE` (D40). `round`, `floor` and `ceil` return the float, so [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) does not arise.

Options: `round_zero_sign`, [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int), `zero_sign`, `pow_one_inf`.

Rows of the choice tables: `fp.round` `round_zero_sign` (fp32, fp64); `fp.floor` `round_zero_sign` (fp32, fp64); `fp.round` [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) (fp32, fp64); `fp.floor` [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) (fp32, fp64); `fp.elem` `zero_sign` (fp32, fp64); `fp.pow` `zero_sign` (fp32, fp64); `fp.atan2` `zero_sign` (fp32, fp64); `fp.pow` `pow_one_inf` (fp32).

Constructs: `round`, `ceil`, `floor`, `arctan2`, `sqrt`, `pow`.

Settings: `{"engine": ["streaming"]}`.

See: issues [\#746](https://github.com/AlexanderNenninger/substrait-lean/issues/746).

Provenance:

- 2026-11-15, probe, by session optimistic-hopper-2d1785 (#746), polars Python 2.1.0, streaming engine
  - `pl.DataFrame({'x': [-0.4,-0.6,0.4,-0.0,1e30,inf,-inf,nan]}, schema={'x': pl.Float64}).lazy().select(round(0), ceil, floor).collect(engine='streaming')` gives `schema Float64 x3; round -0.0 -1.0 0.0 -0.0 1e30 inf -inf nan; ceil -0.0 -0.0 1.0 -0.0 1e30 inf -inf nan; floor -1.0 -1.0 0.0 -0.0 1e30 inf -inf nan; negative zeros confirmed with copysign`
  - `the same with schema Float32` gives `schema Float32 x3; the same values (1e30 as 1.0000000150474662e+30)`
  - `pl.DataFrame({'y':[-0.0,-0.0,0.0,-0.0],'x':[1.0,-1.0,-1.0,-0.0]}).lazy().select(pl.arctan2('y','x'), pl.col('y').sqrt()).collect(engine='streaming')` gives `Float64: atan2 -0.0, -π, π, -π; sqrt -0.0, -0.0, 0.0, -0.0. Float32: the same in Float32`
  - `pl.DataFrame({'a':[1,1,-1,-1,1,nan],'b':[inf,-inf,inf,-inf,nan,0.0]}, schema=Float32).lazy().select(pl.col('a').pow(pl.col('b'))).collect(engine='streaming')` gives `Float32: [1.0, 1.0, 1.0, 1.0, 1.0, 1.0]`
- 2026-11-30, manual-repro, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: The same output on 2.2.0 as on 2.1.0.
  - the repros of this fact's earlier provenance, rerun on 2.1.0 and on 2.2.0 by one script, in memory and streaming where the fact says so


## polars-floor-ceil: `floor` and `ceil` of doubles are the reference's


Engine: polars py-2.2.0; area: doubles; status: no-finding; evidence: probe.


Verdict: native

`floor()` and `ceil()` of a Float64 agree with the reference on every edge case, ±inf, NaN and NULL included: ±inf and NaN stay as they are, and 1e308 is unchanged.

The reference: `UnFn.ffloor` and `UnFn.fceil`: IEEE `floor` and `ceil` of the double, a non-finite value kept.

Constructs: `floor`, `ceil`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-08, probe, by sverify_dev.probe_polars (session lowerings-271, \#271): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; the probe strings; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python) on macOS arm64.
  - probe `Float64.floor()` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Float64.ceil()` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-08, probe, by sverify_dev.probe_polars -diff (session lowerings-271, \#271): `--diff`: the streaming engine gives what the in-memory one gives, one row at a time and on a column of several morsels.
  - probe `Float64.floor()` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json)
  - probe `Float64.ceil()` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json)
- 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions.
  - probe `Float64.ceil()` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `Float64.ceil()` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)
  - probe `Float64.floor()` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `Float64.floor()` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-fp-ieee: `Float32` and `Float64` arithmetic: IEEE 754 between columns


Engine: polars py-2.2.0; area: doubles; status: no-finding; evidence: source.


Verdict: IEEE 754 rounding for `+ - *`, and for `/` between two columns

Polars's user guide says `Float32` and `Float64` generally follow IEEE 754, with exceptions for NaN equality and order and for the sign of zero and NaN. The kernels for `+ - *` are the IEEE operations in both float types, so they round as IEEE 754 binary32 and binary64 do, to nearest with ties to even. `/` between two columns of equal length is the IEEE quotient too.

A length-1 divisor against a longer column (a literal on a frame of two rows or more) is divided by multiplying with its reciprocal, two roundings: polars-double-scalar-divisor and PL-3.

The guide promises no error bound for other computations unless a function says so, so it does not settle the rounding of the elementary functions or logarithms (polars-elem-rounding, polars-log-base).

The reference: `rounding: TIE_TO_EVEN` for `+ - × /` on doubles (native `Float`). `fp32` arithmetic is refused in every profile until \#417's stage 3.

Options: `rounding`.

Rows of the choice tables: `fp.arith` `rounding` (fp32, fp64); `fp.div` `rounding` (fp32, fp64).

Constructs: `+`, `-`, `*`, `/`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: upstream ledger [PL-3](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/upstream-bugs.md#PL-3).

Provenance:

- 2026-11-04, docs, by characterization pipeline round 1 (doubles): Polars's user guide says it generally follows IEEE 754 for `Float32` and `Float64`, with two exceptions: any NaN equals any other NaN and is greater than every non-NaN value, and operations guarantee nothing about the sign of zero or NaN or a NaN's payload (a sort or group by may make every zero +0 and every NaN a positive NaN). It promises no error bound unless a function says otherwise. The user guide is not versioned; the section reads the same at tag py-2.1.0.
  - <https://docs.pola.rs/user-guide/concepts/data-types-and-structures/#floating-point-numbers> User guide, Floating point numbers (stable).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/docs/source/user-guide/concepts/data-types-and-structures.md#L176-L190> The same section at tag py-2.1.0.
- 2026-11-04, source-reading, by characterization pipeline round 2 (doubles): Raises `fp.arith` rounding to source: `+ - *` are the IEEE operations for `f32` and `f64`, column by column and with a literal (whose shortcuts return `x` exactly). The streaming engine runs the same polars-expr kernels.

Corrects the `/` claim: IEEE only when both sides are columns of equal length (or both have length 1). With a length-1 divisor against a longer side, `x / c` is `x * (1 / c)`, which can miss by an ulp (`49.0 / 49.0` is 0.9999999999999999). Title, verdict and description now say so and link polars-double-scalar-divisor (PL-3).

Read at tag py-2.1.0 (commit 7f902bd3). - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/float.rs#L8-L31> Column kernels: `l + r`, `l - r`, `l * r`. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/float.rs#L45-L76> Literal kernels: `x + c`, `x * c`, with shortcuts that return `x` for `c = 0` (add, subtract) and `c = 1`, exact. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/float.rs#L109-L126> `prim_true_div` is `l / r`; `prim_true_div_scalar` multiplies by `1 / rhs`. One macro for pf16, f32, f64. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/arithmetic/numeric.rs#L105-L163> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/arity.rs#L894-L942> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/expression.rs#L10-L38> - 2026-12-05, source-reading, by Claude session for \#2900 (Polars 2.2 profile): polars 2.2.0 from PyPI, macOS arm64: Every cited range of py-2.1.0 is the same at py-2.2.0, but `polars-stream/src/expression.rs`, whose change is one comment's spelling. - <https://github.com/pola-rs/polars/compare/py-2.1.0...py-2.2.0> each cited file read at both tags


## polars-fp32: `Float32` arithmetic stays in `Float32`, and pulls in a double literal


Engine: polars py-2.2.0; area: doubles; status: open; evidence: probe.


Verdict: native single precision; `Float32 + 0.1` is `Float32`

Arithmetic on `Float32` is single precision (`3e38 + 3e38` is inf, `16777216 + 1` is 16777216), and `sum` and `mean` of `Float32` are `Float32`. `sum` adds in `Float32` on both engines; the streaming `mean` sums in `f64` and rounds the quotient to `Float32` once (polars-mean-float-streaming). A Python float or int literal takes the column's type, so `Float32 + 0.1` adds 0.1 rounded to a float. Casts between the formats round to nearest (polars-cast-to-double).

The docs are silent on a literal taking a `Float32` column's type: a docs gap.

No upstream test pins single-precision overflow or rounding (`3e38 + 3e38`, `16777216 + 1`); they may change between versions.

The reference: `fp32` arithmetic is refused in every profile until \#417's stage 3.

Options: `fp32`, `implicit_casts`.

Rows of the choice tables: `fp32` (fp32).

Constructs: `+`, `sum`, `mean`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: issues [\#417](https://github.com/AlexanderNenninger/substrait-lean/issues/417).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `fp32-arith` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

The observations' frames hold a few rows, which streaming runs as one-row morsels; the probes' 6000-row columns cover morsels of many rows.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `fp32-arith` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, source-reading, by characterization pipeline reverse pass: Added to the description: the streaming `mean` of `Float32` sums in `f64` (reduce/mean.rs#L30-L52); the result type stays `Float32`. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/float.rs#L124-L126> the f32 kernels - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/utils/supertype.rs#L519-L520> a dynamic int or float literal takes a float column's type - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/aggregate/mod.rs#L40-L47> SumCast: f32 sums as f32 - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/mean.rs#L30-L52> streaming mean of Float32: f64 sum, quotient cast to f32 - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/datatypes/test_datatypes.py#L296-L315> literals with a Float32 column stay Float32 (lazy, both engines) - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/arithmetic/test_arithmetic.py#L1307-L1319> Float32 / 2 stays Float32 - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `fp32-arith` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `fp32-arith` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-ieee-arith-linux-x86-64: Double `+ - * /` are binary64, round to nearest even, on Linux x86_64 (D31)


Engine: polars py-2.2.0; area: doubles; status: no-finding; evidence: probe.


Verdict: binary64, round to nearest even, no contraction, no flush to zero: native for D31

On Linux x86_64, Rust `f64` operators on two columns, in-memory and streaming: every result of `+ - * /` on doubles is the exact result rounded once to binary64, to nearest with ties to even, bit for bit, on 44864 operations (22432, 22432 per path).

The operands: every pair of a table of edge values (zeros, subnormals, the smallest normal, one and its neighbour, `2⁻⁵³`, `2⁵³`, the largest double, the infinities, NaN, and their negatives), pseudo-random operands at every exponent from 0 to 2046 paired with operands at random exponents, both ways round, and ties (`1 + 2⁻⁵³`, `1 + 3 · 2⁻⁵³`, subnormals times `0.5`).

No contraction: `a * b - c`, with `c` the rounded product of 2,000 random pairs whose product is inexact, is `0.0` for every pair; a fused multiply-add would give the residual. No flush to zero: every subnormal result is the subnormal.

Signed zeros and NaN agree with IEEE 754 on two columns; a NaN's sign is not compared (D31 leaves it open; polars-exec-platform records it per platform). Division by zero is left out: it is `on_division_by_zero` (the engine's `fp.div` facts).

No upstream test pins the platform's rounding; the probe is rerun per platform and engine version.

The reference: D31: `add`, `subtract`, `multiply` and `divide` of doubles are the exact result rounded once to binary64, to nearest, ties to even (`FloatCode.fadd` … in `core/Sverify/Core/FloatArith.lean`). The engine is native for D31 on this platform.

Options: `rounding`.

Rows of the choice tables: `fp.arith` `rounding` (fp64); `fp.div` `rounding` (fp64).

Constructs: `+`, `-`, `*`, `/`.

Settings: `{"engine": ["in-memory", "streaming"], "platform": ["Linux x86_64"]}`.

Provenance:

- 2026-11-07, probe, by sverify_dev.probe_float_arith -seed 929 (commit eb24c710), Python 3.12.3: Mismatches by class: \[{}, {}\].
  - in [`python/tools/sverify_dev/probe_float_arith.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/probe_float_arith.py)
- 2026-12-05, probe, by sverify_dev.probe_float_arith -seed 929 (commit 5daa00ce), Python 3.12.3, polars 2.2.0 from PyPI, homelab (Linux x86_64): 22 432 operations on each of Polars's in-memory and streaming engines; mismatches by class: \[{}, {}\], as at 2.1.0.
  - in [`python/tools/sverify_dev/probe_float_arith.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/probe_float_arith.py)


## polars-ieee-arith-macos-arm64: Double `+ - * /` are binary64, round to nearest even, on macOS arm64 (D31)


Engine: polars py-2.2.0; area: doubles; status: no-finding; evidence: probe.


Verdict: binary64, round to nearest even, no contraction, no flush to zero: native for D31

On macOS arm64, Rust `f64` operators on two columns, in-memory and streaming: every result of `+ - * /` on doubles is the exact result rounded once to binary64, to nearest with ties to even, bit for bit, on 44864 operations (22432, 22432 per path).

The operands: every pair of a table of edge values (zeros, subnormals, the smallest normal, one and its neighbour, `2⁻⁵³`, `2⁵³`, the largest double, the infinities, NaN, and their negatives), pseudo-random operands at every exponent from 0 to 2046 paired with operands at random exponents, both ways round, and ties (`1 + 2⁻⁵³`, `1 + 3 · 2⁻⁵³`, subnormals times `0.5`).

No contraction: `a * b - c`, with `c` the rounded product of 2,000 random pairs whose product is inexact, is `0.0` for every pair; a fused multiply-add would give the residual. No flush to zero: every subnormal result is the subnormal.

Signed zeros and NaN agree with IEEE 754 on two columns; a NaN's sign is not compared (D31 leaves it open; polars-exec-platform records it per platform). Division by zero is left out: it is `on_division_by_zero` (the engine's `fp.div` facts).

No upstream test pins the platform's rounding; the probe is rerun per platform and engine version.

The reference: D31: `add`, `subtract`, `multiply` and `divide` of doubles are the exact result rounded once to binary64, to nearest, ties to even (`FloatCode.fadd` … in `core/Sverify/Core/FloatArith.lean`). The engine is native for D31 on this platform.

Options: `rounding`.

Rows of the choice tables: `fp.arith` `rounding` (fp64); `fp.div` `rounding` (fp64).

Constructs: `+`, `-`, `*`, `/`.

Settings: `{"engine": ["in-memory", "streaming"], "platform": ["macOS arm64"]}`.

Provenance:

- 2026-11-07, probe, by sverify_dev.probe_float_arith -seed 929 (commit eb24c710), Python 3.12.11: Mismatches by class: \[{}, {}\].
  - in [`python/tools/sverify_dev/probe_float_arith.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/probe_float_arith.py)
- 2026-11-30, manual-repro, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: The same output on 2.2.0 as on 2.1.0.
  - the repros of this fact's earlier provenance, rerun on 2.1.0 and on 2.2.0 by one script, in memory and streaming where the fact says so


## polars-int-float-compare: An integer compared with a double: both as doubles


Engine: polars py-2.2.0; area: doubles; status: no-finding; evidence: probe.


Verdict: `Int64 == Float64` compares in `Float64`

Comparing an `Int64` with a `Float64` casts the integer to `Float64` first: `2⁵³ + 1 == 2.0⁵³` is true.

The reference: Substrait's comparisons take two arguments of one type; a plan casts first, and the cast's rounding applies.

Options: `implicit_casts`.

Constructs: `==`, `<`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `int-float-compare` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

The observations' frames hold a few rows, which streaming runs as one-row morsels; the probes' 6000-row columns cover morsels of many rows.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `int-float-compare` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `int-float-compare` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `int-float-compare` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-join-float-keys: Double keys at joins, `group_by`, [unique](../reference/unique.md#sverify.unique) and `over`: one zero and one NaN


Engine: polars py-2.2.0; area: doubles; status: no-finding; evidence: probe.


Verdict: `-0.0` and `0.0` are one key, and every NaN is one key, at every relational boundary probed, in memory and streaming

Each pair of the keys `0.0` (0x0000000000000000), `-0.0` (0x8000000000000000), a quiet NaN (0x7FF8000000000000), a negative quiet NaN (0xFFF8000000000000), a quiet NaN with a payload (0x7FF8000000000001) and a signalling NaN (0x7FF0000000000001) was put at an inner, left, semi and anti `join` on `k`, a `group_by`, a [unique](../reference/unique.md#sverify.unique) and a `pl.len().over('k')`, collected in memory and on the streaming engine. At every boundary, on both engines, the two zeros are one key, and every NaN is one key with every other NaN, whatever its sign, payload or signalling bit. No key is unequal to itself.

In memory, a `group_by` keeps the bits of the first member it sees: grouping `[0.0, -0.0]` gives `0.0`, `[-0.0, NaN]` keeps `-0.0`, and `[-NaN, NaN with a payload]` keeps `-NaN`'s bits. On the streaming engine which member a group keeps varies from run to run: over two runs, `[NaN, NaN with a payload]` kept the quiet NaN once and the payload once (polars-zero-order: the same for zeros). The input reached Polars with its bits.

This settles the left, semi and anti joins, the window partitions on both zeros and NaN, and NaN's sign and payload at joins, grouping and [unique](../reference/unique.md#sverify.unique), which polars-zero-order and polars-nan-equality left open (ruling 289, I1).

The reference: D31: keys compare by canonical codes, one zero and one NaN (`Row.canon`); a group's key is a member of its class or the class's canonical value (`IsReps`).

Options: `zero_sign`, `nan_equality`, `nan_zero_grouping`.

Constructs: `join(how='inner')`, `join(how='left')`, `join(how='semi')`, `join(how='anti')`, `group_by`, [unique](../reference/unique.md#sverify.unique), `over`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-29, probe, by sverify_dev.probe_float_keys (session parity-2539): Polars 2.1.0 (Python) on macOS arm64, frames built from Arrow with exact bits, collected with [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) and `collect(engine='streaming')`.
  - in [`python/tools/sverify_dev/probe_float_keys.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/probe_float_keys.py) python -m sverify_dev.probe_float_keys \[-spark\]
- 2026-11-30, manual-repro, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: `sverify_dev.probe_float_keys`, three runs per version: both zeros are one key, all NaNs one key, and no value is unequal to itself, at every boundary, on both engines and versions. Which NaN payload the in-memory `group_by` keeps varies: the second member of `[-nan, snan]` in 1 of 3 runs on 2.1.0, `0xFFF8…` in 3 of 3 on 2.2.0.
  - the repros of this fact's earlier provenance, rerun on 2.1.0 and on 2.2.0 by one script, in memory and streaming where the fact says so


## polars-literal-sign: A double literal keeps its sign, and when/then returns its branch's bits


Engine: polars py-2.2.0; area: doubles; status: no-finding; evidence: probe.


Verdict: no flip: lit(-0.0), lit(NaN) and a negative NaN come back bit for bit, directly and through when/then, in memory and streaming

A double literal keeps its sign bit: `pl.lit(-0.0)` is `0x8000000000000000`, `pl.lit(nan)` is `0x7ff8000000000000`, and a NaN with the sign bit set (`pl.lit` of the double `0xfff8000000000000`, or `-pl.lit(nan)`) is `0xfff8000000000000`, selected directly or as the value of a `when/then` branch.

`when/then/otherwise` returns the chosen branch's value unchanged: `pl.when(x == 0).then(0.0).otherwise(x)` is +0.0 for x = 0.0 and x = -0.0, and `.then(-0.0)` is -0.0 for both, so the branch alone sets the zero's sign. x = 1.0 comes back as itself. The in-memory and streaming engines agree on every row.

The reference: One zero and one NaN (`zero_sign: ONE_ZERO`, `nan_kind: ONE_NAN`); an engine may return any member of a value's equivalence class (D47 amended, ruling 299). Each result here is the literal's own member.

Options: `zero_sign`, `nan_kind`.

Rows of the choice tables: `nan_kind` (fp64).

Constructs: `when/then/otherwise`, `lit`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-29, probe, by Claude session for \#2540 (ruling 301, item 2), polars 2.1.0 Python on macOS arm64: Raw bits from `struct.pack('>d', v).hex()`. Both engines give the same bits on every row. The same results through sverify's written plans (`run_plan(..., 'polars')`).
  - `df = pl.DataFrame({'x': [0.0, -0.0, 1.0]}); df.lazy().select(pl.when(pl.col('x') == 0).then(pl.lit(0.0)).otherwise(pl.col('x'))).collect(engine=e) # e = 'in-memory', 'streaming'` gives `0000000000000000, 0000000000000000, 3ff0000000000000`
  - `... .then(pl.lit(-0.0)) ...` gives `8000000000000000, 8000000000000000, 3ff0000000000000`
  - `select(pl.lit(-0.0)), select(pl.lit(nan)), select(pl.lit(<double 0xfff8000000000000>)), select(-pl.lit(nan))` gives `8000000000000000, 7ff8000000000000, fff8000000000000, fff8000000000000`
  - `pl.when(pl.col('x') == 1).then(<lit>).otherwise(pl.col('x')) at x = 1.0, for lit(nan), lit(<0xfff8...>), -lit(nan)` gives `7ff8000000000000, fff8000000000000, fff8000000000000`
- 2026-11-30, manual-repro, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: The same output on 2.2.0 as on 2.1.0.
  - the repros of this fact's earlier provenance, rerun on 2.1.0 and on 2.2.0 by one script, in memory and streaming where the fact says so
- 2026-12-06, probe, by Claude session for \#3029 (ruling 367 G2): polars 2.2.0 Python on Linux x86_64 (homelab), and on macOS arm64: The same counts on both platforms. Probed where polars-zero-add bites, the morsels of two rows or more, before `shims.reference_zero` rested on this fact.
  - `pl.when(s == 0.0).then(pl.lit(0.0)).otherwise(s) for s = x, s = pl.lit(0.0) + x, and a grouped sum and mean of groups of only -0.0; frames of 6, 300 and 900 rows (two rows of -0.0 for each 1.0), in memory and streaming, POLARS_MAX_THREADS 1, 2, 4 and 12, a process each` the when/then gives +0.0 on every zero row and group in every run (0 with the sign bit set); `0.0 + x` alone gives -0.0 on every -0.0 row but streaming 6 rows at 12 threads (polars-zero-add) in [`engines/polars/probes/literal_sign_morsels.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/literal_sign_morsels.py)


## polars-log-base: `log10` and `log(base)` divide natural logarithms


Engine: polars py-2.2.0; area: doubles; status: open; evidence: probe.


Verdict: `ln(x) / ln(base)`: last-bit differences from `log10`, `log2`

`log10()` is `log(10.0)`, and `log(base)` is Rust's `f64::log`, `ln(x) / ln(base)`: two roundings, so it can miss the correctly rounded result by an ulp. `log10(0.5)` is -0.30102999566398114 where `log10` gives -0.3010299956639812, and `log2(1e308)` is 1023.1538532253077 where `log2` gives 1023.1538532253076.

On `Float32` the same division runs in single precision, and the default base `math.e` becomes the float nearest e, whose `ln` rounds to 0.99999994. So the natural `log()` of a `Float32` misses by an ulp: `log(0.5)` is -0.69314724 where the correctly rounded value is -0.6931472, and `log10(0.5)` is -0.30102998 where it is -0.30103001. Recorded as PL-4.

The docs are silent on `log10` and `log` dividing two logarithms: a docs gap. The user guide promises no error bound.

No upstream test pins this; it may change between versions.

The reference: `log10` and `log2` are the platform's `log10` and `log2`; only NULL, the sign and the domain are exact in the reference, the last bits are each engine's (#54).

Options: `rounding`.

Rows of the choice tables: `fp.log` `rounding` (fp64); `fp.log` `rounding` (fp32).

Constructs: `log10`, `log`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: upstream ledger [PL-4](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/upstream-bugs.md#PL-4); issues [\#54](https://github.com/AlexanderNenninger/substrait-lean/issues/54).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `Float64.log10()` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Float64.log(2)` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, source-reading, by session brave-borg-41f7cc: Read at tag py-2.1.0 (commit 7f902bd3).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/series/ops/log.rs#L49-L76>
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/src/polars/expr/expr.py#L914-L935>
- 2026-11-04, source-reading, by characterization pipeline round 2 (doubles): `log` keeps a `Float32` input in `Float32` (`log_dtype`) and computes `f32::log`, two single-precision roundings. The base literal is cast to `Float32`.

Read at tag py-2.1.0 (commit 7f902bd3). The streaming engine evaluates expressions through polars-expr on each morsel (crates/polars-stream/src/expression.rs), so these kernels serve both engines. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/series/ops/log.rs#L49-L77> Equal float types: `x.log(base)` in that type; a float input casts the base to its type. - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/src/polars/expr/expr.py#L12229-L12256> `Expr.log(base=math.e)`. - <https://doc.rust-lang.org/1.90.0/std/primitive.f32.html#method.log> `f32::log` may not be correctly rounded; it is `ln(self) / ln(base)`. - 2026-11-04, manual-repro, by characterization pipeline round 2 (doubles): The correctly rounded `Float32` values of `ln(0.5)` and `log10(0.5)` are -0.693147182464599609375 and -0.30103000998497009277. - pl.DataFrame({'x': \[0.5, 2.0, 49.0\]}, schema={'x': pl.Float32}).select(pl.col('x').log(), pl.col('x').log10()): log gave -0.6931472420692444, 0.6931472420692444, 3.8918204307556152, log10 gave -0.3010299801826477, … (Polars 2.1.0, macOS arm64). - 2026-11-04, docs, by characterization pipeline reverse pass - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.log10.html> 'Compute the base 10 logarithm of the input array, element-wise'; no accuracy note. The body is `self.log(10.0)` (expr.py L914-L935). - <https://docs.pola.rs/user-guide/concepts/data-types-and-structures/#floating-point-numbers> Polars 'does not provide guarantees on the error unless mentioned otherwise' (SRC docs/source/user-guide/concepts/data-types-and-structures.md L186-L189). - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/expr/test_exprs.py#L230-L268> `test_log`: \[1, 3, 9, 27, 81\].log(base \[3, 3, 9, 3, 9\]) == \[0, 1, 1, 3, 2\] for Float16/32/64 and mixed types, lazy collect() (both engines in CI), rel_tol 1e-5: pins result types and values, not the last bits. - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/arithmetic/test_arithmetic.py#L1132-L1162> `test_log_exp`: log10 of \[1, 100, 1000\] == \[0, 2, 3\], log vs np.log, rel_tol 1e-5. No upstream test pins the one-ulp misses of ln(x)/ln(base). - 2026-11-04, source-reading, by characterization pipeline reverse pass: From the reverse pass's check of PL-4, which this fact records. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/series/ops/log.rs#L60-L72> A float column with a base of another type casts the base to the column's type (math.e to 2.7182817 for Float32), then x.log(base) in f32. - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `Float64.log(2)` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Float64.log(2)` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Float64.log10()` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Float64.log10()` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-math-domain: Elementary functions: NaN outside the domain, -inf for `log(0)`


Engine: polars py-2.2.0; area: doubles; status: open; evidence: probe.


Verdict: `on_domain_error: NAN`; `on_log_zero: MINUS_INFINITY`

`sqrt`, the logarithms, `arcsin`, `arccos` and `**` give NaN outside their domain (`sqrt(-1)`, `log(-1)`, `arcsin(2.5)`, `(-1) ** 0.5`), `log(0)` is -inf, and `sin`, `cos`, `tan` of ±inf are NaN. Inside the domain they are Rust's `f64` functions (the platform's libm).

The docs are silent on results outside a function's domain: a docs gap.

No upstream test pins `log(0)`, `log(-1)`, `(-1) ** 0.5` or `sin(±inf)`; they may change between versions.

The reference: `on_domain_error: ERROR` and `on_log_zero: ERROR` (#215); `sin(±inf)` is a domain issue.

Options: `on_domain_error`, `on_log_zero`.

Rows of the choice tables: `fp.elem` `on_domain_error` (fp64); `fp.pow` `on_domain_error` (fp64); `fp.log` `on_domain_error` (fp64); `fp.log` `on_log_zero` (fp64); `fp.elem` `on_domain_error` (fp32; evidence probe); `fp.pow` `on_domain_error` (fp32; evidence probe); `fp.log` `on_domain_error` (fp32; evidence probe); `fp.log` `on_log_zero` (fp32).

Constructs: `sqrt`, `log`, `log10`, `sin`, `cos`, `tan`, `arcsin`, `arccos`, `**`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: upstream ledger [ST-16](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/spec-gaps.md#ST-16); issues [\#215](https://github.com/AlexanderNenninger/substrait-lean/issues/215).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `Float64.sqrt()` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Float64.log()` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Float64.log10()` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Float64.log(2)` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Float64.sin()` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Float64.cos()` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Float64.tan()` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Float64.arcsin()` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Float64.arccos()` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Float64 ** Float64` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Float64.exp()` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Float64.arctan()` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, source-reading, by characterization pipeline round 2 (doubles): The elementary functions are generic over the float type and call Rust's `f32` methods for `Float32` (single-precision libm), so `sqrt(-1)`, `asin(2)`, `(-1) ** 0.5` and `log(-1)` are NaN and `sin(±inf)` is NaN in `Float32` as in `Float64`. `log(0)` is `ln(0) / ln(base)`, -inf for any base above 1.

Read at tag py-2.1.0 (commit 7f902bd3). The streaming engine evaluates expressions through polars-expr on each morsel (crates/polars-stream/src/expression.rs), so these kernels serve both engines. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/dispatch/trigonometry.rs#L7-L32> `Float32` stays `Float32`; integers are cast to `Float64`. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/dispatch/trigonometry.rs#L90-L178> Generic over `T: PolarsFloatType` with `num_traits::Float`: `sin`, `cos`, `tan`, `asin`, `acos`, `atan`. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/dispatch/pow.rs#L37-L70> `pow_on_floats`, generic; a literal 0.5 is `sqrt`. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/dispatch/pow.rs#L191-L221> `sqrt` on `Float32` is `f32::sqrt`. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/series/ops/log.rs#L49-L77> `log(base)`: `x.log(base)` in the column's float type. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-plan/src/plans/aexpr/function_expr/schema.rs#L721-L728> `map_to_float_dtype`: `Float32` maps to `Float32`. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-plan/src/plans/aexpr/function_expr/schema.rs#L920-L931> `log_dtype`: a float input keeps its type. - 2026-11-04, manual-repro, by characterization pipeline round 2 (doubles): `on_log_zero` on `Float32`. - pl.DataFrame({'x': \[-0.0\]}, schema={'x': pl.Float32}).select(pl.col('x').log(), pl.col('x').log10(), pl.col('x').log(2)): each -inf, dtype Float32 (Polars 2.1.0, macOS arm64). - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/arithmetic/test_arithmetic.py#L115-L124> `test_sqrt_neg_inf`: sqrt(\[-inf, -9, 0, 9, inf\]) == \[nan, nan, 0.0, 3.0, inf\] (compared as strings), eager, in memory. - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/series/test_series.py#L1872-L1900> `test_trigonometric`: sin, cos, tan, arcsin, arccos, arctan and the hyperbolics of \[0.0, pi, None, nan\] equal numpy's (arcsin(pi), arccos(pi) NaN), eager, in memory. No upstream test of log(0) = -inf, log(-1), (-1) \*\* 0.5 or sin(inf). - 2026-11-04, docs, by characterization pipeline reverse pass - <https://docs.pola.rs/user-guide/concepts/data-types-and-structures/#floating-point-numbers> 'Polars generally follows the IEEE 754 floating point standard' (data-types-and-structures.md L178-L179); the function docstrings say nothing on domain errors. - 2026-11-15, probe, by session \#746 (Polars evidence), sverify_dev.probe_polars observations, Polars 2.1.0, streaming engine with POLARS_MAX_THREADS=1 (the observations that depend on it set it; each equals the in-memory result, probes-streaming.json): Float32: `sqrt(-1)`, `log(-1)`, `arcsin(2)` NaN, `log(0)` -inf, `sin(inf)` NaN, no error. - in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json) construct float32-domain-edges: \[(nan, nan, nan, -1.570796251296997, -0.8414709568023682), (0.0, -inf, -inf, 0.0, 0.0), (1.4142135381698608, 0.6931472420692444, 0.3010299801826477, nan, 0.9092974066734314), (inf, inf, inf, nan, nan), (nan, nan, nan, nan, nan)\] - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `Float64 ** Float64` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Float64 ** Float64` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Float64.arccos()` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Float64.arccos()` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Float64.arcsin()` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Float64.arcsin()` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Float64.arctan()` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Float64.arctan()` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Float64.cos()` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Float64.cos()` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Float64.exp()` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Float64.exp()` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Float64.log()` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Float64.log()` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Float64.log(2)` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Float64.log(2)` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Float64.log10()` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Float64.log10()` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Float64.sin()` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Float64.sin()` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Float64.sqrt()` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Float64.sqrt()` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Float64.tan()` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Float64.tan()` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `float32-domain-edges` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `float32-domain-edges` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-nan-equality: NaN equals NaN: in `==`, grouping, [unique](../reference/unique.md#sverify.unique) and joins


Engine: polars py-2.2.0; area: doubles; status: no-finding; evidence: probe.


Verdict: `nan_equality: NAN_IS_NAN` natively

`NaN == NaN` is true and `NaN != NaN` false; `is_in([nan])` finds NaN; `group_by`, [unique](../reference/unique.md#sverify.unique), `n_unique` put every NaN in one group, and a join matches NaN keys. NULL compares as NULL (`eq_missing` makes NULL equal NULL).

The reference: `NAN_IS_NAN` (#89, an override of IEEE equality) for `=`, grouping, `DISTINCT` and joins.

Options: `nan_equality`, `nan_zero_grouping`.

Rows of the choice tables: `cmp` `nan_equality` (fp64); `cmp` `nan_equality` (fp32; evidence engine_test).

Constructs: `==`, `is_in`, `group_by`, [unique](../reference/unique.md#sverify.unique), `join`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: upstream ledger [ST-4](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/spec-gaps.md#ST-4); issues [\#89](https://github.com/AlexanderNenninger/substrait-lean/issues/89).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `Float64 == Float64` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `nan-compare` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `nan-is-in` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `group-nan-zero` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `unique-nan-zero` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `join-nan-zero-null` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, docs, by characterization pipeline round 1 (doubles): Polars's user guide says it generally follows IEEE 754 for `Float32` and `Float64`, with two exceptions: any NaN equals any other NaN and is greater than every non-NaN value, and operations guarantee nothing about the sign of zero or NaN or a NaN's payload (a sort or group by may make every zero +0 and every NaN a positive NaN). It promises no error bound unless a function says otherwise. The user guide is not versioned; the section reads the same at tag py-2.1.0. The NaN equality is stated for both float types, so it settles the `Float32` row; the probes cover `Float64`.
  - <https://docs.pola.rs/user-guide/concepts/data-types-and-structures/#floating-point-numbers> User guide, Floating point numbers (stable).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/docs/source/user-guide/concepts/data-types-and-structures.md#L176-L190> The same section at tag py-2.1.0.
- 2026-11-04, source-reading, by characterization pipeline round 2 (doubles): Equality, order, sorting and hashing of floats are one generic implementation for `f32` and `f64` (and `pf16`), so `Float32` behaves as the `Float64` probes show.

Read at tag py-2.1.0 (commit 7f902bd3). The streaming engine evaluates expressions through polars-expr on each morsel (crates/polars-stream/src/expression.rs), so these kernels serve both engines. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-utils/src/total_ord.rs#L317-L372> `impl_float_eq_ord!` for pf16, f32, f64: NaN equals NaN and is the largest value. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/comparisons/simd.rs#L171-L286> `impl_float_total_ord_kernel!` for f32 and f64: the column comparison kernels. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-utils/src/total_ord.rs#L24-L48> `canonical_f32` and `canonical_f64`: `x + 0.0`, every NaN one quiet NaN, for hashing (group by, unique, joins). - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-utils/src/total_ord.rs#L384-L402> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/sort/mod.rs#L109-L115> Sorting uses `TotalOrd::tot_cmp`. - 2026-11-04, engine-test, by characterization pipeline round 3 (doubles): Pins NaN equality for `Float32`: `NaN == NaN` and `-NaN == NaN` are true in comparisons, `is_in` and `index_of`.

Polars's CI runs the unit tests by default, where a lazy [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) without [engine](../reference/io.Stored.md#sverify.io.Stored.engine) runs the streaming engine (also once with `POLARS_IDEAL_MORSEL_SIZE=4`), and again with `POLARS_ENGINE_AFFINITY=in-memory` (.github/workflows/test-python.yml#L55-L78, \#L168-L178); eager `Series` and `DataFrame` calls run in memory. Read at tag py-2.1.0 (commit 7f902bd3), not run. - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/test_comparison.py#L313-L474> `test_total_ordering_float_series` (slow): every pair of 0.0, -0.0, ±1.0, ±NaN, ±inf, NULL as `Float32` against `Float32` and `Float64` against `Float32`, column against column and against a broadcast first value or literal; `==`, `!=`, `<`, `<=`, `>`, `>=`, `eq_missing`, `ne_missing` must follow `reference_ordering_propagating`: NaN equals NaN (also -NaN), NaN is above every number including inf, 0.0 equals -0.0, NULL propagates. Eager `DataFrame.select`, in memory - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/test_is_in.py#L376-L381> `test_is_in_float`, `Float32` and `Float64`: NaN `is_in([-0.0, -NaN])` and 0.0 `is_in([-0.0, -NaN])` are both true (eager) - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/test_index_of.py#L61-L90> `test_float`, `Float32` and `Float64`: `index_of(-NaN)` finds NaN and `index_of(-0.0)` finds 0.0, on the series, its ascending and descending sorts and a chunked copy (eager and lazy [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect)) - 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64.

join-nan-zero-null's recorded differ 1 is a tie order: `sort('y')` ties the rows 0.0 and -0.0 (both y = 2), and the engines list them in different orders. The join results are the same set of rows on both engines; it is no engine difference. - probe `Float64 == Float64` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `nan-compare` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `nan-is-in` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `group-nan-zero` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `unique-nan-zero` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `join-nan-zero-null` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: The cited probes give the same on 2.2.0; `join-nan-zero-null`'s streaming rows come in another order (`-0.0` before `0.0`), the same bag. - probe `Float64 == Float64` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Float64 == Float64` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `group-nan-zero` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `group-nan-zero` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `join-nan-zero-null` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `join-nan-zero-null` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `nan-compare` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `nan-compare` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `nan-is-in` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `nan-is-in` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `unique-nan-zero` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `unique-nan-zero` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-nan-order: NaN sorts above +inf, in comparisons and in sorts


Engine: polars py-2.2.0; area: doubles; status: no-finding; evidence: probe.


Verdict: `nan_order: GREATEST` natively, ascending and descending

`NaN > x` is true for every number x, `inf < NaN` is true, and `sort` puts NaN after +inf ascending and first (after the NULLs) descending. `rank`, `median` and [quantile](../reference/sql.Dialect.md#sverify.sql.Dialect.quantile) use the same order, so `median(1, 2, NaN)` is 2.

The reference: `GREATEST`: NaN above +inf in sorts and in `<`.

Options: `nan_order`.

Rows of the choice tables: `cmp` `nan_order` (fp64); `cmp` `nan_order` (fp32; evidence engine_test); `agg.quant` `nan_order` (fp64).

Constructs: `<`, `>`, `sort`, `rank`, `median`, [quantile](../reference/sql.Dialect.md#sverify.sql.Dialect.quantile).

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: upstream ledger [ST-4](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/spec-gaps.md#ST-4).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `Float64 < Float64` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `sort-doubles` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `rank-descending-nan` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `median-nan` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, docs, by characterization pipeline round 1 (doubles): Polars's user guide says it generally follows IEEE 754 for `Float32` and `Float64`, with two exceptions: any NaN equals any other NaN and is greater than every non-NaN value, and operations guarantee nothing about the sign of zero or NaN or a NaN's payload (a sort or group by may make every zero +0 and every NaN a positive NaN). It promises no error bound unless a function says otherwise. The user guide is not versioned; the section reads the same at tag py-2.1.0. NaN above every non-NaN value is stated for both float types, so it settles `cmp`'s `Float32` row; the probes cover `Float64`.
  - <https://docs.pola.rs/user-guide/concepts/data-types-and-structures/#floating-point-numbers> User guide, Floating point numbers (stable).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/docs/source/user-guide/concepts/data-types-and-structures.md#L176-L190> The same section at tag py-2.1.0.
- 2026-11-04, source-reading, by characterization pipeline round 2 (doubles): Equality, order, sorting and hashing of floats are one generic implementation for `f32` and `f64` (and `pf16`), so `Float32` behaves as the `Float64` probes show.

Read at tag py-2.1.0 (commit 7f902bd3). The streaming engine evaluates expressions through polars-expr on each morsel (crates/polars-stream/src/expression.rs), so these kernels serve both engines. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-utils/src/total_ord.rs#L317-L372> `impl_float_eq_ord!` for pf16, f32, f64: NaN equals NaN and is the largest value. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/comparisons/simd.rs#L171-L286> `impl_float_total_ord_kernel!` for f32 and f64: the column comparison kernels. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-utils/src/total_ord.rs#L24-L48> `canonical_f32` and `canonical_f64`: `x + 0.0`, every NaN one quiet NaN, for hashing (group by, unique, joins). - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-utils/src/total_ord.rs#L384-L402> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/sort/mod.rs#L109-L115> Sorting uses `TotalOrd::tot_cmp`. - 2026-11-04, engine-test, by characterization pipeline round 3 (doubles): Pins the NaN order of `Float32` comparisons: NaN is greater than +inf and every number, and equal to NaN. The streaming sort test pins that the streaming engine places NaN, the infinities and the zeros of a `Float32` key as the in-memory sort does; it compares the engines and states no order of its own.

Polars's CI runs the unit tests by default, where a lazy [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) without [engine](../reference/io.Stored.md#sverify.io.Stored.engine) runs the streaming engine (also once with `POLARS_IDEAL_MORSEL_SIZE=4`), and again with `POLARS_ENGINE_AFFINITY=in-memory` (.github/workflows/test-python.yml#L55-L78, \#L168-L178); eager `Series` and `DataFrame` calls run in memory. Read at tag py-2.1.0 (commit 7f902bd3), not run. - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/test_comparison.py#L313-L474> `test_total_ordering_float_series` (slow): every pair of 0.0, -0.0, ±1.0, ±NaN, ±inf, NULL as `Float32` against `Float32` and `Float64` against `Float32`, column against column and against a broadcast first value or literal; `==`, `!=`, `<`, `<=`, `>`, `>=`, `eq_missing`, `ne_missing` must follow `reference_ordering_propagating`: NaN equals NaN (also -NaN), NaN is above every number including inf, 0.0 equals -0.0, NULL propagates. Eager `DataFrame.select`, in memory - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/streaming/test_streaming_sort.py#L280-L395> `test_sort_direct_key_dtypes` with the `f32` key (517 rows with NaN, ±inf, -0.0, NULL), ascending and descending, `maintain_order=True`: the streaming sort must equal the in-memory sort exactly, with the in-memory and the partitioned (`POLARS_SORT_PARTITION_THRESHOLD_BYTES=1`, morsels of 7) sort modes - 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `Float64 < Float64` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `sort-doubles` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `rank-descending-nan` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `median-nan` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `Float64 < Float64` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Float64 < Float64` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `median-nan` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `median-nan` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `rank-descending-nan` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `rank-descending-nan` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `sort-doubles` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `sort-doubles` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-nan-sign: A NaN's sign survives


Engine: polars py-2.2.0; area: doubles; status: open; evidence: probe.


Verdict: `-NaN` keeps its sign bit

Negation flips a NaN's sign bit (`-nan` is `0xfff8000000000000`), [abs](../reference/types.Within.md#sverify.types.Within.abs) clears it and `sqrt` keeps it. The sign of a NaN that arithmetic creates (`inf - inf`) is the platform's: positive on arm64, negative on x86.

No upstream test pins this; it may change between versions.

The reference: One NaN (`nan_kind: ONE_NAN`).

Options: `nan_kind`.

Rows of the choice tables: `nan_kind` (fp64); `nan_kind` (fp32; evidence probe).

Constructs: `unary -`, [abs](../reference/types.Within.md#sverify.types.Within.abs), `sqrt`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: upstream ledger [ST-4](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/spec-gaps.md#ST-4).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `nan-sign-negate` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, docs, by characterization pipeline round 1 (doubles): Polars's user guide says it generally follows IEEE 754 for `Float32` and `Float64`, with two exceptions: any NaN equals any other NaN and is greater than every non-NaN value, and operations guarantee nothing about the sign of zero or NaN or a NaN's payload (a sort or group by may make every zero +0 and every NaN a positive NaN). It promises no error bound unless a function says otherwise. The user guide is not versioned; the section reads the same at tag py-2.1.0. So the sign the probes show surviving is what Polars 2.1.0 happens to do: the docs do not promise it, and a sort or group by may make every NaN positive. The `Float32` row stays open.
  - <https://docs.pola.rs/user-guide/concepts/data-types-and-structures/#floating-point-numbers> User guide, Floating point numbers (stable).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/docs/source/user-guide/concepts/data-types-and-structures.md#L176-L190> The same section at tag py-2.1.0.
- 2026-11-04, source-reading, by characterization pipeline round 2 (doubles): `impl_float_arith_kernel!` is one macro instantiated for `pf16`, `f32` and `f64`, so `Float32` and `Float64` run the same operations. The streaming engine evaluates expressions through polars-expr on each morsel (`StreamExpr` in crates/polars-stream/src/expression.rs), so it shares these kernels with the in-memory engine. `-x` flips the sign bit and [abs](../reference/types.Within.md#sverify.types.Within.abs) clears it for `f32` as for `f64`, and `sqrt` is the hardware square root, which keeps a NaN's sign. A NaN that arithmetic creates takes the platform's default NaN.

Read at tag py-2.1.0 (commit 7f902bd3). The streaming engine evaluates expressions through polars-expr on each morsel (crates/polars-stream/src/expression.rs), so these kernels serve both engines. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/float.rs#L13-L19> [abs](../reference/types.Within.md#sverify.types.Within.abs) is `x.abs()`, negation `-x`. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/float.rs#L124-L126> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/dispatch/pow.rs#L214-L221> - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/datatypes/test_float.py#L131-L146> Closest test, `test_hash`: hash(-nan) == hash(nan) (eager). No upstream test reads the sign bit of a NaN from negation, abs, sqrt or inf - inf. - 2026-11-15, probe, by session \#746 (Polars evidence), sverify_dev.probe_polars observations, Polars 2.1.0, streaming engine with POLARS_MAX_THREADS=1 (the observations that depend on it set it; each equals the in-memory result, probes-streaming.json): Float32 NaN: negation flips the sign bit (0xffc00000), [abs](../reference/types.Within.md#sverify.types.Within.abs) clears it (0x7fc00000). - in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json) construct float32-nan-sign: \['0xffc00000', '0x7fc00000'\] - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `float32-nan-sign` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `float32-nan-sign` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `nan-sign-negate` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `nan-sign-negate` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-nested-float-compare: `==` of lists and structs: one zero and one NaN in their elements; `<` refused


Engine: polars py-2.2.0; area: doubles; status: no-finding; evidence: probe.


Verdict: the zeros, and NaNs of either sign or payload, are equal element by element; Polars has no `<` of lists or structs

Each pair of elements, `0.0` against `-0.0` (both ways), NaN against `-NaN`, NaN against a NaN with a payload, and the controls `0.0` and NaN against themselves, was put in a one-element list, a two-element list `[1.0, x]`, a list of lists `[[x]]`, a struct `{f: x}` and a struct holding a list `{f: [x]}`, and `a == b`, `a < b` and `b < a` were evaluated in memory and on the streaming engine. `a == b` is true in every shape: element-wise, `==` holds the zeros equal and every NaN equal, as on doubles (polars-zero-order, polars-nan-equality). The containers were built from Arrow with exact bits.

Polars has no `<` of lists or structs: `InvalidOperationError: cannot perform '<' comparison` for every shape. sverify's translation refuses [list_lt](../reference/sql.Dialect.md#sverify.sql.Dialect.list_lt) on Polars (`unsupported function list_lt/2`) and its SQL front end refuses ordering comparisons of structs, so no `<` of a list or struct reaches Polars.

This is the fact ruling 305 asked for before narrowing `zero_sign`'s scope at `=` and `<` of lists and structs.

The reference: `BinFn.apply .eq` of lists and structs compares their elements' canonical codes, and `.lt` orders them element by element by `Value.le`, one zero and one NaN (D31): the pairs are equal, and neither is less.

Options: `zero_sign`, `nan_equality`, `nan_order`.

Constructs: `==`, `<`, `list`, `struct`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-29, probe, by sverify_dev.probe_float_keys -compare (session parity-2539): Polars 2.1.0 (Python) on macOS arm64, [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) and `collect(engine='streaming')`; sverify's translation probed through [run_plan](../reference/engines.run.md#sverify.engines.run).
  - in [`python/tools/sverify_dev/probe_float_keys.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/probe_float_keys.py) python -m sverify_dev.probe_float_keys -compare \[-spark\]
- 2026-11-30, manual-repro, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: The same output on 2.2.0 as on 2.1.0.
  - the repros of this fact's earlier provenance, rerun on 2.1.0 and on 2.2.0 by one script, in memory and streaming where the fact says so


## polars-pow-one-inf: `(±1) ** ±inf` and `1 ** NaN` are 1, C's `pow`


Engine: polars py-2.2.0; area: doubles; status: no-finding; evidence: probe.


Verdict: as the reference (`pow_one_inf` = `ONE`)

On doubles, `pl.col("a").pow(pl.col("b"))` gives 1.0 for `a = 1.0, b = ±inf`, `a = -1.0, b = ±inf` and `a = 1.0, b = NaN`, and for `a = NaN, b = 0.0`: Rust's `f64::powf`, C's `pow`.

The reference: `pow_one_inf` = `ONE` (D40), C's `pow`. Spark's `StrictMath.pow` gives NaN there (spark-math-domain).

Options: `pow_one_inf`.

Rows of the choice tables: `fp.pow` `pow_one_inf` (fp64).

Constructs: `**`, `pow`.

Settings: `{"engine": ["streaming"]}`.

Provenance:

- 2026-11-09, probe, by session lowerings-271-7950fd, polars Python 2.1.0, streaming engine
  - `pl.DataFrame({'a': [1.0, 1.0, -1.0, -1.0, 1.0, nan], 'b': [inf, -inf, inf, -inf, nan, 0.0]}).lazy().select(pl.col('a').pow(pl.col('b'))).collect(engine='streaming')` gives `[1.0, 1.0, 1.0, 1.0, 1.0, 1.0]`
- 2026-11-30, manual-repro, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: The same output on 2.2.0 as on 2.1.0.
  - the repros of this fact's earlier provenance, rerun on 2.1.0 and on 2.2.0 by one script, in memory and streaming where the fact says so


## polars-round: `round()`: half to even by default


Engine: polars py-2.2.0; area: doubles; status: open; evidence: probe.


Verdict: `rounding: TIE_TO_EVEN`; `TIE_AWAY_FROM_ZERO` with `mode='half_away_from_zero'`

`round()` rounds half to even (`round_ties_even`): `0.5` is 0, `2.5` is 2, `-2.5` is -2. `round(mode='half_away_from_zero')` is Rust's `f64::round`, and `mode='to_zero'` truncates. `floor` and `ceil` agree with the reference on every edge case. A negative value that rounds to zero gives `-0.0` (`round(-0.4)`, `ceil(-0.4)`), as IEEE 754 does, in-memory and streaming. `round(d)` to `d` digits (2,500 rows, streaming, \#2572): with `mode='half_away_from_zero'` Polars matches the reference's `round(x, d)` (`FloatCode.roundTo`): 1.005 and 2.675 to 2 digits are 1.0 and 2.68, 1234.5678 to 1 digit is 1234.6, and -2.675 to 3 digits is -2.675. By default it rounds the product `x · 10^d` half to even, as `round()` does. Written as `(x * 10^d).round(0, mode='half_away_from_zero') / 10^d` it takes the reciprocal kernel for the literal divisor (polars-scalar-divisor): 1234.6000000000001, 1.0050000000000001 and 2.6750000000000003, so no template from those calls is the reference's. Polars rounds to no negative digits (polars-round-digits). The call the lowering renders, `round(d, mode='half_away_from_zero')`, matches the reference's `round(x, d)` on every value probed at d = 0, 1, 2, 3, 10 and 22: ±0.5, ±1.5, ±2.5, -0.0 (its sign kept), ±0.49999999999999994, values around 2^52, 1e300, -1e-300, 5e-324, NaN and ±∞ (`engines/polars/probes/round_mode_ties.py`), but for the zero of a negative value that rounds to zero: Polars gives IEEE's `-0.0` (`round(-0.004, 2)`, `round(-0.49999999999999994, 0)`), where the reference gives `0.0` (ruling 292), so the lowering writes the zero template over it. Polars rounds to no negative digits.

The reference: `round` with `rounding: TIE_AWAY_FROM_ZERO` (#335) needs `mode='half_away_from_zero'`, which matches on every row. `rounding: TIE_TO_EVEN` at zero digits (D55, `froundEven`) is `round()`, Polars's default: the same values, and the same `-0.0` for a negative value that rounds to zero, which the lowering's `round_zero_sign` template states (`Polars.froundEven_agree`).

Options: `rounding`.

Rows of the choice tables: `fp.round` `rounding` (fp64); `fp.round` `rounding` (fp32; evidence engine_test).

Constructs: `round`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: issues [\#335](https://github.com/AlexanderNenninger/substrait-lean/issues/335).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `Float64.round()` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Float64.round(mode='half_away_from_zero')` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `round-default-mode` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Float64.floor()` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Float64.ceil()` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, source-reading, by session brave-borg-41f7cc: Read at tag py-2.1.0 (commit 7f902bd3).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/series/ops/round.rs#L141-L151>
- 2026-11-04, docs, by characterization pipeline round 1 (doubles): `Expr.round` rounds "floating point data" with [mode](../reference/sql.Dialect.md#sverify.sql.Dialect.mode) `half_to_even` (the default), `half_away_from_zero` or `to_zero`, described by value (`2.5` rounds to 2 under the default). The docstring names no float type, so it holds for `Float32` too. Settles the `Float32` row at docs level; the probes cover `Float64`.
  - <https://docs.pola.rs/api/python/version/2/reference/expressions/api/polars.Expr.round.html> Expr.round (API reference, version 2).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/src/polars/expr/expr.py#L2001-L2030>
- 2026-11-04, source-reading, by characterization pipeline round 2 (doubles): `round()` on `Float32` calls `f32::round_ties_even`, half to even as for `Float64`. With decimals it scales in `f64` and casts back.

Read at tag py-2.1.0 (commit 7f902bd3). The streaming engine evaluates expressions through polars-expr on each morsel (crates/polars-stream/src/expression.rs), so these kernels serve both engines. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/series/ops/round.rs#L141-L153> The default mode is `f32::round_ties_even` or `f64::round_ties_even`. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/series/ops/round.rs#L75-L78> `Float32` with 0 decimals applies the `f32` operation. - 2026-11-04, engine-test, by characterization pipeline round 3 (doubles): The ties at zero digits are exact in `Float32`, so the test pins round half to even (and half away from zero by option) for `fp32` as for `fp64`.

Polars's CI runs the unit tests by default, where a lazy [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) without [engine](../reference/io.Stored.md#sverify.io.Stored.engine) runs the streaming engine (also once with `POLARS_IDEAL_MORSEL_SIZE=4`), and again with `POLARS_ENGINE_AFFINITY=in-memory` (.github/workflows/test-python.yml#L55-L78, \#L168-L178); eager `Series` and `DataFrame` calls run in memory. Read at tag py-2.1.0 (commit 7f902bd3), not run. - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/lazyframe/test_lazyframe.py#L611-L640> `test_round_mode`, for `Float16`, `Float32` and `Float64` (lazy [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect)): `half_to_even` gives 0.5 → 0.0, 1.5 → 2.0, 2.5 → 2.0, -0.5 → -0.0, -1.5 → -2.0, 2.25 → 2.2 and 2.75 → 2.8 at one digit; `half_away_from_zero` gives 1.0, 2.0, 3.0, -1.0, -2.0, 2.3, 2.8 - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/src/polars/expr/expr.py#L2001> `round(decimals=0, mode='half_to_even')`: half to even is the default - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/datatypes/test_decimal.py#L1497-L1525> `test_decimal_rounding_widens_precision`: Decimal(2, 1) \[9.5, -9.5, 0.5\].round(0) == \[10.0, -10.0, 0.0\] (half to even), mode='half_away_from_zero' == \[10.0, -10.0, 1.0\], eager, in memory. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/series/ops/round.rs#L384-L390> \#\[test\] `test_round_series`: \[1.003, 2.23222, 3.4352\].round(2, default) gives 1.0 first (assert_eq!, exact). - 2026-11-09, probe, by canon PR session (claude/canon-congruence), Python 3.12 in python/.venv: Polars py-2.1.0. The sign of a zero result, for the round-to-zero sign option. - `pl.DataFrame({'x': [-0.4, -0.04, -0.6]}).lazy().select(pl.col('x').round(0), pl.col('x').round(1), pl.col('x').ceil(), pl.col('x').floor()).collect(engine=...), engine 'in-memory' and 'streaming'` gives `both engines: round(0) [-0.0, -0.0, -1.0], round(1) [-0.4, -0.0, -0.6], ceil [-0.0, -0.0, -0.0], floor [-1.0, -1.0, -1.0] (signs by math.copysign)` - 2026-11-22, probe, by \#322 session (claude/duckdb-rounding-casts), Python 3.12, polars 2.1.0: The edge cases the cast needs (D55, \#322): ties go to the even integer, NaN and ±inf stay, values from 2^52 up are unchanged, and a negative value that rounds to zero keeps IEEE's `-0.0`. `probes.json` now matches `rounding: TIE_TO_EVEN` for `Float64.round()`.

Polars py-2.1.0, in memory. - `pl.DataFrame({'x': [-0.4, -0.5, 0.5, 1.5, 2.5, -2.5, nan, inf, 4500000000000000.5, 2.0**53, -0.0]}).select(pl.col('x').round(0, mode='half_to_even'), pl.col('x').round(0))` gives `both columns: [-0.0, -0.0, 0.0, 2.0, 2.0, -2.0, nan, inf, 4500000000000000.0, 9007199254740992.0, -0.0]; the sign of the zero results by math.copysign: -1 for -0.4 and -0.5` - probe `Float64.round()` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json) - 2026-11-24, manual-repro, by \#2572 session (polars 2.1.0, collect(engine='streaming'), 2,500 rows) - `x.round(2, mode='half_away_from_zero') for x in 1.005, 2.675, 0.125, 1234.5678, -2.675` gives `1.0, 2.68, 0.13, 1234.57, -2.68` - `x.round(1, mode='half_away_from_zero') for 1234.5678` gives `1234.6` - `(x * 10.0).round(0, mode='half_away_from_zero') / 10.0 for 1234.5678` gives `1234.6000000000001` - `(x * 1000.0).round(0, mode='half_away_from_zero') / 1000.0 for 1.005, 2.675, -2.675` gives `1.0050000000000001, 2.6750000000000003, -2.6750000000000003` - 2026-11-24, probe, by \#2572 session (polars 2.1.0, collect(engine='streaming'), 2,400 rows): Each value at each d compared with a model of FloatCode.roundTo (an exact half-away rounding of x · 10^d, divided by 10^d; x itself where that is not finite), sign of zero included: 0 mismatches. The mode is RoundMode::HalfAwayFromZero, Rust's f64::round, at the pinned tag. - in [`engines/polars/probes/round_mode_ties.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/round_mode_ties.py) - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/series/ops/round.rs#L141-L151> - 2026-11-29, probe, by ruling 292 session (polars 2.1.0, in-memory and streaming): `round(d, mode='half_away_from_zero')` at (-0.0, 2): -0.0; (-0.004, 2): -0.0; (0.0, 2): +0.0; (-0.4, 0): -0.0; (-5e-324, 22): -0.0; (-0.49999999999999994, 0): -0.0; (2.675, 2): 2.68; (-4.0, -1) raises OverflowError. The same in-memory and streaming. sverify's rendering (`lowering.round_to`, the zero template) gives +0.0 at every one of these negative inputs but -0.0, which stays -0.0, and refuses d = -1. - in [`engines/polars/probes/round_digits_zero_sign.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/round_digits_zero_sign.py) - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `Float64.ceil()` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Float64.ceil()` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Float64.floor()` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Float64.floor()` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Float64.round()` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Float64.round()` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Float64.round(mode='half_away_from_zero')` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Float64.round(mode='half_away_from_zero')` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `round-default-mode` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `round-default-mode` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - in [`engines/polars/probes/round_digits_zero_sign.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/round_digits_zero_sign.py) run on 2.1.0 and 2.2.0: the same output but the version line - in [`engines/polars/probes/round_mode_ties.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/round_mode_ties.py) run on 2.1.0 and 2.2.0: the same output but the version line


## polars-round-digits: `round(d)`: `op(x · 10ᵈ) / 10ᵈ`, no negative `d`


Engine: polars py-2.2.0; area: doubles; status: open; evidence: probe.


Verdict: matches the reference for 0 ≤ d ≤ 22, where 10^d is exact, and d ≥ 326; between, it agrees where `powi(10, d)` is `pow(10, d)`, which depends on the platform (to 32 on macOS arm64, not at 23 on Linux x86-64); `d < 0` refused

`round(d)` multiplies by `10ᵈ`, rounds (half to even unless [mode](../reference/sql.Dialect.md#sverify.sql.Dialect.mode) says otherwise) and divides back; from `d = 300` it splits the multiplier into powers of 2 and 5, from `d = 326` it returns the input, and a non-finite intermediate returns the input. The two roundings make ties of the decimal text round either way: `round(2.675, 2)` is 2.68 though the double is below 2.675, and `round(0.285, 2)` is 0.28.

A negative `d` is refused by the Python API (`OverflowError`, [decimals](../reference/sql.Dialect.md#sverify.sql.Dialect.decimals) is a `u32`).

The `round` docs say the `half_` modes round to the nearest rounded value, which `round(2.675, 2) = 2.68` contradicts: PL-9. The docs are silent on a negative [decimals](../reference/sql.Dialect.md#sverify.sql.Dialect.decimals) and on `d ≥ 326` returning the input: a docs gap.

No upstream test pins this; it may change between versions.

A negative value that rounds to zero keeps its sign: `round(-0.04, 1)` is `-0.0`.

Past `d = 22`: Polars multiplies by `10.0.powi(d)`, a square-and-multiply product, where the reference takes C's `pow(10, d)`. On macOS arm64 the two agree for `d ≤ 32` and at a few larger `d` (35, 36, 38, 40-44, 46-48, 50-56, 60-63, 69, 93); on Linux x86-64 they differ already at `d = 23` (`round(-0.4, 23)`), and there Polars's `round` is the reference's on every input probed. Elsewhere below 300 they differ in the last bit, and so does the rounding of some inputs (`round(2.675, 33)` is 2.675, the reference's 2.6749999999999994). From 300 to 325 the split multiplier differs on small values, and from 326 both return the input.

The reference: `round` to `d` digits (#335), `TIE_AWAY_FROM_ZERO`, with negative digits. On the probe's edge cases at `d` = 1, 2, 16, 308, 309, 400 Polars and the reference agree; on the wider inputs of `round_digits_range.py` they agree for `0 ≤ d ≤ 32` and `d ≥ 326`, and differ at 308 and 309, among others.

Options: `rounding`.

Rows of the choice tables: `fp.round` `rounding` (fp64).

Constructs: `round`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: upstream ledger [PL-9](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/upstream-bugs.md#PL-9); issues [\#335](https://github.com/AlexanderNenninger/substrait-lean/issues/335).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `Float64.round(1)` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Float64.round(2)` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Float64.round(16)` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Float64.round(308)` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Float64.round(309)` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Float64.round(400)` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `round-digits-ties` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `round-digits-negative` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, source-reading, by session brave-borg-41f7cc: Read at tag py-2.1.0 (commit 7f902bd3).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/series/ops/round.rs#L100-L136>
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `Float64.round(1)` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `Float64.round(2)` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `Float64.round(16)` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `Float64.round(308)` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `Float64.round(309)` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `Float64.round(400)` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `round-digits-ties` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `round-digits-negative` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, docs, by characterization pipeline reverse pass - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.round.html> 'half\_' strategies 'round all values to the nearest rounded value, only using the strategy to break ties when a value falls exactly between two rounded values' (SRC py-polars/src/polars/expr/expr.py L2001-L2025). Contradicted: round(2.675, 2) is 2.68 though the double 2.67499999999999982… is nearer 2.67. Drafted as a docs entry (PL-D2). - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/lazyframe/test_lazyframe.py#L558-L584> `test_round`: lazy collect(), Float32/Float64, (1835.665, 2) expected 1835.67, (1.005, 2) 1.0, (1e-20, 20) 1e-20, rel_tol 1e-5. Py-2.1.0 returns 1835.66 for the default mode and the test passes on tolerance: it does not pin the x \* 10^d rounding. No test for d \>= 300. - 2026-11-04, probe, by characterization pipeline reverse pass - pl.LazyFrame({'x': \[2.675, 1835.665, 0.285, 1.005\]}).select(e=pl.col('x').round(2), a=pl.col('x').round(2, mode='half_away_from_zero')).collect(engine=…) with POLARS_IDEAL_MORSEL_SIZE=64: in-memory and streaming both e \[2.68, 1835.66, 0.28, 1.0\], a \[2.68, 1835.67, 0.28, 1.0\]; Python round gives \[2.67, 1835.66, 0.28, 1.0\] (Polars 2.1.0, macOS arm64). - 2026-11-09, probe, by canon PR session (claude/canon-congruence), Python 3.12 in python/.venv: Polars py-2.1.0. The sign of a zero result, for the round-to-zero sign option. - `pl.DataFrame({'x': [-0.4, -0.04, -0.6]}).lazy().select(pl.col('x').round(0), pl.col('x').round(1), pl.col('x').ceil(), pl.col('x').floor()).collect(engine=...), engine 'in-memory' and 'streaming'` gives `both engines: round(0) [-0.0, -0.0, -1.0], round(1) [-0.4, -0.0, -0.6], ceil [-0.0, -0.0, -0.0], floor [-1.0, -1.0, -1.0] (signs by math.copysign)` - 2026-11-29, probe, by engines/polars/probes/round_digits_range.py, session templates-opus (#2586): Polars 2.1.0 (Python), macOS arm64. The reference is computed in the script as Lean computes FloatCode.roundTo (C's pow and round on IEEE doubles), checked first against roundTo's 15 \#guards. - in [`engines/polars/probes/round_digits_range.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/round_digits_range.py) d from 0 to 399 on 3,287 doubles, in-memory and streaming equal on every d. Equal to the reference bit for bit, a zero's sign apart, at d = 0-32, 35-36, 38, 40-44, 46-48, 50-56, 60-63, 69, 93 and 326-399; different at d = 33-34, 37, 39, 45, 49, 57-59, 64-68, 70-92 and 94-325 (d = 33: 478 inputs, round(2.675, 33) is 2.675 where the reference gives 2.6749999999999994; d = 309: 362 inputs, round(5e-324, 309) is 0.0 where the reference keeps 5e-324). Below 300 the digits that differ are exactly those where a square-and-multiply 10^d (`f64::powi`) is not C's pow(10, d). A negative d raises OverflowError. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/series/ops/round.rs#L100-L136> Below d = 300 the multiplier is `10.0_f64.powi(d)`; from 300 to 325 it is `scalbn(1, d)` and `5.0_f64.powi(d)`; from 326 the input is returned. - 2026-11-30, engine-test, by CI outside-repo job on PR \#2891 (Linux x86-64), session templates-opus (#2586): Polars 2.1.0 (Python), Linux x86-64, GitHub Actions. - <https://github.com/AlexanderNenninger/substrait-lean/pull/2891> test_round_digits_is_round_to\[23\]: Polars's round(-0.4, 23) is -0.4 on Linux x86-64, where the reference (C's pow(10, 23) and round) gives -0.4000000000000001; the same test passes on macOS arm64. Past d = 22, where 10^d stops being an exact double, powi and pow agree or not by platform. - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `Float64.round(1)` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Float64.round(1)` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Float64.round(16)` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Float64.round(16)` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Float64.round(2)` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Float64.round(2)` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Float64.round(308)` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Float64.round(308)` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Float64.round(309)` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Float64.round(309)` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `Float64.round(400)` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Float64.round(400)` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `round-digits-negative` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `round-digits-negative` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `round-digits-ties` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `round-digits-ties` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - in [`engines/polars/probes/round_digits_range.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/round_digits_range.py) run on 2.1.0 and 2.2.0: the same output but the version line


## polars-scalar-divisor: Double `/`, `//`, `%` by a scalar: a multiplication by the reciprocal


Engine: polars py-2.2.0; area: doubles; status: decided; evidence: probe.


Verdict: `divide` of doubles by a scalar rounds twice (2u, [approx](../reference/approx.md#sverify.approx)) and overflows below the smallest normal divisor; `//` and `%` give wrong results

With a length-1 divisor (a literal) against a column of two or more rows, Polars's in-memory engine computes `x / c` as `x * (1 / c)`: `49.0 / 49.0` is `0.9999999999999999`, and `0.0 / 1e-310` is NaN (`1 / 1e-310` is `inf`, and `0 * inf` NaN). `//` and `%` divide the same way. A column divisor of the same length divides as IEEE does. Here the streaming engine gave the IEEE quotient on four rows, because a frame shorter than the thread count streams as one-row morsels; on longer frames, or on one thread, streaming takes the reciprocal too (polars-double-scalar-divisor, PL-3).

The same finding as polars-double-scalar-divisor (PL-3), which carries the source reading, the streaming probes (the reciprocal path also runs on streaming once a morsel holds two or more rows: `s-scalar-divisor`, 9,000 rows) and the ulp bound (polars-ulp-arith). This fact keeps its id for the engine tables (`SubstraitLean/EngineTables.lean`) that cite it.

Which divisors take the reciprocal kernel (`49.0 % d`, `x` = 49.0 in every row, `d` = 49 in every row; 49.0 is the reciprocal kernel, 0.0 the pure formula). A divisor takes it whenever it reaches the kernel as a scalar, whatever the expression: `lit(7.0) * lit(7.0)`, `lit(49).cast(Float64)`, `when(lit(True)).then(49.0).otherwise(1.0)`, `y.max()`, `when(col(b)).then(49.0).otherwise(49.0)` (which reads a column), `lit(7.0).pow(2)`, `lit(49.0).abs()`, `y.first()`, `coalesce(49.0, y)` and `lit(49.0).fill_null(y)`, in memory and on streaming with one thread. A column divisor takes the pure formula, and so does an expression of one: `y`, `y * 0.0 + 49.0`, `coalesce(y, 49.0)`, `y.fill_null(49.0)`, `when(b).then(y).otherwise(49.0)`; so does a literal dividend (`lit(49.0) % y`). A column that a projection computes from a literal stays a scalar through `with_columns`: `with_columns(w=lit(49.0))` then `x % w` is 49.0 in memory and on streaming. A group aggregate as a window, `y.max().over(g)`, is pure in memory and the reciprocal kernel on streaming. On streaming Polars picks the kernel per morsel, and a one-row morsel takes the pure kernel (PL-3), so probes run with `POLARS_MAX_THREADS=1` set before `polars` is imported.

The reference: `divide` of doubles rounds the exact quotient once (`TIE_TO_EVEN`), and `0.0 / c` is `0.0` for a finite nonzero `c`. Decided on \#444: Polars's `/` is [approx](../reference/approx.md#sverify.approx) with 2u per division, under the precondition that a divisor is 0 or not subnormal; `//` and `%` floor the quotient (`49.0 % 49.0` is `49.0`), so a `%` of doubles divides by `/`'s own kernel and takes the same error by a scalar as `/` (polars-double-modulus).

Options: `rounding`, `nan_creation`.

Constructs: `/`, `//`, `%`.

Provenance:

- 2026-11-04, probe, by Claude session frosty-bassi-b2cf7d (#444 step 3a, PR \#590): Polars 2.1.0 (Python) on macOS arm64.
  - `pl.DataFrame({'x': [49.0, 0.0, 7.0, -0.0]}).select(pl.col('x') / pl.lit(49.0))` gives `[0.9999999999999999, 0.0, 0.14285714285714285, -0.0]`
  - `pl.DataFrame({'x': [49.0, 0.0, 7.0, -0.0]}).select(pl.col('x') / pl.lit(1e-310))` gives `[inf, nan, inf, nan]`
  - `pl.DataFrame({'x': [49.0, 0.0, 7.0, -0.0]}).lazy().select(pl.col('x') / pl.lit(49.0)).collect(engine='streaming')` gives `[1.0, 0.0, 0.14285714285714285, -0.0]`
  - `pl.DataFrame({'x': [1e-300, 49.0, 0.0]}).select(pl.col('x') / pl.lit(1e-310))` gives `[inf, inf, nan]`
  - `pl.DataFrame({'x': [1e-300, 49.0, 0.0]}).select(pl.col('x') % pl.lit(49.0))` gives `[1e-300, 49.0, 0.0]`
- 2026-11-04, probe, by characterization pipeline (merging duplicates after \#636): The same finding as polars-double-scalar-divisor (PL-3), which carries the source reading, the streaming probes (the reciprocal path also runs on streaming once a morsel holds two or more rows: `s-scalar-divisor`, 9,000 rows) and the ulp bound (polars-ulp-arith). This fact keeps its id for the engine tables (`SubstraitLean/EngineTables.lean`) that cite it.
  - probe `s-scalar-divisor` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json)
- 2026-11-04, source-reading, by characterization pipeline reverse pass: Corrected the description: the four-row streaming result is a thread-count effect; with POLARS_MAX_THREADS=1 the same frame gives 0.9999999999999999 (polars-double-scalar-divisor's reverse-pass repro).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/nodes/in_memory_source.rs#L118-L122> morsel length = len.div_ceil(k \* num_pipelines): a frame shorter than the thread count streams as one-row morsels
- 2026-11-15, probe, by Claude session (#1270 PR 4, Fable's rows); POLARS_MAX_THREADS=1, Polars py-2.1.0 on macOS arm64: The in-memory-only rows of the first measurement were confirmed on streaming with one thread. Probe scripts: probe_divisor.py and probe_divisor2.py of the \#1427 session.
  - `pl.DataFrame({'x': [49.0]*6, 'y': [49.0]*6}).lazy().select(pl.col('x') % lit(7.0) * lit(7.0)).collect(engine=eng)` gives `[49.0, 49.0, 49.0, 49.0, 49.0, 49.0] for eng in ('in-memory', 'streaming')`
  - `pl.DataFrame({'x': [49.0]*6, 'y': [49.0]*6}).lazy().select(pl.col('x') % lit(49).cast(Float64)).collect(engine=eng)` gives `[49.0, 49.0, 49.0, 49.0, 49.0, 49.0] for eng in ('in-memory', 'streaming')`
  - `pl.DataFrame({'x': [49.0]*6, 'y': [49.0]*6}).lazy().select(pl.col('x') % when(lit(True)).then(49.0).otherwise(1.0)).collect(engine=eng)` gives `[49.0, 49.0, 49.0, 49.0, 49.0, 49.0] for eng in ('in-memory', 'streaming')`
  - `pl.DataFrame({'x': [49.0]*6, 'y': [49.0]*6}).lazy().select(pl.col('x') % y.max()).collect(engine=eng)` gives `[49.0, 49.0, 49.0, 49.0, 49.0, 49.0] for eng in ('in-memory', 'streaming')`
  - `pl.DataFrame({'x': [49.0]*6, 'y': [49.0]*6}).lazy().select(pl.col('x') % when(col b).then(49.0).otherwise(49.0)).collect(engine=eng)` gives `[49.0, 49.0, 49.0, 49.0, 49.0, 49.0] for eng in ('in-memory', 'streaming')`
  - `pl.DataFrame({'x': [49.0]*6, 'y': [49.0]*6}).lazy().select(pl.col('x') % lit(7.0).pow(2)).collect(engine=eng)` gives `[49.0, 49.0, 49.0, 49.0, 49.0, 49.0] for eng in ('in-memory', 'streaming')`
  - `pl.DataFrame({'x': [49.0]*6, 'y': [49.0]*6}).lazy().select(pl.col('x') % lit(49.0).abs()).collect(engine=eng)` gives `[49.0, 49.0, 49.0, 49.0, 49.0, 49.0] for eng in ('in-memory', 'streaming')`
  - `pl.DataFrame({'x': [49.0]*6, 'y': [49.0]*6}).lazy().select(pl.col('x') % y.first()).collect(engine=eng)` gives `[49.0, 49.0, 49.0, 49.0, 49.0, 49.0] for eng in ('in-memory', 'streaming')`
  - `pl.DataFrame({'x': [49.0]*6, 'y': [49.0]*6}).lazy().select(pl.col('x') % coalesce(49.0, y)).collect(engine=eng)` gives `[49.0, 49.0, 49.0, 49.0, 49.0, 49.0] for eng in ('in-memory', 'streaming')`
  - `pl.DataFrame({'x': [49.0]*6, 'y': [49.0]*6}).lazy().select(pl.col('x') % lit(49.0).fill_null(y)).collect(engine=eng)` gives `[49.0, 49.0, 49.0, 49.0, 49.0, 49.0] for eng in ('in-memory', 'streaming')`
  - `pl.DataFrame({'x': [49.0]*6, 'y': [49.0]*6, 'b': [True]*6}).lazy().select(pl.col('x') % y).collect(engine=eng)` gives `[0.0, 0.0, 0.0, 0.0, 0.0, 0.0] for eng in ('in-memory', 'streaming')`
  - `pl.DataFrame({'x': [49.0]*6, 'y': [49.0]*6, 'b': [True]*6}).lazy().select(pl.col('x') % y * 0.0 + 49.0).collect(engine=eng)` gives `[0.0, 0.0, 0.0, 0.0, 0.0, 0.0] for eng in ('in-memory', 'streaming')`
  - `pl.DataFrame({'x': [49.0]*6, 'y': [49.0]*6, 'b': [True]*6}).lazy().select(pl.col('x') % coalesce(y, 49.0)).collect(engine=eng)` gives `[0.0, 0.0, 0.0, 0.0, 0.0, 0.0] for eng in ('in-memory', 'streaming')`
  - `pl.DataFrame({'x': [49.0]*6, 'y': [49.0]*6, 'b': [True]*6}).lazy().select(pl.col('x') % y.fill_null(49.0)).collect(engine=eng)` gives `[0.0, 0.0, 0.0, 0.0, 0.0, 0.0] for eng in ('in-memory', 'streaming')`
  - `pl.DataFrame({'x': [49.0]*6, 'y': [49.0]*6, 'b': [True]*6}).lazy().select(pl.col('x') % when(b).then(y).otherwise(49.0)).collect(engine=eng)` gives `[0.0, 0.0, 0.0, 0.0, 0.0, 0.0] for eng in ('in-memory', 'streaming')`
  - `pl.DataFrame({'x': [49.0]*6, 'y': [49.0]*6}).lazy().with_columns(w=pl.lit(49.0)).select(pl.col('x') % pl.col('w')).collect(engine=eng)` gives `[49.0, 49.0, 49.0, 49.0, 49.0, 49.0] for eng in ('in-memory', 'streaming')`
  - `pl.DataFrame({'x': [49.0]*6, 'y': [49.0]*6, 'g': [0]*6}).lazy().select(pl.col('x') % pl.col('y').max().over('g')).collect(engine=eng)` gives `in-memory: [0.0, ...]; streaming: [49.0, ...]`
  - `pl.DataFrame({'x': [49.0]*6, 'y': [49.0]*6}).lazy().select(pl.lit(49.0) % pl.col('y')).collect(engine='in-memory')` gives `[0.0, 0.0, 0.0, 0.0, 0.0, 0.0]`
- 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions.
  - probe `s-scalar-divisor` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)


## polars-ulp-arith: `+ - * /` round once; `/` by a literal and `x ** n` round more


Engine: polars py-2.2.0; area: doubles; status: open; evidence: probe.


Verdict: column ops ≤ 0.5 ulp; `x / c` \< 1.5 ulp (1.2 seen); `x ** n` for literal n in 3..9 up to n − 1 ulp (3.8 seen)

`+`, `-`, `*` and `/` of two columns are one IEEE operation in the column's type (`Float32` stays binary32): correctly rounded, ≤ 0.5 ulp, on every platform.

`x / c` with a literal (or any length-1) divisor is `x * (1 / c)` (PL-3, polars-double-scalar-divisor): two roundings. Bound: `1 / c` is off by at most 2^-53 relative (2^-24 for `Float32`), which is at most 1 ulp of the quotient, plus the product's 0.5, so \< 1.5 ulp. Observed, fp64 / fp32: c = 49: 1.20 / 0.84 ulp; c = 7.3: 1.20 / 0.81; c = 0.1: 1.00 / 0.75; c = 10: 0.80 / 0.60; c = 3: 0.67 / 0.67. A third to a half of the quotients miss the correctly rounded value.

`x ** n` with a literal integer `n` from 2 to 9 multiplies `x` by itself `n − 1` times (polars-elem-rounding), rounding after each product: `n − 1` roundings, so up to about `n − 1` ulp. `x ** 2` is one product, correctly rounded. Observed max, fp64 / fp32: n = 3: 1.24 / 1.24; 4: 1.55 / 1.63; 5: 2.16 / 2.27; 6: 2.51 / 2.44; 7: 3.43 / 2.96; 8: 3.17 / 3.50; 9: 3.59 / 3.78 ulp, with 25 to 55 % of results off. DuckDB's `pow(x, n)` on the same inputs stays within 0.51 ulp (libm `pow`). These are hardware operations: the bounds hold on every platform.

No upstream test pins this; it may change between versions.

The reference: `add`, `subtract`, `multiply` and `divide` round once (`rounding: TIE_TO_EVEN`); `power` is one libm `pow` call in Lean's `Float`. sverify's ε (#85) for Polars has to take 1.5 ulp for a division by a literal and n − 1 ulp for `x ** n`, or shim them (divide by a column, `pow` with a non-literal exponent).

Options: `rounding`, `fp32`.

Rows of the choice tables: `fp.arith` `rounding` (fp32, fp64); `fp.div` `rounding` (fp32, fp64); `fp.pow` `rounding` (fp32, fp64).

Constructs: `+`, `-`, `*`, `/`, `**`.

Settings: `{"engine": "streaming", "platform": "macOS arm64"}`.

Provenance:

- 2026-11-04, source-reading, by characterization pipeline round 5 (ulp bounds)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/float.rs#L109-L119> prim_true_div_scalar: lhs \* (1 / rhs)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/dispatch/pow.rs#L37-L70> pow_on_floats: a literal integer exponent in 2..9 is `out = out * base` n − 1 times
- 2026-11-04, probe, by characterization pipeline round 5 (ulp bounds): Probe script ulp_probe.py (session scratchpad, not in the repository), run from python/ as `uv run --with mpmath python ulp_probe.py --n 3000 --seed 1 --out ulp.json`: about 3 000 inputs per operation and type, random and hard cases, against mpmath at 256 bits. 'bad' counts results that differ from the correctly rounded value; the max is in ulps of the result type at the exact value's binade. DuckDB runs on a table loaded from Parquet, Polars on a LazyFrame with collect(engine='streaming'), so the column kernels run. DuckDB 2.0.0 and Polars 2.1.0 (Python wheels), macOS 26.6 arm64, Python 3.12.11, mpmath 1.3.0.

Elementwise kernels are shared by the streaming and in-memory engines (polars-elem-rounding, polars-double-scalar-divisor); the probe collects with engine='streaming' on 3 000-row frames, so morsels hold more than one row and the literal paths run. - pl.LazyFrame({'a': X, 'b': Y}).select(a + b, a - b, a \* b, a / b).collect(engine='streaming'), Float64 and Float32, 3 000 rows: max 0.5000, 0.5000, 0.4994, 0.4999 ulp (fp64), 0.5 each (fp32); 0 off the correctly rounded value. - select(pl.col('a') / pl.lit(c, dtype=…)) for c in 49, 3, 10, 0.1, 7.3: fp64 max 1.2041 (1 490 of 3 000 off), 0.6667 (1 040), 0.8000 (1 018), 0.9999 (975), 1.2006 (1 550); fp32 0.8367 (755), 0.6667 (1 044), 0.6000 (606), 0.7500 (450), 0.8073 (670). Worst fp64 case: -0.8922618801772502 / 7.3. - select(pl.col('x') \*\* n) for n = 2 … 9, x in ±\[0.5, 2\]: fp64 max 0.49999, 1.2436, 1.5533, 2.1604, 2.5084, 3.4332, 3.1737, 3.5886 ulp (0, 772, 1 084, 1 264, 1 383, 1 520, 1 589, 1 656 of 3 000 off); fp32 0.4998, 1.2412, 1.6263, 2.2720, 2.4416, 2.9587, 3.5025, 3.7812. Worst fp64: 1.7975193975534105 \*\* 7. - 2026-11-04, source-reading, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/float.rs#L21-L31> column kernels: add, sub, mul are one IEEE operation per pair (prim_binary_values). - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/float.rs#L109-L112> prim_true_div: l / r, one rounding. - 2026-11-04, docs, by characterization pipeline reverse pass - <https://docs.pola.rs/user-guide/concepts/data-types-and-structures/#floating-point-numbers> No error guarantee 'unless mentioned otherwise'; no operator documents its rounding. No upstream test pins the ulp error of / by a literal or of x \*\* n. - 2026-11-30, manual-repro, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: 500 random pairs per operation against exact `Fraction`s, on both versions (not the recorded 3000-row probe): column operations within 0.5 ulp; `x / c` within 1.2011; `x ** n` within 2.88 (Float64) and 3.04 (Float32); `1.7975193975534105 ** 7` 3.433 ulp, as recorded. Bit-identical results on both versions. - the repros of this fact's earlier provenance, rerun on 2.1.0 and on 2.2.0 by one script, in memory and streaming where the fact says so


## polars-ulp-libm: Elementary functions and logarithms: the platform libm per type; logs divide


Engine: polars py-2.2.0; area: doubles; status: open; evidence: probe.


Verdict: fp64 as the libm (tan 2.3 ulp on macOS); `log10`, `log(b)` 1.5 to 2.1 ulp; `Float32` in single precision, `log()` 1.5 ulp

Each function is Rust's `f64` or `f32` method, so `Float64` calls the libm's double function and `Float32` its float one (`sinf`, `expf`, …) and returns `Float32` (polars-elem-rounding). `sqrt` is the hardware instruction, correctly rounded. `log(base)` is Rust's `x.log(base)`, `ln(x) / ln(base)` in the column's type (polars-log-base, PL-4); `log10()` is `log(10)`, and there is no `log2`, so `log(2)` serves. For `Float64` the default base `e` rounds to a double whose `ln` is 1.0, so `log()` is `ln`.

Max error in ulps, measured on macOS arm64 (3 000 inputs each), fp64 / fp32: sqrt 0.5 / 0.5; exp 0.502 / 0.511; log() 0.500 / 1.500 (528 of 746 fp32 results off, PL-4); log10() 2.09 / 1.53; log(2) 1.46 / 1.15; log(3) 2.05 / 1.53; log(b) with a column base 2.13 / 1.63; `**` with a column exponent (powf) 0.504 / 0.510; sin 0.77 / 0.77; cos 0.83 / 0.72; tan 2.30 / 0.63; arcsin 0.61 / 0.63; arccos 0.89 / 0.63; arctan 0.72 / 0.65; arctan2 0.56 / 0.68.

The fp64 functions return the same values as DuckDB's on every probed input (same libm). Unlike DuckDB, `log10` and `log(2)` divide two logarithms where DuckDB calls `log10` and `log2` (≤ 0.502 ulp), and `Float32` computes in single precision where DuckDB widens to double: the macOS float functions stay below 0.8 ulp but miss the correctly rounded value up to 30 % of the time (arctan 893 of 3 000).

Linux x86_64 (glibc, version unknown; the glibc 2.39 manual's bounds): double exp, log, sin, cos, asin, acos, atan, pow 1 ulp, tan and atan2 no known error; float expf, logf, sinf, cosf, tanf, asinf, acosf, atanf, powf 1 ulp, atan2f 2 ulp. Polars's `log10` and `log(b)` add about 1.5 ulp to the libm's `log` error by their formula. To be measured on homelab.

Linux x86_64 (glibc 2.39), same 3000 inputs per function: most functions are within about 0.5 ulp where macOS is not (sin 0.50 against 0.77, acos 0.50 against 0.89, tan at moderate arguments 0.51 against 2.4), but `cos` and `tan` of DOUBLE reach 7.95 and 14.36 ulp at x = 5.319372648326541e+255, near a zero of `cos` (glibc gives cos = -4.68716592425462e-19, the exact value is -4.6871659242546276e-19; macOS is within 0.05 ulp there, checked with mpmath at 3000 bits). `log10` reaches 1.35 ulp on Linux (0.50 on macOS) and `log(b, x)` 1.47 to 1.56. So no libm-backed function has a platform-independent bound below glibc's: take the larger of the two columns, and more for huge arguments of `cos` and `tan`.

No upstream test pins this; it may change between versions.

The reference: The reference computes these with Lean's `Float` (the platform's libm, in double) and fixes `rounding: TIE_TO_EVEN`; the last bits are each engine's (#54). sverify's ε (#85) per function, type and platform comes from this table; `Float32` would round to binary32 in the reference.

Options: `rounding`, `fp32`.

Rows of the choice tables: `fp.elem` `rounding` (fp32, fp64); `fp.pow` `rounding` (fp32, fp64); `fp.atan2` `rounding` (fp32, fp64); `fp.log` `rounding` (fp32, fp64).

Constructs: `sqrt`, `exp`, `log`, `log10`, `sin`, `cos`, `tan`, `arcsin`, `arccos`, `arctan`, `arctan2`, `**`.

Settings: `{"engine": "streaming", "platform": ["macOS arm64", "Linux x86_64"]}`.

Provenance:

- 2026-11-04, source-reading, by characterization pipeline round 5 (ulp bounds)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/dispatch/trigonometry.rs#L7-L32> Float32 and Float64 each call the generic body: f32 or f64 methods
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/series/ops/log.rs#L49-L77> log(base): x.log(base) in the column's float type
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/dispatch/pow.rs#L37-L70> a non-integer or column exponent: Pow::pow (powf)
  - <https://doc.rust-lang.org/1.90.0/std/primitive.f64.html#method.log> f64::log: 'may not be correctly rounded', ln(self) / ln(base)
- 2026-11-04, docs, by characterization pipeline round 5 (ulp bounds): For the Linux x86_64 column. The glibc version on a given Linux machine is unknown here (`ldd --version` gives it); the 2.39 table is the last that lists x86_64. macOS's libm documents no error bounds (the SDK's man pages for sin, tan, log, pow state special values only), so the macOS column rests on the probe.
  - <https://sourceware.org/glibc/manual/2.39/html_node/Errors-in-Math-Functions.html> glibc 2.39 manual, table 'Known Maximum Errors in Math Functions', x86_64 column, in ulps: double acos 1, asin 1, atan 1, atan2 -, cos 1, exp 1, log 1, log10 2, log2 2, pow 1, sin 1, sqrt -, tan -; float acosf 1, asinf 1, atanf 1, atan2f 2, cosf 1, expf 1, logf 1, log10f 2, log2f 1, powf 1, sinf 1, sqrtf -, tanf 1. '-' is no known error beyond correct rounding.
  - <https://sourceware.org/glibc/manual/latest/html_node/Errors-in-Math-Functions.html> The current manual drops the table: glibc aims at results 'within a few ulp' and correct rounding only for sqrt, fma, rint and string conversions; its test suite flags errors above 9 ulp. The numbers are the largest errors glibc's tests have found, not proved bounds.
- 2026-11-04, probe, by characterization pipeline round 5 (ulp bounds): Probe script ulp_probe.py (session scratchpad, not in the repository), run from python/ as `uv run --with mpmath python ulp_probe.py --n 3000 --seed 1 --out ulp.json`: about 3 000 inputs per operation and type, random and hard cases, against mpmath at 256 bits. 'bad' counts results that differ from the correctly rounded value; the max is in ulps of the result type at the exact value's binade. DuckDB runs on a table loaded from Parquet, Polars on a LazyFrame with collect(engine='streaming'), so the column kernels run. DuckDB 2.0.0 and Polars 2.1.0 (Python wheels), macOS 26.6 arm64, Python 3.12.11, mpmath 1.3.0.

Elementwise kernels are shared by the streaming and in-memory engines (polars-elem-rounding, polars-double-scalar-divisor); the probe collects with engine='streaming' on 3 000-row frames, so morsels hold more than one row and the literal paths run. - pl.LazyFrame({'x': xs}, schema={'x': pl.Float64}).select(f(pl.col('x'))).collect(engine='streaming'): max ulp (off of 3 000): sqrt 0.49998 (0), exp 0.5015 (5), log() 0.5000 (0), log10() 2.0931 (1 735), log(2) 1.4574 (983), sin 0.7687 (108), cos 0.8319 (118), tan 2.3017 (1 252), arcsin 0.6068 (121), arccos 0.8857 (274), arctan 0.7217 (13), arctan2 0.5561 (10), a \*\* b 0.5044 (4), x.log(b) with a column b 2.1326 (1 200), log(10) literal 2.1326 (1 787), log(3) literal 2.0527 (1 625). Worst log10: x = 2.208308239418851e-256. - The same with schema Float32 (results Float32, ulps of binary32): sqrt 0.49996 (0), exp 0.5113 (5 of 1 697), log() 1.4999 (528 of 746), log10() 1.5296 (166), log(2) 1.1541 (167), sin 0.7691 (45 of 2 323), cos 0.7175 (35), tan 0.6323 (126), arcsin 0.6333 (571 of 3 000), arccos 0.6333 (294), arctan 0.6526 (893), arctan2 0.6828 (312), a \*\* b 0.5105 (5 of 1 149), x.log(b) 1.6333 (631 of 2 115), log(10) literal 1.5169, log(3) literal 1.5264. - 2026-11-04, probe, by characterization pipeline platform run (homelab, Linux x86_64, glibc 2.39-0ubuntu8.9; scratchpad ulp_probe.py -n 3000 -seed 1, the same inputs as the macOS run): Same seed and inputs as the macOS measurement. - ulp_probe.py output on homelab: cos fp64 max 7.954598 ulp, tan fp64 max 14.360645 ulp at 5.319372648326541e+255; sin 0.501170, asin 0.501869, acos 0.501590, atan 0.499671, atan2 0.499917, log10 1.347590 (DuckDB), log(b, x) 1.470205 (DuckDB), 2.132601 (Polars) - `python3 -c 'import math; x=5.319372648326541e+255; print(repr(math.cos(x)), repr(math.tan(x)))'` gives `-4.68716592425462e-19 -2.1334853857537075e+18` - 2026-11-04, source-reading, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/rust-toolchain.toml#L1-L2> Polars py-2.1.0 builds with nightly-2026-09-01, so the std docs to read are the nightly ones, not 1.90.0. - 2026-11-04, docs, by characterization pipeline reverse pass - <https://doc.rust-lang.org/nightly/std/primitive.f64.html#method.sin> Rust std: 'Unspecified precision': varies by platform, Rust version and invocation; corresponds to the libc function. The same note is on exp, ln, log, powf, tan, asin, acos, atan, atan2. - <https://docs.pola.rs/user-guide/concepts/data-types-and-structures/#floating-point-numbers> Polars gives no error guarantee 'unless mentioned otherwise'. - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/series/test_series.py#L1872-L1900> `test_trigonometric` compares with numpy at rel_tol 1e-5; no upstream test pins any function's ulp error. - 2026-12-05, source-reading, by Claude session for \#2900 (Polars 2.2 profile): polars 2.2.0 from PyPI, macOS arm64: Every cited range of py-2.1.0 is the same at py-2.2.0, some moved (`log.rs` L48, `test_series.py` L1983); `rust-toolchain.toml` is unchanged, so the same toolchain's std functions call the platform libm. - <https://github.com/pola-rs/polars/compare/py-2.1.0...py-2.2.0> each cited file read at both tags


## polars-ulp-round: `round(d)`: one rounding after the decimal pick


Engine: polars py-2.2.0; area: doubles; status: open; evidence: probe.


Verdict: result ≤ 0.5 ulp from the decimal it picks; the pick follows x·10^d, off the exact decimal on near-ties

`round(d)` for `Float64` is `round_half_even(x · 10^d) / 10^d` (`10^d` by `powi`, exact up to 10^22), for `Float32` the same in `f64` and cast to `f32` (polars-round-digits). The division rounds `n / 10^d` once.

Bounds: the fp64 result is within 0.5 ulp of `n / 10^d` (observed max 0.4999 for d up to 12); the `Float32` result within 0.5 ulp of binary32 in the probes, after two roundings. The pick `n` differs from the exact decimal rounding of `x` where `x · 10^d` rounds onto or across a tie: 0.6 to 3.9 % of random decimals with d to d + 4 digits (6 to 39 of 1 000), about half of decimal-text ties (round(39.55, 1) is 39.6 though the double is below 39.55). `Float32` inputs gave no wrong pick. Hardware operations only (and `powi` for d \> 22): platform-independent.

The `round` docs' "nearest rounded value" is contradicted by the picks: PL-9. No upstream test pins this; it may change between versions.

The reference: The reference rounds with DuckDB's formula, `TIE_AWAY_FROM_ZERO` (#335); Polars's default mode is half to even (polars-round, polars-round-digits). Only the final division's 0.5 ulp is rounding error in the \#85 sense.

Options: `rounding`, `fp32`.

Rows of the choice tables: `fp.round` `rounding` (fp32, fp64).

Constructs: `round`.

Settings: `{"engine": "streaming", "platform": "macOS arm64"}`.

See: upstream ledger [PL-9](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/upstream-bugs.md#PL-9).

Provenance:

- 2026-11-04, source-reading, by characterization pipeline round 5 (ulp bounds)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/series/ops/round.rs#L75-L136> Float32: computed in f64, cast to f32; Float64: f64_op(val \* multiplier) / multiplier
- 2026-11-04, probe, by characterization pipeline round 5 (ulp bounds): Probe script ulp_probe.py (session scratchpad, not in the repository), run from python/ as `uv run --with mpmath python ulp_probe.py --n 3000 --seed 1 --out ulp.json`: about 3 000 inputs per operation and type, random and hard cases, against mpmath at 256 bits. 'bad' counts results that differ from the correctly rounded value; the max is in ulps of the result type at the exact value's binade. DuckDB runs on a table loaded from Parquet, Polars on a LazyFrame with collect(engine='streaming'), so the column kernels run. DuckDB 2.0.0 and Polars 2.1.0 (Python wheels), macOS 26.6 arm64, Python 3.12.11, mpmath 1.3.0.

Elementwise kernels are shared by the streaming and in-memory engines (polars-elem-rounding, polars-double-scalar-divisor); the probe collects with engine='streaming' on 3 000-row frames, so morsels hold more than one row and the literal paths run. - select(pl.col('x').round(d)) for d in 0, 1, 2, 3, 5, 8, 12 on the inputs of duckdb-ulp-round (Float64): final rounding ≤ 0.4000, 0.4800, 0.4960, 0.4998, 0.4998, 0.4999 ulp (d = 1 … 12); wrong pick 0, 697, 827, 864, 831, 771, 940 of 3 000 (0, 7, 12, 16, 10, 6, 39 of the 1 000 random decimals). - The same on Float32: ≤ 0.5 ulp of binary32 from the exact decimal rounding, 0 wrong picks for every d. - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/lazyframe/test_lazyframe.py#L558-L584> `test_round` uses rel_tol 1e-5: (1835.665, 2) expects 1835.67 and py-2.1.0 returns 1835.66 in the default mode; the wrong-pick rate is not pinned by any upstream test. - 2026-11-04, docs, by characterization pipeline reverse pass - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.round.html> 'nearest rounded value' wording contradicted by the x \* 10^d pick (PL-D2). - 2026-11-30, manual-repro, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: 500 decimals per digit count in {0, 1, 2, 3, 5, 8, 12}, Float64 and Float32, on both versions (own inputs): Float64 picks the wrong neighbour 0 to 25 times in 500, with a final error within 0.4996 ulp; Float32 never; `round(39.55, 1)` is 39.6 and `round(1835.665, 2)` 1835.66, as recorded. The same on both versions. - the repros of this fact's earlier provenance, rerun on 2.1.0 and on 2.2.0 by one script, in memory and streaming where the fact says so


## polars-zero-add: `x + 0.0` and `0.0 - x` keep or flip a zero's sign


Engine: polars py-2.2.0; area: doubles; status: shimmed; evidence: probe.


Verdict: `zero_sign`: not IEEE either, so up to one zero (`canon`)

`-0.0 + 0.0` is `-0.0` and `0.0 - 0.0` (as `0.0 - x`) is `-0.0`, where IEEE 754 gives `+0.0` for both under round-to-nearest; `-0.0 - 0.0` is `-0.0`, as IEEE gives. The sign of a zero result of `+` and `-` is therefore Polars's own (polars-zero-sign).

The same finding as polars-zero-sign-streaming (which supersedes polars-zero-sign): the literal shortcuts `x + 0.0 → x` and `0.0 - x → -x` run on both engines once a morsel holds more than one row (PL-15); on streaming frames under about 100 rows (one-row morsels) the IEEE zero comes back (`s-zero-sign-literal`). This fact keeps its id for the engine tables that cite it.

The reference: Values stay raw (D31), and a zero result is promised up to its class (D47 rule 1, as amended; ruling 301): Polars's member is within it (`Polars.arithOwn`, ruling 300), and the translation leaves it as Polars gives it.

Options: `zero_sign`.

Constructs: `+`, `-`.

See: upstream ledger [PL-15](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/upstream-bugs.md#PL-15).

Provenance:

- 2026-11-04, probe, by Claude session frosty-bassi-b2cf7d (#444 step 3a, PR \#590): Polars 2.1.0 (Python) on macOS arm64.
  - `pl.DataFrame({'x': [-0.0, -0.0]}).select(pl.col('x') + 0.0)` gives `[-0.0, -0.0]`
  - `pl.DataFrame({'x': [0.0, 0.0]}).select(pl.lit(0.0) - pl.col('x'))` gives `[-0.0, -0.0]`
  - `pl.DataFrame({'x': [-0.0, -0.0]}).select(pl.col('x') - 0.0)` gives `[-0.0, -0.0]`
- 2026-11-04, probe, by characterization pipeline (merging duplicates after \#636): The same finding as polars-zero-sign-streaming (which supersedes polars-zero-sign): the literal shortcuts `x + 0.0 → x` and `0.0 - x → -x` run on both engines once a morsel holds more than one row; on streaming frames under about 100 rows (one-row morsels) the IEEE zero comes back (`s-zero-sign-literal`). This fact keeps its id for the engine tables that cite it.
  - probe `s-zero-sign-literal` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json)
- 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions.
  - probe `s-zero-sign-literal` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
- 2026-12-06, probe, by Claude session for \#3029: polars 2.2.0 Python on Linux x86_64 (homelab), the release-0.10.0 tree's locked dependencies: \#3029: the Wheels job of the 0.10.0 release PR (ubuntu-latest, four vCPUs) failed on the window oracle with this zero. Ruling 367 gives every double SUM and AVG the reference's +0.0 (`shims.reference_zero`); the arithmetic zeros stay Polars's.
  - `pl.lit(0.0) + pl.col('x') over a frame of 6 rows ending in -0.0 (1.0 before it), streaming, POLARS_MAX_THREADS 4 and 12` gives `-0.0 at 4 threads, +0.0 at 12: the morsel split decides it` in [`engines/polars/probes/literal_sign_morsels.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/literal_sign_morsels.py)
  - `sverify's window SUM(x) OVER (PARTITION BY p, j ROWS BETWEEN CURRENT ROW AND UNBOUNDED FOLLOWING) of six rows, the last (NULL, 0, -0.0): the block fold from pl.lit(0.0)` gives `-0.0 in 50 of 50 runs at POLARS_MAX_THREADS=4; +0.0 in every run at 1, 2, 8 and 12, and on macOS arm64`


## polars-zero-order: `-0.0` equals `0.0` in comparisons, sorts, grouping and joins


Engine: polars py-2.2.0; area: doubles; status: open; evidence: probe.


Verdict: one zero for equality and order; which zero a group or [unique](../reference/unique.md#sverify.unique) keeps depends on `maintain_order`

`0.0 == -0.0` is true, `sort` treats them as equal (with `maintain_order` the input order stays), and `group_by`, [unique](../reference/unique.md#sverify.unique) and joins put them together. Without `maintain_order`, the group's key and the surviving row of [unique](../reference/unique.md#sverify.unique) carry the zero seen first, which can be `-0.0`; with `group_by(maintain_order=True)` the key was `0.0` in a probe where `-0.0` came first. Polars promises neither. Arithmetic still tells the zeros apart (polars-zero-sign).

On the streaming engine, which zero a group key or [unique](../reference/unique.md#sverify.unique) keeps varies from run to run: over 300 runs of `[-0.0] + [0.0] * 99_999`, `group_by('x')` kept `0.0` 5 times and `-0.0` 295 times, [unique()](../reference/unique.md#sverify.unique) kept `0.0` 13 times; `group_by('x', maintain_order=True)` kept `0.0` every time. sverify does not see it: its written plan reads doubles as the one zero (`polars_engine.conform`), and groups on the canonical key (`aggregate`, `distinct`), so a group holds both zeros, and the key it gives is a member of the class (ruling 301) (`test_double_group_keys_have_one_zero_and_one_nan`).

No upstream test pins which zero a group key or [unique](../reference/unique.md#sverify.unique) keeps, or zero grouping on the streaming engine; it may change between versions.

The reference: `ONE_ZERO` (#89): `-0.0` is `0.0` everywhere, so a group key is never `-0.0`.

Options: `zero_sign`, `nan_zero_grouping`.

Rows of the choice tables: `cmp` `zero_sign` (fp64); `cmp` `zero_sign` (fp32; evidence engine_test).

Constructs: `==`, `sort`, `group_by`, [unique](../reference/unique.md#sverify.unique), `join`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: upstream ledger [ST-4](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/spec-gaps.md#ST-4); issues [\#89](https://github.com/AlexanderNenninger/substrait-lean/issues/89).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `nan-compare` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `sort-zero-sign` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `group-nan-zero` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `unique-nan-zero` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `join-nan-zero-null` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, docs, by characterization pipeline round 1 (doubles): Polars's user guide says it generally follows IEEE 754 for `Float32` and `Float64`, with two exceptions: any NaN equals any other NaN and is greater than every non-NaN value, and operations guarantee nothing about the sign of zero or NaN or a NaN's payload (a sort or group by may make every zero +0 and every NaN a positive NaN). It promises no error bound unless a function says otherwise. The user guide is not versioned; the section reads the same at tag py-2.1.0. Comparisons are not among the exceptions, so `-0.0 == 0.0` holds in `Float32` as IEEE 754 compares them, and a sort or group by may make every zero +0, which puts them together. Settles `cmp`'s `Float32` row at docs level. The docs do not promise which zero a group key carries.
  - <https://docs.pola.rs/user-guide/concepts/data-types-and-structures/#floating-point-numbers> User guide, Floating point numbers (stable).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/docs/source/user-guide/concepts/data-types-and-structures.md#L176-L190> The same section at tag py-2.1.0.
- 2026-11-04, source-reading, by characterization pipeline round 2 (doubles): Equality, order, sorting and hashing of floats are one generic implementation for `f32` and `f64` (and `pf16`), so `Float32` behaves as the `Float64` probes show.

Read at tag py-2.1.0 (commit 7f902bd3). The streaming engine evaluates expressions through polars-expr on each morsel (crates/polars-stream/src/expression.rs), so these kernels serve both engines. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-utils/src/total_ord.rs#L317-L372> `impl_float_eq_ord!` for pf16, f32, f64: NaN equals NaN and is the largest value. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/comparisons/simd.rs#L171-L286> `impl_float_total_ord_kernel!` for f32 and f64: the column comparison kernels. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-utils/src/total_ord.rs#L24-L48> `canonical_f32` and `canonical_f64`: `x + 0.0`, every NaN one quiet NaN, for hashing (group by, unique, joins). - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-utils/src/total_ord.rs#L384-L402> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/sort/mod.rs#L109-L115> Sorting uses `TotalOrd::tot_cmp`. - 2026-11-04, engine-test, by characterization pipeline round 3 (doubles): Pins `0.0 == -0.0` (and neither `<` nor `>`) for `Float32`, in comparisons, `is_in` and `index_of`; the streaming sort of a key with both zeros equals the in-memory one with `maintain_order=True`.

Polars's CI runs the unit tests by default, where a lazy [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) without [engine](../reference/io.Stored.md#sverify.io.Stored.engine) runs the streaming engine (also once with `POLARS_IDEAL_MORSEL_SIZE=4`), and again with `POLARS_ENGINE_AFFINITY=in-memory` (.github/workflows/test-python.yml#L55-L78, \#L168-L178); eager `Series` and `DataFrame` calls run in memory. Read at tag py-2.1.0 (commit 7f902bd3), not run. - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/test_comparison.py#L313-L474> `test_total_ordering_float_series` (slow): every pair of 0.0, -0.0, ±1.0, ±NaN, ±inf, NULL as `Float32` against `Float32` and `Float64` against `Float32`, column against column and against a broadcast first value or literal; `==`, `!=`, `<`, `<=`, `>`, `>=`, `eq_missing`, `ne_missing` must follow `reference_ordering_propagating`: NaN equals NaN (also -NaN), NaN is above every number including inf, 0.0 equals -0.0, NULL propagates. Eager `DataFrame.select`, in memory - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/test_is_in.py#L376-L381> `test_is_in_float`, `Float32` and `Float64`: NaN `is_in([-0.0, -NaN])` and 0.0 `is_in([-0.0, -NaN])` are both true (eager) - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/test_index_of.py#L61-L90> `test_float`, `Float32` and `Float64`: `index_of(-NaN)` finds NaN and `index_of(-0.0)` finds 0.0, on the series, its ascending and descending sorts and a chunked copy (eager and lazy [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect)) - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/streaming/test_streaming_sort.py#L280-L395> `test_sort_direct_key_dtypes` with the `f32` key (517 rows with NaN, ±inf, -0.0, NULL), ascending and descending, `maintain_order=True`: the streaming sort must equal the in-memory sort exactly, with the in-memory and the partitioned (`POLARS_SORT_PARTITION_THRESHOLD_BYTES=1`, morsels of 7) sort modes - 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

s-zero-key-first groups and dedups 100 000 zeros, `-0.0` first, lazily on each engine: `group_by` without `maintain_order`, [unique()](../reference/unique.md#sverify.unique) and `unique(maintain_order=True)` keep `-0.0`, the zero seen first; `group_by(maintain_order=True)` gives the key `0.0`, on both engines. That is not the zero seen first, which the description says; reported for review, description unchanged.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64.

join-nan-zero-null's recorded differ 1 is a tie order: `sort('y')` ties the rows 0.0 and -0.0 (both y = 2), and the engines list them in different orders. The join results are the same set of rows on both engines; it is no engine difference. - probe `nan-compare` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `sort-zero-sign` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `group-nan-zero` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `unique-nan-zero` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `join-nan-zero-null` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `s-zero-key-first` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Corrects the verdict and description after s-zero-key-first, on both engines: `group_by` without `maintain_order` and [unique](../reference/unique.md#sverify.unique) (with and without `maintain_order`) keep `-0.0`, the zero seen first, but `group_by(maintain_order=True)` gives the key `0.0`. The description had said the key is always the zero seen first. - probe `s-zero-key-first` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/datatypes/test_float.py#L149-L193> `test_group_by_float`: -0.0 and 0.0 land in one group (and -nan with nan), keys x and (x, a), maintain_order True and False, eager, in memory. - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/datatypes/test_float.py#L67-L128> `test_unique`, `test_unique_counts`: \[-0.0, -nan, 0.0, None, 1.0, nan\] has 4 unique values, counts \[2, 2, 1, 1\]; the expected 0.0 does not pin the sign (assert_series_equal holds -0.0 == 0.0). - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/datatypes/test_float.py#L196> `test_joins`: -0.0 joins 0.0, NaN joins NaN, eager. No upstream test pins which zero a group key or unique row keeps, nor zero grouping on the streaming engine. - 2026-11-08, manual-repro, by session lowerings-271 (#271): Polars 2.1.0 (Python) on macOS arm64, 10 cores, default thread pool. The written plan uses `group_by(..., maintain_order=True)` and `unique(..., maintain_order=True)` on `_float_key` columns, so the varying zero never reaches a result. - `f = pl.LazyFrame({'x': [-0.0] + [0.0] * 99_999}); [math.copysign(1, f.group_by('x', maintain_order=m).agg(pl.len()).collect(engine='streaming').rows()[0][0]) for _ in range(300)], likewise f.unique()` gives `maintain_order=False: 0.0 five times, -0.0 295 times; maintain_order=True: 0.0 300 times; unique(): 0.0 13 times, -0.0 287 times` - probe `s-zero-key-first` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) Recorded with -0.0 for maintain_order=False; a rerun on 2026-11-08 gave 0.0. - test `engines/polars/tests/test_polars_shims.py::test_double_group_keys_have_one_zero_and_one_nan` The written plan's group key is 0.0 where Polars alone keeps -0.0. - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: The cited probes give the same on 2.2.0; `join-nan-zero-null`'s streaming rows come in another order (`-0.0` before `0.0`), the same bag. - probe `group-nan-zero` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `group-nan-zero` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `join-nan-zero-null` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `join-nan-zero-null` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `nan-compare` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `nan-compare` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `s-zero-key-first` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `sort-zero-sign` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `sort-zero-sign` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `unique-nan-zero` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `unique-nan-zero` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - test `engines/polars/tests` sverify's Polars tests on 2.2.0, sverify's version gate lifted for the run: 568 of 570 pass, the 2 others being test_probe_polars's checks that probes.json and probes-streaming.json are 2.1.0's; all 570 pass on 2.1.0


## polars-zero-sign: `-0.0` in arithmetic: two zeros


Engine: polars py-2.1.0; area: doubles; status: open; evidence: probe.


Verdict: IEEE: `1 / -0.0` is -inf

Arithmetic keeps the sign of zero: `1.0 / -0.0` is -inf, `-(0.0)` and `0.0 * -1` are -0.0, `sqrt(-0.0)` is -0.0. Comparison, grouping and sorting are in polars-zero-order.

With a literal operand on a frame of two rows or more, the kernels take shortcuts that move the sign of a zero away from IEEE: `x + 0.0` and `x - 0.0` return `x`, so `-0.0 + 0.0` and `-0.0 - (-0.0)` are -0.0 (IEEE gives 0.0), and `0.0 - x` is `-x`, so `0.0 - 0.0` is -0.0. Two columns use the IEEE operations.

Superseded for sverify by polars-zero-sign-streaming at the same version: this fact records the in-memory engine, a setting sverify does not run. Sverify runs Polars's streaming engine and refuses `engine_affinity` 'in-memory' (`sverify_polars.SETTINGS`, test_engine_settings.py::test_polars_engine_affinity).

The reference: One zero (`zero_sign: ONE_ZERO`, \#89): `-0.0` is `0.0` everywhere.

Options: `zero_sign`.

Rows of the choice tables: `fp.arith` `zero_sign` (fp64); `fp.neg` `zero_sign` (fp64); `fp.div` `zero_sign` (fp64); `fp.arith` `zero_sign` (fp32; evidence source); `fp.neg` `zero_sign` (fp32; evidence source); `fp.div` `zero_sign` (fp32; evidence source).

Constructs: `/`, `unary -`, `*`, `sqrt`.

Settings: `{"engine": "in-memory"}`.

See: issues [\#89](https://github.com/AlexanderNenninger/substrait-lean/issues/89); superseded by [polars-zero-sign-streaming](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/polars-facts.md#polars-zero-sign-streaming).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `zero-sign-arith` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, docs, by characterization pipeline round 1 (doubles): Polars's user guide says it generally follows IEEE 754 for `Float32` and `Float64`, with two exceptions: any NaN equals any other NaN and is greater than every non-NaN value, and operations guarantee nothing about the sign of zero or NaN or a NaN's payload (a sort or group by may make every zero +0 and every NaN a positive NaN). It promises no error bound unless a function says otherwise. The user guide is not versioned; the section reads the same at tag py-2.1.0. So the two zeros the probes show are what Polars 2.1.0 happens to do: the docs do not promise them, and a sort or group by may turn `-0.0` into `0.0`. The `Float32` rows stay open.
  - <https://docs.pola.rs/user-guide/concepts/data-types-and-structures/#floating-point-numbers> User guide, Floating point numbers (stable).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/docs/source/user-guide/concepts/data-types-and-structures.md#L176-L190> The same section at tag py-2.1.0.
- 2026-11-04, source-reading, by characterization pipeline round 2 (doubles): `impl_float_arith_kernel!` is one macro instantiated for `pf16`, `f32` and `f64`, so `Float32` and `Float64` run the same operations. The streaming engine evaluates expressions through polars-expr on each morsel (`StreamExpr` in crates/polars-stream/src/expression.rs), so it shares these kernels with the in-memory engine. The column kernels are the IEEE operations, so `Float32` keeps two zeros as `Float64` does.

The kernels for a literal operand take shortcuts that move the sign of a zero away from IEEE, at both widths: `x + 0.0` and `x - 0.0` return `x` unchanged, so `-0.0 + 0.0` and `-0.0 - (-0.0)` are -0.0 (IEEE gives 0.0), and `0.0 - x` is `-x`, so `0.0 - 0.0` is -0.0. A literal is a length-1 column, so the shortcut runs on frames of two rows or more; on one row both sides have length 1 and the column kernel runs.

Read at tag py-2.1.0 (commit 7f902bd3). The streaming engine evaluates expressions through polars-expr on each morsel (crates/polars-stream/src/expression.rs), so these kernels serve both engines. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/float.rs#L8-L43> The column kernels: `-x`, `l + r`, `l - r`, `l * r`, `l / r`. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/float.rs#L45-L76> The literal kernels: `x + 0` and `x - 0` return `x`, `0 - x` is `-x`, `x * ±1` is `x` or `-x`. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/float.rs#L109-L126> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/arithmetic/numeric.rs#L105-L163> `+ - * // %` on two ChunkedArrays: equal lengths take the array kernel, a length-1 side the scalar kernel. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/arity.rs#L894-L942> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/frame/column/mod.rs#L1816-L1839> A literal is a scalar column, passed to the operation as a one-value Series. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/expression.rs#L10-L38> The streaming engine evaluates each expression with polars-expr's `PhysicalExpr` on every morsel, so it runs the same kernels. - 2026-11-04, manual-repro, by characterization pipeline round 2 (doubles): Confirms the literal shortcuts on `Float64`. - pl.DataFrame({'x': \[49.0, 3.0, -0.0, 0.0, 0.5\]}).select(a=pl.col('x') + 0.0, s=pl.col('x') - (-0.0), l=pl.lit(0.0) - pl.col('x')) gave a = -0.0 and s = -0.0 for x = -0.0, and l = -0.0 for x = 0.0 (Polars 2.1.0, macOS arm64). - 2026-11-04, source-reading, by characterization pipeline round 2 (doubles): Adds the second paragraph of the description: the literal shortcuts for `x + 0`, `x - 0` and `0 - x`, read in the source and seen in the manual repro of this round.

Read at tag py-2.1.0 (commit 7f902bd3). - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/float.rs#L45-L65> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/arithmetic/numeric.rs#L105-L163> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/arity.rs#L894-L942> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/expression.rs#L10-L38> - 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): In memory, s-zero-sign-literal shows the shortcuts on 4 rows and on 6000. Streaming takes them only in morsels of two rows or more: polars-zero-sign-streaming, which supersedes this fact for the streaming engine. - probe `s-zero-sign-literal` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json)


## polars-zero-sign-streaming: `-0.0` in arithmetic on the streaming engine: two zeros, literal shortcuts per morsel


Engine: polars py-2.2.0; area: doubles; status: open; evidence: probe.


Verdict: IEEE: `1 / -0.0` is -inf; with a literal operand the sign depends on the morsel's length

Arithmetic keeps the sign of zero: `1.0 / -0.0` is -inf, `-(0.0)` and `0.0 * -1` are -0.0, `sqrt(-0.0)` is -0.0. Comparison, grouping and sorting are in polars-zero-order.

The streaming engine runs the in-memory kernels on each morsel. With a literal operand, a morsel of two rows or more takes the literal kernels' shortcuts: `x + 0.0` and `x - 0.0` return `x`, so `-0.0 + 0.0` and `-0.0 - (-0.0)` are -0.0, and `0.0 - x` is `-x`, so `0.0 - 0.0` is -0.0 (PL-15). A morsel of one row takes the IEEE operations (0.0 in those three cases).

Which rows land in a one-row morsel depends on the frame's size and the machine's thread count: on 10 cores every row of a frame of up to 10 rows did, so `-0.0 + 0.0` was 0.0 there and -0.0 in memory; from about 100 rows none did. The in-memory engine's behaviour is in polars-zero-sign.

Only the literal shortcuts of `+` and `-` depend on the morsel. Division, negation, `x * -1`, a sum or difference of two columns and `sqrt` give IEEE's sign on both engines at every length. `x ** 0.5` is `sqrt(x)`, so `(-0.0) ** 0.5` is -0.0 on both engines at every length, where `pow` gives 0.0: a fixed difference, not a morsel effect (the 2026-11-29 probe).

polars-zero-add records the literal-shortcut part of this finding from \#590's probe and is the id the engine tables cite.

No upstream test pins this; it may change between versions.

The reference: Values stay raw (D31): a zero result is promised up to its class (D47 rule 1, as amended; ruling 301). Polars's member is in the class of IEEE's, and the translation leaves it as Polars gives it (`Polars.arithOwn`, ruling 300).

Options: `zero_sign`.

Rows of the choice tables: `fp.arith` `zero_sign` (fp64); `fp.neg` `zero_sign` (fp64); `fp.div` `zero_sign` (fp64); `fp.arith` `zero_sign` (fp32; evidence probe); `fp.neg` `zero_sign` (fp32; evidence probe); `fp.div` `zero_sign` (fp32; evidence probe).

Constructs: `/`, `unary -`, `*`, `sqrt`, `+`, `-`.

Settings: `{"engine": "streaming"}`.

See: upstream ledger [PL-15](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/upstream-bugs.md#PL-15), [ST-4](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/spec-gaps.md#ST-4); issues [\#89](https://github.com/AlexanderNenninger/substrait-lean/issues/89); supersedes [polars-zero-sign](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/polars-facts.md#polars-zero-sign).

Provenance:

- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): zero-sign-arith (`1 / z`, `-z`, `z * -1`, `sqrt` on -0.0 and 0.0) gives the same on both engines; for these the shortcuts and IEEE agree.

s-zero-sign-literal counts the negative zeros of `x + 0.0`, `x - (-0.0)`, `x - 0.0` and `0.0 - x` over x = -0.0, 0.0, … : on 6000 rows 3000 in each column on both engines (the shortcuts); on 4 rows in memory 2 in each (the shortcuts), streaming 0, 0, 2, 0 (IEEE).

A manual repro of `x + 0.0` on n copies of -0.0 under streaming gave IEEE's 0.0 in every row for n up to 10 and the shortcut's -0.0 in all rows from n = 100; between them one row of some sizes was 0.0 (n = 11: 10 of 11 rows -0.0). In memory every size gave -0.0. Streaming splits a small frame into several morsels on this 10-core machine, and a one-row morsel takes the column kernel, as for the scalar divisor (polars-double-scalar-divisor, PL-3).

`python -m sverify_dev.probe_polars --diff --write` collects each `s-` observation's lazy query with `engine='in-memory'` and `engine='streaming'`. Polars 2.1.0 (Python), macOS arm64. - probe `zero-sign-arith` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `s-zero-sign-literal` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, source-reading, by characterization pipeline round 5 (streaming engine): Carried over from polars-zero-sign's round-2 reading; the morsel's length decides between the kernels, which the probe confirms. `impl_float_arith_kernel!` serves `f32` and `f64` alike, so the `Float32` rows rest on the source. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/arithmetic/float.rs#L45-L76> The literal kernels: `x + 0` and `x - 0` return `x`, `0 - x` is `-x`, `x * ±1` is `x` or `-x`. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/arithmetic/numeric.rs#L105-L163> Equal lengths take the array kernel, a length-1 side the scalar kernel. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/expression.rs#L10-L38> The streaming engine evaluates each expression with polars-expr's `PhysicalExpr` on every morsel. - 2026-11-04, probe, by characterization pipeline (merging duplicates after \#636): polars-zero-add records the literal-shortcut part of this finding from \#590's probe and is the id the engine tables cite. - probe `s-zero-sign-literal` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, docs, by characterization pipeline reverse pass - <https://docs.pola.rs/user-guide/concepts/data-types-and-structures/#floating-point-numbers> 'Operations do not guarantee any particular behavior on the sign of zero' (SRC docs/source/user-guide/concepts/data-types-and-structures.md L180-L184). No upstream test of the literal kernels' zero shortcuts or of the sign of a zero result. - 2026-11-15, probe, by session \#746 (Polars evidence), sverify_dev.probe_polars observations, Polars 2.1.0, streaming engine with POLARS_MAX_THREADS=1 (the observations that depend on it set it; each equals the in-memory result, probes-streaming.json): Float32 on a two-row frame, one thread: `1 / -0.0` is -inf, `-(0.0)` and `0.0 * -1` are -0.0, `x + 0.0` and `x - 0.0` return `x`, as for Float64. - in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json) construct float32-zero-sign: \[(-inf, 0.0, 0.0, -0.0, -0.0, 0.0), (inf, -0.0, -0.0, 0.0, 0.0, 0.0)\] - 2026-11-29, probe, by session de-critic-2 (ruling 300, the shim removal), engines/polars/probes/zero_sign_morsels.py: Counts of negative zeros over x alternating -0.0 and 0.0 (and y = 0.0, 0.0, -0.0, -0.0, …), N = 1, 2, 4, 10, 100 and 6000, in memory and twice on streaming, against IEEE's operation in Python.

`x + 0.0`, `x - (-0.0)` and `0.0 - x`: in memory the shortcut at every N of 2 or more (N/2); streaming IEEE's 0 up to N = 10 and the shortcut from N = 100; the two streaming runs agreed at every N.

`x - 0.0`, `x + y`, `x - y`, `x * -1.0`, `-x`, `x / 3.0`, `x / -3.0`, `x ** 2.0` and `sqrt(x)`: IEEE's count on both engines at every N.

`x ** 0.5`: N/2 negative zeros on both engines at every N (rounded up), where IEEE's `pow` gives none.

So the morsel effect is the literal kernels' of `fp.arith` alone. The 2628 census's reading of this fact for `fp.div`, `fp.neg` and `fp.pow` (a sign by morsel length) is not borne out: their signs are fixed per row.

Polars 2.1.0 (Python), macOS arm64, 10 threads. - `x + 0.0, x - 0.0, x - (-0.0), 0.0 - x, x + y, x - y, x * -1.0, -x, x / 3.0, x / -3.0, x ** 0.5, x ** 2.0 and sqrt(x) over 1 to 6000 rows of -0.0 and 0.0, in memory and twice on streaming` gives `the literal shortcuts give -0.0 in memory from 2 rows and on streaming from 100; x ** 0.5 gives -0.0 at -0.0 everywhere; the others IEEE's sign everywhere; both streaming runs agree` in [`engines/polars/probes/zero_sign_morsels.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/zero_sign_morsels.py) - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `float32-zero-sign` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `float32-zero-sign` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `s-zero-sign-literal` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `zero-sign-arith` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `zero-sign-arith` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - in [`engines/polars/probes/zero_sign_morsels.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/zero_sign_morsels.py) run on 2.1.0 and 2.2.0: the same counts of negative zeros at every N, on both engines, but the version line


# strings


## polars-case: `to_uppercase`, `to_lowercase`: Rust's Unicode mappings


Engine: polars py-2.2.0; area: strings; status: no-finding; evidence: probe.


Verdict: `char_set: UTF8`, Rust's `str::to_uppercase`

Case mapping is Rust's `str::to_uppercase` and `to_lowercase`: full Unicode mappings, which can change the length (`ß` is `SS`, `İ` lowercases to `i̇`), with a final sigma (`ΣΑΣ` lowercases to `σας`). On ASCII they agree with the reference on every probe row.

The reference: [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper), [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower) with `char_set: UTF8`, a black box defined as Rust's `str::to_uppercase` (`Text.upper`); Lean evaluates them on ASCII only.

Options: `char_set`, `case_mapping`.

Rows of the choice tables: `str.case` `char_set` (string); `str.case` `case_mapping` (string).

Constructs: `str.to_uppercase`, `str.to_lowercase`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: upstream ledger [ST-10](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/spec-gaps.md#ST-10).

Provenance:

- 2026-11-18, source-reading, by D51 facts (C1 of the ruling on the raise sets)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/chunked_array/strings/case.rs#L45-L70> `to_lowercase_helper`: the ASCII prefix byte by byte, then each `char` through `char::to_lowercase`, with `Σ` alone read in its context (`map_uppercase_sigma`); `to_uppercase` is the same without the sigma rule. Polars inlines std's `str::to_lowercase` / `to_uppercase`, so the mapping is scalar by scalar and the Σ is the one context rule
- 2026-11-18, probe, by sverify_dev.case_tables (D51 facts, polars 2.1.0, macOS arm64)
  - in [`engines/polars/probes/case-tables.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/case-tables.json) every Unicode scalar value (without surrogates) through [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper) and [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower) alone: 1580 values for [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper) and 1488 for [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower); full mappings, and a final sigma (`lower('ΑΣ')` is `ας`); the context strings of `CONTEXT` are in the file's `context`
  - in [`engines/case-differences.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/case-differences.json) the values the three tier-1 engines map differently: 157 for [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper), 56 for [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower) (213 in all, none in both); Polars and Spark agree on every one-character string, so each is DuckDB's simple mapping against their full one, and the final sigma is a context rule apart from them
- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `String.str.to_uppercase()` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `String.str.to_lowercase()` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `case-unicode` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `String.str.to_uppercase()` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `String.str.to_lowercase()` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `case-unicode` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `String.str.to_lowercase()` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `String.str.to_lowercase()` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `String.str.to_uppercase()` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `String.str.to_uppercase()` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `case-unicode` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `case-unicode` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-concat: `concat_str`: NULL in, NULL out; `ignore_nulls=True` skips them


Engine: polars py-2.2.0; area: strings; status: no-finding; evidence: probe.


Verdict: `null_handling: ACCEPT_NULLS` by default; `IGNORE_NULLS` with the flag

`pl.concat_str(a, b)` and `a + b` are NULL when an input is NULL; `concat_str(..., ignore_nulls=True)` skips NULLs.

The reference: `str_concat` with `null_handling: ACCEPT_NULLS` (NULL in, NULL out); `IGNORE_NULLS` refused.

Options: `null_handling`.

Rows of the choice tables: `str.concat` `null_handling` (string).

Constructs: `concat_str`, `+`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `pl.concat_str(String, String)` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `concat-nulls` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `pl.concat_str(String, String)` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `concat-nulls` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `concat-nulls` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `concat-nulls` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `pl.concat_str(String, String)` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `pl.concat_str(String, String)` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-length: `len_chars` counts code points; `len_bytes` bytes


Engine: polars py-2.2.0; area: strings; status: no-finding; evidence: probe.


Verdict: `character_length` natively

`len_chars` counts code points (`e` with a combining accent is 2), as `character_length` does; `len_bytes` counts UTF-8 bytes. Both return `UInt32`.

The reference: `character_length` counts code points.

Options: `char_set`.

Constructs: `str.len_chars`, `str.len_bytes`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `String.str.len_chars()` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `len-chars-bytes` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `String.str.len_chars()` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `len-chars-bytes` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `String.str.len_chars()` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `String.str.len_chars()` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `len-chars-bytes` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `len-chars-bytes` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-match-functions: `starts_with`, `ends_with`, literal `replace_all`


Engine: polars py-2.2.0; area: strings; status: no-finding; evidence: probe.


Verdict: native, case-sensitive

`starts_with`, `ends_with`, `contains(literal=True)` and `replace_all(literal=True)` are case-sensitive and agree with the reference on every probe row (the empty prefix matches everything). Case-insensitive matching is a regex flag, `(?i)`.

The reference: `starts_with`, `ends_with`, [replace](../reference/sql.Dialect.md#sverify.sql.Dialect.replace) with `case_sensitivity: CASE_SENSITIVE`.

Options: `case_sensitivity`.

Rows of the choice tables: `str.match` `case_sensitivity` (string).

Constructs: `str.starts_with`, `str.ends_with`, `str.contains`, `str.replace_all`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `String.str.starts_with('a')` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `String.str.starts_with('')` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `String.str.ends_with('a')` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `String.str.ends_with('')` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `String.str.replace_all('a', 'xy', literal=True)` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `String.str.starts_with('a')` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `String.str.starts_with('')` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `String.str.ends_with('a')` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `String.str.ends_with('')` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `String.str.replace_all('a', 'xy', literal=True)` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `String.str.ends_with('')` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `String.str.ends_with('')` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `String.str.ends_with('a')` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `String.str.ends_with('a')` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `String.str.replace_all('a', 'xy', literal=True)` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `String.str.replace_all('a', 'xy', literal=True)` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `String.str.starts_with('')` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `String.str.starts_with('')` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `String.str.starts_with('a')` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `String.str.starts_with('a')` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-regex: Regexes are Rust's `regex` crate: no backreferences or lookaround, Unicode classes


Engine: polars py-2.2.0; area: strings; status: open; evidence: probe.


Verdict: `regex` crate syntax; `extract` is NULL without a match; `$1` in replacements

Patterns are the Rust `regex` crate's: no lookaround and no backreferences (both raise `ComputeError` when the query runs), `\d` and `\w` are Unicode (`\d` matches `٣`), POSIX classes are ASCII. An invalid pattern raises.

`str.extract(p, g)` is NULL where the pattern does not match or the group did not take part; DuckDB's `regexp_extract` gives `''` there. `replace_all` replaces every match, including empty ones (`b*` in `aaa` gives `-a-a-a-`), and its replacement names groups as `$1` or `${1}`; `\1` is literal. [replace](../reference/sql.Dialect.md#sverify.sql.Dialect.replace) replaces the first match.

On ASCII, `replace_all` agrees with `regexp_replace(…, 'g')` on the probe's patterns, and `extract` with `regexp_extract` wherever the pattern matches.

No upstream test pins the refusal of lookaround and backreferences, Unicode `\d` or empty-match replacement; they may change between versions.

Rendering of `regexp_extract` and `regexp_replace` (#2824 P4, P5, ruling 314): `str.extract(p, g).fill_null('')`, the reference's `''` where nothing matches or the group took no part; the replacement's `\0`…`\9` as `${0}`…`${9}`, `\\` as a backslash and `$` as `$$` (`rust_replacement`); NULL text gives NULL. A pattern with `\d`, `\w`, `\s` or `\b` raises on text that is not ASCII or holds a vertical tab (`Issue.nonAscii`), as the writers do. The reference's value on every probe text (ASCII, accents, combining marks, an emoji sequence, CJK, `$` and backslashes), for optional groups, empty matches and `g`.

The reference: `regexp_extract`, `regexp_replace` with a constant pattern (#50), RE2's syntax, which has no backreferences or lookaround either; a pattern that does not match extracts `''`. Lean evaluates the classes on ASCII only (`Text.classesDiffer`).

Options: `regex_dialect`, `case_sensitivity`, `non_ascii_text`.

Rows of the choice tables: `str.ascii` `non_ascii_text` (string).

Constructs: `str.contains`, `str.extract`, `str.replace`, `str.replace_all`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: issues [\#50](https://github.com/AlexanderNenninger/substrait-lean/issues/50).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `String.str.extract('^(a+)(b)?', 2)` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `String.str.extract('(a|ab)(c|bcd)?', 0)` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `String.str.extract('(a*)*', 1)` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `String.str.extract('x(?:a)(y)', 1)` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `String.str.extract('.$', 0)` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `String.str.extract('(b)', 1)` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `String.str.replace_all('a+', '-')` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `String.str.replace_all('b*', '-')` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `String.str.replace_all('$', '!')` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `regex-syntax` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `regex-invalid` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `regex-replace-refs` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `regex-extract-nomatch` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `String.str.extract('^(a+)(b)?', 2)` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `String.str.extract('(a|ab)(c|bcd)?', 0)` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `String.str.extract('(a*)*', 1)` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `String.str.extract('x(?:a)(y)', 1)` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `String.str.extract('.$', 0)` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `String.str.extract('(b)', 1)` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `String.str.replace_all('a+', '-')` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `String.str.replace_all('b*', '-')` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `String.str.replace_all('$', '!')` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `regex-syntax` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `regex-invalid` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `regex-replace-refs` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `regex-extract-nomatch` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, source-reading, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-utils/src/regex_cache.rs#L39-L51> patterns compile with regex::RegexBuilder (regex 1.13.1) - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/chunked_array/strings/extract.rs#L72-L92> extract: NULL on no match or a group that did not take part - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/chunked_array/strings/namespace.rs#L652-L654> replace_all: regex_replacen with n=0 (\$1 / \${1} groups, empty matches replaced) - 2026-11-04, docs, by characterization pipeline reverse pass - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.str.extract.html> regex crate syntax; null if the regex captures nothing - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.str.replace_all.html> \$ names a capture group; \$\$ for a literal \$ - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/namespaces/string/test_string.py#L1039-L1071> extract: no match → None (in-memory) - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/namespaces/string/test_string.py#L1328-L1384> replace_all: \$1 substitution; invalid regex raises ComputeError (in-memory) - 2026-11-29, probe, by Claude session for \#2824 (Polars R3, ruling 314), Polars 2.1.0 against Rel.eval - test `engines/polars/tests/test_polars_renderings.py::test_p4_p5_regex_rewrites` - The raise on text that is not ASCII is \#2858's: engines/polars/tests/test_polars_text_guards.py (#2857). - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `String.str.extract('(a*)*', 1)` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `String.str.extract('(a*)*', 1)` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `String.str.extract('(a|ab)(c|bcd)?', 0)` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `String.str.extract('(a|ab)(c|bcd)?', 0)` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `String.str.extract('(b)', 1)` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `String.str.extract('(b)', 1)` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `String.str.extract('.$', 0)` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `String.str.extract('.$', 0)` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `String.str.extract('^(a+)(b)?', 2)` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `String.str.extract('^(a+)(b)?', 2)` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `String.str.extract('x(?:a)(y)', 1)` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `String.str.extract('x(?:a)(y)', 1)` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `String.str.replace_all('$', '!')` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `String.str.replace_all('$', '!')` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `String.str.replace_all('a+', '-')` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `String.str.replace_all('a+', '-')` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `String.str.replace_all('b*', '-')` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `String.str.replace_all('b*', '-')` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `regex-extract-nomatch` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `regex-extract-nomatch` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `regex-invalid` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `regex-invalid` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `regex-replace-refs` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `regex-replace-refs` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `regex-syntax` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `regex-syntax` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - test `engines/polars/tests` sverify's Polars tests on 2.2.0, sverify's version gate lifted for the run: 568 of 570 pass, the 2 others being test_probe_polars's checks that probes.json and probes-streaming.json are 2.1.0's; all 570 pass on 2.1.0


## polars-reverse: `str.reverse` reverses grapheme clusters


Engine: polars py-2.2.0; area: strings; status: open; evidence: probe.


Verdict: graphemes, where the reference reverses code points

`str.reverse` reverses extended grapheme clusters (`unicode_reverse`): a letter keeps its combining accent (`e\u0301x` becomes `xe\u0301`) and a flag's two regional indicators stay together. It agrees with the reference on ASCII and on precomposed text.

Rendering of `reverse` (#2824 P8, ruling 314): by code points, as the reference, through `str.split('')` (code points), `list.reverse` and `list.join('')`, not `str.reverse`'s graphemes. Text that is not ASCII raises (`Issue.nonAscii`: engines reverse it differently), as the writers do.

The reference: `reverse` reverses the code points (`String.toList.reverse`), so a combining accent moves to the other side of its letter.

Options: `char_set`, `non_ascii_text`.

Rows of the choice tables: `str.ascii` `non_ascii_text` (string).

Constructs: `str.reverse`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `String.str.reverse()` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `reverse-graphemes` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, source-reading, by session brave-borg-41f7cc: Read at tag py-2.1.0 (commit 7f902bd3).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/chunked_array/strings/reverse.rs#L1-L9>
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `String.str.reverse()` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `reverse-graphemes` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, docs, by characterization pipeline reverse pass - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.str.reverse.html> example: 'man303ana' reverses to 'anañam', the combining tilde stays on its n - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/namespaces/string/test_string.py#L2164-L2181> test_string_reverse: 'man303ana' → 'anan303am' (grapheme clusters, in-memory) - 2026-11-29, probe, by Claude session for \#2824 (Polars R3, ruling 314), Polars 2.1.0 against Rel.eval - test `engines/polars/tests/test_polars_renderings.py::test_p8_reverse_by_code_points` - The raise on text that is not ASCII is \#2858's: engines/polars/tests/test_polars_text_guards.py (#2857). - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `String.str.reverse()` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `String.str.reverse()` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `reverse-graphemes` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `reverse-graphemes` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - test `engines/polars/tests` sverify's Polars tests on 2.2.0, sverify's version gate lifted for the run: 568 of 570 pass, the 2 others being test_probe_polars's checks that probes.json and probes-streaming.json are 2.1.0's; all 570 pass on 2.1.0


## polars-split-first: `str.split(t).list.first()`: the prefix before the leftmost `t`, characters for an empty `t`


Engine: polars py-2.2.0; area: strings; status: open; evidence: probe.


Verdict: `sverify_split_first` for `t ≠ ''`; for `t = ''` the first code point, NULL for `''`

`s.str.split(t).list.first()` is the part of `s` before the leftmost occurrence of `t`, or `s` where `t` does not occur, counted in characters on non-ASCII text, with `t` read literally (`.` and `*` are not patterns). A NULL `s` or `t` gives NULL.

An empty `t` splits `s` into its code points, so the first part is the first code point: `'abc'` gives `'a'`, `'日本'` `'日'`, `'😀a'` `'😀'`, `'éx'` written as the single code point U+00E9 gives `'é'` whole, and `'éx'` written as `e` followed by U+0301 (a combining acute) gives `'e'`: code points, not graphemes. An empty `s` gives NULL. That is `substr(s, 1, 1)` of the reference, which counts code points (`Text.substr`), and NULL for `''`.

The native call returns on every one of these inputs, an empty pattern included: it raises nowhere and gives a value or NULL (ruling 290's P6), so a lowering that evaluates it there and discards the value is safe.

The reference: `sverify_split_first(s, t)` (`Text.splitFirst`, ruling 286) is the prefix before the leftmost `t`, `s` where `t` does not occur, and `s` for an empty `t`. The two agree but for a string and an empty `t` (`Polars.splitExcepted`), which `Profile.polars` keeps as the reference's: the lowering writes `if t = '' then s else split` and never reaches the split there (ruling 290, `Polars.split_native_not_excepted`).

Constructs: `str.split`, `list.first`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-28, probe, by \#2586 session (polars 2.1.0, collect(engine='in-memory') and collect(engine='streaming'), 25 rows): Each row compared with a model of Text.splitFirst: non-ASCII text and needles, several and overlapping occurrences (the leftmost wins), a needle at the start, regex metacharacters, an absent needle, one longer than s, the empty s, the whole string, NULLs in either argument; 15 rows agree on both engines, and the two with an empty t differ. Eight more rows with an empty t (first characters of three and four bytes, U+00E9 as one code point, e followed by U+0301, one character, the empty s, a NULL s, a NULL t) compared with the first code point, NULL for '': 0 mismatches on both engines.
  - in [`engines/polars/probes/split_first.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/split_first.py)
- 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions.
  - in [`engines/polars/probes/split_first.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/split_first.py) run on 2.1.0 and 2.2.0: the same output but the version line


## polars-string-functions-missing: No `levenshtein`, digests, [repeat](../reference/sql.Dialect.md#sverify.sql.Dialect.repeat), `ascii` or `LIKE` on expressions


Engine: polars py-2.2.0; area: strings; status: open; evidence: probe.


Verdict: missing from `pl.Expr.str`

`pl.Expr.str` has no `levenshtein`, `md5`, `sha256`, [repeat](../reference/sql.Dialect.md#sverify.sql.Dialect.repeat), `ascii`, [like](../reference/sql.Dialect.md#sverify.sql.Dialect.like) or [ilike](../reference/sql.Dialect.md#sverify.sql.Dialect.ilike). `LIKE` exists in Polars's SQL interface; through expressions it is a regex (`str.contains`) with the pattern translated. `hash` is Polars's own hash, unrelated to the digests.

The docs are silent on SQL `LIKE` running as a regex: a docs gap.

Renderings of the missing `ascii` and [repeat](../reference/sql.Dialect.md#sverify.sql.Dialect.repeat) (#2824 P8, ruling 314): `ascii` is the first character's UTF-8 bytes (`str.slice(0, 1)`, `str.encode('hex')`, `str.to_integer(base=16)`) decoded to its code point, 0 for `''` (`first_code_point`); text that is not ASCII raises (`Issue.nonAscii`), as the writers do. [repeat](../reference/sql.Dialect.md#sverify.sql.Dialect.repeat) is `repeat_by` of the count, capped so that the product cannot pass `2³¹ - 1` bytes (a longer result raises), joined (`list.join('')`), `''` for a count below 1 and NULL for a NULL argument. The reference's value for ASCII text, and for [repeat](../reference/sql.Dialect.md#sverify.sql.Dialect.repeat) every probe text at counts NULL, -1, 0, 1 and 3.

The reference: Each is a Substrait function (or sverify's black box) the reference evaluates.

Options: [digests](../reference/io.Stored.md#sverify.io.Stored.digests).

Constructs: `levenshtein`, `md5`, `sha256`, [repeat](../reference/sql.Dialect.md#sverify.sql.Dialect.repeat), `ascii`, [like](../reference/sql.Dialect.md#sverify.sql.Dialect.like), [ilike](../reference/sql.Dialect.md#sverify.sql.Dialect.ilike).

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `string-functions-missing` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

The observation reads the Python API (`hasattr(pl.Expr.str, …)`), which both engines share.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `string-functions-missing` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, source-reading, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/src/polars/expr/string.py> the str namespace defines no levenshtein, md5, sha256, repeat, ascii, like or ilike - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-sql/src/sql_expr.rs#L719-L766> SQL LIKE/ILIKE: literal fast path, else regex (?s)/(?is) with % → .*, \_ → ., via str.contains - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/sql/test_strings.py#L210-L249> test_string_like: LIKE/ILIKE/~~/~~* patterns, regex metacharacters literal - 2026-11-29, probe, by Claude session for \#2824 (Polars R3, ruling 314), Polars 2.1.0 against Rel.eval - test `engines/polars/tests/test_polars_renderings.py::test_p8_ascii_repeat` - The raise on text that is not ASCII is \#2858's: engines/polars/tests/test_polars_text_guards.py (#2857). - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `slice` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `slice` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `string-functions-missing` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `string-functions-missing` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - test `engines/polars/tests` sverify's Polars tests on 2.2.0, sverify's version gate lifted for the run: 568 of 570 pass, the 2 others being test_probe_polars's checks that probes.json and probes-streaming.json are 2.1.0's; all 570 pass on 2.1.0


## polars-string-natives: Native forms of [replace](../reference/sql.Dialect.md#sverify.sql.Dialect.replace), `reverse`, `ascii` and [repeat](../reference/sql.Dialect.md#sverify.sql.Dialect.repeat); [replace](../reference/sql.Dialect.md#sverify.sql.Dialect.replace) takes no pattern per row


Engine: polars py-2.2.0; area: strings; status: no-finding; evidence: probe.


Verdict: exact with a non-empty literal pattern; the empty literal is folded to the string (D44); a pattern per row is refused by Polars

Polars has no `ascii` or [repeat](../reference/sql.Dialect.md#sverify.sql.Dialect.repeat) and reverses grapheme clusters (polars-string-functions-missing, polars-reverse), but these expressions give the reference's values. `str.replace_all(p, r, literal=True)` with a literal `p` replaces every occurrence as Python's `str.replace` does: the empty pattern matches at every character boundary (`-a-b-c-`), and `r` is taken literally (`\1` stays). `str.split("")` splits into code points (`split_chars`), so `list.reverse` and `list.join("")` reverse by code point. `str.slice(0, 1).str.encode("hex").str.to_integer(base=16)` is the first character's UTF-8 bytes as an integer, NULL for `''`, which decodes exactly to its code point. `repeat_by(n).list.join("")` is `s` repeated `n` times, `''` for `n` = 0, but `''` (not NULL) for a NULL `s`. A pattern per row is refused: `replace_all` with a column pattern raises `ComputeError: dynamic pattern length in 'str.replace' expressions is not supported yet` (a six-row frame once did not raise; 20,000 rows did, on both engines).

Rendering of [replace](../reference/sql.Dialect.md#sverify.sql.Dialect.replace) (#2824 P6, ruling 314): `str.replace_all(p, r, literal=True)` with the constant pattern; the empty pattern, which Polars matches at every character boundary, is folded to the string (D44); NULL text gives NULL. The reference's value for the empty, one-letter, two-letter, absent and multibyte patterns and the empty, one-letter and `$1` replacements.

The reference: `Text.replace` is `str.replace` for a non-empty pattern (an empty one matches nowhere, D44: the plan folds it to `s`, a constant fold and not a shim, so this fact's empty-pattern row is not used), `Text.reverse` reverses the code points, `Text.ascii` is the first code point (0 for `''`), `Text.repeatStr` repeats `n` times (`''` for `n` ≤ 0); NULL in, NULL out.

Options: `char_set`.

Constructs: `str.replace_all(literal=True)`, `str.split("")`, `str.encode("hex")`, `str.to_integer(base=16)`, `repeat_by`, `list.join`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: upstream ledger [ST-17](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/spec-gaps.md#ST-17).

Provenance:

- 2026-11-11, probe, by session brave-edison-d2a175 (#1270): Each test compares the expression with the Python it replaced on 4,000 strings of a, b, é, 日, e+U+0301, a flag's two regional indicators, %, \_, backslash, ., (, space, newline, A and É, with NULLs, on the streaming engine. The same checks on 20,000 rows ran on both engines with no mismatch. Polars 2.1.0 (Python), macOS arm64.
  - in [`engines/polars/tests/test_polars_natives.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/tests/test_polars_natives.py) test `engines/polars/tests/test_polars_natives.py::test_replace_of_a_literal_pattern_is_pythons`
  - in [`engines/polars/tests/test_polars_natives.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/tests/test_polars_natives.py) test `engines/polars/tests/test_polars_natives.py::test_reverse_and_ascii_are_by_code_point`
  - in [`engines/polars/tests/test_polars_natives.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/tests/test_polars_natives.py) test `engines/polars/tests/test_polars_natives.py::test_repeat_is_pythons`
- 2026-11-11, source-reading, by session brave-edison-d2a175 (#1270): Read at tag py-2.1.0 (commit 7f902bd3).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/dispatch/strings.rs#L703-L755> replace_all: a scalar pattern and value take replace_literal_all; a scalar pattern with a value per row, an escaped regex with NoExpand; a pattern per row bails out
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/chunked_array/strings/namespace.rs#L656-L689> replace_literal_all: Rust's `match_indices`, as `str.replace`
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/chunked_array/strings/split.rs#L156-L215> an empty separator splits into characters (`split_chars`)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/chunked_array/strings/namespace.rs#L347-L349> hex_encode: the string's UTF-8 bytes as hex
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/chunked_array/repeat_by.rs#L63-L80> repeat_by of strings and binaries
- 2026-11-29, probe, by Claude session for \#2824 (Polars R3, ruling 314), Polars 2.1.0 against Rel.eval
  - test `engines/polars/tests/test_polars_renderings.py::test_p6_replace`
- 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions.
  - probe `slice` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `slice` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)
  - test `engines/polars/tests` sverify's Polars tests on 2.2.0, sverify's version gate lifted for the run: 568 of 570 pass, the 2 others being test_probe_polars's checks that probes.json and probes-streaming.json are 2.1.0's; all 570 pass on 2.1.0


## polars-string-order: Strings sort by UTF-8 bytes; `False` before `True`


Engine: polars py-2.2.0; area: strings; status: no-finding; evidence: probe.


Verdict: code point order, no collation

Strings compare and sort by their UTF-8 bytes, which is code point order: `''` \< `B` \< `Z` \< `a` \< `b` \< `é`. Booleans sort `False` before `True`. NULLs first by default (polars-null-order).

The reference: Strings in code point order (Lean's `String` order); booleans `false < true`.

Constructs: `sort`, `<`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `sort-strings-bools` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

The observations' frames hold a few rows, which streaming runs as one-row morsels; the probes' 6000-row columns cover morsels of many rows.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `sort-strings-bools` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `sort-strings-bools` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `sort-strings-bools` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-strpos: `str.find`: a 0-based byte offset, NULL when absent


Engine: polars py-2.1.0; area: strings; status: open; evidence: probe.


Verdict: byte offset from 0; NULL where `strpos` is 0

`str.find(t)` returns the byte offset of the first match, from 0, or NULL when there is none: `find('héllo', 'l')` is 3 (the character position is 2), and `find('', 'a')` is NULL. The empty pattern is found at 0.

No upstream test pins byte offsets on non-ASCII text; it may change between versions.

The reference: `strpos(s, t)` is the 1-based character position of the first match, 0 when there is none (#209). A writer adds 1 and maps NULL to 0, and on text that is not ASCII it needs the character position (the bytes before the match are not the characters).

Options: `negative_start`, `string_positions`.

Rows of the choice tables: `str.match` `string_positions` (string).

Constructs: `str.find`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: superseded by [polars-strpos-2](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/polars-facts.md#polars-strpos-2).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `String.str.find('a', literal=True)` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `String.str.find('b', literal=True)` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `String.str.find('', literal=True)` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `find-bytes` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, source-reading, by session brave-borg-41f7cc: Read at tag py-2.1.0 (commit 7f902bd3).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/chunked_array/strings/namespace.rs#L455-L492>
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `String.str.find('a', literal=True)` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `String.str.find('b', literal=True)` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `String.str.find('', literal=True)` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `find-bytes` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, docs, by characterization pipeline reverse pass - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.str.find.html> 'Return the bytes offset of the first substring matching a pattern'; None when not found - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/namespaces/string/test_string.py#L335-L373> test_str_find: 0-based offsets and None on no match, ASCII only (in-memory); bytes vs characters not pinned - 2026-11-04, probe, by characterization pipeline reverse pass - LazyFrame({'s':\['héllo'\]}).select(str.find('l', literal=True)) on in-memory and streaming: 3


## polars-strpos-2: `str.find`: a 0-based character offset, NULL when absent


Engine: polars py-2.2.0; area: strings; status: open; evidence: probe.


Verdict: character offset from 0; NULL where `strpos` is 0

`str.find(t)` returns the character offset of the first match, from 0, or NULL when there is none, for a literal and for a regex pattern: `find('héllo', 'l')` is 2 and `find('日本語の本', '本')` is 1, where 2.1.0 gave the byte offsets 3 and 3 (polars-strpos). `find('', 'a')` is NULL, and the empty pattern is found at 0, the empty string included, as on 2.1.0.

The change is Polars \#31026 ('return char offsets in `Expr.str.find(_many)`'), a breaking change of 2.2.0; `bin.find` gives byte offsets now.

The reference: `strpos(s, t)` is the 1-based character position of the first match, 0 when there is none (#209). A writer adds 1 and maps NULL to 0; the offset is in characters, as the reference counts.

Options: `negative_start`, `string_positions`.

Rows of the choice tables: `str.match` `string_positions` (string).

Constructs: `str.find`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: supersedes [polars-strpos](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/polars-facts.md#polars-strpos).

Provenance:

- 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: `find-bytes` (`str.find` of 'héllo', 'hello', 'xyz', '') is (2, 0), (2, 0), (None, 0), (None, 0) on 2.2.0, (3, 0) for 'héllo' on 2.1.0.
  - probe `find-bytes` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)
  - probe `find-bytes` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - `pl.LazyFrame({'s': ['héllo', 'hello', 'xyz', '', None, '日本語の本', 'aé']}).select(str.find('l', literal=True), str.find('l'), str.find('', literal=True), str.find('本', literal=True), str.find('é.'), str.find('q', literal=True)) on in-memory and streaming` gives `2.2.0, both engines: (2, 2, 0, None, 1, None), (2, 2, 0, None, None, None), (None, None, 0, None, None, None), (None, None, 0, None, None, None), (None, None, None, None, None, None), (None, None, 0, 1, None, None), (None, None, 0, None, None, None); 2.1.0 gave 3 for 'héllo' and 3 for '本' in '日本語の本'`
- 2026-11-30, docs, by Claude session for \#2900 (Polars 2.2.0 facts)
  - <https://github.com/pola-rs/polars/releases/tag/py-2.2.0> Breaking changes: 'Add Expr.bin.find(\_many), and return char offsets in Expr.str.find(\_many) (#31026)'


## polars-substring: `str.slice`: 0-based, negative offsets from the end


Engine: polars py-2.2.0; area: strings; status: no-finding; evidence: probe.


Verdict: [substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring) with `negative_start: WRAP_FROM_END`, offset - 1

`str.slice(offset, length)` counts characters (code points) from 0; a negative offset counts from the end, and the part before the start is cut off (`slice(-10, 7)` of `hello` is `he`). An offset past the end gives `''`. A length of NULL takes the rest; a negative length is refused (`InvalidOperationError`, cast to `u64`).

With the offset shifted by one for positive starts, it matches Substrait's [substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring) with `WRAP_FROM_END` on every probe row.

The reference: `substring(s, start, length)`, 1-based, `negative_start: WRAP_FROM_END` (#209); offsets outside `[-2³², 2³²)` raise (#336).

Options: `negative_start`, `string_positions`.

Rows of the choice tables: `str.sub` `negative_start` (string); `str.sub` `string_positions` (string).

Constructs: `str.slice`, `str.head`, `str.tail`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: issues [\#209](https://github.com/AlexanderNenninger/substrait-lean/issues/209), [\#336](https://github.com/AlexanderNenninger/substrait-lean/issues/336).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `String.str.slice(0, 2)` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `String.str.slice(1, 2)` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `String.str.slice(-2, 5)` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `String.str.slice(-10, 3)` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `String.str.slice(5, 1)` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `slice` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `slice-negative-length` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `String.str.slice(0, 2)` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `String.str.slice(1, 2)` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `String.str.slice(-2, 5)` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `String.str.slice(-10, 3)` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `String.str.slice(5, 1)` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `slice` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `slice-negative-length` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-29, probe, by substr session (polars 2.1.0, in-memory and streaming): `str.slice(o, n)` against `Text.substrWrap(s, o + 1 if o >= 0 else o, n)` (`Polars.sliceT`): 450 rows, 0 mismatches, over offsets from -n - 2 to 2 and lengths 0, 1, 2, 4, 7 and none, on '', 'a', 'ab', 'abcdef', 'héllo', 'e' followed by U+0301 and 'x', CJK text, a flag emoji and NULL. The pad-and-slice composition for [substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring) with `LEFT_OF_BEGINNING`: 558 rows against `Text.substr`, 0 mismatches, a start of -2^31 included; [repeat](../reference/sql.Dialect.md#sverify.sql.Dialect.repeat) and `+` of strings are NULL where an operand is. - in [`engines/polars/probes/substr_pad_slice.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/substr_pad_slice.py) - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `String.str.slice(-10, 3)` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `String.str.slice(-10, 3)` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `String.str.slice(-2, 5)` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `String.str.slice(-2, 5)` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `String.str.slice(0, 2)` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `String.str.slice(0, 2)` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `String.str.slice(1, 2)` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `String.str.slice(1, 2)` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `String.str.slice(5, 1)` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `String.str.slice(5, 1)` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `slice` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `slice` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `slice-negative-length` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `slice-negative-length` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - in [`engines/polars/probes/substr_pad_slice.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/substr_pad_slice.py) run on 2.1.0 and 2.2.0: the same output but the version line


## polars-substring-range: `str.slice` takes any 64-bit offset


Engine: polars py-2.2.0; area: strings; status: open; evidence: probe.


Verdict: computes for offsets past 32 bits; a negative length raises

No offset makes `str.slice` raise: an offset of 2⁴⁰ gives `''`, and `slice(-2⁴⁰, 2⁴¹)` the whole string. A negative length raises (`InvalidOperationError`): the length is cast to `UInt64` strictly.

The docs are silent on out-of-range offsets and a negative length raising: a docs gap.

No upstream test pins offsets as large as 2⁴⁰; it may change between versions.

The reference: `substring_range`: offsets outside `[-2³², 2³²)` raise (#336), as DuckDB does (duckdb-substring-range).

Options: `substring_range`.

Rows of the choice tables: `str.sub` `substring_range` (string).

Constructs: `str.slice`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: issues [\#336](https://github.com/AlexanderNenninger/substrait-lean/issues/336).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `substring-huge` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

The observations' frames hold a few rows, which streaming runs as one-row morsels; the probes' 6000-row columns cover morsels of many rows.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `substring-huge` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, source-reading, by characterization pipeline reverse pass: Corrected the description: it said no offset or length makes `str.slice` raise. A negative length raises (namespace.rs#L915-L922, pinned by test_string.py#L59-L61); the claim holds for offsets. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/chunked_array/strings/namespace.rs#L915-L922> offset cast to Int64; length strict-cast to UInt64, so a negative length raises - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/chunked_array/strings/substring.rs#L172-L206> offset \>= len gives ''; a negative offset before the start is clamped with saturating arithmetic; never raises - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/namespaces/string/test_string.py#L30-L61> test_str_slice_expr: negative offsets; str.slice(0, -1) raises InvalidOperationError (in-memory) - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/namespaces/string/test_string.py#L225-L238> test_str_slice_multibyte: offsets outside the string clip (in-memory) - 2026-11-04, probe, by characterization pipeline reverse pass - LazyFrame({'s':\['abc'\]}).select(str.slice(0, -1)) raises InvalidOperationError (conversion from i32 to u64 failed) on in-memory and streaming - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `slice` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `slice` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `substring-huge` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `substring-huge` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-trim: `strip_chars()` trims Unicode whitespace; with characters, those


Engine: polars py-2.2.0; area: strings; status: open; evidence: probe.


Verdict: `btrim(s, ' ')` natively; the default trims all whitespace

`strip_chars()` with no argument is Rust's `str::trim`, every Unicode whitespace character (tab, newline, no-break space, em space). With characters it trims those: `strip_chars(' ')` is `btrim(s, ' ')` on every probe row.

The docs are silent on whitespace meaning Unicode's `White_Space`: a docs gap.

No upstream test pins non-ASCII whitespace; it may change between versions.

Rendering of [trim](../reference/sql.Dialect.md#sverify.sql.Dialect.trim), `ltrim` and `rtrim` of a character set (#2824 P7, ruling 314): `strip_chars`, `strip_chars_start` or `strip_chars_end` of the set where it is not NULL, and NULL where it is (Polars trims whitespace for a NULL set). The reference's value for the NULL, empty, space, two-letter and multibyte sets.

The reference: `btrim(s)` trims spaces only; `btrim(s, chars)` the given characters.

Constructs: `str.strip_chars`, `str.strip_chars_start`, `str.strip_chars_end`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `String.str.strip_chars(' ')` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `strip-whitespace` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, source-reading, by session brave-borg-41f7cc: Read at tag py-2.1.0 (commit 7f902bd3).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/chunked_array/strings/strip.rs#L55-L70>
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `String.str.strip_chars(' ')` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `strip-whitespace` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, docs, by characterization pipeline reverse pass - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.str.strip_chars.html> None strips 'all leading and trailing whitespace'; silent on Unicode whitespace (docs gap) - <https://doc.rust-lang.org/std/primitive.str.html#method.trim> str::trim: Unicode White_Space - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/namespaces/string/test_string.py#L699-L708> test_str_strip_chars: tab and space stripped; character sets (ASCII only, in-memory) - 2026-11-29, probe, by Claude session for \#2824 (Polars R3, ruling 314), Polars 2.1.0 against Rel.eval - test `engines/polars/tests/test_polars_renderings.py::test_p7_trim_of_a_character_set` - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `String.str.strip_chars(' ')` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `String.str.strip_chars(' ')` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `strip-whitespace` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `strip-whitespace` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - test `engines/polars/tests` sverify's Polars tests on 2.2.0, sverify's version gate lifted for the run: 568 of 570 pass, the 2 others being test_probe_polars's checks that probes.json and probes-streaming.json are 2.1.0's; all 570 pass on 2.1.0


# temporal


## polars-calendar-range: Calendar parts and truncations agree with the reference from 0001 to 9999


Engine: polars 2.2.0; area: temporal; status: shimmed; evidence: probe.


Verdict: native in 0001-01-01 … 9999-12-31 on Datetime("us"); the translation raises outside

At 0001-01-01, the leap days 0004-02-29, 1600-02-29 and 2000-02-29, 1900-02-28 and 1900-03-01 (1900 is not a leap year), both sides of the Gregorian switch (1582-10-04 and 1582-10-15, ten days apart in history and eleven in the proleptic calendar) and 9999-12-31, each at 23:59:59.999999, the engine gives the proleptic Gregorian values `core/Sverify/Core/Time.lean`'s `#guard`s give: 0001-01-01 is a Monday (its own week), the week of 9999-12-31 starts 9999-12-27, its ISO week is 52 and its weekday Friday.

sverify's translation reads timestamps as `Datetime("us")` (`polars_engine.US`). `Datetime("ns")` covers only 1677 … 2262 and is never used for the reference's timestamps.

The reference: D32: the reference's timestamps are 0001-01-01 00:00:00 to 9999-12-31 23:59:59.999999 (`Time.tsMin`, `Time.tsMax`); [date_part](../reference/sql.Dialect.md#sverify.sql.Dialect.date_part), truncation to a week or longer, `date_bin`, `strftime` and adding months raise outside them (`Issue.overflow`), and the writers guard, since the engine computes there.

Constructs: `dt.truncate`, `dt.year`, `dt.quarter`, `dt.month`, `dt.week`, `dt.day`, `dt.weekday`, `dt.ordinal_day`.

Settings: `{"engine": "streaming", "timestamp type": "Datetime(\"us\")"}`.

Provenance:

- 2026-11-08, probe, by D32 probe (session youthful-margulis), polars 2.1.0, macOS arm64: Columns: date_trunc week, month, quarter, year; year, quarter, month, ISO week, day, dow (Sunday 0), doy.
  - `dt.truncate('1w'|'1mo'|'1q'|'1y'), dt.year, dt.quarter, dt.month, dt.week, dt.day, dt.weekday() % 7, dt.ordinal_day on Datetime('us'), streaming at 0001-01-01 23:59:59.999999` gives `["0001-01-01", "0001-01-01", "0001-01-01", "0001-01-01", 1, 1, 1, 1, 1, 1, 1]`
  - `dt.truncate('1w'|'1mo'|'1q'|'1y'), dt.year, dt.quarter, dt.month, dt.week, dt.day, dt.weekday() % 7, dt.ordinal_day on Datetime('us'), streaming at 0004-02-29 23:59:59.999999` gives `["0004-02-23", "0004-02-01", "0004-01-01", "0004-01-01", 4, 1, 2, 9, 29, 0, 60]`
  - `dt.truncate('1w'|'1mo'|'1q'|'1y'), dt.year, dt.quarter, dt.month, dt.week, dt.day, dt.weekday() % 7, dt.ordinal_day on Datetime('us'), streaming at 1582-10-04 23:59:59.999999` gives `["1582-10-04", "1582-10-01", "1582-10-01", "1582-01-01", 1582, 4, 10, 40, 4, 1, 277]`
  - `dt.truncate('1w'|'1mo'|'1q'|'1y'), dt.year, dt.quarter, dt.month, dt.week, dt.day, dt.weekday() % 7, dt.ordinal_day on Datetime('us'), streaming at 1582-10-15 23:59:59.999999` gives `["1582-10-11", "1582-10-01", "1582-10-01", "1582-01-01", 1582, 4, 10, 41, 15, 5, 288]`
  - `dt.truncate('1w'|'1mo'|'1q'|'1y'), dt.year, dt.quarter, dt.month, dt.week, dt.day, dt.weekday() % 7, dt.ordinal_day on Datetime('us'), streaming at 1600-02-29 23:59:59.999999` gives `["1600-02-28", "1600-02-01", "1600-01-01", "1600-01-01", 1600, 1, 2, 9, 29, 2, 60]`
  - `dt.truncate('1w'|'1mo'|'1q'|'1y'), dt.year, dt.quarter, dt.month, dt.week, dt.day, dt.weekday() % 7, dt.ordinal_day on Datetime('us'), streaming at 1900-02-28 23:59:59.999999` gives `["1900-02-26", "1900-02-01", "1900-01-01", "1900-01-01", 1900, 1, 2, 9, 28, 3, 59]`
  - `dt.truncate('1w'|'1mo'|'1q'|'1y'), dt.year, dt.quarter, dt.month, dt.week, dt.day, dt.weekday() % 7, dt.ordinal_day on Datetime('us'), streaming at 1900-03-01 23:59:59.999999` gives `["1900-02-26", "1900-03-01", "1900-01-01", "1900-01-01", 1900, 1, 3, 9, 1, 4, 60]`
  - `dt.truncate('1w'|'1mo'|'1q'|'1y'), dt.year, dt.quarter, dt.month, dt.week, dt.day, dt.weekday() % 7, dt.ordinal_day on Datetime('us'), streaming at 2000-02-29 23:59:59.999999` gives `["2000-02-28", "2000-02-01", "2000-01-01", "2000-01-01", 2000, 1, 2, 9, 29, 2, 60]`
  - `dt.truncate('1w'|'1mo'|'1q'|'1y'), dt.year, dt.quarter, dt.month, dt.week, dt.day, dt.weekday() % 7, dt.ordinal_day on Datetime('us'), streaming at 9999-12-31 23:59:59.999999` gives `["9999-12-27", "9999-12-01", "9999-10-01", "9999-01-01", 9999, 4, 12, 52, 31, 5, 365]`
  - test `python/tests/test_time.py::test_d32_probe_points`
- 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions.
  - probe `strftime` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `strftime` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-date-days: A date's physical value is its days since 1970-01-01


Engine: polars py-2.2.0; area: temporal; status: no-finding; evidence: probe.


Verdict: native

`to_physical()` of a Date is its count of days since 1970-01-01 (Int32): the difference of two, as `polars_engine` writes `date_diff`, is the reference's on 0001-01-01, 9999-12-31 and across 1970 (−3652058, 3652058, −1); NULL in, NULL out.

The reference: `BinFn.dateDiff`: the difference of the two dates' day numbers.

Constructs: `Date.to_physical`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-08, probe, by sverify_dev.probe_polars (session lowerings-271, \#271): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; the probe strings; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python) on macOS arm64.
  - probe `date-physical-diff` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-08, probe, by sverify_dev.probe_polars -diff (session lowerings-271, \#271): `--diff`: the streaming engine gives what the in-memory one gives, one row at a time and on a column of several morsels.
  - probe `date-physical-diff` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json)
- 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions.
  - probe `date-physical-diff` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `date-physical-diff` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-date-parts: Date parts: ISO weeks, weekday 1-7, floor before 1970


Engine: polars py-2.2.0; area: temporal; status: no-finding; evidence: probe.


Verdict: ISO week and year; Monday is 1; parts and epoch floor

`week` is the ISO week and `iso_year` its year (2024-12-30 is week 1 of 2025; 2021-01-03 is week 53 of 2020); `weekday` runs from Monday 1 to Sunday 7; `millisecond` and `microsecond` are the fraction of the second in those units.

Before 1970 parts floor: 1969-12-31 23:59:59.5 has `second` 59, `microsecond` 500000, `epoch('s')` -1, and `truncate('1s')` goes down to 23:59:59. `truncate('1w')` goes to Monday, `'1mo'`, `'1q'`, `'1y'` to the first day.

The translation's rendering of the time bucket (`date_bin`) is `us - (us - origin) % k` in integer microseconds, a floor since Polars's `%` takes the divisor's sign, and raises outside the reference's timestamps.

The reference: [date_part](../reference/sql.Dialect.md#sverify.sql.Dialect.date_part) and [date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc) (`Time.lean`): ISO weeks, Monday-based `isodow`, flooring before the epoch; their range is open in the reference.

Options: `week_numbering`.

Constructs: `dt.year`, `dt.iso_year`, `dt.week`, `dt.weekday`, `dt.ordinal_day`, `dt.quarter`, `dt.epoch`, `dt.second`, `dt.truncate`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: issues [\#2824](https://github.com/AlexanderNenninger/substrait-lean/issues/2824).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `date-parts` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `before-epoch` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `truncate-units` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `date-diff` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

The observations' frames hold a few rows, which streaming runs as one-row morsels; the probes' 6000-row columns cover morsels of many rows.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `date-parts` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `before-epoch` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `truncate-units` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `date-diff` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `before-epoch` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `before-epoch` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `date-diff` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `date-diff` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `date-parts` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `date-parts` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `truncate-units` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `truncate-units` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - 2026-12-05, probe, by session quantile-2983 (#2824, ruling 314) - in [`engines/polars/tests/test_polars_renderings.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/tests/test_polars_renderings.py) test_a_bucket_floors_before_the_epoch_too: the ends of the reference's timestamps, instants either side of the epoch and of a 15-minute boundary, and NULL, at 1 s, 15 min and 1 day, equal the reference.


## polars-date-range: Dates past 9999 and before year 1; out-of-range days panic


Engine: polars py-2.2.0; area: temporal; status: open; evidence: probe.


Verdict: no `date_range` limit; `Int32` days beyond chrono's range panic

Date arithmetic is not limited to 0001-01-01 … 9999-12-31: one day before 0001-01-01 is 0000-12-31 and one after 9999-12-31 is +10000-01-01; timestamps (microseconds) reach year 12736 and beyond.

A date is an `Int32` of days, wider than chrono's `NaiveDate` (about ±262 000 years). Casting such a day count to `Date` succeeds, `dt.year()` of it is NULL, and turning it into text or a Python value panics (`PanicException: out-of-range date`, PL-2).

A `Datetime` with a time zone adds a `Duration` on its physical `Int64` (UTC) and keeps the zone, the same addition as a naive timestamp, so it has no `date_range` limit either: Europe/Berlin 9999-12-31 12:00 plus a day is +10000-01-01 12:00 CET, and 0001-01-01 12:00 minus a day is 0000-12-31 12:00 LMT. `dt.offset_by` with months works in local time and crosses both bounds the same way.

The docs are silent on chrono's range and the panic: a docs gap.

No upstream test pins the panic (PL-2) or 0000-12-31; it may change between versions.

The reference: `date_range`: date arithmetic raises outside 0001-01-01 … 9999-12-31 (#251).

Options: `date_range`, `raise_set`.

Rows of the choice tables: `time.arith` `date_range` (date, timestamp, timestamp_tz).

Constructs: `+`, `-`, `dt.offset_by`, `cast`.

Settings: `{"engine": ["streaming", "in-memory"]}`.

See: upstream ledger [PL-2](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/upstream-bugs.md#PL-2); issues [\#251](https://github.com/AlexanderNenninger/substrait-lean/issues/251).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `date-range` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `date-physical-range` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `timestamp-range` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, source-reading, by session brave-borg-41f7cc: Read at tag py-2.1.0 (commit 7f902bd3).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-arrow/src/temporal_conversions.rs#L43-L47>
- 2026-11-04, source-reading, by characterization pipeline round 2 (temporal): Read at tag py-2.1.0 (commit 7f902bd3).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/series/implementations/datetime.rs#L107-L139> `Datetime(tu, tz)` ± `Duration`: `Int64` arithmetic, then `into_datetime(tu, tz)`
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/utils/supertype.rs#L393-L405> `Duration` with a zoned or naive `Datetime`: the `Datetime`
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-time/src/offset_by.rs#L30-L63> `offset_by` on a zoned `Datetime` adds through `Duration::add` with the zone
- 2026-11-04, manual-repro, by characterization pipeline round 2 (temporal): Polars 2.1.0 (Python) from the project's environment, macOS arm64, `POLARS_MAX_THREADS=2`; each `LazyFrame` collected with `engine="in-memory"` and `engine="streaming"`.
  - Datetime('us', 'Europe/Berlin') column \[9999-12-31 12:00, 0001-01-01 12:00\]: + pl.duration(days=1) gives years 10000 and 1, - pl.duration(days=1) years 9999 and 0, dt.offset_by('1mo') +10000-01-31 and 0001-02-01, dt.offset_by('-1mo') 9999-11-30 and 0000-12-01, on both engines
- 2026-11-04, source-reading, by characterization pipeline reverse pass
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/series/implementations/date.rs#L102-L134> Date ± Duration: cast to Datetime(us), Int64 arithmetic, cast back; no range check
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-time/src/chunkedarray/kernels.rs#L38-L53> to_temporal_unit: date32_to_datetime_opt, None becomes NULL (date_to_year at L106-L112)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/temporal/date.rs#L35-L49> Date to text calls the panicking date32_to_date
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://docs.pola.rs/api/python/stable/reference/api/polars.datatypes.Date.html> a 32-bit signed integer of days since 1970-01-01; silent on chrono's range and the panic (docs gap)
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/namespaces/temporal/test_datetime.py#L1570-L1580> test_out_of_range_date_year_11991: cast(-96465659 → Date).dt.year() is None (in-memory)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/series/test_item.py#L44-L48> date(9999,12,31).offset_by('1d') builds a date past 9999; item() raises Python's ValueError (Python \>= 3.14 only)
- 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions.
  - probe `date-physical-range` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `date-physical-range` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)
  - probe `date-range` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `date-range` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)
  - probe `timestamp-range` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `timestamp-range` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-datetime-zone: `dt.offset_by` on a zoned `Datetime` follows the column's time zone


Engine: polars 2.2.0; area: temporal; status: no-finding; evidence: probe.


Verdict: a day added across a DST change keeps the wall clock of the column's zone

`Datetime("us", "UTC")` 2024-03-30 11:00, converted to Europe/Berlin and offset by `1d`, is 2024-03-31 10:00 UTC: the day is a calendar day of the column's zone (CET to CEST), not 24 hours. Calendar arithmetic on an instant depends on the zone the column carries, which a plan does not state.

The reference: `Kind.timeTz` is refused: the reference's calendar arithmetic on instants would need a time zone the plan does not carry.

Constructs: `dt.offset_by`, `dt.convert_time_zone`.

Settings: `{"engine": "streaming"}`.

Provenance:

- 2026-11-08, probe, by \#1166 restatement probe (session youthful-margulis), polars 2.1.0, macOS arm64
  - `pl.LazyFrame({'t': [datetime(2024, 3, 30, 11)]}).select(pl.col('t').dt.replace_time_zone('UTC').dt.convert_time_zone('Europe/Berlin').dt.offset_by('1d').dt.convert_time_zone('UTC')).collect(engine='streaming')` gives `2024-03-31 10:00:00+00:00`
- 2026-11-30, manual-repro, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: The same output on 2.2.0 as on 2.1.0.
  - the repros of this fact's earlier provenance, rerun on 2.1.0 and on 2.2.0 by one script, in memory and streaming where the fact says so


## polars-instant-conversion: `dt.replace_time_zone('UTC')` and `dt.replace_time_zone(None)` keep the wall clock of a UTC instant


Engine: polars 2.2.0; area: temporal; status: no-finding; evidence: probe.


Verdict: a naive Datetime becomes the UTC instant of the same microseconds, and back

`replace_time_zone('UTC')` of a naive `Datetime("us")` gives `Datetime("us", "UTC")` with the same epoch microseconds (including year 1 and NULL), and `replace_time_zone(None)` of that gives the naive timestamp back: both directions at UTC, which has no DST, so no gap or overlap arises.

The reference: `UnFn.atUtc` (D53) returns its argument; Polars gives it natively.

Constructs: `dt.replace_time_zone`, `dt.epoch`.

Provenance:

- 2026-11-19, probe, by sverify_dev.probe_polars (polars 2.1.0, macOS arm64; \#1725)
  - `(lambda s: (s.dt.replace_time_zone('UTC').dtype, s.dt.replace_time_zone('UTC').dt.epoch('us').to_list(), s.dt.replace_time_zone('UTC').dt.replace_time_zone(None).to_list(), s.dt.epoch('us').to_list()))(df(x=[dt.datetime(2024, 3, 31, 2, 30), dt.datetime(1, 1, 1), None]).to_series())` gives `(Datetime(time_unit='us', time_zone='UTC'), [1711852200000000, -62135596800000000, None], [datetime.datetime(2024, 3, 31, 2, 30), datetime.datetime(1, 1, 1, 0, 0), None], [1711852200000000, -62135596800000000, None])`
- 2026-11-30, manual-repro, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: The same output on 2.2.0 as on 2.1.0.
  - the repros of this fact's earlier provenance, rerun on 2.1.0 and on 2.2.0 by one script, in memory and streaming where the fact says so


## polars-int-to-time: An Int64 of nanoseconds casts to the time of day it counts


Engine: polars py-2.2.0; area: temporal; status: no-finding; evidence: probe.


Verdict: native

`cast(pl.Time)` of an Int64 is the time of day with that many nanoseconds (0, 1000 and 86399999999000 give 00:00:00, 00:00:00.000001 and 23:59:59.999999, and `to_physical` gives the count back); NULL in, NULL out. `polars_engine` feeds it `ts % 86400000000 * 1000`, always in range.

The reference: `UnFn.timeOfDay`: the microseconds since midnight, `Time.timeOfDay`.

Constructs: `cast(pl.Time)`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-08, probe, by sverify_dev.probe_polars (session lowerings-271, \#271): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; the probe strings; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python) on macOS arm64.
  - probe `int-to-time` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-08, probe, by sverify_dev.probe_polars -diff (session lowerings-271, \#271): `--diff`: the streaming engine gives what the in-memory one gives, one row at a time and on a column of several morsels.
  - probe `int-to-time` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json)
- 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions.
  - probe `int-to-time` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `int-to-time` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-month-arith: `offset_by('1mo')` clamps to the month's end


Engine: polars py-2.2.0; area: temporal; status: no-finding; evidence: probe.


Verdict: end-of-month clamping

Adding months keeps the day where it exists and otherwise takes the month's last day: 2024-01-31 plus a month is 2024-02-29, 2024-02-29 plus a year is 2025-02-28, 2023-03-31 minus a month is 2023-02-28. `pl.duration` has no months; calendar steps go through `offset_by`.

The reference: Adding months keeps the day of month, or takes the month's last day where it is shorter (`Time.addMonths`: 2024-01-31 + 1 month is 2024-02-29).

Options: `date_range`.

Constructs: `dt.offset_by`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `date-month-arith` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

The observations' frames hold a few rows, which streaming runs as one-row morsels; the probes' 6000-row columns cover morsels of many rows.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `date-month-arith` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `date-month-arith` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `date-month-arith` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-strftime: `strftime` is chrono's format


Engine: polars py-2.2.0; area: temporal; status: open; evidence: probe.


Verdict: chrono's specifiers: `%.f` milliseconds here, `%U` Sunday weeks

`dt.strftime` uses chrono's specifiers: `%j` the day of the year, `%a` the short weekday, `%U` the week with weeks starting Sunday, `%V` the ISO week; `%.f` printed `.600` for 600 000 µs (the shortest of 3, 6 or 9 digits).

No upstream test pins this; it may change between versions.

The reference: `strftime` is opaque in the reference (`time.part`); DuckDB's specifiers are its own.

Options: `cast_formatting`.

Constructs: `dt.strftime`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `strftime` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

The observations' frames hold a few rows, which streaming runs as one-row morsels; the probes' 6000-row columns cover morsels of many rows.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `strftime` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, source-reading, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/temporal/datetime.rs#L47-L81> strftime: chrono StrftimeItems + format_with_items (chrono 0.4.45) - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/temporal/date.rs#L35-L49> Date: the same, via date32_to_date - 2026-11-04, docs, by characterization pipeline reverse pass - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.dt.strftime.html> refers to chrono's strftime table - <https://docs.rs/chrono/0.4.45/chrono/format/strftime/index.html> %j, %a, %U, %V; %.f chooses 3, 6 or 9 digits - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `strftime` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `strftime` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-temporal-errors: `TIME + duration` unsupported; DST gaps and invalid dates raise


Engine: polars py-2.2.0; area: temporal; status: open; evidence: probe.


Verdict: raises where the reference refuses or computes

`time + duration` is refused ([SchemaError](../reference/errors.SchemaError.md#sverify.errors.SchemaError), no supertype). `replace_time_zone` raises on a local time in a DST gap (`non_existent='null'` gives NULL). `str.to_date` raises on an invalid date such as 2024-02-30 and, with `strict=False`, gives NULL; it accepts `2024-2-3` for `%Y-%m-%d`.

Months only exist in `dt.offset_by` (`pl.duration` has none), and `offset_by` accepts `Date` and `Datetime`: on a `Time` column it raises `InvalidOperationError` (`expected Date or Datetime, got time`). `Time ± Duration` finds no supertype, so `TIME ± INTERVAL` with or without months is refused when the plan is resolved.

The docs are silent on `time + duration` being refused and `2024-2-3` parsing: a docs gap.

No upstream test pins `time + duration`, `offset_by` on `Time`, `2024-02-30` or `2024-2-3`; they may change between versions.

The reference: `TIME ± INTERVAL` is refused (`time_interval_months`); time zones are outside the model.

Options: `time_interval_months`, `time_zones`, `cast_parsing`.

Rows of the choice tables: `time.arith` `time_interval_months` (time).

Constructs: `+`, `dt.replace_time_zone`, `str.to_date`.

Settings: `{"engine": ["streaming", "in-memory"]}`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `time-plus-duration` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `tz-nonexistent` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `str-to-date` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, source-reading, by characterization pipeline round 2 (temporal): Read at tag py-2.1.0 (commit 7f902bd3).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-plan/src/plans/aexpr/schema.rs#L694-L715> `+` of `Time` and `Duration` asks for their supertype
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-plan/src/plans/aexpr/schema.rs#L627-L635> `-` the same
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/utils/supertype.rs#L360-L407> the supertypes of `Time` and of `Duration`: none for the pair
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-time/src/offset_by.rs#L58-L63> `offset_by`: `Date` or `Datetime`, else `InvalidOperation`
- 2026-11-04, manual-repro, by characterization pipeline round 2 (temporal): Polars 2.1.0 (Python) from the project's environment, macOS arm64, `POLARS_MAX_THREADS=2`; each `LazyFrame` collected with `engine="in-memory"` and `engine="streaming"`.
  - Time column \[23:00\]: pl.col('t') + pl.duration(hours=2) raises SchemaError (failed to determine supertype of time and duration\[μs\]); pl.col('t').dt.offset_by('1mo') raises InvalidOperationError (expected Date or Datetime, got time)
- 2026-11-04, source-reading, by characterization pipeline reverse pass
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/temporal/string/mod.rs#L205-L240> str.to_date: fast parser, then chrono NaiveDate::parse_from_str (accepts 2024-2-3, rejects 2024-02-30); failure NULL, raised under strict
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.dt.replace_time_zone.html> non_existent: 'raise' (default) or 'null'
  - <https://docs.pola.rs/api/python/stable/reference/functions/api/polars.duration.html> weeks … nanoseconds; no months
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/datatypes/test_temporal.py#L1268-L1277> replace_time_zone non_existent='null' gives None in the DST gap (in-memory)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/namespaces/test_strptime.py#L124-L140> to_date strict=False gives None, strict=True raises (in-memory)
- 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions.
  - probe `str-to-date` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `str-to-date` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)
  - probe `time-plus-duration` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `time-plus-duration` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)
  - probe `tz-nonexistent` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `tz-nonexistent` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-timestamp-unit: Timestamps are microseconds by default; nanoseconds reach 2262


Engine: polars py-2.2.0; area: temporal; status: no-finding; evidence: probe.


Verdict: `Datetime('us')`; `ns` casts fail past 2262-04-11

A Python `datetime` becomes `Datetime('us')`. `Datetime('ns')` holds 1677-09-21 … 2262-04-11; a cast to it outside that range raises (`InvalidOperationError`) unless `strict=False`.

The reference: `precision_timestamp` at 0, 3, 6, 9 (#323); the reference's timestamps are microseconds.

Options: `timestamp_precision`.

Constructs: `Datetime`, `cast`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: issues [\#323](https://github.com/AlexanderNenninger/substrait-lean/issues/323).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `timestamp-unit` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

The default unit is the frame's, set when it is built, before any engine runs; the cast to `Datetime('ns')` and its overflow ran on both.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `timestamp-unit` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `timestamp-unit` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `timestamp-unit` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-ts-narrow-floor: Narrowing a Datetime cast floors


Engine: polars py-2.2.0; area: temporal; status: no-finding; evidence: probe.


Verdict: floor, as the reference

`cast(pl.Datetime("ms"))` of a `Datetime("us")`, and `cast(pl.Datetime("us"))` of a `Datetime("ns")`, floor the count: -1 us is -1000 us at ms, -1 ns and -1500 ns are -1 us and -2 us. The in-memory and the streaming engine agree.

The reference: D61: a cast to a coarser precision floors on the timeline ([date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc)); from nanoseconds it is the floor of the count divided by 1000.

Options: `timestamp_precision`.

Constructs: `cast`, `Datetime`.

See: issues [\#323](https://github.com/AlexanderNenninger/substrait-lean/issues/323).

Provenance:

- 2026-11-19, probe, by worker 5, \#323 (D61), 2026-11-19: Polars 2.1.0 (Python), collected with engine="in-memory" and engine="streaming".
  - `pl.Series([-1,-1001]).cast(Datetime('us')).cast(Datetime('ms')).dt.timestamp('us')` gives `[-1000, -2000]`
  - `pl.Series([-1,-1001,-1500]).cast(Datetime('ns')).cast(Datetime('us')).dt.timestamp('us')` gives `[-1, -2, -2]`
- 2026-11-30, manual-repro, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: The same output on 2.2.0 as on 2.1.0.
  - the repros of this fact's earlier provenance, rerun on 2.1.0 and on 2.2.0 by one script, in memory and streaming where the fact says so


## polars-ts-units-compare-coarse: A comparison of two Datetime units casts to the coarser


Engine: polars py-2.2.0; area: temporal; status: deviation; evidence: probe.


Verdict: truncates the finer side

`Datetime("ms") == Datetime("us")` casts both sides to the coarser unit: 1.5 s as ms equals 1.5005 s as us (PL-18). DuckDB compares the same pair on the timeline and gives false.

This is why a scan widens a coarser unit to microseconds once, before any operation sees two units.

The reference: D61: scans read s and ms as microseconds; a microsecond and a nanosecond timestamp meet only through a written cast.

Options: `timestamp_precision`.

Constructs: `==`, `<`, `Datetime`.

See: upstream ledger [PL-18](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/upstream-bugs.md#PL-18); issues [\#323](https://github.com/AlexanderNenninger/substrait-lean/issues/323).

Provenance:

- 2026-11-19, probe, by worker 5, \#323 (D61), 2026-11-19: Polars 2.1.0 (Python). DuckDB 2.0.0 for `select m=u, m<u` over `TIMESTAMP_MS '1970-01-01 00:00:01.5'` and `TIMESTAMP '1970-01-01 00:00:01.5005'`: (false, true).
  - `DataFrame({m: 1500 as Datetime('ms'), u: 1500500 as Datetime('us')}).select(m == u, m < u)` gives `(True, False)`
- 2026-11-30, manual-repro, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: The same output on 2.2.0 as on 2.1.0.
  - the repros of this fact's earlier provenance, rerun on 2.1.0 and on 2.2.0 by one script, in memory and streaming where the fact says so


## polars-ts-us-to-ns-range: Widening a timestamp to nanoseconds raises outside 64 bits


Engine: polars py-2.2.0; area: temporal; status: no-finding; evidence: probe.


Verdict: raises, as the reference

A cast from microseconds to nanoseconds multiplies by 1000 and raises (`InvalidOperationError`) when the count leaves 64 bits: counts -9223372036854775 and 9223372036854775 give -9223372036854775000 and 9223372036854775000, one past either end raises. The streaming engine agrees.

The reference: D61: a cast from microseconds to nanoseconds raises `overflow` when the result leaves 64 bits.

Options: `timestamp_precision`.

Constructs: `CAST`, `TIMESTAMP_NS`, `Datetime`.

See: issues [\#323](https://github.com/AlexanderNenninger/substrait-lean/issues/323).

Provenance:

- 2026-11-19, probe, by worker 5, \#323 (D61), 2026-11-19: Probed at both ends and one past each.
  - `us count 9223372036854775 / 9223372036854776, -9223372036854775 / -9223372036854776 cast to nanoseconds` gives `ok, ERR InvalidOperationError, ok, ERR InvalidOperationError`
- 2026-11-30, manual-repro, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: The same output on 2.2.0 as on 2.1.0.
  - the repros of this fact's earlier provenance, rerun on 2.1.0 and on 2.2.0 by one script, in memory and streaming where the fact says so


## polars-ts-widen-wraps: Widening a Datetime of huge counts to microseconds wraps


Engine: polars py-2.2.0; area: temporal; status: deviation; evidence: probe.


Verdict: wraps where DuckDB raises

Casting an Arrow `timestamp[s]` holding 2^62 (read as `Datetime("ms")`) to `Datetime("us")` multiplies by 1000 without a check: the count wraps (PL-19). DuckDB raises `ConversionException` ("Could not convert Timestamp(S) to Timestamp(US)"). Inside 0001..9999 (D32) nothing wraps.

A scan that widens s and ms to microseconds needs a range check on Polars.

The reference: D61: s and ms are read as microseconds, exactly; D32 bounds the years.

Options: `timestamp_precision`.

Constructs: `cast`, `Datetime`.

See: upstream ledger [PL-19](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/upstream-bugs.md#PL-19); issues [\#323](https://github.com/AlexanderNenninger/substrait-lean/issues/323).

Provenance:

- 2026-11-19, probe, by worker 5, \#323 (D61), 2026-11-19: Polars 2.1.0 (Python). DuckDB 2.0.0: `ConversionException` on the same table.
  - `pl.from_arrow(pa.table({x: pa.array([2**62], pa.timestamp('s'))})).select(pl.col('x').cast(pl.Datetime('us')))` gives `[datetime(1970, 1, 1, 0, 0)]`
- 2026-11-30, manual-repro, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: The same output on 2.2.0 as on 2.1.0.
  - the repros of this fact's earlier provenance, rerun on 2.1.0 and on 2.2.0 by one script, in memory and streaming where the fact says so


# casts


## polars-cast-decimal-timestamp-text: Casts of a decimal and a datetime to a string


Engine: polars py-2.2.0; area: casts; status: open; evidence: probe.


Verdict: the scale's digits with a leading zero; datetimes always print six fraction digits

A Decimal(p, s) casts to its integer part (at least one digit), a `.` and s fraction digits, with `-` for a negative (`10.50`, `-0.05`, `0.00`, scale 0 `12`). When precision equals scale the integer part is `0` (`-0.500`), where DuckDB prints `-.500`.

A Datetime(us) casts to `YYYY-MM-DD HH:MM:SS.ffffff` with all six fraction digits, also when they are zero (`2024-01-05 09:30:00.000000`, `…00.250000`), where DuckDB and Spark trim trailing zeros.

The reference: Open (#346): a reference text for decimals and timestamps is not decided; this records what Polars gives.

Constructs: `CAST`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: issues [\#346](https://github.com/AlexanderNenninger/substrait-lean/issues/346).

Provenance:

- 2026-11-21, probe, by session worker 5 (#346), polars 2.1.0 Python package: Re-run under `collect(engine="streaming")` on the decimals (`10.50`, `-0.05`, `0.00`, `-0.500`, `0.500`, `0.05`, `12`) and read by reviewer 2 on the datetimes: the same text.
  - `pl.DataFrame({'d': [Decimal('10.50'), Decimal('-0.05'), Decimal('0.00')]}, schema={'d': pl.Decimal(10, 2)}).select(pl.col('d').cast(pl.String))` gives `10.50, -0.05, 0.00`
  - `pl.Decimal(3, 3) of -0.5 and 0.5, pl.Decimal(4, 2) of 0.05, pl.Decimal(10, 0) of 12, cast to pl.String` gives `-0.500, 0.500, 0.05, 12`
  - `pl.DataFrame({'t': [datetime(2024,1,5,9,30), datetime(2024,1,5,9,30,0,250000), datetime(2024,1,5,9,30,0,123456)]}).select(pl.col('t').cast(pl.String))` gives `2024-01-05 09:30:00.000000, 2024-01-05 09:30:00.250000, 2024-01-05 09:30:00.123456`
- 2026-11-30, manual-repro, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: The same output on 2.2.0 as on 2.1.0.
  - the repros of this fact's earlier provenance, rerun on 2.1.0 and on 2.2.0 by one script, in memory and streaming where the fact says so


## polars-cast-double-to-int: Double to integer: truncates; out of range raises or is NULL


Engine: polars py-2.2.0; area: casts; status: no-finding; evidence: probe.


Verdict: `float_to_int: TRUNCATE`; `strict` raises, `strict=False` NULL; `wrap_numerical` saturates

A cast from `Float64` to an integer truncates toward zero (2.7 is 2, -2.7 is -2). A value out of the target's range, ±inf or NaN raises with `strict=True` (the default, `InvalidOperationError`) and is NULL with `strict=False`.

`wrap_numerical=True` saturates for doubles (1e19 is 127 in `Int8`, -1e19 is -128, NaN is 0, Rust's `as`), where it wraps for integers (polars-cast-int).

The reference: `float_to_int: TRUNCATE` (#209); `cast_failure` as the cast states, `THROW_EXCEPTION` for `UNSPECIFIED`.

Options: [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int), `cast_failure`.

Rows of the choice tables: [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) (any); `cast.num` [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) (any); `cast_failure` (any).

Constructs: `cast`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: upstream ledger [ST-6](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/spec-gaps.md#ST-6); issues [\#209](https://github.com/AlexanderNenninger/substrait-lean/issues/209).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `cast-double-to-int` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `cast-double-to-int-strict` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `cast-double-to-int-wrap` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `cast-decimal-to-int` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

The observations' frames hold a few rows, which streaming runs as one-row morsels; the probes' 6000-row columns cover morsels of many rows.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `cast-double-to-int` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `cast-double-to-int-strict` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `cast-double-to-int-wrap` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `cast-decimal-to-int` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `cast-decimal-to-int` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `cast-decimal-to-int` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `cast-double-to-int` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `cast-double-to-int` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `cast-double-to-int-strict` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `cast-double-to-int-strict` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `cast-double-to-int-wrap` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `cast-double-to-int-wrap` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-cast-int: Integer to a narrower integer or decimal: raises, NULL, or wraps


Engine: polars py-2.2.0; area: casts; status: no-finding; evidence: probe.


Verdict: `strict` raises, `strict=False` NULL, `wrap_numerical` wraps

A cast to a narrower integer that does not fit raises with `strict=True`, is NULL with `strict=False`, and wraps with `wrap_numerical=True` (300 is 44 in `Int8`). A cast to a decimal too narrow for it raises or is NULL the same way. A decimal to an integer truncates.

The reference: `cast_failure`: `THROW_EXCEPTION` or `RETURN_NULL`, as the cast states.

Options: `cast_failure`.

Rows of the choice tables: `cast_failure` (any).

Constructs: `cast`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `cast-int-narrow` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `cast-int-narrow-strict` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `cast-int-to-decimal-overflow` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `cast-decimal-to-int` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

The observations' frames hold a few rows, which streaming runs as one-row morsels; the probes' 6000-row columns cover morsels of many rows.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `cast-int-narrow` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `cast-int-narrow-strict` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `cast-int-to-decimal-overflow` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `cast-decimal-to-int` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `cast-decimal-to-int` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `cast-decimal-to-int` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `cast-int-narrow` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `cast-int-narrow` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `cast-int-narrow-strict` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `cast-int-narrow-strict` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `cast-int-to-decimal-overflow` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `cast-int-to-decimal-overflow` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-cast-string: Casts from and to strings


Engine: polars py-2.2.0; area: casts; status: open; evidence: probe.


Verdict: strict parsing; shortest round-trip for doubles; no string → bool or date

Text to an integer accepts an optional sign and digits only (`2`, `3.0`, `1e2`, `0x10` fail); text to a double accepts `nan`, `inf`, `-Infinity`, `.5`, `5.` and rounds `1e400` to inf. Failures raise with `strict=True` and are NULL with `strict=False`.

A double becomes its shortest round-trip text, with an exponent at 1e16 (`1e+16`) and at 1e-7 (`1e-7`), without one at 1e15 and 1e-5, `-0.0`, `inf` and `NaN`. Booleans become `true` and `false`; integers and doubles become booleans by `!= 0` (NaN is true).

Text to `Boolean` or to `Date` is refused (`InvalidOperationError`); `str.to_date` parses dates.

The docs are silent on the text forms that parse, how a double prints and text to `Boolean` being refused: a docs gap.

No upstream test pins the rejected forms, `nan`/`inf` parsing or the double's text format; they may change between versions.

The reference: Casts to and from strings follow the reference's `cast` rules; `cast_failure` as stated.

Options: `cast_parsing`, `cast_formatting`, `cast_failure`.

Rows of the choice tables: `cast_failure` (any).

Constructs: `cast`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `cast-string-to-int` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `cast-string-to-double` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `cast-double-to-string` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `cast-bool` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `cast-string-to-bool` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `cast-string-to-date` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

The observations' frames hold a few rows, which streaming runs as one-row morsels; the probes' 6000-row columns cover morsels of many rows.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `cast-string-to-int` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `cast-string-to-double` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `cast-double-to-string` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `cast-bool` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `cast-string-to-bool` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `cast-string-to-date` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, source-reading, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/cast/binary_to.rs#L20-L68> integers: atoi_simd::parse::\<\_, true, true\> (0.18.1), sign and digits; doubles: fast_float2::parse (0.2.4) - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/cast/binview_to.rs#L66-L84> unparsable text becomes NULL; strict mode raises on the new NULLs - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/cast/primitive_to.rs#L64-L86> double to text: zmij 1.0.23 shortest round-trip - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/cast/boolean_to.rs#L39-L43> Boolean to text: true/false (the doc comments at L38 and mod.rs L379 say 1/0) - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/cast/mod.rs#L555-L601> text to Date bails (removed in 2.0); number to Boolean is != 0; no text arm for Boolean, so it bails - 2026-11-04, docs, by characterization pipeline reverse pass - <https://docs.pola.rs/releases/upgrade/2/> 'Remove casts from string to temporal types': cast(pl.Date) of text raises, use str.to_date (docs/source/releases/upgrade/2.md L1357-L1390) - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.cast.html> states strict/non-strict only; silent on accepted text formats, float text format and text to Boolean - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/test_cast.py#L39-L88> test_leading_plus_zero_int/uint/float: sign and leading zeros accepted, '-.5', '0.', '+.5' parse; eager Series.cast (in-memory) - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/datatypes/test_temporal.py#L2676-L2698> test_string_to_temporal_cast_unsupported: text to Date/Datetime/Time raises InvalidOperationError (in-memory) - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `cast-bool` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `cast-bool` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `cast-double-to-string` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `cast-double-to-string` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `cast-string-to-bool` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `cast-string-to-bool` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `cast-string-to-date` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `cast-string-to-date` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `cast-string-to-double` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `cast-string-to-double` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `cast-string-to-int` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `cast-string-to-int` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-cast-to-double: Integer to double and double to float round to nearest


Engine: polars py-2.2.0; area: casts; status: no-finding; evidence: probe.


Verdict: round to nearest even; overflow to ±inf

`Int64` to `Float64` rounds to the nearest double (2⁵³ + 1 is 2⁵³). `Float64` to `Float32` rounds to the nearest float, overflows to inf and underflows to 0.

The reference: The conversions between integers and doubles are opaque constants with proved properties (`core/Sverify/Core/Conversions.lean`), the same in every profile; `fp32` arithmetic is refused until \#417.

Options: `fp32`.

Rows of the choice tables: `fp32` (fp32).

Constructs: `cast`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: issues [\#417](https://github.com/AlexanderNenninger/substrait-lean/issues/417).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `cast-int-to-double` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `cast-double-to-float` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

The observations' frames hold a few rows, which streaming runs as one-row morsels; the probes' 6000-row columns cover morsels of many rows.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `cast-int-to-double` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `cast-double-to-float` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `cast-double-to-float` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `cast-double-to-float` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `cast-int-to-double` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `cast-int-to-double` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-struct-cast-by-name: A cast between struct types pairs the fields by name when no field narrows; a reorder with a narrowing field raises


Engine: polars py-2.1.0; area: casts; status: open; evidence: probe.


Verdict: Polars pairs struct-cast fields by name where no field narrows, and raises a name mismatch on a reorder that narrows.

Polars casts a struct column to another struct dtype by field name. A reordered target takes each value from the field of its name (`{a: 100000, b: 1}` to `Struct(b: Int32, a: Int32)` is `{b: 1, a: 100000}`), a target field the source lacks is NULL, a source field the target lacks is dropped, and a nested struct is paired the same way at every level. A renamed target (`Struct(x, y)` of a source `(a, b)`) has no matching name: every field is NULL, with no error, where DuckDB refuses the cast (binder error: no matching member) and Spark pairs by position. A field that does not fit raises (`InvalidOperationError: conversion from i32 to i16 failed in column 'a'`). A reorder pairs by name only where every field keeps or widens its type: when a reordered target narrows any field, Polars raises `structs field name mismatch: a vs b` even where every value fits (`{a: i64, b: i64}` to `Struct(b: Int32, a: Int32)`), at every nesting level, and the same narrowing in the source's order succeeds (PL-21). The narrowing path is positional. A list of structs is cast the same way: `List(Struct(a: Int32, b: Int16))` to `List(Struct(b: Int32, a: Int32))` is `[{b: 1, a: 100000}]`, and the narrowing target raises the conversion error.

Same behaviour as DuckDB's (`duckdb-struct-cast-by-name`) for reorder, missing, extra and nested fields; the engines differ on a rename (DuckDB error, Polars NULLs) and Spark differs on everything (`spark-struct-cast-by-position`).

The reference: The core's struct kind carries no field names; a struct cast is refused at 1.0 (ruling 186) and a cast of a list of structs between the same field kinds is the identity, refused by \#2376.

Constructs: `CAST`.

Settings: `{"engine": ["streaming"]}`.

See: upstream ledger [PL-21](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/upstream-bugs.md#PL-21); issues [\#2376](https://github.com/AlexanderNenninger/substrait-lean/issues/2376); superseded by [polars-struct-cast-by-name-2](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/polars-facts.md#polars-struct-cast-by-name-2).

Provenance:

- 2026-11-22, probe, by session for \#2376, polars 2.1.0 (Python) on macOS arm64, `collect(engine="streaming")`
  - `pl.DataFrame({'s': [{'a': 100000, 'b': 1}]}, schema={'s': Struct({'a': Int32, 'b': Int16})}).lazy().select(pl.col('s').cast(Struct({'b': Int32, 'a': Int32})))` gives `[{'b': 1, 'a': 100000}]`
  - `... .cast(Struct({'x': Int32, 'y': Int32}))` gives `[{'x': None, 'y': None}]`
  - `... .cast(Struct({'b': Int16, 'a': Int16}))` InvalidOperationError: conversion from `i32` to `i16` failed in column 'a' for 1 out of 1 values: \[100000\]
  - `... .cast(Struct({'a': Int32, 'b': Int16, 'c': Int32}))` gives `[{'a': 100000, 'b': 1, 'c': None}]`
  - `... .cast(Struct({'a': Int32}))` gives `[{'a': 100000}]`
  - `{'a': 1, 'b': {'c': 2, 'd': 3}} cast to Struct({'b': Struct({'d': Int32, 'c': Int32}), 'a': Int32})` gives `[{'b': {'d': 3, 'c': 2}, 'a': 1}]`
  - `{'a': 1, 'b': 1} (Int64, Int64) cast to Struct({'b': Int32, 'a': Int32})` gives `InvalidOperationError: structs field name mismatch: a vs b`
  - `{'a': 1, 'b': 1} (Int64, Int64) cast to Struct({'a': Int32, 'b': Int32})` gives `[{'a': 1, 'b': 1}]`
  - `{'a': 1, 'b': 1} (Int32, Int16) cast to Struct({'b': Int64, 'a': Int64})` gives `[{'b': 1, 'a': 1}]`
  - `{'a': 1, 'b': {'c': 1, 'd': 1}} (Int64 inside) cast to Struct({'a': Int32, 'b': Struct({'d': Int32, 'c': Int32})})` gives `InvalidOperationError: structs field name mismatch: c vs d`
  - `[{'a': 100000, 'b': 1}] List(Struct(a Int32, b Int16)) cast to List(Struct(b Int32, a Int32))` gives `[[{'b': 1, 'a': 100000}]]`
  - `... cast to List(Struct(b Int16, a Int16))` InvalidOperationError: conversion from `i32` to `i16` failed in column 'a'


## polars-struct-cast-by-name-2: A cast between struct types needs the same field names in the same order; any other target raises


Engine: polars py-2.2.0; area: casts; status: open; evidence: probe.


Verdict: Polars casts a struct only to the same field names in the same order, field by field, and raises otherwise.

On 2.2.0 a struct cast pairs fields by position and requires the target's field names in the source's order and the same number of fields, at every nesting level and inside a list. A reordered target raises `structs field name mismatch: a vs b`, whether or not a field narrows: `{a: 100000, b: 1}` to `Struct(b: Int32, a: Int32)` and to `Struct(b: Int64, a: Int64)`, a nested reorder, and `List(Struct(a: Int32, b: Int16))` to `List(Struct(b: Int32, a: Int32))`. A renamed target (`Struct(x, y)` of `(a, b)`) raises `a vs x`. A target with a field more or less raises `structs do not have the same number of fields: 2 vs 3` (`2 vs 1`). A target in the source's order casts each field: a widening succeeds, and a value that does not fit raises `conversion from i32 to i16 failed in column 'a'`.

On 2.1.0 (polars-struct-cast-by-name) Polars paired by name: a reorder took each value from the field of its name, a missing field was NULL, an extra one dropped, and a rename gave NULLs. The change is Polars \#30538 ('make strict struct casts in expressions match `Series.cast`').

DuckDB pairs by name (`duckdb-struct-cast-by-name`) and Spark by position (`spark-struct-cast-by-position`); Polars 2.2.0 now refuses every target that the two would read differently.

The reference: The core's struct kind carries no field names; a struct cast is refused at 1.0 (ruling 186) and a cast of a list of structs between the same field kinds is the identity, refused by \#2376.

Constructs: `CAST`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: issues [\#2376](https://github.com/AlexanderNenninger/substrait-lean/issues/2376); supersedes [polars-struct-cast-by-name](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/polars-facts.md#polars-struct-cast-by-name).

Provenance:

- 2026-11-30, manual-repro, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64
  - `the twelve struct casts of polars-struct-cast-by-name's provenance (reorder, rename, extra and missing fields, narrowing in order and reordered, nested, Int64 reorder, same order, list of structs), in-memory and streaming` gives `2.2.0, both engines: every reorder, rename and nested reorder raises 'structs field name mismatch'; a field more or less raises 'structs do not have the same number of fields'; the narrowing cast in order raises the i32 to i16 conversion error; the same-order cast gives [{'a': 1, 'b': 1}]. 2.1.0 paired by name: [{'b': 1, 'a': 100000}], [{'x': None, 'y': None}], [{'a': 100000, 'b': 1, 'c': None}], [{'a': 100000}]`
  - `docs/upstream/bugs/PL-21.json's repro` gives `2.2.0: the Int64 reorder raises 'structs field name mismatch: a vs b' as the narrowing reorder does; the Int32 cast in the source's order gives {1,2}. 2.1.0: the Int64 reorder gave {2,1}`
- 2026-11-30, docs, by Claude session for \#2900 (Polars 2.2.0 facts)
  - <https://github.com/pola-rs/polars/releases/tag/py-2.2.0> Bug fixes: 'Make strict struct casts in expressions match `Series.cast` (#30538)'


## polars-ulp-casts: Integer and decimal to Float64 and Float32: correctly rounded


Engine: polars py-2.2.0; area: casts; status: no-finding; evidence: probe.


Verdict: ≤ 0.5 ulp: Int64, Int128 and Decimal to Float64 and Float32

Int64 and Int128 to Float64 and Float32 are Rust `as` casts (through `num_traits`), which round to nearest, ties to even: ≤ 0.5 ulp, also above 2^53 and for 128-bit values.

Decimal to Float64 divides once when the unscaled value is at most 2^53 and the scale at most 22, and otherwise formats `<unscaled>e-<scale>` and parses it with Rust's correctly rounded parser; Decimal to Float32 rounds the Float64 again unless it sits exactly on a binary32 midpoint, then parses. Both correctly rounded.

Observed, 3 000 values each: 0 off the correctly rounded value for Int64, Int128 (to ±2^126) and Decimal(18, 6), (18, 17), (38, 10), (38, 30), (38, 2), to Float64 and Float32. Platform-independent. DuckDB 2.0.0's HUGEINT cast misses by up to 0.625 ulp where Polars's Int128 cast is exact on the same values; DuckDB 2.0.1's is exact too (duckdb-ulp-casts).

The reference: Casts of integers and decimals to doubles round once to nearest, ties to even (Lean's `Float.ofInt`, `Float.ofScientific`).

Options: `fp32`.

Constructs: `cast(pl.Float64)`, `cast(pl.Float32)`.

Settings: `{"engine": "streaming", "platform": "macOS arm64"}`.

Provenance:

- 2026-11-04, source-reading, by characterization pipeline round 5 (ulp bounds)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/cast/mod.rs#L889-L890> Int64 to Float32, Float64: primitive_to_primitive_dyn
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/cast/mod.rs#L917> Int128 to Float64
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/cast/primitive_to.rs#L295-L306> primitive_as_primitive: `as`
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/cast/mod.rs#L1005-L1011> Decimal to Float32, Float64: dec128_to_f32, dec128_to_f64
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/decimal.rs#L559-L594> dec128_to_f64: one exact division or parse_dec128; dec128_to_f32 checks the midpoint
  - <https://doc.rust-lang.org/reference/expressions/operator-expr.html#numeric-cast> int to float `as`: rounds to nearest, ties to even
- 2026-11-04, probe, by characterization pipeline round 5 (ulp bounds): Probe script ulp_probe.py (session scratchpad, not in the repository), run from python/ as `uv run --with mpmath python ulp_probe.py --n 3000 --seed 1 --out ulp.json`: about 3 000 inputs per operation and type, random and hard cases, against mpmath at 256 bits. 'bad' counts results that differ from the correctly rounded value; the max is in ulps of the result type at the exact value's binade. DuckDB runs on a table loaded from Parquet, Polars on a LazyFrame with collect(engine='streaming'), so the column kernels run. DuckDB 2.0.0 and Polars 2.1.0 (Python wheels), macOS 26.6 arm64, Python 3.12.11, mpmath 1.3.0.

Elementwise kernels are shared by the streaming and in-memory engines (polars-elem-rounding, polars-double-scalar-divisor); the probe collects with engine='streaming' on 3 000-row frames, so morsels hold more than one row and the literal paths run. - pl.LazyFrame({'x': ints}, schema={'x': pl.Int64}).select(pl.col('x').cast(pl.Float64), …cast(pl.Float32)).collect(engine='streaming'): max 0.5000 / 0.49999 ulp, 0 of 3 000 off. The same for Int128 (±2^126): 0.5000 / 0.49998, 0 off. - pl.Series(decimals, dtype=pl.Decimal(p, s)).cast(…) for (18,6), (18,17), (38,10), (38,30), (38,2): max ≤ 0.49997 (Float64), ≤ 0.5000 (Float32) ulp, 0 off for each. - 2026-11-30, manual-repro, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: 500 values each of `Int64`, `Int128` and five `Decimal` types cast to `Float64` and `Float32`: within 0.5 ulp, none off, on both versions. - the repros of this fact's earlier provenance, rerun on 2.1.0 and on 2.2.0 by one script, in memory and streaming where the fact says so


# nulls


## polars-is-null: `is_null` is the reference's for doubles, integers and strings


Engine: polars py-2.2.0; area: nulls; status: no-finding; evidence: probe.


Verdict: native

`is_null()` is true exactly for NULL, on Float64 (NaN is not NULL), Int64 and String.

The reference: `UnFn.isNull`: true for NULL, false for every other value.

Constructs: `is_null`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-08, probe, by sverify_dev.probe_polars (session lowerings-271, \#271): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; the probe strings; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python) on macOS arm64.
  - probe `Float64.is_null()` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `Int64.is_null()` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `String.is_null()` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-08, probe, by sverify_dev.probe_polars -diff (session lowerings-271, \#271): `--diff`: the streaming engine gives what the in-memory one gives, one row at a time and on a column of several morsels.
  - probe `Float64.is_null()` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json)
  - probe `Int64.is_null()` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json)
  - probe `String.is_null()` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json)
- 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions.
  - probe `Float64.is_null()` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `Float64.is_null()` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)
  - probe `Int64.is_null()` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `Int64.is_null()` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)
  - probe `String.is_null()` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `String.is_null()` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-kleene: Boolean logic is Kleene's; `all` and `any` skip NULLs by default


Engine: polars py-2.2.0; area: nulls; status: no-finding; evidence: probe.


Verdict: three-valued `&`, `|`, `~`; `all(ignore_nulls=False)` is Kleene's

`&`, `|` and `~` follow three-valued logic (`False & NULL` is False, `True | NULL` is True, `True & NULL` is NULL). `all()` and `any()` skip NULLs (`all(True, NULL)` is True); with `ignore_nulls=False` they are Kleene's (`all(True, NULL)` is NULL).

The reference: `and`, `or`, `not` are Kleene's; `bool_and` and `bool_or` skip NULLs as aggregates do.

Options: `three_valued_logic`.

Constructs: `&`, `|`, `~`, `all`, `any`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `kleene` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `any-all-nulls` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

The observations' frames hold a few rows, which streaming runs as one-row morsels; the probes' 6000-row columns cover morsels of many rows.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `kleene` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `any-all-nulls` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `any-all-nulls` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `any-all-nulls` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `kleene` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `kleene` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-nan-is-null: `IS NULL`, `NOT`, `AND` and `OR` of a NaN: value-blind


Engine: polars py-2.2.0; area: nulls; status: no-finding; evidence: probe.


Verdict: `NaN IS NULL` is false; `NOT`, `AND` and `OR` over it give the reference's booleans

`x IS NULL` of a NaN is false, as of every other double, and `NOT`, `AND` and `OR` over it read only that boolean: none of them compares, orders or shows the NaN (ruling 331, as ruling 305 for the zero's sign). So the scopes of `nan_equality`, `nan_order` and `nan_kind` leave out these value-blind functions (`Ctor.valueBlind`).

The reference: `UnFn.isNull`: true only of NULL; `not`, `and3`, `or3` on booleans (`core/Sverify/Core/Expr.lean`).

Options: `nan_equality`, `nan_order`, `nan_kind`.

Rows of the choice tables: `cmp` `nan_equality` (fp64); `cmp` `nan_order` (fp64).

See: issues [\#2824](https://github.com/AlexanderNenninger/substrait-lean/issues/2824).

Provenance:

- 2026-11-30, probe, by session parity-2539 (ruling 331, V2): Polars 2.1.0 (Python), streaming engine, macOS arm64.
  - `pl.LazyFrame({'x': [nan, -nan, None, 1.0]}).select(x, x.is_null(), ~x.is_null(), x.is_null() & True, x.is_null() | False).collect(engine='streaming')` gives `[[NaN, false, true, false, false], [NaN, false, true, false, false], [None, true, false, true, true], [1.0, false, true, false, false]]`
- 2026-12-05, probe, by Claude session for \#2900 (Polars 2.2 profile): polars 2.2.0 from PyPI, macOS arm64: Polars 2.2.0 gives what 2.1.0 gave.
  - `pl.LazyFrame({'x': [nan, -nan, None, 1.0]}).select(x, x.is_null(), ~x.is_null(), x.is_null() & True, x.is_null() | False).collect(engine='streaming')` gives `[(nan, False, True, False, False), (nan, False, True, False, False), (None, True, False, True, True), (1.0, False, True, False, False)]`


## polars-null-keys: NULL keys: one group; joins skip them by default


Engine: polars py-2.2.0; area: nulls; status: no-finding; evidence: probe.


Verdict: NULLs group together; `nulls_equal=True` joins them

`group_by` and [unique](../reference/unique.md#sverify.unique) put the NULLs in one group. A join does not match NULL keys unless `nulls_equal=True`.

The reference: Grouping and `DISTINCT` put NULLs together; an equi-join's `=` does not match NULL (and `IS NOT DISTINCT FROM` keys do).

Options: `null_join_keys`.

Rows of the choice tables: `null_join_keys` (any).

Constructs: `group_by`, [unique](../reference/unique.md#sverify.unique), `join`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `group-nan-zero` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `unique-nan-zero` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `join-nan-zero-null` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

The observations' frames hold a few rows, which streaming runs as one-row morsels; the probes' 6000-row columns cover morsels of many rows.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64.

join-nan-zero-null's recorded differ 1 is a tie order: `sort('y')` ties the rows 0.0 and -0.0 (both y = 2), and the engines list them in different orders. The join results are the same set of rows on both engines; it is no engine difference. - probe `group-nan-zero` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `unique-nan-zero` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `join-nan-zero-null` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: The cited probes give the same on 2.2.0; `join-nan-zero-null`'s streaming rows come in another order (`-0.0` before `0.0`), the same bag. - probe `group-nan-zero` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `group-nan-zero` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `join-nan-zero-null` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `join-nan-zero-null` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `unique-nan-zero` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `unique-nan-zero` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


# nested


## polars-explode: `explode` keeps a row for a NULL list and drops an empty list


Engine: polars py-2.2.0; area: nested; status: open; evidence: probe.


Verdict: a NULL list gives a NULL row, `[]` no row; `keep_nulls=False` drops the NULL row too

`explode` gives one row per element, one NULL row for a NULL list and no row for an empty list (the defaults `empty_as_null=False, keep_nulls=True`). With `keep_nulls=False` a NULL list gives no row either, which is SQL's `UNNEST`; `empty_as_null=True` gives an empty list a NULL row.

The reference: `UNNEST`: one row per element, none for an empty list or NULL.

Options: `unnest_null_empty`.

Constructs: `explode`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `explode` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

explode calls the eager `DataFrame.explode`, in memory; s-explode explodes 6000 rows lazily on each engine, with and without `empty_as_null=False, keep_nulls=False`: the same rows in the same order (6000 and 4500).

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `explode` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `s-explode` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, source-reading, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/explode_and_offsets.rs#L59-L175> empty list: NULL row only if empty_as_null; NULL list: NULL row only if keep_nulls; else dropped - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/src/polars/lazyframe/frame.py#L7840-L7846> defaults empty_as_null=False, keep_nulls=True - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/lower_ir.rs#L645-L666> streaming: Explode is streamable and runs as a Map node calling the in-memory evaluate_function_ir per morsel - 2026-11-04, docs, by characterization pipeline reverse pass - <https://docs.pola.rs/api/python/stable/reference/lazyframe/api/polars.LazyFrame.explode.html> empty_as_null and keep_nulls documented; defaults False and True - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/test_explode.py#L620-L640> test_explode_params: \[\[1,2,3\], None, \[4,5,6\], \[\]\] under all four flag pairs (in-memory) - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/test_explode.py#L526-L548> test_explode_parametric: Hypothesis over the flags - 2026-11-04, probe, by characterization pipeline reverse pass: Corrected the description: it said the default gives a NULL row for an empty list. At 2.1.0 the default `empty_as_null=False` gives no row for an empty list (the probe explode shows it too) and one NULL row for a NULL list. - LazyFrame({'i':\[1,2,3,4\],'l':\[\[1,2\],\[\],None,\[None\]\]}).explode('l') on in-memory and streaming (morsel 64): \[(1,1),(1,2),(3,None),(4,None)\]; the empty list gives no row by default - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `explode` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `explode` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `s-explode` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)


## polars-list-any-null: `list.any` and `list.all` skip NULL elements


Engine: polars py-2.2.0; area: nested; status: no-finding; evidence: probe.


Verdict: two-valued: `any([false, NULL])` is false and `all([NULL])` true, where Kleene logic gives NULL

`pl.col('l').list.any()` and `list.all()` skip NULL elements: `[true, NULL]` gives true and true, `[false, NULL]` false and false, `[NULL]` and `[]` false and true; a NULL list gives NULL. The reference's `any_match` and `all_match` are Kleene: a NULL element makes the result NULL unless another element decides it (`HoFn.apply`).

Rendering of `any_match`/`all_match` (#2824 P10, ruling 314): the predicate on each element (`list.eval`); a deciding element (true for `any_match`, false for `all_match`) found with NULL counted as not deciding; else NULL where some element's predicate is NULL; else the other value; NULL for a NULL list. The reference's value for NULL, empty, all-NULL, mixed and duplicate lists, with `IS NOT DISTINCT FROM` and with `=`, which is NULL on a NULL element.

The reference: `HoFn.apply` of `any_match`/`all_match`: Kleene OR and AND of the predicate over the elements.

Constructs: `list.any`, `list.all`, `any_match`, `all_match`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-29, probe, by Claude session for \#2824 (Polars R3, ruling 314), Polars 2.1.0: Each test runs the plan through `Rel.eval` (`lean_values`) and Polars's streaming engine and compares column by column; doubles by value and sign.
  - `pl.DataFrame({'l': [[True, None], [False, None], [None], [], None, [True], [False]]}).select(pl.col('l').list.any(), pl.col('l').list.all()) # in-memory and streaming` gives `any: true, false, false, false, NULL, true, false; all: true, false, true, true, NULL, true, false`
  - test `engines/polars/tests/test_polars_renderings.py::test_p10_any_all_match`
- 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions.
  - test `engines/polars/tests` sverify's Polars tests on 2.2.0, sverify's version gate lifted for the run: 568 of 570 pass, the 2 others being test_probe_polars's checks that probes.json and probes-streaming.json are 2.1.0's; all 570 pass on 2.1.0
- 2026-11-30, manual-repro, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: The same output on 2.2.0 as on 2.1.0.
  - the repros of this fact's earlier provenance, rerun on 2.1.0 and on 2.2.0 by one script, in memory and streaming where the fact says so


## polars-list-index: `list.get`: 0-based, negative from the end, out of range raises


Engine: polars py-2.2.0; area: nested; status: open; evidence: probe.


Verdict: 0-based; raises out of range unless `null_on_oob=True`

`list.get(i)` counts from 0, a negative index from the end (`-1` is the last element). An index out of range raises (`ComputeError: get index is out of bounds`) by default and is NULL with `null_on_oob=True`; a NULL list gives NULL.

The `list.get` docs say an out-of-range index returns None, and the default raises: PL-12.

No upstream test pins the default `null_on_oob=False`; it may change between versions.

The reference: `list_extract(l, i)` (reference-semantics.md, Nested) counts from 1, as DuckDB's does.

Options: `list_indexing`, `raise_set`.

Constructs: `list.get`, `list.slice`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: upstream ledger [PL-12](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/upstream-bugs.md#PL-12).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `list-get` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

The observations' frames hold a few rows, which streaming runs as one-row morsels; the probes' 6000-row columns cover morsels of many rows.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `list-get` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, source-reading, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/chunked_array/list/namespace.rs#L320-L338> lst_get: bails 'get index is out of bounds' unless null_on_oob; negative index from the end - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/chunked_array/list/get.rs#L9-L75> per-row index: start+idx or end+idx, bail or NULL; NULL list or index gives NULL - 2026-11-04, docs, by characterization pipeline reverse pass - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.list.get.html> docs bug (draft PL-D5): says an out-of-bounds index returns None, but the default null_on_oob=False raises - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/namespaces/list/test_list.py#L24-L92> test_list_arr_get: get(0)→\[1,4,6\], get(-1)→\[3,5,9\], get(3)/get(-3) with null_on_oob=False raise (in-memory) - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/namespaces/list/test_list.py#L95-L140> test_list_arr_get_null_on_oob: out of range → None - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `list-get` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `list-get` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `slice` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `slice` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-list-len: `list.len` counts every element, NULL elements included


Engine: polars py-2.2.0; area: nested; status: no-finding; evidence: probe.


Verdict: native

`list.len()` of `[1, 2]`, `[]`, NULL, `[NULL]` and `[1, NULL, 3]` is 2, 0, NULL, 1 and 3: a NULL list has a NULL length, a NULL element counts.

The reference: `UnFn.cardinality`: the list's length, NULL for a NULL list.

Constructs: `list.len`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-08, probe, by sverify_dev.probe_polars (session lowerings-271, \#271): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; the probe strings; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python) on macOS arm64.
  - probe `list-len` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-08, probe, by sverify_dev.probe_polars -diff (session lowerings-271, \#271): `--diff`: the streaming engine gives what the in-memory one gives, one row at a time and on a column of several morsels.
  - probe `list-len` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json)
- 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions.
  - probe `list-len` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `list-len` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-list-order: Lists sort with NULL elements lowest; no `<` or `min` on lists


Engine: polars py-2.1.0; area: nested; status: open; evidence: probe.


Verdict: `list_null_order: LEAST` in sorts; list comparisons refused

`sort` orders lists lexicographically, a prefix first, and a NULL element below every value: `[] < [NULL] < [1] < [1, NULL] < [1, 2]` ascending, reversed descending, NULL lists first by default. `<` between lists and `min`, `max` of lists raise (`InvalidOperationError`).

The docs are silent on how lists sort: a docs gap.

No upstream test pins the prefix order; it may change between versions.

The reference: `list_null_order`: NULL where a NULL element decides `<`, and `GREATEST` in `ORDER BY` (#207). DuckDB puts the NULL element above every value (duckdb-R11).

Options: `list_null_order`.

Rows of the choice tables: `list.order` `list_null_order` (list); `agg.order` `list_null_order` (list).

Constructs: `sort`, `<`, `min`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: issues [\#207](https://github.com/AlexanderNenninger/substrait-lean/issues/207); superseded by [polars-list-order-2](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/polars-facts.md#polars-list-order-2).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `list-sort` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `list-compare` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `list-min` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, docs, by characterization pipeline round 1 (nested): The docs are silent on the order of lists and on `min`/`max` of lists; the rows rest on the 2026-11-04 probes (list-sort, list-compare, list-min).

The docs at `stable` are those of Polars 2.1.0: their \[source\] links point at tag py-2.1.0. - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.list.sort.html> `list.sort(descending=False, nulls_last=False)` sorts the elements inside each list; it says nothing about how lists compare - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.sort.html> `sort(descending, nulls_last)`; no word on list keys - 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

The observations' frames hold a few rows, which streaming runs as one-row morsels; the probes' 6000-row columns cover morsels of many rows.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `list-sort` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `list-compare` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `list-min` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, source-reading, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/sort/mod.rs#L692-L725> list sort: arg_sort over row-encoded keys - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-row/src/encode.rs#L788-L866> list encoding: continuation token per element, termination token after; prefix sorts first - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-row/src/row.rs#L98-L129> into_nested: element NULLS_LAST = DESCENDING, so a NULL element is lowest ascending (#22557) - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/lower_expr.rs#L3236-L3264> streaming sort row-encodes a list key the same way - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/series/comparison.rs#L248> \< between lists bails InvalidOperation - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/test_row_encoding.py#L407-L431> test_nested_sorting_22557: \[\['A'\], None, \[None\], \['B'\]\] sorts to \[None, \[None\], \['A'\], \['B'\]\] (in-memory) - 2026-11-29, probe, by session templates-opus (#2545 follow-up): Polars 2.1.0 (Python), macOS arm64. sverify never reaches these: the checker refuses MIN and MAX of a list or struct ('min of this type is not supported'), under `--contract` and `--check`, so neither a verified plan nor [run_plan](../reference/engines.run.md#sverify.engines.run) writes one for Polars. - in [`engines/polars/probes/minmax_lists.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/minmax_lists.py) MIN and MAX of a list column (\[1, NULL\] beside \[1, 2\] or \[1, 0\]) and of a struct column ({a: 1, b: NULL} beside {a: 1, b: 2}): on the streaming engine every case raises InvalidOperationError ('`min` operation not supported for dtype `list[i64]`', and `struct[2]` likewise), grouped and ungrouped. In memory, ungrouped raises the same, and grouped returns NULL.


## polars-list-order-2: Lists sort, and `min` and `max` of lists pick, with NULL elements lowest; no `<` on lists


Engine: polars py-2.2.0; area: nested; status: open; evidence: probe.


Verdict: `list_null_order: LEAST` in sorts and in `min`/`max`; `<` between lists refused

`sort` orders lists lexicographically, a prefix first, and a NULL element below every value: `[] < [NULL] < [1] < [1, NULL] < [1, 2]` ascending, reversed descending, NULL lists first by default, as on 2.1.0. `<` between lists still raises (`InvalidOperationError`).

`min` and `max` of a list column, which raised on 2.1.0 (and gave NULL grouped in memory, polars-list-order), pick by the same order on 2.2.0, ungrouped and grouped, in memory and streaming: of `[1, NULL]` and `[1, 2]` the minimum is `[1, NULL]` and the maximum `[1, 2]`; of `[1, NULL]` and `[1, 0]` the minimum is `[1, NULL]` and the maximum `[1, 0]`. Structs do the same: of `{a: 1, b: NULL}` and `{a: 1, b: 2}` the minimum is the one with the NULL field. The change is Polars \#30745 ('make ordering aggregations on nested … dtypes consistent across contexts').

The docs are silent on how lists sort: a docs gap.

No upstream test pins the prefix order; it may change between versions.

The reference: `list_null_order`: NULL where a NULL element decides `<`, and `GREATEST` in `ORDER BY` (#207). DuckDB puts the NULL element above every value (duckdb-R11).

Options: `list_null_order`.

Rows of the choice tables: `list.order` `list_null_order` (list); `agg.order` `list_null_order` (list).

Constructs: `sort`, `<`, `min`, `max`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: issues [\#207](https://github.com/AlexanderNenninger/substrait-lean/issues/207); supersedes [polars-list-order](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/polars-facts.md#polars-list-order).

Provenance:

- 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: `list-sort` and `list-compare` give on 2.2.0 what they give on 2.1.0; `list-min` (`df(l=[[1], [2]]).select(pl.col('l').min())`) is the list `[1]` on 2.2.0 where it raised on 2.1.0.
  - probe `list-sort` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)
  - probe `list-compare` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)
  - probe `list-min` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)
  - probe `list-min` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - in [`engines/polars/probes/minmax_lists.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/minmax_lists.py) 2.2.0, in memory and streaming, ungrouped and grouped: min \[\[1, None\]\] and max \[\[1, 2\]\] (NULL element vs 2); min \[\[1, None\]\] and max \[\[1, 0\]\] (vs 0); struct min \[{'a': 1, 'b': None}\], max \[{'a': 1, 'b': 2}\]. 2.1.0: InvalidOperationError but grouped in memory, \[None\]
- 2026-11-30, docs, by Claude session for \#2900 (Polars 2.2.0 facts)
  - <https://github.com/pola-rs/polars/releases/tag/py-2.2.0> Bug fixes: 'Make ordering aggregations on nested, Extension and Object dtypes consistent across contexts (#30745)'


## polars-nested-equality: Lists and structs: NULL elements and fields compare equal


Engine: polars py-2.2.0; area: nested; status: no-finding; evidence: probe.


Verdict: structural equality, NULL inside equals NULL

`==` on lists and on structs treats a NULL element or field as equal to NULL: `[1, NULL] == [1, NULL]` and `{a: 1, b: NULL} == {a: 1, b: NULL}` are true; a NULL list or struct gives NULL (`eq_missing` makes it equal). Grouping puts equal structs together.

Structs sort field by field, a NULL field first.

The reference: Equality is structural, and list equality treats NULLs as equal, as grouping does (reference-semantics.md, "Equality for grouping" and Nested).

Options: `struct_equality`.

Constructs: `==`, `group_by`, `sort`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `list-equality` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `struct-equality` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `struct-group-sort` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

The observations' frames hold a few rows, which streaming runs as one-row morsels; the probes' 6000-row columns cover morsels of many rows.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `list-equality` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `struct-equality` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `struct-group-sort` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `list-equality` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `list-equality` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `struct-equality` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `struct-equality` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `struct-group-sort` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `struct-group-sort` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-opaque-carry: A binary or map column is carried unchanged through project, filter, join, sort, UNION ALL and LIMIT


Engine: polars 2.2.0; area: nested; status: decided; evidence: probe.


Verdict: values and types arrive as read; IS NULL is exact

A binary column and a map column read from a table arrive unchanged after a projection, a filter on another column, an inner join on another column, a sort on another column, a UNION ALL and a LIMIT: every value equal, NULL included, for the binary values b'ab', NULL, the empty value, one zero byte and a 1 MiB value, and the maps \[(a, 1)\], NULL, the empty map, \[('z', 0)\] and one of 1,000 entries (map\<string, int64\>). IS NULL is true exactly for the NULL rows.

Polars reads them as Binary and Map(String, Int64): it has a map type. Its Arrow output is large_binary and map\<large_string, int64\>, the large variants of the input's types, the same values.

The reference: D67 (ruling 187): a column of a type the model does not read is opaque, carried and never read; the model holds an image of its value, and a well-kinded plan reads nothing from it. This fact is K7's evidence that the engine carries such a column unchanged.

Constructs: `project`, `filter`, `join`, `sort`, `UNION ALL`, `LIMIT`, `IS NULL`.

Settings: `{"engine": "streaming"}`.

See: issues [\#1958](https://github.com/AlexanderNenninger/substrait-lean/issues/1958).

Provenance:

- 2026-11-20, probe, by types-casts session (polars 2.1.0 in Python 3.12, macOS arm64, LazyFrame collected with engine='streaming'), for ruling 187 K7: Probe: id 1..5 with the binary and map values listed in the description, joined with u(id, x) on id.
  - `lazy: select, filter(id > 0), join(on='id'), sort('id', descending=True), concat of two filters, head(10), each collected with engine='streaming'` gives `all six operations: every row equal to the input row (by id); IS NULL true only for id 2`
- 2026-11-30, manual-repro, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: The same output on 2.2.0 as on 2.1.0.
  - the repros of this fact's earlier provenance, rerun on 2.1.0 and on 2.2.0 by one script, in memory and streaming where the fact says so


# aggregates


## polars-arg-min-max: `arg_min`, `arg_max`: the first index of a tie in memory and in a list, any tied row on streaming


Engine: polars py-2.2.0; area: aggregates; status: no-finding; evidence: probe.


Verdict: in memory and `list.arg_*`: the first of tied rows; streaming column-level: any of them

`arg_max` over 1, 3, 3, 1 is 1 and `arg_min` is 0 in memory: the first of the tied rows. On streaming the column-level `arg_max`/`arg_min` pick any tied row, since each morsel has its own first and the morsels merge in the threads' order: with 2 threads `arg_max` was 2 (the second 3). The per-list form (`list.arg_max`, `list.arg_min`) works within one row's list, which no morsel splits, and keeps the first. NaN is skipped (polars-min-max-nan).

The reference: `tie_pick`: any row of the tie.

Options: `tie_pick`.

Rows of the choice tables: `agg.pick` `tie_pick` (any).

Constructs: `arg_min`, `arg_max`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `arg-min-max-ties` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `min-max-nan` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

The observations' frames hold a few rows, which streaming runs as one-row morsels; the probes' 6000-row columns cover morsels of many rows.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `arg-min-max-ties` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `min-max-nan` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-18, probe, by sverify_dev.probe_polars, `s-`/`arg-min-max-ties` observation, PR \#1685 (session worker 3): The observation `df(x=[1, 3, 3, 1]).select(arg_max, arg_min).rows()` on the streaming engine gave `[(2, 3)]` with `POLARS_MAX_THREADS=2` (in memory `[(1, 0)]`), where the recorded run on 10 cores gave `[(1, 0)]`: the earlier round's 'streaming gives what in memory gives' holds for that machine only. The ledger job failed on the 2-thread AWS runner (ci.yml [route](../reference/Report.route.md#sverify.Report.route), self-hosted linux x64) over a neighbouring observation; this result was reproduced locally on macOS arm64 (Apple M4) by limiting the threads, Polars 2.1.0 (Python), not on the runner itself.

The translator uses only the per-list form (`engine.py`, [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest)/[least](../reference/sql.Dialect.md#sverify.sql.Dialect.least)), which morsels do not split, so no lowered plan changes; the reference's `tie_pick` allows any tied row. - probe `arg-min-max-ties` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `arg-min-max-ties` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `arg-min-max-ties` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `min-max-nan` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `min-max-nan` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-avg-int: `mean` and `median` of integers: `Float64`


Engine: polars py-2.2.0; area: aggregates; status: open; evidence: probe.


Verdict: a double: the `Float64` sum over the count

`mean` of integers is a `Float64` (the values cast to doubles and summed, polars-sum-float), so it rounds above 2⁵³ (`mean(2⁶², 2⁶², 1)` is 3.0744573456182584e18). `median` of integers is a `Float64` too. Both are NULL for no values.

Every integer width takes one generic path (`with_match_physical_numeric_polars_type`, `T: PolarsIntegerType`): each value becomes an `f64`, exactly for 8 to 32 bits, and the sum is an `f64`: pairwise ungrouped, Kahan per group in memory, value by value per group when streaming. A sum below 2⁵³ is exact in any order, so for `Int8` to `Int32` the mean is the exact quotient rounded once on either engine. Above 2⁵³ (`Int64`) the engines can round the sum differently.

The docs are silent on the rounding above 2⁵³: a docs gap.

No upstream test pins the rounding above 2⁵³; it may change between versions.

The reference: `avg` of `i64` returns `i64` in Substrait; the reference follows the declared output type (`avg_int_result`, \#209).

Options: `avg_int_result`, `empty_group_aggregates`.

Rows of the choice tables: `agg.isum` `avg_int_result` (i64); `agg.isum` `avg_int_result` (i8, i16, i32; evidence engine_test); `agg.isum` `empty_group_aggregates` (i64); `agg.isum` `empty_group_aggregates` (i8, i16, i32; evidence probe).

Constructs: `mean`, `median`.

Settings: `{"engine": ["streaming", "in-memory"]}`.

See: issues [\#209](https://github.com/AlexanderNenninger/substrait-lean/issues/209).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `int-mean` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, source-reading, by characterization pipeline round 2 (aggregates): Read at tag py-2.1.0 (commit 7f902bd3).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/aggregate/mod.rs#L240-L246> `mean` of any numeric `ChunkedArray`: `_sum_as_f64` / count
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/float_sum.rs#L292-L314> `sum_arr_as_f64` converts each integer to `f64` (`as_`) and sums pairwise
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/frame/group_by/aggregations/mod.rs#L1234-L1309> in-memory grouped mean of integers: `KahanSum` of `to_f64` values, `Float64` result
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/mean.rs#L9-L52> streaming: one `NumMeanReducer` per physical numeric type, `Float64` output for integers
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/mean.rs#L98-L113> `reduce_one` adds `b.as_()` to an `f64`; `reduce_ca` adds `_sum_as_f64`
- 2026-11-04, engine-test, by characterization pipeline round 3 (aggregates): Pins that the mean of `Int8` to `Int32` is a `Float64` with the exact quotient on these inputs, on both engines, and that the sum does not overflow the input width.

Polars's CI runs the unit tests by default, where a lazy [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) without [engine](../reference/io.Stored.md#sverify.io.Stored.engine) runs the streaming engine (also once with `POLARS_IDEAL_MORSEL_SIZE=4`), and again with `POLARS_ENGINE_AFFINITY=in-memory` (.github/workflows/test-python.yml#L55-L78, \#L168-L178); eager `Series` and `DataFrame` calls run in memory. Read at tag py-2.1.0 (commit 7f902bd3), not run. - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/test_group_by.py#L104-L199> `test_group_by_mean_by_dtype`: grouped `mean` of 1, 2, 3 \| 4 is `Float64` 2.0, 4.0 for `Int8`, `Int16`, `Int32` (and the unsigned widths); `Float32` stays `Float32`. Lazy [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect), schema and values checked - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/test_group_by.py#L907-L918> `test_overflow_mean_partitioned_group_by_5194` (slow): grouped `mean` of 100 000 `Int32` values of 10⁷ is 10000000.0, past the `Int32` range of the sum (eager, in memory) - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/sql/test_window_functions.py#L1369-L1386> `test_window_avg_of_large_integers`: SQL `AVG` of `Int32` 2·10⁹ over three window frames matches DuckDB, on `engines=['in-memory', 'streaming']` - 2026-11-04, docs, by characterization pipeline reverse pass - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.mean.html> the example shows mean of an integer column as f64; silent on rounding above 2^53 - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/src/polars/expr/expr.py#L3801-L3820> - 2026-11-15, probe, by session \#746 (Polars evidence), sverify_dev.probe_polars observations, Polars 2.1.0, streaming engine with POLARS_MAX_THREADS=1 (the observations that depend on it set it; each equals the in-memory result, probes-streaming.json): `mean` of no values, of only NULLs and of a NULL group is NULL at every integer width. - in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json) construct int-mean-empty-widths: {8: \[None, None, None\], 16: \[None, None, None\], 32: \[None, None, None\], 64: \[None, None, None\]} - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `int-mean` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `int-mean` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `int-mean-empty-widths` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `int-mean-empty-widths` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-avg-int-rendering: `avg_int_declared`: an integer `AVG` as the Int128 sum truncated toward zero by the count


Engine: polars py-2.2.0; area: aggregates; status: shimmed; evidence: probe.


Verdict: The rendering gives `AggFn.iavg`'s exact mean, truncated toward zero, on every case probed, with sums past 2^63 in both directions, a negative sum with a remainder and a group without values (NULL)

What `shims.avg_int_declared` (through `shims.int_mean`) writes for `AggFn.iavg`, an `AVG` of integers declared to give an integer: the values cast to `Int128` and summed, the count, and the sum divided by the count with the generated lowering's truncating `//` (`Polars.idivTemplate`), NULL where the count is 0. Polars's own `mean` of integers is a `Float64` (polars-avg-int), and its own `sum` of `Int64` wraps past 2^63 (polars-sum-int), so the rendering sums in 128 bits instead (ruling 329, R3').

A sum of 64-bit values fits 128 bits for any group a frame can hold, and the mean lies between the values, so it fits 64 bits.

The reference: `AggFn.iavg`: the exact sum truncated toward zero by the count (`finish_iavg`, `Shim.avg_trunc`), NULL for no values.

Options: `avg_int_result`.

Rows of the choice tables: `agg.isum` `avg_int_result` (i64).

Constructs: `sum`, `count`, `Int128`, `//`.

See: issues [\#2824](https://github.com/AlexanderNenninger/substrait-lean/issues/2824).

Provenance:

- 2026-11-30, probe, by session parity-2539 (#2824 F4-3, ruling 329): Polars 2.1.0 (Python), macOS arm64.
  - in [`engines/polars/tests/test_polars_shims.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/tests/test_polars_shims.py) `test_avg_of_integers_in_the_declared_type_matches_lean`: groups with sums of 2^63 (2^62 + 2^62) and -(2^64 - 1) (MIN + MIN + 1), a negative sum with a remainder (-7 + 2 + 2), only NULL, and others, against the reference (`lean_rows`); the means past 2^63 are 2^62 and MIN + 1. `test_polars_sums_nothing_to_zero_and_averages_to_a_double` checks the expression alone: -1 for -7, 2, 2, NULL for no values, and the exact mean of 2^62, 2^62, 1, which Polars's `mean` rounds.
- 2026-12-05, probe, by Claude session for \#2900 (Polars 2.2 profile): polars 2.2.0 from PyPI, macOS arm64: The rendering gives `AggFn.iavg`'s mean on every case on Polars 2.2.0, as on 2.1.0.
  - test `engines/polars/tests/test_polars_shims.py::test_avg_of_integers_in_the_declared_type_matches_lean` Passes on Polars 2.2.0 with \#2991's checker (homelab, 582 of 583 Polars tests passed; the other was the probes recording, since regenerated).


## polars-collect-empty: A list aggregate of no values is `[]` on the streaming engine


Engine: polars py-2.2.0; area: aggregates; status: shimmed; evidence: probe.


Verdict: `implode` and a `group_by` list of no values (no rows, NULLs dropped, a filter that keeps none): `[]`, `ZERO`; NULLs are kept (`KEEP`) unless dropped

On the streaming engine, `pl.col(x).implode()` over no rows, `drop_nulls().implode()` over NULLs only, and a `group_by` aggregation of a column whose kept values are none give `[]`, not NULL.

Without `drop_nulls`, the list keeps NULLs: `implode` of NULLs only is `[None, None]`, and a `group_by` list of a group of NULLs is `[None, None]` (`agg_nulls` KEEP, D78, ruling 330).

The reference: The reference's `array_agg` of no values is NULL (`AggFn.apply`); `ZERO`, the empty fold's value, is Polars's `[]` (ruling 316), as Polars's global `empty_group_aggregates = ZERO` says. The translation writes NULL where the list is empty (`sverify_polars.engine`, `Measure.result`). \#2824.

Options: `empty_group_aggregates`, `agg_nulls`.

Rows of the choice tables: `agg.list` `empty_group_aggregates` (any); `agg.list` `agg_nulls` (any).

Constructs: `implode`, `group_by().agg(col)`, `drop_nulls`.

Settings: `{"engine": ["streaming"]}`.

Provenance:

- 2026-11-30, probe, by ruling 316 session: Observed: implode with NULLs kept \[None, None\], group_by with NULLs kept (1, \[None, None\]) (2, \[5\]); implode of no rows \[\], implode of NULLs dropped \[\], group_by NULLs dropped (1, \[\]) (2, \[5\]), group_by with a filter keeping none (1, \[\]) (2, \[\]). Polars 2.1.0, `collect(engine="streaming")`, macOS arm64.
  - in [`engines/polars/probes/collect_empty_streaming.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/collect_empty_streaming.py)
- 2026-12-05, probe, by Claude session for \#2900 (Polars 2.2 profile): polars 2.2.0 from PyPI, macOS arm64: Polars 2.2.0 gives what 2.1.0 gave: implode of no rows \[\], implode of NULLs dropped \[\], group_by NULLs dropped (1, \[\]) (2, \[5\]), implode with NULLs kept \[None, None\], group_by with NULLs kept (1, \[None, None\]) (2, \[5\]), group_by with a filter keeping none (1, \[\]) (2, \[\]), `collect(engine="streaming")`.
  - in [`engines/polars/probes/collect_empty_streaming.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/collect_empty_streaming.py)


## polars-corr: `corr`: shared state; NaN for one pair or zero variance


Engine: polars py-2.1.0; area: aggregates; status: open; evidence: probe.


Verdict: dp_xy / sqrt(dp_xx · dp_yy); NaN where the reference is NULL; no clamp

`PearsonState` returns `dp_xy / sqrt(dp_xx * dp_yy)` if `dp_xx * dp_yy > 0`, else NaN: one pair or a zero variance is NaN. Not clamped to \[-1, 1\]. `dp_xx * dp_yy` can overflow or underflow before the square root.

No pairs: null in the streaming reducer; the in-memory path (`polars-ops` `cov.rs`) returns NaN.

Integers become doubles (`as f64`) and decimals are cast to `Float64` in memory, so the degenerate cases are those of doubles: one pair or a constant side is NaN for `Int64` and `Decimal` too. Above 2⁵³ distinct integers can round to one double: `corr` of 2⁶², 2⁶² + 1, 2⁶² + 2 with 1, 2, 3 is NaN.

The streaming reduction accepts primitive numerics only: `corr` of a `Decimal` column raises `InvalidOperationError` on the default lazy engine and succeeds in memory. No pairs is null when streaming and NaN in memory (above).

The docs are silent on one pair, a constant side and no pairs, the types `corr` takes and the engines: a docs gap.

No upstream test pins no pairs or a `Decimal` input; they may change between versions.

Probed: `pl.corr(x, 2x)` is 1.0 for {4, 7, 13, 16} shifted by up to 1e12 on the streaming engine, ungrouped and grouped; a constant side is NaN.

The reference: `AggFn.corr` (`corrOf`): NULL for fewer than two pairs, or for a side whose values are all equal; else the co-deviation sum by the square root of the product of the two squared-deviation sums. It is not clamped to \[-1, 1\]. Engines may differ in the last bits (#54) until \#85 bounds the error.

Where the reference is NULL (one pair, a constant side), Polars gives NaN.

Options: `stat_algo`, `stat_degenerate`.

Rows of the choice tables: `agg.stat` `stat_algo` (i64, fp64, decimal); `agg.stat` `stat_degenerate` (i64, fp64, decimal).

Constructs: `corr`, `pearson_corr`.

Settings: `{"engine": ["streaming", "in-memory"]}`.

See: upstream ledger [PL-5](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/upstream-bugs.md#PL-5), [ST-3](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/spec-gaps.md#ST-3); issues [\#54](https://github.com/AlexanderNenninger/substrait-lean/issues/54), [\#85](https://github.com/AlexanderNenninger/substrait-lean/issues/85); superseded by [polars-corr-2](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/polars-facts.md#polars-corr-2).

Provenance:

- 2026-11-03, source-reading, by coordinator subagent of session local_974f7865 (aggregate-algorithms research): Read at tag py-2.1.0 (commit 7f902bd3). Unverified: what the SQL layer (polars-sql) returns for no pairs; only the Rust paths were read.
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/moment.rs#L273-L280>
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/cov.rs#L297-L305>
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/chunked_array/cov.rs#L28-L43>
- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): In a [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select) (in memory): a constant side, one pair and no pairs are all NaN. Polars 2.1.0.
  - probe `corr-degenerate` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, source-reading, by characterization pipeline round 2 (aggregates): Read at tag py-2.1.0 (commit 7f902bd3).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/chunked_array/cov.rs#L7-L43> in memory: a length-1 side is a broadcast constant (cov 0.0 or null, corr NaN); else `CovState`/`PearsonState` per chunk pair, merged by `combine`
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/dispatch/misc.rs#L967-L1040> in memory: `Int32`, `Int64`, `UInt32`, `UInt64` (and `UInt64` for cov) read `as f64`; other types, decimals among them, cast to `Float64`
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-plan/src/plans/aexpr/function_expr/schema.rs#L403-L408> result type: the inputs' float supertype, else `Float64`
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/moment.rs#L136-L281> `CovState`, `PearsonState`: two-pass blocks, Welford's `insert_one`, Chan's `combine`
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/moment.rs#L646-L690> `cov`, `pearson_corr`: pairs with both values valid, `as_()` `f64`, blocks of 128
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/cov.rs#L18-L38> streaming `new_cov_reduction`: `polars_ensure!(dtype.is_primitive_numeric())`, which a decimal is not
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/cov.rs#L65-L125> streaming: `update_group` casts to `Float64` and merges `moment::cov` per chunk (ungrouped); `update_groups_while_evicting` uses `insert_one` per row (grouped)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/cov.rs#L167-L180> streaming `new_pearson_corr_reduction`: the same primitive-numeric check
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/cov.rs#L297-L310> streaming corr finish: null at weight 0, else `PearsonState::finalize`
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/datatypes/dtype.rs#L648-L650> `is_primitive_numeric`: float or integer
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/lower_expr.rs#L2334-L2347> ungrouped `cov`/`corr` lower to a streaming reduction
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/lower_group_by.rs#L516-L523> grouped `cov`/`corr` lower to a streaming reduction
- 2026-11-04, manual-repro, by characterization pipeline round 2 (aggregates): Polars 2.1.0 (Python) from the project's environment, macOS arm64, `POLARS_MAX_THREADS=2`; each `LazyFrame` collected with `engine="in-memory"` and `engine="streaming"`.
  - Decimal(10, 2) columns a = \[1.10, 2.20, 3.35\], b = \[1.00, 2.00, 4.00\]: pl.cov('a', 'b') is 1.6916666666666667 and pl.corr('a', 'b') 0.9843241382880894 in memory; streaming raises InvalidOperationError: `cov` (`corr`) operation not supported for dtype `decimal[10,2]`
  - Int64 a = \[5\], b = \[7\]: pl.corr NaN on both engines; a = \[5, 5, 5\], b = \[1, 2, 3\]: NaN on both; a = \[None\], b = \[1\]: NaN in memory, null streaming; Decimal(10, 2) a = \[5\], b = \[7\]: NaN in memory, InvalidOperationError streaming
  - Int64 a = \[2**62, 2**62 + 1, 2\*\*62 + 2\], b = \[1, 2, 3\]: pl.corr NaN on both engines
- 2026-11-04, engine-test, by characterization pipeline round 3 (aggregates): Pins NaN for a zero variance in memory, past the 128-value block boundary (n = 245). Not tested on the streaming engine.

Polars's CI runs the unit tests by default, where a lazy [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) without [engine](../reference/io.Stored.md#sverify.io.Stored.engine) runs the streaming engine (also once with `POLARS_IDEAL_MORSEL_SIZE=4`), and again with `POLARS_ENGINE_AFFINITY=in-memory` (.github/workflows/test-python.yml#L55-L78, \#L168-L178); eager `Series` and `DataFrame` calls run in memory. Read at tag py-2.1.0 (commit 7f902bd3), not run. - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/test_statistics.py#L320-L323> `test_pearson_corr_zero_column_29315`: `corr` of a constant 0.0 column with 0..n-1 is NaN for n = 117 and 245 (eager, in memory) - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/test_statistics.py#L261-L267> `test_corr_cov_lit_produces_zero_nan_26633`: `corr(lit(1), a)` is NaN and `cov` 0.0 (eager) - 2026-11-04, probe, by characterization pipeline round 4 (streaming probes): Confirms PL-5 for `corr`: the same query (with `cov` and `corr` of `Decimal` columns) raises on the streaming engine and gives 0.9707253433941508 in memory.

`python -m sverify_dev.probe_polars --diff --write` runs each observation (`STREAMING_OBSERVATIONS`, python/tools/sverify_dev/probe_polars.py) with `collect(engine='in-memory')` and `collect(engine='streaming')` and records both results. Polars 2.1.0 (Python), macOS arm64. - probe `s-cov-decimal` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, docs, by characterization pipeline reverse pass - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.corr.html> silent on degenerate inputs (one pair, a constant side, no pairs), on accepted dtypes and on the engines; no engine-support directive - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/test_statistics.py#L40-L42> `test_corr_nan`: a = \[1.0, 1.0\], b = \[1.0, 2.0\] gives NaN (eager, in memory). No upstream test pins no-pairs (null streaming, NaN in memory) or Decimal input - 2026-11-04, engine-test, by characterization pipeline reverse pass: From the reverse pass's check of PL-5, which this fact records. - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/test_statistics.py#L269-L293> no test of cov/corr on Decimal; skew's streaming-vs-in-memory hypothesis test includes pl.Decimal in its dtypes, so the suite expects decimal parity for moment reductions - 2026-11-04, docs, by characterization pipeline reverse pass: From the reverse pass's check of PL-5, which this fact records. - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.cov.html> no dtypes and no engine-support directive; pl.corr likewise - 2026-11-07, probe, by sverify_dev.probe_statistics (statistics evidence session for \#918 Part B and D30), polars 2.1.0, streaming engine (`collect(engine="streaming")`), ungrouped and grouped, Python, macOS arm64: shift-0 … shift-1e+12: {4, 7, 13, 16} + s for s in 0, 1e6, 1e8, 1e9, 1e12, y = 2x; corr-const: y constant. - in [`python/tools/sverify_dev/probe_statistics.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/probe_statistics.py) - pl.corr(x, 2x) 1.0 at every shift, ungrouped and grouped - one pair, a constant side, both sides constant: NaN; no pairs: null (streaming)


## polars-corr-2: `corr`: shared state; NaN for one pair or zero variance, NULL for no pairs on both engines


Engine: polars py-2.2.0; area: aggregates; status: open; evidence: probe.


Verdict: dp_xy / sqrt(dp_xx · dp_yy); NaN where the reference is NULL but for no pairs; no clamp

As on 2.1.0 (polars-corr): `dp_xy / sqrt(dp_xx * dp_yy)` if `dp_xx * dp_yy > 0`, else NaN, so one pair or a zero variance is NaN, in memory and streaming, ungrouped and grouped. Not clamped to \[-1, 1\].

No pairs (an empty frame, or one side NULL in every row) is NULL on both engines, ungrouped and grouped. On 2.1.0 it was NULL streaming and NaN in memory. The change is Polars \#30370 ('return null from `corr` when no pair is complete').

Integers become doubles and decimals are cast to `Float64` in memory, as on 2.1.0: `corr` of 2⁶², 2⁶² + 1, 2⁶² + 2 with 1, 2, 3 is NaN. `corr` of a `Decimal` column still raises `InvalidOperationError` on the streaming engine and succeeds in memory (PL-5).

The docs are silent on one pair, a constant side and no pairs, the types `corr` takes and the engines: a docs gap.

The reference: `AggFn.corr` (`corrOf`): NULL for fewer than two pairs, or for a side whose values are all equal; else the co-deviation sum by the square root of the product of the two squared-deviation sums. It is not clamped to \[-1, 1\]. Engines may differ in the last bits (#54) until \#85 bounds the error.

Where the reference is NULL for one pair or a constant side, Polars gives NaN; for no pairs it gives NULL, as the reference does.

Options: `stat_algo`, `stat_degenerate`.

Rows of the choice tables: `agg.stat` `stat_algo` (i64, fp64, decimal); `agg.stat` `stat_degenerate` (i64, fp64, decimal).

Constructs: `corr`, `pearson_corr`.

Settings: `{"engine": ["streaming", "in-memory"]}`.

See: issues [\#54](https://github.com/AlexanderNenninger/substrait-lean/issues/54), [\#85](https://github.com/AlexanderNenninger/substrait-lean/issues/85); supersedes [polars-corr](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/polars-facts.md#polars-corr).

Provenance:

- 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: `corr-degenerate` is `[(nan, nan, None)]` on both engines on 2.2.0; in memory it was `[(nan, nan, nan)]` on 2.1.0.
  - probe `corr-degenerate` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)
  - probe `corr-degenerate` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - `pl.corr('x', 'y') ungrouped and in group_by('g').agg, in-memory and streaming, of: an empty frame; x NULL in every row; one pair; a constant x; x = 2^62, 2^62 + 1, 2^62 + 2 with y = 1, 2, 3; y = 2x; Decimal(10, 2) columns` gives `2.2.0: no pairs NULL on both engines (2.1.0: NaN in memory, NULL streaming); one pair, constant side, 2^62: NaN on both; y = 2x: 1.0; Decimal: 0.9843241382880894 in memory, InvalidOperationError streaming, as on 2.1.0`
- 2026-11-30, docs, by Claude session for \#2900 (Polars 2.2.0 facts)
  - <https://github.com/pola-rs/polars/releases/tag/py-2.2.0> Bug fixes: 'Return null from `corr` when no pair is complete, and broadcast literals in streaming `cov`/`corr` (#30370)'


## polars-corr-degenerate-ungrouped: `corr` with a side of equal values: NaN grouped; ungrouped, a kind that depends on the thread count and morsel size


Engine: polars py-2.2.0; area: aggregates; status: open; evidence: probe.


Verdict: grouped `stat_degenerate: NAN`; ungrouped NaN, 0 or a number of either sign, by POLARS_MAX_THREADS and POLARS_IDEAL_MORSEL_SIZE, so by machine; `cov` of no pairs or one pair matches the reference

Grouped (`group_by(...).agg(pl.corr(y, x))`), a group whose `x` values are all equal gives NaN in every setting and every run: the option's `NAN` value. A group of one row gives NaN too.

Ungrouped (`select(pl.corr(y, x))`), the same input gives NaN, an exact 0, or a number of either sign, and which one depends on `POLARS_MAX_THREADS` and `POLARS_IDEAL_MORSEL_SIZE` (PL-23). The default thread count is the host's core count, so two runs of one plan on two hosts can give different kinds. Within one setting on one host, the kind and the sign held over 50 runs, but the number moved: up to 41 distinct values in 50 runs, spread up to 0.36 (\|corr\| up to about 0.32), and 1 to 3 ulps at 100 000 rows and more. `corr(x, x)` of equal values is NaN or a number in the same way. Two rows give NaN in every setting.

The ungrouped streaming `corr` merges per-morsel and per-pipeline states (as `var` does, polars-var-std-streaming): with every `x` equal, the merged co-moment of `x` is a rounding residue, positive or zero, whose size follows the block and merge order, so the quotient is NaN (0/0), 0 or that residue's ratio.

`cov(x, y)` at its degenerate inputs is the same in every setting and run, grouped and ungrouped: no pairs (an empty frame, or `x` NULL in every row) gives NULL for `ddof=1` and `ddof=0`; one pair gives NULL for `ddof=1` and 0 for `ddof=0`.

`var` and `std` of equal values are 0 grouped, and 0 or about 1e-34 (for 0.1) ungrouped, by setting: `stat_algo`'s variation within the plan's absolute bound, not a degenerate case (polars-var-std-streaming). A sample of one value is NULL in every setting.

CORR(y, x) with x = 0.1 in every row, ungrouped, by row count n and setting (morsel size / thread count; default threads = 12 on the probe host): NaN, 0, + or - for the sign of a number, ×k for k distinct values in 50 runs of that setting.

n: default/default \| default/1 \| default/4 \| 64/default \| 64/1 \| 64/4 \| 1000/default \| 1000/1 \| 1000/4

2: NaN \| NaN \| NaN \| NaN \| NaN \| NaN \| NaN \| NaN \| NaN

63: +×29 \| 0 \| +×8 \| +×32 \| 0 \| +×5 \| +×32 \| 0 \| +×5

64: +×29 \| NaN \| NaN \| +×27 \| NaN \| NaN \| +×36 \| NaN \| NaN

65: +×33 \| NaN \| +×6 \| +×27 \| NaN \| +×6 \| +×28 \| NaN \| +×5

127: -×30 \| 0 \| +×6 \| -×29 \| 0 \| +×5 \| -×28 \| 0 \| +×4

128: -×30 \| 0 \| NaN \| -×36 \| NaN \| NaN \| -×32 \| 0 \| NaN

129: NaN \| + \| +×6 \| NaN \| NaN \| +×4 \| NaN \| + \| +×6

1000: +×34 \| 0 \| - \| NaN \| 0 \| 0 \| +×30 \| 0 \| -

100000: +×2 \| + \| + \| NaN \| + \| NaN \| +×3 \| 0 \| 0

300001: +×2 \| + \| - \| NaN \| + \| NaN \| -×3 \| - \| -×6

The reference: `CORR` is NULL for fewer than two pairs or a side whose values are all equal (`Sxx = 0` or `Syy = 0`), `stat_degenerate` `NULL` (D30); `COVAR_SAMP` is NULL for fewer than two pairs and `COVAR_POP` 0 for one pair. The reference picks NULL; Polars's table leaves `stat_degenerate` uncharacterised.

Options: `stat_degenerate`.

Rows of the choice tables: `agg.stat` `stat_degenerate` (fp64).

Constructs: `corr`, `cov`.

Settings: `{"POLARS_IDEAL_MORSEL_SIZE": ["100000 (default)", "64", "1000"], "POLARS_MAX_THREADS": ["the host's core count (12, default)", "1", "4"], "engine": "streaming"}`.

See: upstream ledger [PL-23](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/upstream-bugs.md#PL-23); issues [\#2628](https://github.com/AlexanderNenninger/substrait-lean/issues/2628).

Provenance:

- 2026-11-28, probe, by session agitated-napier-aa917f (#2628, ruling 291), on homelab (Linux x86-64, 12 cores): Polars 2.1.0 (Python 3.12), `collect(engine='streaming')`. Each case ran 50 times in a fresh process per setting: equal values 0.1, 1/3 and 1e8+0.3; 1, 2, 63, 64, 65, 127, 128, 129, 1000, 100 000 and 300 001 rows; ungrouped and grouped by `i % G` for G = 1, 4 and 1000; morsel size default, 64 and 1000 times thread count default, 1 and 4. That is 5,508 cells for `var`, `std` and `corr`, of which 98 varied within a setting and none changed kind within a setting, and 774 cells for `cov`, none varying.

The ungrouped table in the description is for x = 0.1; 1/3 and 1e8+0.3 behave alike. The scripts reproduce the full results, and the \#2628 comment lists every varying ungrouped cell. - in [`engines/polars/probes/stat_degenerate_streaming.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/stat_degenerate_streaming.py) - in [`engines/polars/probes/covar_degenerate_streaming.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/covar_degenerate_streaming.py) - <https://github.com/AlexanderNenninger/substrait-lean/issues/2628#issuecomment-7243249757> the probe's results, every varying ungrouped cell by setting - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - in [`engines/polars/probes/covar_degenerate_streaming.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/covar_degenerate_streaming.py) run on 2.1.0 and 2.2.0: the same output but the version line - in [`engines/polars/probes/stat_degenerate_streaming.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/stat_degenerate_streaming.py) run on 2.1.0 and 2.2.0: the same output but the version line


## polars-count-empty: `count` skips NULLs; aggregates of nothing


Engine: polars py-2.2.0; area: aggregates; status: no-finding; evidence: probe.


Verdict: `count` skips NULLs, `len` counts rows; `min`, `first` of NULLs are NULL

`count` counts the non-NULL values and `len` (`pl.len()`) the rows. Over NULLs only, `min`, `max` and `first` are NULL, `count` is 0 and [mode](../reference/sql.Dialect.md#sverify.sql.Dialect.mode) is `[NULL]`. `sum` gives 0 there (polars-sum-int, polars-sum-float).

The reference: `count(x)` skips NULLs and `count(*)` counts rows; other aggregates of no values are NULL.

Options: `empty_group_aggregates`.

Constructs: `count`, `len`, `min`, `first`, [mode](../reference/sql.Dialect.md#sverify.sql.Dialect.mode).

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `count-nulls` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `aggregates-empty` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

The observations' frames hold a few rows, which streaming runs as one-row morsels; the probes' 6000-row columns cover morsels of many rows.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `count-nulls` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `aggregates-empty` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `aggregates-empty` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `aggregates-empty` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `count-nulls` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `count-nulls` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-cov: `cov`: two-pass blocks with Chan merge; Welford when grouped on streaming


Engine: polars py-2.2.0; area: aggregates; status: open; evidence: probe.


Verdict: two-pass per block + Chan (in memory; streaming ungrouped); Welford (streaming grouped); no clamp; Decimal raises on streaming (PL-5)

`CovState` follows `var` (polars-var-std): two-pass per block of 128 merged by Chan's combine in memory, Welford's update in the streaming reducer. A weight at most `ddof` is null. `CovState` does not clamp.

Integers become doubles (`as f64`), so values above 2⁵³ round; decimals are cast to `Float64` in memory. The streaming engine checks for a primitive numeric type before it builds the reduction, and a decimal is not one: `cov` of a `Decimal` column raises `InvalidOperationError` on the default lazy engine and succeeds in memory.

Streaming, ungrouped, merges `moment::cov` per chunk, the block algorithm of the in-memory path; the per-value Welford update is the grouped streaming path. In memory a column of length 1 is taken as a broadcast constant, so the covariance of one pair is 0.0 with `ddof=0` and null with `ddof=1` without reaching `CovState`.

The docs are silent on a weight at most `ddof` giving NULL, the algorithm, the types `cov` takes and the engines: a docs gap.

No upstream test pins a `Decimal` input; it may change between versions.

Probed: `pl.cov(x, 2x)` is 60 (`ddof=1`) and 45 (`ddof=0`) for {4, 7, 13, 16} shifted by up to 1e12 on the streaming engine, ungrouped and grouped.

The reference: `AggFn.cov` (`covOf`) is two-pass: the two means, then the products of the deviations added in list order from +0.0, by n or n - 1. No pairs is NULL, and so is a sample of one pair. Engines may differ in the last bits (#54) until \#85 bounds the error.

Options: `stat_algo`.

Rows of the choice tables: `agg.stat` `stat_algo` (i64, fp64, decimal).

Constructs: `cov`.

Settings: `{"engine": ["streaming", "in-memory"]}`.

See: upstream ledger [PL-5](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/upstream-bugs.md#PL-5); issues [\#54](https://github.com/AlexanderNenninger/substrait-lean/issues/54), [\#85](https://github.com/AlexanderNenninger/substrait-lean/issues/85).

Provenance:

- 2026-11-03, source-reading, by coordinator subagent of session local_974f7865 (aggregate-algorithms research): Read at tag py-2.1.0 (commit 7f902bd3).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/moment.rs>
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/cov.rs>
- 2026-11-04, source-reading, by characterization pipeline round 2 (aggregates): Read at tag py-2.1.0 (commit 7f902bd3).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/chunked_array/cov.rs#L7-L43> in memory: a length-1 side is a broadcast constant (cov 0.0 or null, corr NaN); else `CovState`/`PearsonState` per chunk pair, merged by `combine`
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/dispatch/misc.rs#L967-L1040> in memory: `Int32`, `Int64`, `UInt32`, `UInt64` (and `UInt64` for cov) read `as f64`; other types, decimals among them, cast to `Float64`
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-plan/src/plans/aexpr/function_expr/schema.rs#L403-L408> result type: the inputs' float supertype, else `Float64`
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/moment.rs#L136-L281> `CovState`, `PearsonState`: two-pass blocks, Welford's `insert_one`, Chan's `combine`
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/moment.rs#L646-L690> `cov`, `pearson_corr`: pairs with both values valid, `as_()` `f64`, blocks of 128
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/cov.rs#L18-L38> streaming `new_cov_reduction`: `polars_ensure!(dtype.is_primitive_numeric())`, which a decimal is not
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/cov.rs#L65-L125> streaming: `update_group` casts to `Float64` and merges `moment::cov` per chunk (ungrouped); `update_groups_while_evicting` uses `insert_one` per row (grouped)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/cov.rs#L167-L180> streaming `new_pearson_corr_reduction`: the same primitive-numeric check
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/cov.rs#L297-L310> streaming corr finish: null at weight 0, else `PearsonState::finalize`
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/datatypes/dtype.rs#L648-L650> `is_primitive_numeric`: float or integer
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/lower_expr.rs#L2334-L2347> ungrouped `cov`/`corr` lower to a streaming reduction
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/lower_group_by.rs#L516-L523> grouped `cov`/`corr` lower to a streaming reduction
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/nodes/reduce.rs#L42-L104> ungrouped streaming reduce: each pipeline folds its morsels into a local state (`update_group`), the local states merge in pipeline order (`combine_subset`)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/mod.rs#L396-L455> `VecGroupedReduction`: `update_group` calls `reduce_ca` on a morsel; `update_groups_subset` calls `reduce_one` per row
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/mod.rs#L457-L528> `update_groups_while_evicting` (per row `reduce_one`) and `combine_subset` (`combine`)
- 2026-11-04, manual-repro, by characterization pipeline round 2 (aggregates): Polars 2.1.0 (Python) from the project's environment, macOS arm64, `POLARS_MAX_THREADS=2`; each `LazyFrame` collected with `engine="in-memory"` and `engine="streaming"`.
  - Decimal(10, 2) columns a = \[1.10, 2.20, 3.35\], b = \[1.00, 2.00, 4.00\]: pl.cov('a', 'b') is 1.6916666666666667 and pl.corr('a', 'b') 0.9843241382880894 in memory; streaming raises InvalidOperationError: `cov` (`corr`) operation not supported for dtype `decimal[10,2]`
  - Int64 a = \[5\], b = \[7\]: pl.cov null on both engines; a = \[5, 5, 5\], b = \[1, 2, 3\]: 0.0 on both
- 2026-11-04, source-reading, by characterization pipeline round 2 (aggregates): Retitled from "`cov`: two-pass blocks with Chan merge; Welford when streaming" and the verdict from "two-pass per block + Chan (in memory); Welford (streaming); no clamp": the streaming engine uses Welford's update only when grouped; ungrouped it runs the block algorithm of the in-memory path. The verdict also names PL-5 (streaming `cov` of `Decimal` raises).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/cov.rs#L65-L125> `update_group` (ungrouped) merges `moment::cov` per chunk; `update_groups_while_evicting` (grouped) uses `insert_one`
- 2026-11-04, engine-test, by characterization pipeline round 3 (aggregates): Confirms the null for a weight at most `ddof` on both engines. No test at py-2.1.0 runs `cov` or `corr` of a `Decimal` column on the streaming engine, so PL-5 has no test either way.

stics.py#L74-L96> `test_cov_corr_mixed_float_schema`, both engines: `cov` and `corr` of `Float32` with `Float64` are `Float64`, grouped and not - 2026-11-04, probe, by characterization pipeline round 4 (streaming probes): Confirms PL-5 on the streaming engine: `cov` of two `Decimal(10, 2)` columns raises `InvalidOperationError` (`cov` operation not supported for dtype `decimal[10,2]`), where memory gives 2.625 (and `corr` 0.9707253433941508).

`python -m sverify_dev.probe_polars --diff --write` runs each observation (`STREAMING_OBSERVATIONS`, python/tools/sverify_dev/probe_polars.py) with `collect(engine='in-memory')` and `collect(engine='streaming')` and records both results. Polars 2.1.0 (Python), macOS arm64. - probe `s-cov-decimal` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, docs, by characterization pipeline reverse pass - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.cov.html> states ddof as the divisor N - ddof; silent on a weight at most ddof (null), the algorithm, dtypes and engines - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/test_statistics.py#L98-L104> `test_cov`: cov(A, B) of fruits_cars is -2.5, Float64 (lazy collect, default engine). No upstream test of Decimal input - 2026-11-04, engine-test, by characterization pipeline reverse pass: From the reverse pass's check of PL-5, which this fact records. - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/test_statistics.py#L269-L293> no test of cov/corr on Decimal; skew's streaming-vs-in-memory hypothesis test includes pl.Decimal in its dtypes, so the suite expects decimal parity for moment reductions - 2026-11-07, probe, by sverify_dev.probe_statistics (statistics evidence session for \#918 Part B and D30), polars 2.1.0, streaming engine (`collect(engine="streaming")`), ungrouped and grouped, Python, macOS arm64: shift-0 … shift-1e+12: {4, 7, 13, 16} + s for s in 0, 1e6, 1e8, 1e9, 1e12, y = 2x. - in [`python/tools/sverify_dev/probe_statistics.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/probe_statistics.py) - pl.cov(x, y, ddof=1) 60.0, ddof=0 45.0 at every shift, ungrouped and grouped - n1: ddof=1 null, ddof=0 0.0; a NaN or ±inf in x: NaN - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `s-cov-decimal` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)


## polars-first-last: `first`, `last`: the first and last row in input order, NULL included


Engine: polars py-2.2.0; area: aggregates; status: no-finding; evidence: probe.


Verdict: input order, deterministic; NULLs taken unless `ignore_nulls=True`

`first` and `last` take the first and last row of the group in input order, also when it is NULL; `ignore_nulls=True` skips NULLs. Over 200 000 rows in 10 groups, in memory and streaming, `first` was the least row index, `last` the greatest, and the list a group collects (`pl.col(x)` in `agg`, `implode`) kept input order.

`str.join` concatenates in that order and skips NULLs.

Streaming, `first` and `last` are reductions keyed by the morsel's sequence number: `first` keeps the value of the lowest sequence number (the first row of a morsel, or the earliest row of a group in it), `last` the highest (a later row of the same morsel replaces it), and pipelines merge by the same rule. So they follow input order as far as morsel numbers do. `implode` with `maintain_order` (the list `agg(pl.col(x))` builds) has no streaming lowering: a group_by with it falls back to the in-memory engine, and ungrouped it runs in the in-memory fallback. `implode(maintain_order=False)` streams and keeps no order.

The reference: `tie_pick`: any row of the group (each measure may take its own); `tie_order`: any order for [string_agg](../reference/sql.Dialect.md#sverify.sql.Dialect.string_agg) and `array_agg`. Polars's choice is allowed, and deterministic where DuckDB's depends on parallelism (duckdb-mode-ties).

Options: `tie_pick`, `tie_order`, `agg_nulls`.

Rows of the choice tables: `agg.pick` `tie_pick` (any); `agg.first` `tie_pick` (any); `agg.first` `agg_nulls` (any); `agg.seq` `tie_order` (any); `agg.list` `tie_order` (any).

Constructs: `first`, `last`, `implode`, `str.join`, `group_by`.

Settings: `{"engine": ["streaming", "in-memory"]}`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `first-last` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `first-input-order` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `string-agg` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, source-reading, by characterization pipeline round 2 (aggregates): Read at tag py-2.1.0 (commit 7f902bd3).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/first_last.rs#L56-L102> `First::should_replace` keeps the lowest sequence id, `Last` the highest (`new >= old`)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/first_last.rs#L160-L195> `combine`, `reduce_one`, `reduce_ca` by sequence id; `reduce_ca` takes the morsel's first or last value
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/nodes/reduce.rs#L63-L78> each morsel's `seq` is passed to `update_group`
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/convert.rs#L104-L119> streaming implode: only `maintain_order: false` (unordered); `Implode { .. }` otherwise `todo!()`
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/lower_group_by.rs#L632-L640> grouped: `Implode { maintain_order: false }` lowers
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/lower_group_by.rs#L709-L713> grouped: `Implode { maintain_order: true }` does not (the group_by falls back)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/lower_expr.rs#L2276-L2280> ungrouped `Implode`: in-memory fallback
- 2026-11-04, engine-test, by characterization pipeline round 3 (aggregates): Pins on the streaming engine that `first` and `last` take the group's first and last row in input order, NULL included, across morsels and partitions.

Polars's CI runs the unit tests by default, where a lazy [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) without [engine](../reference/io.Stored.md#sverify.io.Stored.engine) runs the streaming engine (also once with `POLARS_IDEAL_MORSEL_SIZE=4`), and again with `POLARS_ENGINE_AFFINITY=in-memory` (.github/workflows/test-python.yml#L55-L78, \#L168-L178); eager `Series` and `DataFrame` calls run in memory. Read at tag py-2.1.0 (commit 7f902bd3), not run. - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/streaming/test_streaming_group_by.py#L786-L808> `test_streaming_group_by_first_last_stored`, `engine='streaming'` with morsels of 32, hot tables of 4 and stored partitions: over `k = i % 50`, `v = i if i >= 50 else NULL`, `first` is NULL, `last` 950 + k, `first(ignore_nulls=True)` 50 + k, `last(ignore_nulls=True)` 950 + k - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/streaming/test_streaming_group_by.py#L43-L125> `test_streaming_group_by_types`, streaming: `first` and `last` of strings, booleans and dates follow input order within the group - 2026-11-04, probe, by characterization pipeline round 4 (streaming probes): Streaming agrees with memory: over 100 000 rows in 7 groups, `first` and `last` are the group's least and greatest row index, and the list `agg(pl.col('i'))` builds is in input order.

`python -m sverify_dev.probe_polars --diff --write` runs each observation (`STREAMING_OBSERVATIONS`, python/tools/sverify_dev/probe_polars.py) with `collect(engine='in-memory')` and `collect(engine='streaming')` and records both results. Polars 2.1.0 (Python), macOS arm64. - probe `s-first-last-grouped` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `s-implode-order` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `first-input-order` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `first-input-order` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `first-last` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `first-last` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `s-first-last-grouped` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `s-implode-order` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `string-agg` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `string-agg` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-mean-float: `mean` of floats: the sum by the count


Engine: polars py-2.1.0; area: aggregates; status: open; evidence: probe.


Verdict: sum / n

`mean` is the sum (polars-sum-float, pairwise or Kahan by path) divided by the count.

The mean sums in `f64` whatever the input: `_sum_as_f64` (pairwise, `f32` lanes widened to `f64`) ungrouped, `KahanSum<f64>` per index group in memory. A `Float32` mean is that `f64` quotient rounded to `f32`.

Streaming: `NumMeanReducer` keeps an `f64` sum and a count; a morsel adds its `_sum_as_f64`, a grouped row adds itself (`reduce_one`), and pipelines merge by adding sums and counts. So a grouped mean is Kahan in memory and a plain left-to-right `f64` sum when streaming, as for `sum` (polars-sum-float).

Order class (in memory): (a) ungrouped, `_sum_as_f64`: the pairwise kernel per chunk (`Float32` lanes widened exactly to `f64`), chunks added in turn, then one division by the count; index-grouped, Kahan in `f64`, then the division; a `Float32` mean rounds the `f64` quotient to `f32`. (b) Pairwise: γ\_{h+1} Σ\|x_i\| / n with h as in polars-sum-float (Higham §4.2); Kahan: (2u + O(nu²)) Σ\|x_i\| / n plus the quotient's u (§4.3); u = 2⁻⁵³; the `Float32` result adds one rounding at 2⁻²⁴. (c) The source below; s-group-mean-cancel (0.5 in memory). (d) Ungrouped `Float64`: ANY. Grouped (Kahan): no Lean order. `Float32`: the sum refines ANY on the widened values, but the final rounding to `f32` is outside `AggFn.avg`, which returns the double quotient.

Superseded for sverify by polars-mean-float-streaming at the same version: this fact records the in-memory engine, a setting sverify does not run. Sverify runs Polars's streaming engine and refuses `engine_affinity` 'in-memory' (`sverify_polars.SETTINGS`, test_engine_settings.py::test_polars_engine_affinity).

The reference: `AggFn.avg` is `floatAvgCR` (D25): the exact sum of the doubles divided by the count, rounded once; non-finite values as for `SUM`. NULL without values. An engine's sum divided by n is within the plan's bound (`sum_order`, `StdModel.epsilon_avg_cr`).

Options: `sum_order`, `rounding`.

Rows of the choice tables: `agg.fsum` `sum_order` (fp32, fp64); `agg.fsum` `rounding` (fp32, fp64; evidence source).

Constructs: `mean`, `avg`.

Settings: `{"engine": "in-memory"}`.

See: issues [\#54](https://github.com/AlexanderNenninger/substrait-lean/issues/54), [\#85](https://github.com/AlexanderNenninger/substrait-lean/issues/85), [\#1608](https://github.com/AlexanderNenninger/substrait-lean/issues/1608); superseded by [polars-mean-float-streaming](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/polars-facts.md#polars-mean-float-streaming).

Provenance:

- 2026-11-03, source-reading, by coordinator subagent of session local_974f7865 (aggregate-algorithms research): Read at tag py-2.1.0 (commit 7f902bd3).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/frame/group_by/aggregations/mod.rs#L867-L891>
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/float_sum.rs#L194-L215>
- 2026-11-04, source-reading, by characterization pipeline round 2 (aggregates): Read at tag py-2.1.0 (commit 7f902bd3).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/aggregate/mod.rs#L135-L137> `_sum_as_f64`
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/aggregate/mod.rs#L240-L246> `mean`: `_sum_as_f64` over the non-null count
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/frame/group_by/aggregations/mod.rs#L952-L990> in-memory grouped mean of floats: `KahanSum` of the values as `f64`
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/mean.rs#L29-L52> streaming finish: `f64` sum over the count, cast to `f32` for `Float32`
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/mean.rs#L80-L124> `NumMeanReducer`: `(f64, usize)` state, plain `+=`
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/nodes/reduce.rs#L42-L104> ungrouped streaming reduce: each pipeline folds its morsels into a local state (`update_group`), the local states merge in pipeline order (`combine_subset`)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/mod.rs#L396-L455> `VecGroupedReduction`: `update_group` calls `reduce_ca` on a morsel; `update_groups_subset` calls `reduce_one` per row
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/mod.rs#L457-L528> `update_groups_while_evicting` (per row `reduce_one`) and `combine_subset` (`combine`)
- 2026-11-04, probe, by characterization pipeline round 4 (streaming probes): Narrowed to the in-memory engine; the streaming engine is in polars-mean-float-streaming. Its grouped mean of 1e16, 1, 1, -1e16 is 0.25 or 0.0 depending on the run (in memory 0.5), which this fact did not say.

`python -m sverify_dev.probe_polars --diff --write` runs each observation (`STREAMING_OBSERVATIONS`, python/tools/sverify_dev/probe_polars.py) with `collect(engine='in-memory')` and `collect(engine='streaming')` and records both results. Polars 2.1.0 (Python), macOS arm64. - probe `s-group-mean-cancel` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, source-reading, by characterization pipeline round 5 (summation order classes): Read at tag py-2.1.0 (commit 7f902bd3). - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/aggregate/mod.rs#L135-L137> \_sum_as_f64 - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/aggregate/mod.rs#L240-L246> mean: \_sum_as_f64 / count - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/frame/group_by/aggregations/mod.rs#L952-L990> agg_mean: KahanSum of f64 per index group - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/float_sum.rs#L254-L265> the first n mod 128 values added in turn, then mainsum + restsum - <https://epubs.siam.org/doi/10.1137/1.9780898718027.ch4> Higham, Accuracy and Stability of Numerical Algorithms (2nd ed., SIAM 2002), ch. 4 Summation: §4.2 recursive, pairwise and any-order bounds; §4.3 compensated summation - 2026-11-19, manual-repro, by track A's Lean worker (#1608 12b-1, D35 amended 2026-11-19), polars Python package, macOS arm64: Exactness on small integers: where every value is an integer-valued double and the magnitudes sum to at most 2^53, the engine's sum is the exact sum and its mean the exact mean rounded once (python/tests/\_int_sums.py's cases). This is the evidence for D35's amendment on this engine's sum_order row. - in [`engines/polars/tests/test_polars_int_sums.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/tests/test_polars_int_sums.py) mean, streaming over seven chunks and grouped in memory: the exact mean rounded once in every case


## polars-mean-float-streaming: `mean` of floats on the streaming engine: varies between runs when grouped


Engine: polars py-2.2.0; area: aggregates; status: open; evidence: probe.


Verdict: f64 sum / n; grouped, the order of the additions varies between runs

On the streaming engine `mean` is `NumMeanReducer`: an `f64` sum and a count. A morsel adds its `_sum_as_f64`, a grouped row adds itself, and pipelines merge by adding sums and counts. A `Float32` mean is the `f64` quotient rounded to `f32`.

The grouping of the additions follows the scheduling of morsels, so a grouped mean can change between runs: one `Float64` group of 1e16, 1, 1, -1e16 gave 0.5, 0.25 and 0.0 on different runs (in memory, Kahan: 0.5). A frame of 2 to 4 rows streams as one-row morsels on a 10-thread machine, so which pipelines add which rows, and in what order their partial sums merge, changes between runs. Its sum takes the same additions as polars-sum-float-streaming's (2.0, 1.0 or 0.0 over 200 runs; always 0.0 with `POLARS_MAX_THREADS=1` or 2), so the mean is that sum divided by 4; the mean's own counts were not recorded. The recorded s-group-mean-cancel (`differ` 0, streaming 0.5) is one outcome among several. The in-memory engine's algorithms are in polars-mean-float.

Order class (streaming): (a) `NumMeanReducer` keeps an `f64` sum: ungrouped, each morsel adds its `_sum_as_f64` (pairwise per chunk) and pipelines merge in turn; grouped, each row is added in turn per pipeline and the pipelines' sums merge; one division by the count, rounded to `f32` for `Float32`. (b) Any tree: γ\_{h+1} Σ\|x_i\| / n, h as in polars-sum-float-streaming, at most n − 1 (Higham §4.2), u = 2⁻⁵³; `Float32` adds one rounding at 2⁻²⁴. (c) The source below; s-group-mean-cancel (0.25 and 0.0 on different runs). (d) `Float64`: ANY. `Float32`: the `f64` sum of the widened values refines ANY, and the final rounding to `f32` is outside `AggFn.avg`.

The docs are silent on the summation order, its variation between runs and the `f64` sum of a `Float32` mean: a docs gap.

No upstream test pins the streaming summation order; it may change between versions.

The reference: `AggFn.avg` is `floatAvgCR` (D25): the exact sum of the doubles divided by the count, rounded once; non-finite values as for `SUM`. NULL without values. An engine's sum divided by n is within the plan's bound (`sum_order`, `StdModel.epsilon_avg_cr`).

Options: `sum_order`, `rounding`, `empty_group_aggregates`.

Rows of the choice tables: `agg.fsum` `sum_order` (fp64); `agg.fsum` `sum_order` (fp32; evidence probe); `agg.fsum` `rounding` (fp64); `agg.fsum` `rounding` (fp32; evidence probe); `agg.fsum` `empty_group_aggregates` (fp32, fp64; evidence probe).

Constructs: `mean`, `avg`.

Settings: `{"engine": "streaming"}`.

See: issues [\#54](https://github.com/AlexanderNenninger/substrait-lean/issues/54), [\#85](https://github.com/AlexanderNenninger/substrait-lean/issues/85); supersedes [polars-mean-float](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/polars-facts.md#polars-mean-float).

Provenance:

- 2026-11-04, probe, by characterization pipeline round 4 (streaming probes): s-group-mean-cancel: 0.5 in memory; streaming 0.25 in the recorded run and 0.0 in another, so the result depends on the run.

`python -m sverify_dev.probe_polars --diff --write` runs each observation (`STREAMING_OBSERVATIONS`, python/tools/sverify_dev/probe_polars.py) with `collect(engine='in-memory')` and `collect(engine='streaming')` and records both results. Polars 2.1.0 (Python), macOS arm64.

Corrected (thread-count runs): s-group-mean-cancel's recorded differ 0 (streaming 0.5) is one outcome among several; on 10 threads the streaming mean varies by run, and one or two threads give the sum 0.0. - probe `s-group-mean-cancel` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, source-reading, by characterization pipeline round 4 (streaming probes): Carried over from polars-mean-float's round-2 reading. The `Float32` row rests on it: the probes ran `Float64` only. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/mean.rs#L29-L52> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/mean.rs#L80-L124> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/nodes/reduce.rs#L42-L104> - 2026-11-04, source-reading, by characterization pipeline round 5 (summation order classes): Read at tag py-2.1.0 (commit 7f902bd3). - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/mean.rs#L29-L52> finish: f64 sum / count, cast to f32 for Float32 - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/mean.rs#L73-L124> NumMeanReducer: reduce_ca adds \_sum_as_f64, reduce_one and combine `+=` - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/nodes/reduce.rs#L42-L104> ungrouped: one state per pipeline, merged in pipeline order - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/mod.rs#L457-L528> grouped: reduce_one per row; combine_subset merges the pipelines' states - <https://epubs.siam.org/doi/10.1137/1.9780898718027.ch4> Higham, Accuracy and Stability of Numerical Algorithms (2nd ed., SIAM 2002), ch. 4 Summation: §4.2 recursive, pairwise and any-order bounds; §4.3 compensated summation - 2026-11-04, docs, by characterization pipeline reverse pass - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.mean.html> silent on the summation algorithm, run-to-run variation and Float32 handling; engine-support in-memory, streaming, distributed - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/streaming/test_streaming_scalar_window.py#L84> streaming `mean().over()` compared with in memory under `check_exact=False`: the test suite tolerates rounding differences. No test pins the streaming order - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/aggregation/test_aggregations.py#L737-L740> `test_mean_overflow`: Int64 mean of \[9223372036854775800, 100\] is a float ≈ 4.611686018427388e18 (eager, in memory) - 2026-11-04, probe, by regression-test runs on macOS arm64, 10 threads (reported to the characterization pipeline): Corrected the description: the 4-row grouped mean is not fixed on streaming. The recorded differ 0 is one outcome; the regression-test runs saw it vary on 10 threads, as the sum does (2.0 ×92, 1.0 ×75, 0.0 ×33 over 200 runs; always 0.0 on 1 or 2 threads). - probe `s-group-mean-cancel` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-15, probe, by session \#746 (Polars evidence), sverify_dev.probe_polars observations, Polars 2.1.0, streaming engine with POLARS_MAX_THREADS=1 (the observations that depend on it set it; each equals the in-memory result, probes-streaming.json): A Float32 mean is the f64 sum's quotient rounded (16777218 / 3 = 5592406.0); the mean of no values is NULL, and of a NULL group NULL, at both widths. - in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json) construct float32-mean-grouped: \[5592406.0, 5592406.0\] - in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json) construct float-sum-mean-empty: {'Float32': \[0.0, None, 0.0, 0.0, None\], 'Float64': \[0.0, None, 0.0, 0.0, None\]} - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `float-sum-mean-empty` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `float-sum-mean-empty` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `float32-mean-grouped` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `float32-mean-grouped` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `s-group-mean-cancel` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)


## polars-min-max-nan: `min`, `max` and `max_horizontal` skip NaN


Engine: polars py-2.2.0; area: aggregates; status: open; evidence: probe.


Verdict: NaN is ignored unless every value is NaN; `nan_max` propagates it

`max` over 1, NaN, -inf, inf is inf and `arg_max` points at inf, though `sort` puts NaN last: the aggregates skip NaN, and give NaN only when there is nothing else (`max(NaN, NULL)` is NaN). `pl.max_horizontal(x, NaN)` is x. `nan_max` and `nan_min` propagate NaN.

`min` and `min_horizontal` agree with NaN-as-greatest, since a NaN is never the least of a group with a number.

`Float32` and `Float64` share the code, and the streaming reducers call the in-memory kernel per morsel and merge with the same `min_ignore_nan`, so both widths and both engines skip NaN.

The `nan_min` docstring names numpy's `nanmax` and gets numpy's NaN handling backwards: PL-10, a text fix.

No upstream test pins NaN in `min` and `max` on the streaming engine; it may change between versions.

Rendering of [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest)/[least](../reference/sql.Dialect.md#sverify.sql.Dialect.least) of doubles (#2824 P2, ruling 314): the arguments' order keys (`ordered`: NaN above every number, one zero) in one list, the first extreme's index by `list.arg_max`/`arg_min`, which skip NULL and NaN; for doubles the first NaN's index takes precedence for [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest) and is the fallback for [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least); the value at that index (`list.get`). NULL where every argument is. `Value.pick`'s answer on every pair of NULL, ±NaN, ±0.0, ±inf, ±1.0 and 2.5, bit for bit.

The reference: `MAX`, [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest) follow `nan_order: GREATEST`, so `max(1, NaN)` is NaN. The Polars translation writes the shim `max_nan_greatest` for `MAX` of doubles (#697) and needs a NaN check for [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest); 20 of 144 rows of [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest) differ.

Options: `nan_order`.

Rows of the choice tables: `agg.order` `nan_order` (fp32, fp64); `cmp` `nan_order` (fp64).

Constructs: `min`, `max`, `arg_max`, `max_horizontal`, `min_horizontal`, `nan_max`, `nan_min`.

Settings: `{"engine": ["streaming", "in-memory"]}`.

See: upstream ledger [PL-10](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/upstream-bugs.md#PL-10), [ST-4](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/spec-gaps.md#ST-4).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `min-max-nan` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `min-max-only-nan` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `pl.max_horizontal(Float64, Float64)` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `pl.min_horizontal(Float64, Float64)` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, source-reading, by characterization pipeline round 2 (aggregates): Read at tag py-2.1.0 (commit 7f902bd3).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-utils/src/min_max.rs#L87-L133> floats: `min_ignore_nan` is `f32::min`/`f64::min`, `max_ignore_nan` `max`; one macro for `f32` and `f64`
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/min_max/simd.rs#L239-L256> SIMD kernel: `simd_min`/`simd_max` from a NaN start, then `reduce_min`/`reduce_max`
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/min_max/simd.rs#L373-L374> the kernel for `f32` (16 lanes) and `f64` (8 lanes)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/aggregate/mod.rs#L139-L192> `ChunkAgg::min`/`max`: the sorted flag's first or last value, else the kernel per chunk merged by `min_ignore_nan`
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/min_max.rs#L17-L99> streaming: `Min`/`Max` for `Float32` and `Float64` unless `propagate_nans` (`nan_min`, `nan_max`)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/min_max.rs#L217-L270> streaming `Min`/`Max`: `reduce_ca` is `ChunkAgg::min`/`max`, `combine` is `MinMax::min_ignore_nan`/`max_ignore_nan`
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/frame/group_by/aggregations/mod.rs#L494-L540> in-memory grouped `min`: `min_ignore_nan` per group
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/nodes/reduce.rs#L42-L104> ungrouped streaming reduce: each pipeline folds its morsels into a local state (`update_group`), the local states merge in pipeline order (`combine_subset`)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/mod.rs#L396-L455> `VecGroupedReduction`: `update_group` calls `reduce_ca` on a morsel; `update_groups_subset` calls `reduce_one` per row
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/mod.rs#L457-L528> `update_groups_while_evicting` (per row `reduce_one`) and `combine_subset` (`combine`)
- 2026-11-04, manual-repro, by characterization pipeline round 2 (aggregates): Polars 2.1.0 (Python) from the project's environment, macOS arm64, `POLARS_MAX_THREADS=2`; each `LazyFrame` collected with `engine="in-memory"` and `engine="streaming"`.
  - Float32 and Float64 column \[1.0, NaN, -1.0\] in one group: min -1.0 and max 1.0, in select and group_by, in memory and streaming
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.max.html> Example: \[-1.0, NaN, 1.0\].max() is 1.0 (SRC py-polars/src/polars/expr/expr.py L3609-L3627); min gives -1.0 (L3666-L3684).
  - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.nan_max.html> nan_max/nan_min 'propagate/poison encountered NaN values'; Polars 'defaults to ignoring them' (expr.py L3723-L3769).
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/datatypes/test_float.py#L8-L64> `test_nan_in_group_by_agg`, `test_nan_aggregations`, `test_sorted_nan_max_12931`: max/min skip NaN (\[1, NaN, 2, 3\] max 3.0 min 1.0, nan_max/nan_min NaN; sorted \[1, 2, NaN\] max 2.0), select and group_by, eager, in memory.
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/aggregation/test_aggregations.py#L961-L1000> `test_nan_inf_aggregation`: group \[NaN, 5\] min 5 max 5, \[NaN, None\] NaN, eager.
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/aggregation/test_horizontal.py#L768-L784> `test_min_max_horizontal_with_nan_28682`: min_horizontal(NaN, 20, 30) 20, max_horizontal 30, eager. No streaming test with NaN in min/max.
- 2026-11-05, manual-repro, by session polars-minmax-doubles (#697): Polars 2.1.0 (Python) from the project's environment, macOS arm64; each `LazyFrame` collected with `engine="streaming"`. The translation now runs `MIN` and `MAX` of doubles with the shim `max_nan_greatest` (`Polars.max_nan_greatest`, `Polars.min_ignore_nan`, `engines/polars/Sverify/Polars/Shims.lean`).
  - Float64 column, streaming engine: \[1.0, NaN, -1.0\] min -1.0 max 1.0; \[NaN, NULL\] min and max NaN; \[NULL, NULL\] NULL; \[NaN, inf\] min and max inf. The same in select, group_by and `.over` (a window).
- 2026-11-29, probe, by Claude session for \#2824 (Polars R3, ruling 314), Polars 2.1.0 against Rel.eval
  - test `engines/polars/tests/test_polars_renderings.py::test_p2_greatest_least_of_doubles`
- 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions.
  - probe `min-max-nan` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `min-max-nan` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)
  - probe `min-max-only-nan` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `min-max-only-nan` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)
  - probe `pl.max_horizontal(Float64, Float64)` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `pl.max_horizontal(Float64, Float64)` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)
  - probe `pl.min_horizontal(Float64, Float64)` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `pl.min_horizontal(Float64, Float64)` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)
  - test `engines/polars/tests` sverify's Polars tests on 2.2.0, sverify's version gate lifted for the run: 568 of 570 pass, the 2 others being test_probe_polars's checks that probes.json and probes-streaming.json are 2.1.0's; all 570 pass on 2.1.0


## polars-min-max-zero: `min` and `max` of ±0: the sign is the platform's


Engine: polars py-2.2.0; area: aggregates; status: open; evidence: probe.


Verdict: `f64::min`/`simd_min` pick the zero; -0.0 for `min` on arm64

`min` and `max` of doubles combine values with Rust's `f32::min`/`f64::min` (`max`) and the SIMD kernel's `simd_min`/`simd_max`, which give either zero when the operands are 0.0 and -0.0. On macOS arm64 `min` over {0.0, -0.0} is -0.0 and `max` is 0.0 in either input order, for `Float32` and `Float64`, grouped or not, on both engines. On Linux x86_64 `max` of \[0.0, -0.0\] is -0.0 too.

With the column's sorted flag set, `min` returns the first non-null value and `max` the last, so it returns the zero the sort put first, and the sort holds the two zeros equal (polars-zero-order).

No upstream test pins this; it may change between versions.

The reference: One zero (`zero_sign: ONE_ZERO`, \#89): `-0.0` is `0.0` everywhere, so `MIN` and `MAX` over zeros are `0.0`.

Options: `zero_sign`.

Rows of the choice tables: `agg.order` `zero_sign` (fp32, fp64).

Constructs: `min`, `max`.

Settings: `{"engine": ["streaming", "in-memory"]}`.

See: issues [\#89](https://github.com/AlexanderNenninger/substrait-lean/issues/89).

Provenance:

- 2026-11-04, source-reading, by characterization pipeline round 2 (aggregates): Read at tag py-2.1.0 (commit 7f902bd3).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-utils/src/min_max.rs#L87-L133> floats: `min_ignore_nan` is `f32::min`/`f64::min`, `max_ignore_nan` `max`; one macro for `f32` and `f64`
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/min_max/simd.rs#L239-L256> SIMD kernel: `simd_min`/`simd_max` from a NaN start, then `reduce_min`/`reduce_max`
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/min_max/simd.rs#L373-L374> the kernel for `f32` (16 lanes) and `f64` (8 lanes)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/aggregate/mod.rs#L139-L192> `ChunkAgg::min`/`max`: the sorted flag's first or last value, else the kernel per chunk merged by `min_ignore_nan`
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/min_max.rs#L17-L99> streaming: `Min`/`Max` for `Float32` and `Float64` unless `propagate_nans` (`nan_min`, `nan_max`)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/min_max.rs#L217-L270> streaming `Min`/`Max`: `reduce_ca` is `ChunkAgg::min`/`max`, `combine` is `MinMax::min_ignore_nan`/`max_ignore_nan`
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/frame/group_by/aggregations/mod.rs#L494-L540> in-memory grouped `min`: `min_ignore_nan` per group
  - <https://doc.rust-lang.org/std/primitive.f64.html#method.min> `f64::min` returns the other operand for a NaN; for operands that compare equal, such as 0.0 and -0.0, it may return either
- 2026-11-04, manual-repro, by characterization pipeline round 2 (aggregates): Polars 2.1.0 (Python) from the project's environment, macOS arm64, `POLARS_MAX_THREADS=2`; each `LazyFrame` collected with `engine="in-memory"` and `engine="streaming"`.
  - Float32 and Float64 columns \[0.0, -0.0\] and \[-0.0, 0.0\] in one group: the sign of min is -1 and of max +1, in select and group_by, in memory and streaming
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://docs.pola.rs/user-guide/concepts/data-types-and-structures/#floating-point-numbers> No guarantee on the sign of zero (data-types-and-structures.md L180-L184); Expr.min/max docstrings silent. No upstream test pins the sign of min/max over 0.0 and -0.0.
- 2026-11-05, manual-repro, by session polars-minmax-doubles (#697): Polars 2.1.0 (Python) from the project's environment, macOS arm64; `engine="streaming"`. The translation gives Polars's zero, a member of the class, up to which `Polars.min_ignore_nan` and `Polars.max_nan_greatest` state the result (ruling 301).
  - Float64 columns \[0.0, -0.0\] and \[-0.0, 0.0\], streaming engine: min -0.0 and max 0.0, in select, group_by and `.over` (a window).
- 2026-11-05, manual-repro, by CI of PR \#718 (test (polars snowflake), job 127139080369): Polars 2.1.0 (Python); `engines/polars/tests/test_polars_shims.py::test_polars_skips_nan_and_keeps_either_zero_and_the_shims_do_not` before it stopped pinning the native `max`.
  - Float64 column \[0.0, -0.0\], streaming engine, Linux x86_64 (GitHub's ubuntu-latest): min -0.0 and max -0.0, where macOS arm64 gives max 0.0. The zero is the platform's.
- 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions.
  - test `engines/polars/tests` sverify's Polars tests on 2.2.0, sverify's version gate lifted for the run: 568 of 570 pass, the 2 others being test_probe_polars's checks that probes.json and probes-streaming.json are 2.1.0's; all 570 pass on 2.1.0
- 2026-11-30, manual-repro, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: The same output on 2.2.0 as on 2.1.0.
  - the repros of this fact's earlier provenance, rerun on 2.1.0 and on 2.2.0 by one script, in memory and streaming where the fact says so


## polars-mode: [mode](../reference/sql.Dialect.md#sverify.sql.Dialect.mode) returns every most frequent value


Engine: polars py-2.2.0; area: aggregates; status: open; evidence: fuzz.


Verdict: a list of all modes, in no stated order

[mode](../reference/sql.Dialect.md#sverify.sql.Dialect.mode) returns all the values tied for most frequent, as several rows (a list per group); with `maintain_order=True` in order of first occurrence, otherwise in an unspecified order. NULL counts as a value (`[None, None, True].mode()` is `[None]`), on both engines. `mode().first()` picks one.

The docs are silent on the default order and on NULL counting as a value: a docs gap.

No upstream test pins the streaming engine's tie order; it may change between versions.

The reference: `MODE` returns one value, any of the tie (`tie_pick`). A writer takes one element of Polars's list.

Options: `tie_pick`.

Constructs: [mode](../reference/sql.Dialect.md#sverify.sql.Dialect.mode).

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `mode-ties` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `aggregates-empty` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

The observations' frames hold a few rows, which streaming runs as one-row morsels; the probes' 6000-row columns cover morsels of many rows.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `mode-ties` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `aggregates-empty` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, source-reading, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/chunked_array/mode.rs#L4-L37> in memory: group_tuples(parallel, maintain_order), keep every group of maximal size in group order; NULL is a group - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/lower_expr.rs#L988-L1052> streaming ungrouped: group_by(value).agg(len), filter(count == max(count)); tie order from the streaming group_by unless maintain_order - 2026-11-04, docs, by characterization pipeline reverse pass: Corrected the description: it said the order of the modes is not documented; the docs offer `maintain_order` and are silent on the default. Added NULL counting as a value. - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.mode.html> may return several values; maintain_order parameter; silent on the default order and on NULL counting as a value - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/test_mode.py#L7-L37> `test_mode`: ties \["B", "C"\] (order checked only with maintain_order), \[1, 2, 3\] all tied, \[None, None, True\] → \[None\] (eager, in memory) - 2026-11-04, probe, by characterization pipeline reverse pass - pl.LazyFrame({'x': \[None, None, True\]}).select(pl.col('x').mode()).collect(engine='streaming') is \[None\]: NULL counts as a value on the streaming engine too (polars 2.1.0) - 2026-11-29, fuzz, by Claude session for \#2540 (S3b/P3), quantile_probe.py on homelab, job 1129-143935-daa15a; mode().first() on the laptop: 400 random groups per type (double, int64, string), each of 0, 1, 2, 3, 4, 5, 7, 10, 26 or 50 rows plus one NULL, about 10 % NULLs; the doubles draw from NaN, ±0.0, ±inf, ±1.0, 2.5, ±1e308, 5e-324 and the integers −5 to 5. Twelve fractions q: 0, 0.001, 0.1, 0.25, 0.3, 0.333, 0.5, 0.6, 0.75, 0.9, 0.999, 1. Each result is compared with a Python model of the reference (core/Sverify/Core/Aggregate.lean): `discIndex` (the value at ⌈n·q⌉, at least the first, of the sorted non-NULL values, NaN greatest, one zero), `contAllowed` (the value at the exact position or any double between its neighbours) and the modes (the most frequent values, NaN one value, ±0 one value). - `pl.col('v').drop_nulls().mode()` per group: 0 of 400 groups each of doubles, int64 and strings differ from the set of modes, so NaN counts as one value and -0.0 and 0.0 as one. - `v.mode().first()` over the non-NULL values with each zero made 0.0 and each NaN the positive NaN (`pl.when(v == 0).then(0.0).when(v.is_nan()).then(nan).otherwise(v)`), on the in-memory and the streaming engine: 0 of 2400 results is not a mode. Which mode it picks among ties is unstated (above). - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `aggregates-empty` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `aggregates-empty` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `mode-ties` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `mode-ties` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-nonfinite-aggregates: Aggregates over ±inf: NaN


Engine: polars py-2.2.0; area: aggregates; status: open; evidence: probe.


Verdict: `sum(inf, -inf)` and `std` over inf are NaN

A `sum` or `mean` over both infinities is NaN, and `std`, `var` over a group with an infinity are NaN.

`Float32` takes the same generic code in single precision, so a `Float32` sum of inf and -inf is NaN too, on both engines, grouped and not. Nothing checks for the infinities; the Kahan step keeps its error term only while it is finite, so it adds no NaN of its own.

A `sum` of finite values that overflows is `±inf` without raising: `sum` of 1e308 and 1e308 (`Float64`) and of 3e38 and 3e38 (`Float32`, summed in `Float32`) is inf, grouped and not, on both engines. `mean` of the `Float64` pair is inf; `mean` of the `Float32` pair sums in `f64` and is the finite 3.0000000054977558e+38.

The docs are silent on infinities and NaN in `sum`, `mean`, `var` and `std`: a docs gap.

No upstream test pins `inf + (-inf)` or `var` and `std` with an infinity; they may change between versions.

`var`, `std`, `cov` and `corr` of a group holding `+inf` or `-inf` in `x` are NaN (streaming, one thread): no operation of the plan makes the NaN, so it is `nan_creation`'s (the reference raises, D37). An infinity only in `y` leaves `var(x)` finite and makes `cov` and `corr` NaN; a single `inf` alone gives a null sample `var` and a NaN `corr`. Grouped, only the group holding the infinity is NaN.

`quantile_cont` and `median` over values holding both `-inf` and `+inf` give NaN at a fraction between the two infinite neighbours: the NaN is `nan_creation`'s (the reference raises, D37).

A variance, deviation or covariance of finite doubles whose correctly rounded value overflows is `+inf` (`var_pop`, `var_samp`, `stddev_pop`, `covar_pop`, `covar_samp` of \[1e200, -1e200\], ungrouped and grouped), where the reference raises (`AggFn.infAgg`, \#1601). `corr` of the same values is NaN, `inf / inf`: its exact value, 1, is finite, so `float_overflow` does not apply to it, and outside `Stat.fits` (values above 2³⁹⁸) `StatProps` allows any double.

The reference: `nan_creation`: raise (#257); a statistical aggregate of ±inf raises (`nan_creation`). ST-3 and ST-5 record that Substrait leaves both open.

Options: `nonfinite_aggregates`, `nan_creation`, `float_overflow`.

Rows of the choice tables: `agg.fsum` `nan_creation` (fp32, fp64); `agg.fsum` `float_overflow` (fp32, fp64); `agg.var` `nan_creation` (fp64; evidence probe); `agg.stat` `nan_creation` (fp64; evidence probe); `agg.quant` `nan_creation` (fp64; evidence probe); `agg.var` `float_overflow` (fp64); `agg.stat` `float_overflow` (fp64).

Constructs: `sum`, `mean`, `std`, `var`.

Settings: `{"engine": ["streaming", "in-memory"]}`.

See: upstream ledger [ST-3](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/spec-gaps.md#ST-3), [ST-5](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/spec-gaps.md#ST-5); issues [\#257](https://github.com/AlexanderNenninger/substrait-lean/issues/257).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `float-sum-nonfinite` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `float-std-inf` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, source-reading, by characterization pipeline round 2 (aggregates): Read at tag py-2.1.0 (commit 7f902bd3).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/float_sum.rs#L248-L290> plain IEEE additions, no finiteness check
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-utils/src/kahan_sum.rs#L37-L49> Kahan step: `new_err` kept only if finite
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/sum.rs#L89-L115> streaming: `+=` in the input's float type
- 2026-11-04, manual-repro, by characterization pipeline round 2 (aggregates): Polars 2.1.0 (Python) from the project's environment, macOS arm64, `POLARS_MAX_THREADS=2`; each `LazyFrame` collected with `engine="in-memory"` and `engine="streaming"`.
  - pl.LazyFrame({'g': \[1, 1\], 'x': \[inf, -inf\]}) with x Float32 and Float64: x.sum() is NaN in select and in group_by, in memory and streaming
- 2026-11-04, probe, by characterization pipeline session (float_overflow rows), polars 2.1.0
  - pl.LazyFrame({'g': \[1, 1\], 'x': \[big, big\]}) with x Float64 (big 1e308) and Float32 (big 3e38); select x.sum(), x.mean(), and group_by('g').agg the same; pl.LazyFrame(…).collect(engine=e) for e in ('in-memory', 'streaming'), polars 2.1.0 → Float64: (inf, inf) ungrouped and grouped; Float32: (inf, 3.0000000054977558e+38) ungrouped and grouped; streaming the same
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.sum.html> sum, mean, var and std pages are silent on infinities and NaN
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/aggregation/test_aggregations.py#L1747-L1750> `test_sum_inf_not_nan_25849`: grouped Float64 sum with one inf among finite values is inf (eager, in memory). No test of inf + -inf or var/std with inf
- 2026-11-15, manual-repro, by session optimistic-hopper-2d1785 (#1446 follow-up), probe script ps.py: Streaming engine, one thread.
  - Polars 2.1.0, `collect(engine="streaming")`, POLARS_MAX_THREADS=1, Float64: x = \[inf, 1, 2\] (or \[-inf, 1, 2\], \[inf, -inf, 1\], \[inf, inf\]) with y = \[1, 2, 4\]: `x.var(1)`, `x.var(0)`, `x.std(1)`, `x.std(0)`, `pl.cov(x, y)` and `pl.corr(x, y)` are all NaN, grouped too (a second group of \[3, 4\] with y = \[5, 7\] gives var 0.5, corr 1.0); x = \[1, 2, 3\], y = \[inf, 2, 5\]: var(x) 1.0, cov and corr NaN; x = \[inf\], y = \[1\]: var(1) null, var(0) NaN, corr NaN
- 2026-11-15, manual-repro, by session optimistic-hopper-2d1785 (±∞ aggregate cleanup, PR 2), probe scripts pq.py, pq2.py (Polars), spq3.py (Spark on homelab-run)
  - Polars 2.1.0 (streaming engine, POLARS_MAX_THREADS=1): `quantile(p, 'linear')` of \[-inf, +inf\] at p = 0.25, 0.5, 0.75 is NaN (-inf at 0.0, +inf at 1.0); of \[-inf, 1\] it is NaN at 0.25, 0.5, 0.75 and 1 at 1.0; of \[-inf, 1, +inf\]: NaN at 0.25, 1 at 0.5, +inf at 0.75; of \[-inf, -inf, 1\]: -inf at 0.25 and 0.5, NaN at 0.75; of \[1, +inf\]: +inf. `lo + (hi − lo)·w` is NaN wherever `lo` is -inf and `hi` is greater.
- 2026-11-23, probe, by lean-c session (#1601), polars 2.1.0, Python 3.12, macOS arm64: Probed for the agg.var and agg.stat float_overflow rows (#1601).
  - `pl.DataFrame({'x': [1e200, -1e200]}).lazy().select(x.var(ddof=0), x.var(ddof=1), x.std(ddof=0), pl.cov('x', 'x', ddof=0), pl.corr('x', 'x')).collect(engine=...), and the same grouped by a constant key` gives `streaming and in-memory: (inf, inf, inf, inf, nan); group_by a constant key: var inf, cov inf, corr NaN`
- 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions.
  - probe `float-std-inf` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `float-std-inf` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)
  - probe `float-sum-nonfinite` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `float-sum-nonfinite` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-quantile: [quantile](../reference/sql.Dialect.md#sverify.sql.Dialect.quantile): `nearest` by default, six methods


Engine: polars py-2.2.0; area: aggregates; status: open; evidence: fuzz.


Verdict: `nearest` by default; `linear` interpolates

`quantile(q)` takes the `nearest` value by default (index `round(q · (n - 1))`); the other methods are [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower), `higher`, `midpoint`, `linear` and `equiprobable`. `median` is `quantile(0.5, 'linear')`. At `q = 0.4` over 1, 2, 3, 4: nearest 2, lower 2, higher 3, midpoint 2.5, linear 2.2, equiprobable 2. NaN sorts above every number (polars-nan-order).

The position is `f = q · (n - 1)` over the non-null values; `nearest` takes index `f.round()` (halves away from zero), `linear` gives `(f - ⌊f⌋) · (hi - lo) + lo` in `f64`, `midpoint` `(lo + hi) / 2`, and equal neighbours give `lo`. For neighbours of opposite sign near the double's range `hi - lo` overflows to inf, and the result leaves the interval.

Integers go through the same kernel (`QuantileDispatcher` for every `PolarsIntegerType`), each value read `to_f64`, so the result is `Float64`. Decimals: ungrouped, the kernel runs on the scaled `Int128` values, then divides by 10^scale (two roundings); grouped, the column is first cast to `Float64` (correctly rounded). The result is `Float64` in both cases.

The result type is `moment_dtype`: integers, decimals and `Float64` give `Float64`, `Float32` (and `Float16`) keep their type, and `Date` gives `Datetime(us)`. The docs say a single quantile is f64: PL-11.

The streaming engine has no quantile reduction: ungrouped, [quantile](../reference/sql.Dialect.md#sverify.sql.Dialect.quantile) runs as a columnar function on the collected column and `median` through the in-memory fallback; grouped, the query falls back to the in-memory group_by. So both engines run this kernel.

Probed: `linear` is computed in doubles, `lo + (hi − lo)·d` unfused: of 0.4 and 1.697 at 0.3 it is 0.7891000000000001, an ulp above the exact interpolation rounded once (0.7891). It stays between the neighbours of the double position (`⌊f⌋` and `⌈f⌉`, `f = q·(n − 1)` in doubles) except where `hi − lo` overflows; those are not the neighbours of the exact position where the exact position is whole and `f` misses it (below).

With an infinite or overflowing difference, `lo + (hi − lo)·w` is NaN where `lo` is -inf and `hi` is greater (`hi − lo` is +inf, and `-inf + inf·w` is NaN), and +inf where `hi − lo` overflows to +inf (`[-1e308, 1e308]` gives +inf at 0.25, 0.5 and 0.75): neither is a double between the neighbours, so the engine's behaviour is `LINEAR_DIFF`, a value between them, a NaN or +inf, each only on neighbours that make it (`contDiffExtra`).

Like DuckDB, the position `(n − 1)·q` is computed in doubles, so where the exact position is whole and its double is not (n = 26, q = 0.28), the engine interpolates toward the next value with a weight near 1e-15: with neighbours 1.0 and 1e300 the result is 8.9e284 where the exact position holds 1.0. The result then lies between the group's minimum and maximum but not between the model's neighbours; `LINEAR_DIFF` takes the neighbours of the double position (`contNeighboursD`), which admits it.

The reference: `quantile_disc` takes a value of the input; `quantile_cont` any double between the neighbours (`contAllowed`).

Options: `quantile_interp`.

Rows of the choice tables: `agg.quant` `quantile_interp` (i64, fp64, decimal).

Constructs: [quantile](../reference/sql.Dialect.md#sverify.sql.Dialect.quantile), `median`.

Settings: `{"engine": ["streaming", "in-memory"]}`.

See: upstream ledger [PL-11](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/upstream-bugs.md#PL-11).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `quantile-methods` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `quantile-default` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, docs, by characterization pipeline round 1 (aggregates): The examples run on an Int64 column, so the methods and the Float64 result hold for integers. They agree with the probe: nearest takes index round(0.3 · 5) = 2. The docs do not mention decimal input.

The docs at `stable` are those of Polars 2.1.0: their \[source\] links point at tag py-2.1.0. - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.quantile.html> `quantile(q, interpolation='nearest')`, methods nearest, higher, lower, midpoint, linear, equiprobable; a single quantile is one f64. Over the Int64 column 0..5 at q = 0.3: nearest 2.0, higher 2.0, lower 1.0, midpoint 1.5, linear 1.5 - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.median.html> `median` uses linear interpolation; f64 result - 2026-11-04, source-reading, by characterization pipeline round 2 (aggregates): Read at tag py-2.1.0 (commit 7f902bd3). Confirms the docs-level `i64` row. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/aggregate/quantile.rs#L21-L112> `quantile_idx` and the interpolations - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/aggregate/quantile.rs#L266-L268> `median` is `quantile(0.5, Linear)` - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/frame/group_by/aggregations/mod.rs#L271-L283> `QuantileDispatcher` for every integer type, `f64` result - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/series/implementations/decimal.rs#L35-L47> `apply_scale`: the `f64` result divided by the scale factor - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/series/implementations/decimal.rs#L508-L517> decimal `median`: on the physical `Int128`, then scaled - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/series/implementations/decimal.rs#L535-L540> decimal `quantile_reduce`: on the physical `Int128`, then scaled - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/frame/group_by/aggregations/dispatch.rs#L428-L428> grouped decimal median: cast to `Float64` - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/frame/group_by/aggregations/dispatch.rs#L467-L492> grouped quantile: decimals cast to `Float64` - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/convert.rs#L59-L120> the streaming reductions: no quantile; `Median` is `todo!()` - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/lower_expr.rs#L2276-L2280> ungrouped `median`: in-memory fallback - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/lower_expr.rs#L2784-L2837> other functions ([quantile](../reference/sql.Dialect.md#sverify.sql.Dialect.quantile)): a `ColumnarFunction` node over the collected input - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/lower_group_by.rs#L534-L536> grouped: only elementwise functions lower; others make the group_by fall back - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/lower_group_by.rs#L709-L713> grouped `median`: no streaming lowering - 2026-11-04, manual-repro, by characterization pipeline round 2 (aggregates): Polars 2.1.0 (Python) from the project's environment, macOS arm64, `POLARS_MAX_THREADS=2`; each `LazyFrame` collected with `engine="in-memory"` and `engine="streaming"`. - Decimal(10, 2) column \[1.10, 2.20, 3.35\]: quantile(0.4, 'linear') 1.98 and median() 2.2, Float64, on both engines - 2026-11-04, probe, by characterization pipeline round 4 (streaming probes): Streaming agrees with memory: grouped `median` and `quantile(0.3, 'linear')` over 30 000 rows give 50.0 and 30.0 per group on both engines.

`python -m sverify_dev.probe_polars --diff --write` runs each observation (`STREAMING_OBSERVATIONS`, python/tools/sverify_dev/probe_polars.py) with `collect(engine='in-memory')` and `collect(engine='streaming')` and records both results. Polars 2.1.0 (Python), macOS arm64. - probe `s-quantile-median` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, source-reading, by characterization pipeline reverse pass: Corrected: the description implied the result is always `Float64`; `Float32` stays `Float32` and `Date` gives `Datetime(us)` (`moment_dtype`). - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-plan/src/plans/aexpr/function_expr/schema.rs#L689-L704> moment_dtype: Float32 stays Float32, Float16 stays Float16, other numerics Float64, Date → Datetime(us) - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/aggregate/mod.rs#L933-L1010> `test_quantile` (crate): each method on UInt32 \[2, 1, null, 3, 5, null, 4\] (in memory) - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/test_statistics.py#L151-L165> `test_quantile`: nearest 2, lower 1, higher 3, midpoint 1.5, linear 1.96 on fruits_cars A (eager and lazy) - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/test_statistics.py#L168-L216> `test_quantile_list_schema_29030`, `test_quantile_schema_dtypes_29030`: result types Float64, List(Float64), Datetime for Date - 2026-11-04, probe, by characterization pipeline reverse pass - Float32 \[1, 2, 3, 4\]: quantile(0.4, 'linear') and median() are Float32 on both engines; Date quantile(0.5) is Datetime(us). polars 2.1.0, macOS arm64; the docstring says f64 - 2026-11-07, probe, by sverify_dev.probe_statistics (statistics evidence session for \#918 Part B and D30), polars 2.1.0, streaming engine (`collect(engine="streaming")`), ungrouped and grouped, Python, macOS arm64: x = 0.4, 1.697, quantile(0.3, 'linear'). - in [`python/tools/sverify_dev/probe_statistics.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/probe_statistics.py) - 0.7891000000000001, ungrouped and grouped: (f − ⌊f⌋)·(hi − lo) + lo in plain doubles; the exact interpolation rounded once is 0.7891 - 2026-11-15, manual-repro, by session optimistic-hopper-2d1785 (±∞ aggregate cleanup, PR 2), probe scripts pq.py, pq2.py (Polars), spq3.py (Spark on homelab-run) - Polars 2.1.0 (streaming engine, POLARS_MAX_THREADS=1): `quantile(p, 'linear')` of \[-inf, +inf\] at p = 0.25, 0.5, 0.75 is NaN (-inf at 0.0, +inf at 1.0); of \[-inf, 1\] it is NaN at 0.25, 0.5, 0.75 and 1 at 1.0; of \[-inf, 1, +inf\]: NaN at 0.25, 1 at 0.5, +inf at 0.75; of \[-inf, -inf, 1\]: -inf at 0.25 and 0.5, NaN at 0.75; of \[1, +inf\]: +inf. `lo + (hi − lo)·w` is NaN wherever `lo` is -inf and `hi` is greater. - 2026-11-16, manual-repro, by session optimistic-hopper-2d1785 (#1475 review, Fable's required change) - Polars 2.1.0, POLARS_MAX_THREADS=1, streaming: `quantile(q, 'linear')` of \[-1e308, 1e308\] is -1e308 at 0, +inf at 0.25, 0.5 and 0.75, 1e308 at 1 (DuckDB 2.0.0: -5e307, 0, 5e307 at 0.25, 0.5, 0.75); of \[-1.7e308, 0, 1.7e308\] and \[1e308, 1.7e308\] the values are between the neighbours, as DuckDB's. - 2026-11-16, manual-repro, by session optimistic-hopper-2d1785 (#1475 reviewer's probe), local - Polars 2.1.0, `POLARS_MAX_THREADS=1`, streaming, `quantile(q, 'linear')`: n = 26, q = 0.28 (exact position 7, whole): the values 1.0 up to the position and 1e300 after give 8.881784197001253e+284 (the value at the position is 1.0), and `x = i` gives 7.000000000000001; n = 51, q = 0.58 (position 29): `x = i` gives 28.999999999999996, and the 1.0-then-1e300 shape gives 1.0. - 2026-11-17, source-reading, by session optimistic-hopper-2d1785 (#900 follow-up) - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/aggregate/quantile.rs#L21-L56> `quantile_idx`: `float_idx = (nonnull_count - 1.0) * quantile + null_count` in `f64`; `base_idx = float_idx as usize` (truncation, `⌊f⌋`) clamped to the length, `top_idx = f64::ceil(float_idx)`; `linear_interpol`: [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower) where `lower == upper`, else `(float_idx - idx) * (upper - lower) + lower`. - 2026-11-29, fuzz, by Claude session for \#2540 (S3b/P3), quantile_probe.py on homelab, job 1129-143935-daa15a: 400 random groups per type (double, int64, string), each of 0, 1, 2, 3, 4, 5, 7, 10, 26 or 50 rows plus one NULL, about 10 % NULLs; the doubles draw from NaN, ±0.0, ±inf, ±1.0, 2.5, ±1e308, 5e-324 and the integers −5 to 5. Twelve fractions q: 0, 0.001, 0.1, 0.25, 0.3, 0.333, 0.5, 0.6, 0.75, 0.9, 0.999, 1. Each result is compared with a Python model of the reference (core/Sverify/Core/Aggregate.lean): `discIndex` (the value at ⌈n·q⌉, at least the first, of the sorted non-NULL values, NaN greatest, one zero), `contAllowed` (the value at the exact position or any double between its neighbours) and the modes (the most frequent values, NaN one value, ±0 one value). - Polars 2.1.0, `df.group_by('g').agg(pl.col('v').quantile(q, method))`. `equiprobable`: 0 of 4800 doubles and 0 of 4800 int64 groups differ from `discIndex`, so it is the reference's QUANTILE_DISC (NULLs skipped, NaN greatest). `linear`: 0 of 4800 int64 groups and 177 of 4800 double groups outside `contAllowed`, the same groups as Spark's, each at a −inf lower neighbour where `linear` gives NaN (LINEAR_DIFF). [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower) (842 doubles, 683 int64), `higher` (1247, 1057), `nearest` (482, 388) and `midpoint` (1758, 1740) differ from `discIndex`. - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `quantile-default` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `quantile-default` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `quantile-methods` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `quantile-methods` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `s-quantile-median` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)


## polars-sum-float: `sum` of floats: pairwise, Kahan when grouped


Engine: polars py-2.1.0; area: aggregates; status: open; evidence: probe.


Verdict: pairwise (full); Kahan (grouped, in memory); in turn (grouped, streaming); in the input's width

A full aggregation sums pairwise: blocks of 128 in 16 SIMD stripes, combined pairwise, the remainder added in turn. Groups of indices use Kahan summation with a finiteness guard. Streaming merges partial sums plainly.

The sum of no values (or only nulls) is 0 in the Series API.

The sum has the input's width. A `Float32` column adds in single precision on every path: `sum_arr_as_f32` with `f32` lanes, `KahanSum<f32>` per group, `NumSumReducer<Float32Type>` (`SumCast` maps `f32` to `f32`). One `Float32` group of 16777216, 1, 1 sums to 16777216 ungrouped and grouped when streaming, and to 16777218 grouped in memory (Kahan). Each step is one IEEE addition, rounded to nearest with ties to even; the paths differ in the order of the additions. The float-sum kernel uses plain `+`, not the reassociable `alg_add_f64`.

Streaming engine (a lazy [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) by default, polars-exec-engine): ungrouped, each morsel is summed by the in-memory kernel (`ChunkAgg::sum`, pairwise per chunk), added to its pipeline's running sum, and the pipelines' sums are added in pipeline order. Which morsels a pipeline receives depends on scheduling, so the grouping of a large sum can change between runs. Grouped, each value is added in turn to its group's sum (`reduce_one`, `+=`) and the pipelines' partial sums are added on merge. So grouped sums differ between the engines: Kahan in memory, plain left-to-right when streaming. One `Float64` group of 1e16, 1, 1, -1e16 sums to 2.0 in memory and 0.0 streaming.

Order class (in memory): (a) ungrouped, pairwise with blocks of 128: in a block each of 16 lanes adds its 8 values in turn and the lanes reduce in a tree of depth 4, the blocks combine pairwise, and the first n mod 128 values are added in turn and then to the rest; several chunks add their sums in turn. Grouped by index groups, Kahan's compensated sum in the input's width with the error kept only while finite; grouped by slices (sorted keys), the ungrouped kernel per slice. (b) Any tree: \|ŝ − s\| ≤ γ_h Σ\|x_i\| (Higham §4.2), h ≤ max(12 + ⌈log₂ B⌉, r) for one array of n = 128B + r values (7 lane additions, 4 lane levels, ⌈log₂ B⌉ pairwise levels, the final addition; r for the leading remainder); for n ≥ 2¹⁶ that is about ⌈log₂ n⌉ + 5, below the sequential n − 1. Kahan: (2u + O(nu²)) Σ\|x_i\| (§4.3). u = 2⁻⁵³ for `Float64`, 2⁻²⁴ for `Float32`, which sums in `f32` throughout. (c) The source below; polars-sum-float's manual repros (16777218 and 2.0 grouped in memory). (d) Ungrouped and slice-grouped: ANY (a fixed tree), never SEQUENTIAL past 128 values. Index-grouped Kahan: no Lean order (duckdb-kahan-sum has a four-value Kahan result outside every tree sum). `Float32`: no Lean order either, as `SumOrder` rounds every step to a double; the class is ANY at u = 2⁻²⁴. The in-memory planner can also hand a group_by with at most two plain column keys and sum/mean/min/max/first/last/count aggregations to the streaming group-by (`partitionable_gb`, when it has a streaming builder); the probes saw Kahan in memory, so that branch was not taken there.

A grouped sum or mean with a NaN or an infinity among its values is not finite, in memory and on streaming, for short groups and for groups of 401 rows that Kahan's sum (`COMPENSATED`) takes: NaN gives NaN, one kind of infinity gives it, and both give NaN (`float-sum-grouped-nonfinite`). The writer's two-stage double `SUM` and `AVG` reads this where the Lean lemma `SumOrder.isFinCode` has no shape to prove it from (ruling 212, A2).

Superseded for sverify by polars-sum-float-streaming at the same version: this fact records the in-memory engine, a setting sverify does not run. Sverify runs Polars's streaming engine and refuses `engine_affinity` 'in-memory' (`sverify_polars.SETTINGS`, test_engine_settings.py::test_polars_engine_affinity).

The reference: `AggFn.fsum` is `floatSumCR` (D25): the exact sum of the doubles, rounded once to nearest with ties to even; a NaN, or `+∞` with `-∞`, gives NaN, and one kind of infinity gives it. NULL without values. An engine's own order of additions is within the plan's bound (`sum_order`, `StdModel.epsilon_sum_cr`).

Options: `sum_order`, `empty_group_aggregates`, `rounding`.

Rows of the choice tables: `agg.fsum` `sum_order` (fp32, fp64); `agg.fsum` `rounding` (fp32, fp64; evidence source).

Constructs: `sum`.

Settings: `{"POLARS_IDEAL_MORSEL_SIZE": ["100000 (default)", "64"], "POLARS_SORT_PARTITION_THRESHOLD_BYTES": ["33554432 (default)", "1024"], "engine": "in-memory"}`.

See: issues [\#54](https://github.com/AlexanderNenninger/substrait-lean/issues/54), [\#85](https://github.com/AlexanderNenninger/substrait-lean/issues/85), [\#1608](https://github.com/AlexanderNenninger/substrait-lean/issues/1608); superseded by [polars-sum-float-streaming](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/polars-facts.md#polars-sum-float-streaming).

Provenance:

- 2026-11-03, source-reading, by coordinator subagent of session local_974f7865 (aggregate-algorithms research): Read at tag py-2.1.0 (commit 7f902bd3). Unverified: the sum of no values through polars-sql.
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/float_sum.rs#L194-L215>
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/float_sum.rs#L254-L265>
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-utils/src/kahan_sum.rs>
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/frame/group_by/aggregations/mod.rs#L867-L891>
- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): The sum of no values and of NULLs only is 0.0; `mean` of no values is NULL. Polars 2.1.0.
  - probe `float-sum-empty` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, source-reading, by characterization pipeline round 2 (aggregates): Read at tag py-2.1.0 (commit 7f902bd3). The streaming engine has its own reducers in `polars-expr/src/reduce`, lowered by `polars-stream`; sums of `Float32` and `Float64` take the same generic code.
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/aggregate/mod.rs#L40-L47> `SumCast`: `f32` and `f64` sum in their own type
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/aggregate/mod.rs#L86-L133> per-array sum: `sum_arr_as_f32` for `f32`, `sum_arr_as_f64` for `f64`; chunks folded left
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/float_sum.rs#L71-L103> SIMD block sum: 16 lanes of the output type, then `vector_horizontal_sum`
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/float_sum.rs#L248-L314> pairwise main part plus the remainder added in turn
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/frame/group_by/aggregations/mod.rs#L867-L939> in-memory `agg_sum`: `KahanSum<T::Native>` per index group
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-utils/src/kahan_sum.rs#L37-L49> Kahan step; the error term is kept only while finite
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/sum.rs#L63-L115> `NumSumReducer`: `reduce_ca` uses `ChunkAgg::sum`, `reduce_one` and `combine` plain `+=`
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/nodes/reduce.rs#L42-L104> ungrouped streaming reduce: each pipeline folds its morsels into a local state (`update_group`), the local states merge in pipeline order (`combine_subset`)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/mod.rs#L396-L455> `VecGroupedReduction`: `update_group` calls `reduce_ca` on a morsel; `update_groups_subset` calls `reduce_one` per row
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/mod.rs#L457-L528> `update_groups_while_evicting` (per row `reduce_one`) and `combine_subset` (`combine`)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/nodes/group_by/sink.rs#L636-L655> streaming group_by: each pipeline updates its local per-group states row by row
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/nodes/group_by/table.rs#L105-L115> the pipelines' pre-aggregated states merge with `combine_subset`
- 2026-11-04, manual-repro, by characterization pipeline round 2 (aggregates): Polars 2.1.0 (Python) from the project's environment, macOS arm64, `POLARS_MAX_THREADS=2`; each `LazyFrame` collected with `engine="in-memory"` and `engine="streaming"`.
  - pl.LazyFrame({'g': \[1\]\*3, 'x': \[16777216.0, 1.0, 1.0\]}, schema={'g': pl.Int64, 'x': pl.Float32}): select(x.sum()) is 16777216.0 on both engines; group_by('g').agg(x.sum()) is 16777218.0 in memory and 16777216.0 streaming
  - pl.LazyFrame({'g': \[1\]\*4, 'x': \[1e16, 1.0, 1.0, -1e16\]}): group_by('g').agg(x.sum()) is 2.0 in memory and 0.0 streaming; select(x.sum()) is 0.0 on both
- 2026-11-04, probe, by characterization pipeline round 4 (streaming probes): Narrowed to the in-memory engine; the streaming engine, which sverify targets, is in polars-sum-float-streaming. The streaming probes show a grouped sum adding in turn (0.0 and 16777216 where memory gives 2.0 and 16777218) and an ungrouped sum that varies between runs.

`python -m sverify_dev.probe_polars --diff --write` runs each observation (`STREAMING_OBSERVATIONS`, python/tools/sverify_dev/probe_polars.py) with `collect(engine='in-memory')` and `collect(engine='streaming')` and records both results. Polars 2.1.0 (Python), macOS arm64. - probe `s-group-fsum-cancel` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `s-group-fsum-f32` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `s-fsum-runs` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, source-reading, by characterization pipeline round 5 (summation order classes): Read at tag py-2.1.0 (commit 7f902bd3). With the `simd` feature the block uses `Simd<F, 16>` lanes; without it the same 16-lane loop, so the tree is the same. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/float_sum.rs#L13-L14> STRIPE = 16, PAIRWISE_RECURSION_LIMIT = 128 - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/float_sum.rs#L45-L64> horizontal sum: 16 → 8 → 4 lanes, then (v0 + v2) + (v1 + v3) - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/float_sum.rs#L72-L104> a block of 128: 16 lanes, each adding 8 values in turn - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/float_sum.rs#L194-L216> pairwise over whole blocks, split at half the blocks - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/float_sum.rs#L254-L265> the first n mod 128 values added in turn, then mainsum + restsum - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/aggregate/mod.rs#L127-L137> ChunkAgg::sum folds the chunks' sums left; \_sum_as_f64 likewise - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/frame/group_by/aggregations/mod.rs#L867-L936> agg_sum: KahanSum per index group; per slice ChunkAgg::sum or the rolling kernel for overlapping slices - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-utils/src/kahan_sum.rs#L38-L50> Kahan step; the error kept only while finite - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-mem-engine/src/planner/lp.rs#L19-L50> partitionable_gb - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-mem-engine/src/planner/lp.rs#L674-L706> a partitionable group_by goes to GroupByStreamingExec when a streaming builder is given - <https://epubs.siam.org/doi/10.1137/1.9780898718027.ch4> Higham, Accuracy and Stability of Numerical Algorithms (2nd ed., SIAM 2002), ch. 4 Summation: §4.2 recursive, pairwise and any-order bounds; §4.3 compensated summation - 2026-11-04, probe, by characterization pipeline round 5 (probe_polars -diff, small morsels): Rerun on small inputs (3,000 or 5,000 rows) in a subprocess with POLARS_IDEAL_MORSEL_SIZE=64 and POLARS_SORT_PARTITION_THRESHOLD_BYTES=1024, which Polars reads at start-up: the same behaviour as the large inputs at the defaults (the unstable streaming sort, sums and var varying by run), so the probes stay cheap. The variables only move the thresholds; the large-input results at the defaults stand. - probe `s-fsum-runs` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-19, manual-repro, by track A's Lean worker (#1608 12b-1, D35 amended 2026-11-19), polars Python package, macOS arm64: Exactness on small integers: where every value is an integer-valued double and the magnitudes sum to at most 2^53, the engine's sum is the exact sum and its mean the exact mean rounded once (python/tests/\_int_sums.py's cases). This is the evidence for D35's amendment on this engine's sum_order row. - in [`engines/polars/tests/test_polars_int_sums.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/tests/test_polars_int_sums.py) a grouped sum in memory (Kahan's, COMPENSATED): the exact sum in every case - 2026-11-20, probe, by optimizer session (#1608 item 7, ruling 212 A2), polars 2.1.0 Python package, macOS arm64: NaN with finite values, +inf and -inf each before and after a finite value, both infinities in either order, and each in a group of 401 rows. - probe `float-sum-grouped-nonfinite` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json) - probe `float-sum-grouped-nonfinite` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json)


## polars-sum-float-streaming: `sum` of floats on the streaming engine: in turn per group, scheduling-dependent


Engine: polars py-2.2.0; area: aggregates; status: open; evidence: probe.


Verdict: grouped: plain left-to-right; ungrouped: pairwise per morsel, grouping varies between runs

On the streaming engine a grouped float `sum` adds each value in turn to its group's sum (`NumSumReducer`, `reduce_one`, `+=`), in the input's width, and adds the pipelines' partial sums on merge. With one pipeline the additions run in input order: one `Float64` group of 1e16, 1, 1, -1e16 sums to 0.0 (in memory, Kahan: 2.0), and one `Float32` group of 16777216, 1, 1 to 16777216 (in memory 16777218). A frame of 2 to 4 rows streams as one-row morsels on a 10-thread machine, so which pipelines add which rows, and in what order their partial sums merge, changes between runs. Over 200 runs on 10 threads the `Float64` group gave 2.0 92 times, 1.0 75 times and 0.0 33 times; with `POLARS_MAX_THREADS=1` or 2 it is always 0.0. The `Float32` group varies the same way (counts not recorded). The recorded results of s-group-fsum-cancel (0.0) and s-group-fsum-f32 (16777216) are one outcome among several. Each step is one IEEE addition rounded to nearest, ties to even.

Ungrouped, each morsel is summed pairwise by the in-memory kernel and added to its pipeline's running sum; which morsels a pipeline gets depends on scheduling. So the same query can give different sums from run to run: five runs of a 300 000-value sum gave 151234.90000035526 and 151234.9000003553 (in memory always the first). A grouped sum over 300 000 rows also varied between runs, on both engines (polars-exec-row-order).

The sum of no values (or only nulls) is 0. The in-memory engine's algorithms are in polars-sum-float.

Order class (streaming): (a) ungrouped, each morsel is summed by the in-memory kernel (pairwise with blocks of 128: in a block each of 16 lanes adds its 8 values in turn and the lanes reduce in a tree of depth 4, the blocks combine pairwise, and the first n mod 128 values are added in turn and then to the rest), added in turn to its pipeline's running sum, and the pipelines' sums are added in pipeline order; the morsels each pipeline gets depend on scheduling, so the tree's shape changes between runs. Grouped, each pipeline adds each row in turn to its group's sum and the pipelines' partial sums are added on merge: sequential leaves combined in an order of unknown shape. (b) Any tree: γ_h Σ\|x_i\| (Higham §4.2). Ungrouped, h ≤ h_morsel + M + P with h_morsel as in polars-sum-float (h ≤ max(12 + ⌈log₂ B⌉, r) for one array of n = 128B + r values (7 lane additions, 4 lane levels, ⌈log₂ B⌉ pairwise levels, the final addition; r for the leading remainder) per morsel), M the morsels of one pipeline and P the pipelines; grouped, h ≤ m − 1 + P with m the largest pipeline's row count for the group; at most n − 1 in both. u = 2⁻⁵³ for `Float64`, 2⁻²⁴ for `Float32` (summed in `f32`). (c) The source below; s-fsum-runs (two results over five runs), s-group-fsum-runs, s-group-fsum-cancel (0.0) and s-group-fsum-f32 (16777216). (d) `Float64`: ANY. Grouped with one pipeline, SEQUENTIAL in the order rows arrive; in general ANY. `Float32`: the class of ANY at u = 2⁻²⁴, which `SumOrder` (double steps) cannot express.

The docs are silent on the float summation order and its variation between runs: a docs gap.

No upstream test pins the streaming summation order; it may change between versions.

The reference: `AggFn.fsum` is `floatSumCR` (D25): the exact sum of the doubles, rounded once to nearest with ties to even; a NaN, or `+∞` with `-∞`, gives NaN, and one kind of infinity gives it. NULL without values. An engine's own order of additions is within the plan's bound (`sum_order`, `StdModel.epsilon_sum_cr`).

Options: `sum_order`, `empty_group_aggregates`, `rounding`.

Rows of the choice tables: `agg.fsum` `sum_order` (fp32, fp64); `agg.fsum` `rounding` (fp32, fp64); `agg.fsum` `empty_group_aggregates` (fp32, fp64; evidence probe).

Constructs: `sum`.

Settings: `{"POLARS_IDEAL_MORSEL_SIZE": ["100000 (default)", "64"], "POLARS_SORT_PARTITION_THRESHOLD_BYTES": ["33554432 (default)", "1024"], "engine": "streaming"}`.

See: issues [\#54](https://github.com/AlexanderNenninger/substrait-lean/issues/54), [\#85](https://github.com/AlexanderNenninger/substrait-lean/issues/85), [\#1608](https://github.com/AlexanderNenninger/substrait-lean/issues/1608); supersedes [polars-sum-float](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/polars-facts.md#polars-sum-float).

Provenance:

- 2026-11-04, probe, by characterization pipeline round 4 (streaming probes): s-group-fsum-cancel: 2.0 in memory, 0.0 streaming; s-group-fsum-f32: 16777218 in memory, 16777216 streaming; s-fsum-runs: streaming gave two values over five runs, in memory one; s-group-fsum-runs varied on both engines.

`python -m sverify_dev.probe_polars --diff --write` runs each observation (`STREAMING_OBSERVATIONS`, python/tools/sverify_dev/probe_polars.py) with `collect(engine='in-memory')` and `collect(engine='streaming')` and records both results. Polars 2.1.0 (Python), macOS arm64. - probe `s-group-fsum-cancel` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `s-group-fsum-f32` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `s-fsum-runs` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `s-group-fsum-runs` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, source-reading, by characterization pipeline round 4 (streaming probes): Carried over from polars-sum-float's round-2 reading of the streaming paths, which the probes confirm. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/sum.rs> `NumSumReducer`: `reduce_one` adds a value to its group's sum; `combine` adds partial sums - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/nodes/reduce.rs#L42-L104> ungrouped reduce: one state per pipeline, merged in turn - 2026-11-04, source-reading, by characterization pipeline round 5 (summation order classes): Read at tag py-2.1.0 (commit 7f902bd3). - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/float_sum.rs#L13-L14> STRIPE = 16, PAIRWISE_RECURSION_LIMIT = 128 - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/float_sum.rs#L45-L64> horizontal sum: 16 → 8 → 4 lanes, then (v0 + v2) + (v1 + v3) - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/float_sum.rs#L72-L104> a block of 128: 16 lanes, each adding 8 values in turn - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/float_sum.rs#L194-L216> pairwise over whole blocks, split at half the blocks - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/float_sum.rs#L254-L265> the first n mod 128 values added in turn, then mainsum + restsum - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/aggregate/mod.rs#L127-L137> ChunkAgg::sum folds the chunks' sums left; \_sum_as_f64 likewise - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/sum.rs#L63-L115> NumSumReducer: reduce_ca adds the morsel's ChunkAgg::sum; reduce_one and combine `+=` - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/nodes/reduce.rs#L42-L104> ungrouped: one state per pipeline, merged in pipeline order - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/mod.rs#L457-L528> grouped: reduce_one per row; combine_subset merges the pipelines' states - <https://epubs.siam.org/doi/10.1137/1.9780898718027.ch4> Higham, Accuracy and Stability of Numerical Algorithms (2nd ed., SIAM 2002), ch. 4 Summation: §4.2 recursive, pairwise and any-order bounds; §4.3 compensated summation - 2026-11-04, probe, by characterization pipeline round 5 (probe_polars -diff, small morsels): Rerun on small inputs (3,000 or 5,000 rows) in a subprocess with POLARS_IDEAL_MORSEL_SIZE=64 and POLARS_SORT_PARTITION_THRESHOLD_BYTES=1024, which Polars reads at start-up: the same behaviour as the large inputs at the defaults (the unstable streaming sort, sums and var varying by run), so the probes stay cheap. The variables only move the thresholds; the large-input results at the defaults stand. - probe `s-fsum-runs` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `s-group-fsum-runs` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, docs, by characterization pipeline reverse pass - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.sum.html> states the Int8/UInt8/Int16/UInt16 → Int64 cast and 0 for no non-null values; silent on float summation order and run-to-run variation - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/streaming/test_streaming_scalar_window.py#L84> streaming `sum().over()` compared with in memory under `check_exact=False` - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/aggregation/test_aggregations.py#L872-L884> `test_sum_empty_and_null_set`: Float32 empty and all-null sums are 0, select and group_by (eager, in memory) - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/aggregation/test_aggregations.py#L1747-L1750> `test_sum_inf_not_nan_25849`: grouped sum with one inf is inf (eager, in memory) - 2026-11-04, probe, by regression-test runs on macOS arm64, 10 threads (reported to the characterization pipeline): Corrected the description: it gave the 4-row grouped sums as fixed. On 10 threads they vary by run (s-group-fsum-cancel over 200 runs: 2.0 ×92, 1.0 ×75, 0.0 ×33); POLARS_MAX_THREADS=1 or 2 always gives 0.0. The recorded `differ` of both probes is one run's outcome. - probe `s-group-fsum-cancel` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `s-group-fsum-f32` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-15, probe, by session \#746 (Polars evidence), sverify_dev.probe_polars observations, Polars 2.1.0, streaming engine with POLARS_MAX_THREADS=1 (the observations that depend on it set it; each equals the in-memory result, probes-streaming.json): The sum of no values, of only NULLs and of a NULL group is 0.0 at both widths. - in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json) construct float-sum-mean-empty: {'Float32': \[0.0, None, 0.0, 0.0, None\], 'Float64': \[0.0, None, 0.0, 0.0, None\]} - 2026-11-19, manual-repro, by track A's Lean worker (#1608 12b-1, D35 amended 2026-11-19), polars Python package, macOS arm64: Exactness on small integers: where every value is an integer-valued double and the magnitudes sum to at most 2^53, the engine's sum is the exact sum and its mean the exact mean rounded once (python/tests/\_int_sums.py's cases). This is the evidence for D35's amendment on this engine's sum_order row. - in [`engines/polars/tests/test_polars_int_sums.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/tests/test_polars_int_sums.py) sum over seven chunks under the streaming engine: the exact sum in every case - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `float-sum-mean-empty` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `float-sum-mean-empty` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `s-fsum-runs` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `s-group-fsum-cancel` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `s-group-fsum-f32` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `s-group-fsum-runs` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - test `engines/polars/tests` sverify's Polars tests on 2.2.0, sverify's version gate lifted for the run: 568 of 570 pass, the 2 others being test_probe_polars's checks that probes.json and probes-streaming.json are 2.1.0's; all 570 pass on 2.1.0


## polars-sum-int: `sum` of integers: widened below 32 bits, wraps at 32 and 64; 0 for no values


Engine: polars py-2.2.0; area: aggregates; status: open; evidence: probe.


Verdict: `Int8`/`Int16` sum to `Int64`; `Int32`/`Int64` wrap; empty is 0

`sum` of `Int8`, `Int16`, `UInt8` and `UInt16` returns `Int64`; `Int32` and `Int64` keep their type and wrap, ungrouped and grouped (`Int32` 2³¹-1 + 1 is -2³¹).

The sum of no values, or of NULLs only, is 0, also per group: Substrait's `sum0`. `product` of no values is 1.

Both engines wrap, by different code: in memory `wrapping_sum_arr` calls `wrapping_add`; the streaming `NumSumReducer` adds with `+=`, which wraps because Polars's release builds leave overflow checks off.

The docs are silent on `Int32` and `Int64` sums wrapping: a docs gap.

No upstream test pins the wrap; it may change between versions.

The reference: `sum` of integers returns the input type, with `overflow: ERROR` (an inferred precondition checked on the data, \#316, \#437), and NULL for no values (`functions_arithmetic.yaml`: "The sum of zero elements yields null").

Options: `overflow`, `empty_group_aggregates`.

Rows of the choice tables: `agg.isum` `overflow` (i8, i16, i32, i64); `agg.isum` `empty_group_aggregates` (i64).

Constructs: `sum`, `product`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: issues [\#316](https://github.com/AlexanderNenninger/substrait-lean/issues/316), [\#437](https://github.com/AlexanderNenninger/substrait-lean/issues/437).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `int-sum-types` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `int-sum-grouped` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `int-sum-empty` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, source-reading, by session brave-borg-41f7cc: Read at tag py-2.1.0 (commit 7f902bd3).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-plan/src/plans/aexpr/schema.rs#L190-L202>
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

The observations' frames hold a few rows, which streaming runs as one-row morsels; the probes' 6000-row columns cover morsels of many rows.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `int-sum-types` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `int-sum-grouped` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `int-sum-empty` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, source-reading, by characterization pipeline reverse pass: Added to the description: the in-memory and streaming kernels and why both wrap. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/aggregate/mod.rs#L27-L44> SumCast: u8, u16, i8, i16 sum as i64; u32, u64, i32, i64 keep their type - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/sum.rs#L178-L203> in memory: wrapping_sum_arr / wrapping_sum_arr_upcast, wrapping_add - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/sum.rs#L16-L60> streaming new_sum_reduction: NumSumReducer per physical type; null_on_empty uses VecMaskGroupedReduction - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/sum.rs#L80-L113> streaming: init zero; reduce_one, reduce_ca and combine use `+=`, which wraps in release builds - <https://github.com/pola-rs/polars/blob/py-2.1.0/Cargo.toml#L210-L212> release profile: lto and debug only, overflow-checks stay off - 2026-11-04, docs, by characterization pipeline reverse pass - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.sum.html> states Int8/UInt8/Int16/UInt16 → Int64 and 0 for no non-null values; silent on Int32/Int64 wrapping - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/datatypes/test_list.py#L316-L358> `test_list_sum_and_dtypes`: sum dtypes Int8/Int16/UInt8/UInt16 → Int64, Int32 → Int32, Int64 → Int64 (eager) - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/lazyframe/test_optimizations.py#L178-L211> `test_count_guarded_sum`, in-memory and streaming: when(count \> 0).then(sum) becomes sum(null_on_empty=true), same result. No upstream test of integer overflow wrapping - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/streaming/test_streaming_group_by.py#L313-L337> streaming grouped sums over every integer dtype match the eager total - 2026-11-04, probe, by characterization pipeline reverse pass - Int32 \[2\*\*31 - 1, 1\]: sum() is -2147483648 with engine in-memory and streaming (POLARS_IDEAL_MORSEL_SIZE=64), polars 2.1.0, macOS arm64 - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `int-sum-empty` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `int-sum-empty` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `int-sum-grouped` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `int-sum-grouped` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `int-sum-types` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `int-sum-types` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-sum-negative-zero: SUM and AVG of a group or window frame of one `-0.0` give `-0.0`


Engine: polars py-2.2.0; area: aggregates; status: shimmed; evidence: probe.


Verdict: -0.0 for a one-row group or frame holding -0.0; +0.0 otherwise

A grouped `sum`/`mean` (in memory and streaming) and an in-memory `.over` window of a group whose only value is `-0.0` return `-0.0`: a one-row group's sum is its value. Ungrouped `sum`/`mean`, `cum_sum`, a streaming `.over`, and every group of two `-0.0` give `+0.0`, as the accumulator starts at `+0.0`.

sverify's translation gives the reference's `+0.0` for every double SUM and AVG whose sum is a zero, grouped, ungrouped and windowed: `shims.reference_zero`, `pl.when(s == 0.0).then(pl.lit(0.0)).otherwise(s)` (ruling 367, \#3029), where `==` reads -0.0 as 0.0 (polars-zero-order) and `when/then` returns its branch's bits (polars-literal-sign). An AVG keeps Polars's mean where the sum is not a zero. Ruling 285 F1's `s + 0.0` would meet the literal shortcut of polars-zero-add, and from ruling 301 to ruling 367 the translation gave Polars's own zero.

The reference: The reference's SUM is D25's exact sum rounded once (`floatSumCR`), so a sum of only -0.0 is the exact zero, +0.0; AVG divides it, +0.0 (ruling 285, F285). `agg.fsum` reads no `zero_sign`.

Constructs: `SUM`, `AVG`, `SUM OVER`, `AVG OVER`.

Settings: `{"platform": "macOS arm64"}`.

See: issues [\#2587](https://github.com/AlexanderNenninger/substrait-lean/issues/2587), [\#3029](https://github.com/AlexanderNenninger/substrait-lean/issues/3029).

Provenance:

- 2026-11-24, probe, by session types-casts (#2587, ruling 285 F2), engines/polars/probes/negzero_sum.py: polars py-2.1.0 Python package, macOS arm64, Python 3.12.
  - `SUM and AVG of a double column holding {-0.0} and {-0.0, -0.0}: ungrouped, GROUP BY, a PARTITION window and a running window` gives `grouped and in-memory window, one -0.0: -0.0; ungrouped, cum_sum, streaming window, two -0.0: +0.0` in [`engines/polars/probes/negzero_sum.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/negzero_sum.py)
- 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions.
  - in [`engines/polars/probes/negzero_sum.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/negzero_sum.py) run on 2.1.0 and 2.2.0: the same output but the version line


## polars-var-bound: `var` is within about 1.03 · n·u·√(Q'S) of the exact moments, by fuzz


Engine: polars py-2.2.0; area: aggregates; status: open; evidence: fuzz.


Verdict: the co-moment error stays under 1.03 · n·u·√(Q'S) over 3,000 fuzzed columns; varTol's leading constant is 160

Polars's `var` merges two-pass blocks of up to 128 values (ungrouped) or Welford states (grouped) by Schubert and Gertz's update (polars-var-std-streaming). Its error has the shape of the leading term of `Stat.varTol`: the computed co-moment `v · d` is within `c · n · u · √(Q' S)` of the exact `S = Σx² − (Σx)²/n`, with `Q' = Σ (|x| + 2⁻¹⁰²²)²` and `u = 2⁻⁵³`.

Fuzzed on the streaming engine, `var(ddof=0)` and `var(ddof=1)`, ungrouped and grouped by one constant key: 8 seeds of 300 columns each (6,033,974 values), sizes 2 to 20,000, shifts 0 to 1e12, spreads 1e-8 to 1e3. The largest `c` was 1.031 ungrouped (seed 2) and 0.588 grouped (seed 918, second run); every other seed stayed under 0.59. Both paths vary run to run with the streaming merge order (polars-var-std-streaming): seed 2 gave 1.031 and 0.756 ungrouped in two runs, seed 918 0.588 and 0.460 ungrouped, 0.429 and 0.588 grouped.

For `var` and `std` the fuzz is the evidence the proved constant is compared with: `FloatBounds.StdModel.plVar_rel` puts the co-moment within `148 n u √(Q' S) + 3961 n² u² Q' + 793 n u · tiny` of `S` for two-pass blocks, Welford's update and Schubert and Gertz's merge in any tree, and `core_var_polars` the variance within `varTol` (#1808). The merge's `(mb − m)` term cancels; its error is within the tree invariant's `u A Σ|D|` term (`sgMerge_spec`). `cov` is proved too: `core_cov_polars` puts `COVAR_*` within `covTolK 107` (`StatTol.sg`, ruling 271), the co-moment within `106 n u (√(Q'_x S_yy) + √(Q'_y S_xx))` to first order (`plCov_rel`). `corr` is proved within `corrErr` at Chan's constants (`core_corr_polars`). The fuzz measures `var` only; its 1.031 stays two orders of magnitude inside both constants.

Outside the range where `Stat.fits` holds (more than 2³² values, or a value above 2³⁹⁸ ≈ 6.5e119 in magnitude) the bound is not claimed, and the fuzz above (sizes 2 to 20,000, shifts up to 1e12) does not reach it. There the kernel can overflow on the way. Of \[1e308, 1e308\] (exact variance 0), Polars 2.1.0 gives, by plan shape and size: `var` alone, ungrouped, streaming, default threads: 0.0 at 2, 3 and 10 values, NaN at 100000 (PL-22); with `POLARS_MAX_THREADS=1`, NaN at every size; in memory: NaN at every size; `var` beside the writer's flags (`is_infinite().any()`, `is_finite().all()`, `is_nan().any()`): the same values, with `bad` False, `fin` True and `nan` False; grouped by a constant key: 0.0 at every size, streaming and in memory; eager `Series.var`: NaN. Also, over \[1e308, 1e308\], ungrouped `cov` is +inf and `corr` NaN, and 1e154 and 1e200 give 0.0 either way.

Outside the fuzzed range the bound does not hold. `var(ddof=0)` of equal values 1e308, ungrouped, bare [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select) (the written plan, `var` beside the flags `bad`, `fin`, `nan`, gives the same): with the default thread count (10 on the probe machine, the setting users and CI run), `engine="streaming"` gives 0.0 over 2, 3 and 10 values and NaN over 1,000 and 100,000; `engine="in-memory"` gives NaN at every size. With `POLARS_MAX_THREADS=1`, set before Polars is imported, both engines give NaN at every size (2, 3, 10, 100,000). Grouped by a constant key: 0.0 at every size, both engines, both thread counts. The written plan over 100,000 values returns NaN with `fin` true and `nan` false; the reference gives 0.0. The engine raises there (`VarianceNaN`, `fin & r.is_nan()`), the engine's limit under D16. The engine has no covariance or correlation path, so `cov` and `corr` stay description.

The fuzz covers shifts up to 1e12, and the bound is claimed inside `Stat.fits` only (at most 2^32 values, each at most 2^398 in magnitude).

The reference: D30: the reference's `VAR_*` is `S / d` rounded once (`varOf`). Polars's `agg.var` `stat_algo` row is proved (`core_var_polars`, within `StatProps`' `varTol`, leading constant 160), and the fuzz stays two orders of magnitude inside it; the `agg.stat` row (`cov`, `corr`) is proved too (`core_cov_polars`, `core_corr_polars`, ruling 271).

Options: `stat_algo`.

Rows of the choice tables: `agg.var` `stat_algo` (fp64).

Constructs: `var`.

Settings: `{"engine": "streaming"}`.

See: upstream ledger [PL-22](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/upstream-bugs.md#PL-22); issues [\#918](https://github.com/AlexanderNenninger/substrait-lean/issues/918).

Provenance:

- 2026-11-08, fuzz, by stats-918 session (#918), started by session local_974f7865; polars 2.1.0, Python 3.12, macOS arm64: Exact moments with Python's `fractions`; seeds 918 and 2 run twice.
  - in [`python/tools/sverify_dev/polars_var_fuzz.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/polars_var_fuzz.py) `python -m sverify_dev.polars_var_fuzz 918 1 2 3 4 5 6 7`: ungrouped 0.588, 0.429, 1.031, 0.467, 0.560, 0.477, 0.570, 0.541; grouped 0.429, 0.429, 0.468, 0.510, 0.560, 0.450, 0.570, 0.465. A second run of seeds 918 and 2: ungrouped 0.460, 0.756; grouped 0.588, 0.429
- 2026-11-16, manual-repro, by session optimistic-hopper-2d1785 (probes from the orchestrator's backlog), scripts ov.py, dq.py, dq2.py, dq3.py, dq4.py, spo.py
  - Polars 2.1.0: `select(x.var(), x.std(), cov(x, y), corr(x, y))` over x = y = \[1e308, 1e308\], `POLARS_MAX_THREADS=1`: streaming and in-memory give var NaN, std NaN, cov inf, corr NaN; grouped by a constant key: var 0.0, std 0.0, cov 0.0 (streaming) or inf (in-memory), corr NaN. x = y = \[1e154, 1e154\] and \[1e200, 1e200\]: var 0.0, std 0.0, cov 0.0, corr NaN, grouped or not.
- 2026-11-16, manual-repro, by session optimistic-hopper-2d1785 (#1476 review: rulings 4.3 and 5.5), the probe scripts of the review rerun against DuckDB 2.0.0 and Polars 2.1.0
  - Polars 2.1.0, `lf.select(v.var(ddof=1))`, `std`, `var` beside the three flags, and `group_by('k').agg(...)`, over n equal values 1e308 (n = 2, 3, 10, 100000), ten cores: streaming var 0.0 at n = 2, 3, 10 and NaN at 100000; in memory NaN at every n; the flags `(bad, fin, nan)` = (False, True, False) with NaN results; grouped: 0.0 at every n on both engines. With `POLARS_MAX_THREADS=1` the streaming ungrouped var is NaN at every n (the grouped one 0.0). Eager `Series.var` and `std`: NaN.
- 2026-11-16, manual-repro, by session optimistic-hopper-2d1785 (#1476 review: rulings 4.3 and 5.5), the probe scripts of the review rerun against DuckDB 2.0.0 and Polars 2.1.0
  - Polars 2.1.0, `var_pop`/`var(ddof=0)` of \[1e150, 3e150\]: 9.999999999999999e+299 streaming and 1e+300 in memory, ungrouped (the exact variance, rounded once, is 1.0000000000000002e+300); of \[1e130, 2e130, 4e130\]: 1.555555555555556e+260 ungrouped streaming and 1.5555555555555561e+260 grouped streaming (exact 1.555555555555556e+260). DuckDB 2.0.0 gives 9.999999999999999e+299 and 1.5555555555555556e+260 (duckdb-var-stddev).
- 2026-11-16, probe, by worker for \#1486 part (i), probe at POLARS_MAX_THREADS=1 and at the default thread count (10); second reviewer's rerun on the default; polars 2.1.0, Python 3.12, macOS arm64: Bare `var` ungrouped: with the default threads, streaming 0.0 at n = 2, 3, 10 and NaN at 1,000 and 100,000, in-memory NaN at every n; with POLARS_MAX_THREADS=1, NaN at every n on both engines. Grouped by a constant key: 0.0 at all sizes on both engines and both thread counts.
  - in [`engines/polars/tests/test_polars.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/tests/test_polars.py) `test_variance_of_finite_values_that_polars_makes_nan_is_refused`: ungrouped over 100,000 values of 1e308 raises `VarianceNaN` with or without guards; grouped gives 0.0
- 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions.
  - test `engines/polars/tests` sverify's Polars tests on 2.2.0, sverify's version gate lifted for the run: 568 of 570 pass, the 2 others being test_probe_polars's checks that probes.json and probes-streaming.json are 2.1.0's; all 570 pass on 2.1.0


## polars-var-pop-one-nan: Streaming `group_by` of a one-row frame: `var(ddof=0)` and `std(ddof=0)` of NaN are 0


Engine: polars py-2.1.0; area: aggregates; status: shimmed; evidence: probe.


Verdict: NaN everywhere else; 0.0 for a group_by over an input of exactly one row whose value is NaN (or ±inf), on the streaming engine

Ungrouped, `var(ddof=0)` and `std(ddof=0)` of `[NaN]` and of `[NULL, NaN]` are NaN on both engines, as the reference. Grouped, a group whose only value is NaN is NaN when the frame has more rows: `[NaN, NULL]` in one group, or `[NaN]` beside a second group, and a frame filtered down to the one NaN row.

On the streaming engine, a `group_by(...).agg(var(ddof=0))` whose input is a one-row frame with NaN gives 0.0, with or without `maintain_order` (PL-14); `+inf` gives 0.0 too. The in-memory engine gives NaN for both. It is DuckDB's DD-3 on a narrower path: a variance of one value finalized as 0 without looking at the value.

sverify's Polars path aggregates `var`/`std` with its flags and the group keys' `first()`, which does not take that path: the written plan gave NaN before any guard. Since the result depends on which path Polars picks, the run returns NaN where a value is NaN (`_polars_shims.nan_through`, the guard `Stat.nanGuard_varStat` proves), as DuckDB's SQL does ([Dialect.nan_through](../reference/sql.Dialect.md#sverify.sql.Dialect.nan_through), DD-3). An infinity raises before the variance (`DomainError`).

The reference: `varOf` (`core/Sverify/Core/Aggregate.lean`, D30): NaN for a NaN among the values. Polars agrees except on this path; Profile.polars's `agg.var` `stat_algo` row names the shim [nan_through](../reference/sql.Dialect.md#sverify.sql.Dialect.nan_through).

Options: `stat_degenerate`.

Rows of the choice tables: `agg.var` `stat_degenerate` (fp64).

Constructs: `var`, `std`, `group_by`.

Settings: `{"engine": ["streaming", "in-memory"]}`.

See: upstream ledger [PL-14](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/upstream-bugs.md#PL-14); issues [\#54](https://github.com/AlexanderNenninger/substrait-lean/issues/54), [\#758](https://github.com/AlexanderNenninger/substrait-lean/issues/758); superseded by [polars-var-pop-one-nan-2](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/polars-facts.md#polars-var-pop-one-nan-2).

Provenance:

- 2026-11-08, probe, by engine-leaks session (DD-3 guard as a dialect hook), polars 2.1.0, Python 3.12, macOS arm64: Not yet reported upstream, nor searched for in Polars's issues.
  - `pl.LazyFrame({'g': [1], 'x': [nan]}).group_by('g').agg(vp=pl.col('x').var(ddof=0), sp=pl.col('x').std(ddof=0)).collect(engine='streaming')` gives `(1, 0.0, 0.0); engine='in-memory': (1, NaN, NaN)`
  - `pl.LazyFrame({'g': [1], 'x': [inf]}).group_by('g').agg(pl.col('x').var(ddof=0)).collect(engine='streaming')` gives `(1, 0.0); engine='in-memory': (1, NaN)`
  - `pl.LazyFrame({'g': [1, 1], 'x': [nan, None]}).group_by('g').agg(var(ddof=0), std(ddof=0)), streaming and in-memory` gives `(1, NaN, NaN)`
  - `pl.LazyFrame({'g': [1, 2], 'x': [nan, 1.0]}).group_by('g').agg(var(ddof=0), std(ddof=0)), streaming and in-memory` gives `(1, NaN, NaN), (2, 0.0, 0.0)`
  - `pl.LazyFrame({'g': [1, 2, 3], 'x': [nan, 1.0, 2.0]}).filter(pl.col('g') == 1).group_by('g').agg(var(ddof=0)), streaming` gives `(1, NaN)`
  - `pl.LazyFrame({'x': [nan]}).select(var(ddof=0), std(ddof=0), var(ddof=1)), streaming; also [None, nan] and [nan, 1.0]` gives `(NaN, NaN, NULL); (NaN, NaN, NULL); (NaN, NaN, NaN)`
  - `pl.LazyFrame({'g': [1, 2], 'x': [nan, 1.0]}).select(pl.col('x').var(ddof=0).over('g')), streaming and in-memory` gives `NaN, 0.0`
- 2026-11-08, probe, by engine-leaks session, polars 2.1.0, Python 3.12, macOS arm64
  - `SELECT g, var_pop(x) AS vp FROM t GROUP BY g, t = (1, NaN), through sverify's written plan on Polars, before the guard` gives `(1, NaN): the plan's AGGREGATE also computes the group key's first() and the flags`
  - `pl.LazyFrame({'g': [1], 'x': [nan]}).group_by('g').agg(pl.col('x').var(ddof=0), pl.col('x').is_infinite().any()).collect(engine='streaming')` gives `(1, 0.0, False)`
  - in [`engines/polars/tests/test_polars.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/tests/test_polars.py) test_variance_of_a_nan_through_the_written_plan


## polars-var-pop-one-nan-2: `var(ddof=0)` and `std(ddof=0)` of a NaN or an infinity are NaN, a one-row streaming `group_by` included


Engine: polars py-2.2.0; area: aggregates; status: no-finding; evidence: probe.


Verdict: NaN everywhere, as the reference

Ungrouped and grouped, in memory and streaming, `var(ddof=0)` and `std(ddof=0)` of a NaN, `+inf` or `-inf` are NaN, and `var(ddof=1)` of one value is NULL.

The one path that gave 0.0 on 2.1.0 (polars-var-pop-one-nan, PL-14), a streaming `group_by(...).agg(var(ddof=0))` over a one-row frame whose value is NaN or ±inf, gives NaN on 2.2.0: `g = [1], x = [nan]` is `(1, nan, nan)` for `var` and `std`, `x = [inf]` is `(1, nan)`, `x = [-inf]` is `(1, nan, None, nan)` for `var(ddof=0)`, `var(ddof=1)` and `std(ddof=0)`. A one-row group whose value is NULL is NULL. The change is Polars \#30747 ('return null/NaN for var/std of a single null/non-finite value in sorted group_by').

sverify's NaN guard on Polars's `var`/`std` (`_polars_shims.nan_through`, `Stat.nanGuard_varStat`) was for that path; on 2.2.0 Polars gives the reference's NaN without it.

The reference: `varOf` (`core/Sverify/Core/Aggregate.lean`, D30): NaN for a NaN among the values.

Options: `stat_degenerate`.

Rows of the choice tables: `agg.var` `stat_degenerate` (fp64).

Constructs: `var`, `std`, `group_by`.

Settings: `{"engine": ["streaming", "in-memory"]}`.

See: issues [\#54](https://github.com/AlexanderNenninger/substrait-lean/issues/54), [\#758](https://github.com/AlexanderNenninger/substrait-lean/issues/758); supersedes [polars-var-pop-one-nan](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/polars-facts.md#polars-var-pop-one-nan).

Provenance:

- 2026-11-30, manual-repro, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64
  - `pl.LazyFrame({'g': [1], 'x': [v]}).group_by('g').agg(pl.col('x').var(ddof=0), pl.col('x').std(ddof=0)) for v in (nan, inf, -inf), in-memory and streaming; and the fact's other recorded repros ([nan, None] in one group, [nan] beside a second group, a filter to the NaN row, select, over, is_infinite().any())` gives `2.2.0, both engines: nan for var and std at nan, inf and -inf (var ddof=1 None); 2.1.0 gave 0.0 streaming at a one-row frame; the other repros the same on both versions`
  - `docs/upstream/bugs/PL-14.json's repro` gives `2.2.0 streaming: [(0, None, None)] for a one-row NULL group and [(1, nan)] for a one-row NaN group, as in memory; 2.1.0 streaming: [(0, 0.0, 0.0)] and [(1, 0.0)]`
- 2026-11-30, docs, by Claude session for \#2900 (Polars 2.2.0 facts)
  - <https://github.com/pola-rs/polars/releases/tag/py-2.2.0> Bug fixes: 'Return null/NaN for var/std of a single null/non-finite value in sorted group_by (#30747)'


## polars-var-std: `var` and `std`: two-pass blocks of 128, or Welford, by path


Engine: polars py-2.1.0; area: aggregates; status: open; evidence: probe.


Verdict: two-pass per 128-block with Chan merge (ungrouped); Welford (grouped); clamps below 0

Ungrouped: two-pass per block of 128 values (`mean = alg_sum(x) / n`, then `dp = alg_sum((x - mean)^2)`; `alg_sum` is a plain left fold, reassociated only on nightly Rust), blocks merged in turn by Chan's combine. The chunks of a ChunkedArray merge the same way.

Grouped, in memory: groups of indices use Welford's online variance; slice groups use the block algorithm; overlapping slices use rolling `VarState` windows. The streaming reducers insert one value at a time (Welford) or combine per chunk. So grouped and ungrouped results come from different algorithms.

A weight at most `ddof` is null: no values is null, the sample variance of one value is null, the population variance of one value is 0. `VarState::finalize` clamps a negative variance to 0 and propagates NaN; the Welford path does not clamp.

Integers and decimals become doubles first, on both engines: an integer by `as f64` (round to nearest, so 2⁶², 2⁶² + 1, 2⁶² + 2 all become 2⁶² and their variance is 0.0), a decimal by the cast to `Float64` (`dec128_to_f64`, correctly rounded; `VarStdReducer` with `needs_cast`, `Decimal`'s `var` and `agg_var`). The result is `Float64` (`Float32` for `Float32` input). `ddof` is a `u8` and the divisor `n - ddof`: Substrait's SAMPLE is `ddof=1`, POPULATION `ddof=0`.

The Python wheels build with the `nightly` feature, so `alg_add_f64` is Rust's `algebraic_add`, which lets the compiler reassociate and fuse the additions of a block's two passes: their rounding order is the compiler's, fixed per build. Welford's updates (`online_variance`, `VarState::insert_one`) and Chan's merge use plain IEEE operations.

Streaming runs `VarState` too. Ungrouped, each morsel's chunks go through the 128-value blocks and merge by Chan's formula into their pipeline's state, and the pipelines' states merge in pipeline order: block boundaries follow the morsels. Grouped, each value goes through `insert_one` (Welford) and the pipelines merge by Chan's formula. In memory, groups of indices use `online_variance` (Welford, no clamp). The two engines agree on NULL, the clamp of `VarState` and the type, and can differ in the last bits.

Superseded for sverify by polars-var-std-streaming at the same version: this fact records the in-memory engine, a setting sverify does not run. Sverify runs Polars's streaming engine and refuses `engine_affinity` 'in-memory' (`sverify_polars.SETTINGS`, test_engine_settings.py::test_polars_engine_affinity).

The reference: `AggFn.var` (`varOf`, `core/Sverify/Core/Aggregate.lean`) is two-pass with native doubles in list order: the mean (`floatSum` / n), then the squared deviations from it, added from +0.0, by n or n - 1, and never below 0. A sample of one value is NULL. Only NULL and the sign are exact; engines may differ in the last bits (#54) until \#85 bounds the error.

Options: `stat_algo`, `stat_degenerate`, `rounding`.

Rows of the choice tables: `agg.var` `stat_algo` (i64, fp64, decimal); `agg.var` `stat_degenerate` (i64, fp64, decimal); `agg.var` `distribution` (i64, fp64, decimal); `agg.var` `rounding` (i64); `agg.var` `rounding` (fp64, decimal; evidence source).

Constructs: `var`, `std`.

Settings: `{"POLARS_IDEAL_MORSEL_SIZE": ["100000 (default)", "64"], "POLARS_SORT_PARTITION_THRESHOLD_BYTES": ["33554432 (default)", "1024"], "engine": "in-memory"}`.

See: issues [\#54](https://github.com/AlexanderNenninger/substrait-lean/issues/54), [\#85](https://github.com/AlexanderNenninger/substrait-lean/issues/85); superseded by [polars-var-std-streaming](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/polars-facts.md#polars-var-std-streaming).

Provenance:

- 2026-11-03, source-reading, by coordinator subagent of session local_974f7865 (aggregate-algorithms research): Read at tag py-2.1.0 (commit 7f902bd3).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/moment.rs#L37>
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/moment.rs#L71-L83>
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/moment.rs#L105-L118>
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/moment.rs#L120-L133>
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/moment.rs#L629-L644>
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/aggregate/var.rs#L17-L23>
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-arrow/src/legacy/kernels/take_agg/var.rs#L11-L40>
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/frame/group_by/aggregations/mod.rs#L1033-L1110>
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/var_std.rs>
- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `var` of one value is NULL (sample) and 0.0 (`ddof=0`); `std` of one value is NULL. Polars 2.1.0.
  - probe `var-one-value` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, docs, by characterization pipeline round 1 (aggregates): Substrait's `distribution` is `ddof`: SAMPLE is `ddof=1`, the default, and POPULATION is `ddof=0`; any other integer is allowed. The example shows an Int64 column gives a Float64 sample variance. The docs say nothing about the algorithm, about a divisor at most 0, or about decimal input.

The docs at `stable` are those of Polars 2.1.0: their \[source\] links point at tag py-2.1.0. - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.var.html> `var(ddof=1)`: the divisor is N - ddof; `var` of the Int64 column -1, 0, 1 is the Float64 1.0 - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.std.html> `std(ddof=1)`, the same divisor; `std` of the Int64 column -1, 0, 1 is 1.0 - 2026-11-04, source-reading, by characterization pipeline round 2 (aggregates): Read at tag py-2.1.0 (commit 7f902bd3). Confirms the docs-level `distribution` row: `ddof` is the divisor's offset on every path. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/moment.rs#L70-L134> `VarState`: two-pass block (`alg_sum_f64`), `insert_one`, Chan's `combine`, `finalize` (null at weight ≤ ddof, clamp below 0) - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/moment.rs#L584-L644> `var`: values `as_()` `f64` in blocks of 128 (`CHUNK_SIZE`), merged in turn - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/aggregate/var.rs#L12-L28> in-memory `var`: chunks merged by `combine` - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-arrow/src/legacy/kernels/take_agg/var.rs#L11-L63> `online_variance` for groups of indices, values `to_f64` - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/frame/group_by/aggregations/mod.rs#L1311-L1360> in-memory grouped `var` of integers: `online_variance`, or the `Float64` cast for rolling slices - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/series/implementations/decimal.rs#L182-L195> grouped `var`/`std` of decimals: cast to `Float64` - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/series/implementations/decimal.rs#L519-L533> ungrouped `var`/`std` of decimals: cast to `Float64` - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/decimal.rs#L557-L565> `dec128_to_f64`: the nearest `f64` - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/var_std.rs#L9-L47> streaming: `VarStdReducer` per physical numeric type; decimals through `Float64Type` with `needs_cast` - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/var_std.rs#L67-L142> `reduce_one` is `insert_one`, `reduce_ca` merges `moment::var` per chunk, `finish` is `finalize(ddof)` - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/runtime/polars-runtime-64/Cargo.toml#L47-L48> `nightly` feature, which also turns on `simd` - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/runtime/polars-runtime-64/Cargo.toml#L114> `default = ["full", "nightly"]`: the wheels build with it - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/rust-toolchain.toml> toolchain nightly-2026-09-01 - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-utils/src/algebraic_ops.rs#L1-L29> `alg_add_f64` is `algebraic_add` under `nightly`, a plain `+` otherwise; `alg_sum_f64` folds from -0.0 - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/nodes/reduce.rs#L42-L104> ungrouped streaming reduce: each pipeline folds its morsels into a local state (`update_group`), the local states merge in pipeline order (`combine_subset`) - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/mod.rs#L396-L455> `VecGroupedReduction`: `update_group` calls `reduce_ca` on a morsel; `update_groups_subset` calls `reduce_one` per row - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/mod.rs#L457-L528> `update_groups_while_evicting` (per row `reduce_one`) and `combine_subset` (`combine`) - 2026-11-04, manual-repro, by characterization pipeline round 2 (aggregates): Polars 2.1.0 (Python) from the project's environment, macOS arm64, `POLARS_MAX_THREADS=2`; each `LazyFrame` collected with `engine="in-memory"` and `engine="streaming"`. - Int64 column \[5\]: var() null, var(ddof=0) 0.0, std() null, on both engines; Decimal(10, 2) column \[5\]: the same - Int64 column \[2**62, 2**62 + 1, 2\*\*62 + 2\]: var() 0.0 on both engines (the exact sample variance is 1) - Decimal(10, 2) column \[1.10, 2.20, 3.35\]: var() 1.2658333333333334 on both engines - 2026-11-04, engine-test, by characterization pipeline round 3 (aggregates): Supports the decimal path (cast to `Float64`) and the agreement of the engines on degenerate input; the decimal test compares within a tolerance, so it does not pin the rounding. The `rounding` rows stay where they are.

Polars's CI runs the unit tests by default, where a lazy [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) without [engine](../reference/io.Stored.md#sverify.io.Stored.engine) runs the streaming engine (also once with `POLARS_IDEAL_MORSEL_SIZE=4`), and again with `POLARS_ENGINE_AFFINITY=in-memory` (.github/workflows/test-python.yml#L55-L78, \#L168-L178); eager `Series` and `DataFrame` calls run in memory. Read at tag py-2.1.0 (commit 7f902bd3), not run. - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/aggregation/test_aggregations.py#L1424-L1518> `test_agg_invalid_same_engines_behavior`: `var` and `std` of one value, `Decimal`, `Float32`, `Float64`, `Int32` and others, grouped and not: the streaming engine errors exactly when the in-memory engine does, and otherwise returns the same frame - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/aggregate/mod.rs#L727-L753> Rust `test_var`: `Int32` 5, 8, 9, 5, 0 (and with NULLs) `var(1)` is exactly 12.3 - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/datatypes/test_decimal.py#L1036-L1064> `test_decimal_agg`: `var` and `std` of a `Decimal(scale=3)` column equal those of the `Int64` column, grouped and not, within `assert_frame_equal`'s default tolerance (eager) - 2026-11-04, probe, by characterization pipeline round 4 (streaming probes): Narrowed to the in-memory engine; the streaming engine is in polars-var-std-streaming. Its ungrouped variance changes between runs (three values in five runs), which this fact did not say; grouped it agrees with the in-memory engine on the probe.

`python -m sverify_dev.probe_polars --diff --write` runs each observation (`STREAMING_OBSERVATIONS`, python/tools/sverify_dev/probe_polars.py) with `collect(engine='in-memory')` and `collect(engine='streaming')` and records both results. Polars 2.1.0 (Python), macOS arm64. - probe `s-var-runs` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `s-group-var` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, probe, by characterization pipeline round 5 (probe_polars -diff, small morsels): Rerun on small inputs (3,000 or 5,000 rows) in a subprocess with POLARS_IDEAL_MORSEL_SIZE=64 and POLARS_SORT_PARTITION_THRESHOLD_BYTES=1024, which Polars reads at start-up: the same behaviour as the large inputs at the defaults (the unstable streaming sort, sums and var varying by run), so the probes stay cheap. The variables only move the thresholds; the large-input results at the defaults stand. - probe `s-var-runs` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json)


## polars-var-std-streaming: `var`/`std` on the streaming engine: ungrouped result varies between runs


Engine: polars py-2.2.0; area: aggregates; status: open; evidence: probe.


Verdict: Chan merge of per-morsel blocks (ungrouped, run-dependent); Welford per value (grouped)

On the streaming engine `var` and `std` run `VarState`. Ungrouped, each morsel's chunks go through the 128-value two-pass blocks and merge by Chan's formula into their pipeline's state, and the pipelines' states merge in turn. Block boundaries follow the morsels and the merge order follows scheduling, so the result can change in the last bits between runs: five runs over 300 000 values gave 4.440337823592621, …622 and …623 (in memory always 4.440337823592626).

Grouped, each value goes through `insert_one` (Welford) and pipelines merge by Chan's formula; on four values near 1e8 the in-memory engine gives 1.6666666666666667 and the recorded streaming run 1.6666666716337204. That is one outcome among several: the four rows stream as one-row morsels on a 10-thread machine, so which pipelines' states merge, and in what order, changes between runs, and the result varies by run (the counts were not recorded; the one-thread value was not recorded either).

Integers and decimals become doubles first (`as f64`, `dec128_to_f64`); the result is `Float64` (`Float32` for `Float32` input). `ddof` is the divisor's offset: SAMPLE is `ddof=1`, POPULATION `ddof=0`; a weight at most `ddof` is NULL, and `VarState::finalize` clamps a negative variance to 0. The in-memory engine's algorithms are in polars-var-std.

Algorithm and error (sum_order does not apply; `stat_algo`): ungrouped, each run of up to 128 values (`chunk_as_float`, values widened to `f64`) is a two-pass block: the mean by `alg_sum_f64`, then the sum of squared deviations by `alg_sum_f64`, and blocks merge by Schubert and Gertz's update (Chan's pairwise formula), chained per pipeline and then across pipelines. `alg_sum_f64` folds with `algebraic_add` in the `nightly` build the wheels use (`default = ["full", "nightly"]`), which lets the compiler reassociate, so the order inside a block is unspecified. Grouped, Welford's update per value and the same merge. Error: the two-pass formula has a relative error of order n·u + n²u²κ² for the condition number κ (Higham §1.9), with n ≤ 128 per block here; the chained merges add errors of order u·κ per merge (Higham §1.9 for the updating formulas), unbounded in the number of merges; no tighter bound is stated. For the Lean side this is `stat_algo` `SCHUBERT_GERTZ` (ruling 271): `StatAlgo` gives it `StatProps` at `StatTol.sg`, which `core_var_polars` and `core_cov_polars` prove for `VAR_*` and `COVAR_*`.

The docs are silent on the algorithm, the variation between runs, the clamp to 0 and NULL for a weight at most `ddof`: a docs gap.

No upstream test pins the streaming order, the clamp or that NULL; they may change between versions.

Probed (`sverify_dev.probe_statistics`): of {4, 7, 13, 16} shifted by 0, 1e6, 1e8, 1e9 and 1e12, `var(ddof=1)` is 30 and `var(ddof=0)` 22.5 at every shift, ungrouped and grouped, where the textbook formula gives 29.33 at 1e8 and 0 at 1e9. Values whose textbook variance in doubles is negative give 0.0. A NaN or ±inf gives NaN.

One quirk (PL-14): a frame of one row whose value is NULL, grouped by one plain input column, gives `var(ddof=0)` and `std(ddof=0)` 0.0 on the streaming engine, where no values should be null; in memory, with a computed or second key, with two such rows, or beside another group it is null. Sverify groups by computed keys, so its plans give null.

Degenerate inputs, ungrouped: `corr` with a side of equal values gives NaN, 0 or a number by thread count and morsel size, and `var` of equal values 0 or a residue near 1e-34; grouped `corr` there is NaN (polars-corr-degenerate-ungrouped). A sample of one value is NULL in every setting.

The reference: Substrait's `variance` and `std_dev` with `distribution`; the reference states the generic properties (non-negative, NULL for a weight at most `ddof`) and leaves the algorithm to the engine profile.

Options: `stat_algo`, `stat_degenerate`, `rounding`.

Rows of the choice tables: `agg.var` `stat_algo` (fp64); `agg.var` `stat_algo` (i64, decimal; evidence probe); `agg.var` `stat_degenerate` (fp64); `agg.var` `stat_degenerate` (i64, decimal; evidence probe); `agg.var` `distribution` (fp64); `agg.var` `distribution` (i64, decimal; evidence probe); `agg.var` `rounding` (fp64); `agg.var` `rounding` (i64, decimal; evidence probe).

Constructs: `var`, `std`.

Settings: `{"POLARS_IDEAL_MORSEL_SIZE": ["100000 (default)", "64"], "POLARS_SORT_PARTITION_THRESHOLD_BYTES": ["33554432 (default)", "1024"], "engine": "streaming"}`.

See: upstream ledger [PL-14](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/upstream-bugs.md#PL-14); supersedes [polars-var-std](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/polars-facts.md#polars-var-std).

Provenance:

- 2026-11-04, probe, by characterization pipeline round 4 (streaming probes): s-var-runs: streaming gave three values over five runs, in memory one; s-group-var: in memory 1.6666666666666667, streaming 1.6666666716337204 (differ=1).

`python -m sverify_dev.probe_polars --diff --write` runs each observation (`STREAMING_OBSERVATIONS`, python/tools/sverify_dev/probe_polars.py) with `collect(engine='in-memory')` and `collect(engine='streaming')` and records both results. Polars 2.1.0 (Python), macOS arm64.

Corrected (thread-count runs): s-group-var's recorded agreement (differ 0) is one outcome among several; the regression-test runs on 10 threads saw it vary by run. - probe `s-var-runs` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `s-group-var` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, source-reading, by characterization pipeline round 4 (streaming probes): Carried over from polars-var-std's round-2 reading of the streaming paths (`VarStdReducer` with `needs_cast` for integers and decimals). The `i64` and `decimal` rows rest on it: the streaming probes ran `Float64`. Polars's `test_agg_invalid_same_engines_behavior` (round 3) checks the engines agree on one-value input, `Decimal` included. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/moment.rs> `VarState`: blocks, `insert_one`, Chan's `combine`, `finalize` clamp - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/var_std.rs> `VarStdReducer`, `needs_cast` for integers and decimals - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/nodes/reduce.rs#L42-L104> - 2026-11-04, source-reading, by characterization pipeline round 5 (summation order classes): Read at tag py-2.1.0 (commit 7f902bd3). That the `nightly` feature reaches polars-utils through polars-python was not traced link by link. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/moment.rs#L37-L133> CHUNK_SIZE = 128; VarState::new (two-pass), insert_one (Welford), combine, finalize - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/moment.rs#L584-L602> chunk_as_float: runs of 128 widened values - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/moment.rs#L629-L642> var: VarState::new per chunk, combined - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-utils/src/algebraic_ops.rs#L1-L29> alg_add_f64: algebraic_add with `nightly`; alg_sum_f64 folds from -0.0 - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/runtime/polars-runtime-64/Cargo.toml#L48> nightly feature - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/runtime/polars-runtime-64/Cargo.toml#L114> default = \["full", "nightly"\] - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/var_std.rs#L80-L100> VarStdReducer: combine, insert_one per row, var(arr) per morsel - <https://epubs.siam.org/doi/10.1137/1.9780898718027.ch1> Higham, ch. 1, §1.9: error of the two-pass and updating formulas for the sample variance - 2026-11-04, probe, by characterization pipeline round 5 (probe_polars -diff, small morsels): Rerun on small inputs (3,000 or 5,000 rows) in a subprocess with POLARS_IDEAL_MORSEL_SIZE=64 and POLARS_SORT_PARTITION_THRESHOLD_BYTES=1024, which Polars reads at start-up: the same behaviour as the large inputs at the defaults (the unstable streaming sort, sums and var varying by run), so the probes stay cheap. The variables only move the thresholds; the large-input results at the defaults stand. - probe `s-var-runs` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, docs, by characterization pipeline reverse pass - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.var.html> ddof is the divisor's offset N - ddof; silent on algorithm, variation, clamp and NULL for a weight at most ddof - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.std.html> same as var - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/aggregate/mod.rs#L729-L751> `test_var` (crate): Int32 \[5, 8, 9, 5, 0\] with and without nulls, var(1) = 12.3 exactly, std(1) within 1e-9 of 3.5071355833500366 (in memory) - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/streaming/test_streaming_scalar_window.py#L84> streaming std/var over windows compared with in memory under check_exact=False. No test pins the streaming bits - 2026-11-04, probe, by regression-test runs on macOS arm64, 10 threads (reported to the characterization pipeline): Corrected the description: it gave the 4-row grouped variance as matching in memory. On 10 threads it varies by run, as the grouped sum and mean do; the recorded differ 0 is one outcome. - probe `s-group-var` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-07, probe, by sverify_dev.probe_statistics (statistics evidence session for \#918 Part B and D30), polars 2.1.0, streaming engine (`collect(engine="streaming")`), ungrouped and grouped, Python, macOS arm64: shift-0 … shift-1e+12: {4, 7, 13, 16} + s for s in 0, 1e6, 1e8, 1e9, 1e12. n0 is one row whose value is NULL, alone in the frame. - in [`python/tools/sverify_dev/probe_statistics.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/probe_statistics.py) - shift ladder, ungrouped and grouped: var 30.0 (ddof 1), 22.5 (ddof 0) at every shift - repeats of 0.1, 0.3 and 1e8 + 0.1: var 0.0, ungrouped and grouped - x = 1, NaN, 2; 1, ±inf, 2; inf, inf: var and std NaN, ungrouped and grouped - n0, grouped: `pl.LazyFrame({'g': [0], 'x': [None]}).group_by('g').agg(pl.col('x').var(ddof=0))` gives 0.0 (std 0.0) on the streaming engine, null in memory; with two NULL rows, or another group beside it, null; ungrouped null; grouped by a computed key (`with_columns(k=pl.col('g')).group_by('k')`) or two keys: null; through sverify (computed keys): null - 2026-11-15, probe, by session \#746 (Polars evidence), sverify_dev.probe_polars observations, Polars 2.1.0, streaming engine with POLARS_MAX_THREADS=1 (the observations that depend on it set it; each equals the in-memory result, probes-streaming.json): Int64 and Decimal: Float64 results equal to the doubles' bit for bit, sample `ddof=1` by default (`var(0)` is the population variance), NULL for one value and for none, grouped equals ungrouped on four values. - in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json) construct var-std-int-decimal: {'int64': \[9.583333333333334, 3.095695936834452, None, 9.583333333333334, None\], 'decimal': \[11.595833333333337, 3.405265530517897, None, 11.595833333333337, None\]} - in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json) construct var-std-ddof-and-cast: {'int64': \[7.1875, 9.583333333333334, True, True, 'Float64'\], 'decimal': \[8.696875000000002, 11.595833333333337, True, True, 'Float64'\]} - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `s-group-var` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `s-var-runs` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `var-std-ddof-and-cast` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `var-std-ddof-and-cast` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `var-std-int-decimal` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `var-std-int-decimal` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


# windows


## polars-cum-sum-float: `cum_sum` of doubles: one running `+=` in row order, in memory, streaming and per partition under `over`


Engine: polars py-2.1.0; area: windows; status: no-finding; evidence: probe.


Verdict: the value at row i is the values up to i added one at a time from 0.0, in row order; NULL rows skipped

`cum_sum` of a `Float64` column folds `det_sum` over the rows in order: one `f64` state, starting at 0.0 (`init.unwrap_or(T::Native::zero())`), and `*state += v` for each non-NULL value, whose row gets the new state; a NULL row gets NULL and leaves the state as it is (`v?`). There is no compensation and no reordering: the value at row `i` is the sequential sum of the values up to `i`, a sum in the `SEQUENTIAL` order.

On the streaming engine `cum_sum` is a `CumAggNode`: it receives the morsels serially, in order, runs the same kernel on each with the last non-NULL output of the previous one as its initial state (`cum_sum_with_init`), so the whole column is the one sequential fold.

Under `over(partition)` on the streaming engine, the `window` node gathers each partition's rows in input order (a stable counting sort on the partition id, `maintain_order: ordered_eval`) and evaluates the expression on each partition's contiguous slice, so each partition gets its own sequential fold from 0.0.

sverify's translation reads `cum_sum().over(partition)` of a frame's values (NULLs as 0.0, which adds nothing) at the frame's last row when the frame starts at the partition's first row (polars-window-agg): the frame's values added in frame order from 0.0, the sum `WinFn.valueIn`'s sequential reading gives.

The reference: A window `SUM` of doubles is a sum of the frame's values in an order the profile's `sum_order` allows (`WinFn.AllowedP`); the sequential order is one of Polars's (`SEQUENTIAL`), so the value is in `Allowed` (`window_sum_algo = RUNNING_ADD`, a sum of exactly the frame's rows).

Options: `window_sum_algo`.

Rows of the choice tables: `win.agg` `window_sum_algo` (any).

Constructs: `cum_sum`, `over`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: superseded by [polars-cum-sum-float-2](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/polars-facts.md#polars-cum-sum-float-2).

Provenance:

- 2026-11-08, source-reading, by session vigilant-brattain-703421 (native windows, \#1266): Read at tag py-2.1.0 (commit 7f902bd3).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/series/ops/cum_agg.rs#L30-L36> `det_sum`: `*state += v?; Some(*state)`
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/series/ops/cum_agg.rs#L55-L76> `cum_scan_numeric`: one state, the rows in order (reversed only for `reverse=True`)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/series/ops/cum_agg.rs#L223-L234> `cum_sum_numeric`: the scan from `init`, 0 by default
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/nodes/cum_agg.rs#L61-L118> `CumAggNode`: serial receive, `cum_sum_with_init` with the previous morsel's last non-NULL value as the state
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/nodes/window/evaluate.rs#L607-L715> `evaluate_partition`: stable counting sort on the partition id, rows in input order (`ordered_eval`), the expression evaluated on each partition's slice
- 2026-11-08, probe, by session vigilant-brattain-703421 (native windows, \#1266): `cum_sum` of `[1e16] + [1.0] * 1000 + [-1e16]`: last value 0.0 with `collect(engine='in-memory')`, `collect(engine='streaming')` under `POLARS_IDEAL_MORSEL_SIZE=4` (about 250 morsels), and `cum_sum().over('g')` with one partition, streaming. A sequential sum gives 0.0; a tree or a compensated sum gives 1000.0. Polars 2.1.0 (Python), macOS arm64.
  - in [`engines/polars/tests/test_polars_windows.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/tests/test_polars_windows.py) test_native_windows_match_the_row_by_row_oracle: running double sums equal the former row-by-row loop's sequential sums


## polars-cum-sum-float-2: `cum_sum` of doubles: in row order in memory and per partition under `over`; in blocks on the streaming engine without a partition


Engine: polars py-2.2.0; area: windows; status: open; evidence: probe.


Verdict: row order in memory and under `over`; streaming without a partition, each block's running sum from 0.0 plus the earlier blocks' total, a block per thread or morsel

In memory, `cum_sum` of a `Float64` column is the sequential sum of the values up to each row, from 0.0, NULL rows skipped, as on 2.1.0 (polars-cum-sum-float). So is `cum_sum().over(partition)` on both engines, each partition from 0.0, and `group_by(...).agg(cum_sum)` on both engines.

On the streaming engine a `cum_sum` without a partition is no longer one sequential fold. The column is cut into blocks, one per thread, or per morsel where the morsel is smaller (100 000 rows: blocks of 10 000 rows on 10 threads, 25 000 on 4, 1000 with `POLARS_IDEAL_MORSEL_SIZE=1000`). Each block is summed from 0.0, and each of its values is the total of the earlier blocks plus that local running sum. With one thread (`POLARS_MAX_THREADS=1`) it is the sequential sum. On a given host and setting the result is the same in every run (20 of 20); it differs from the sequential sum at 1000 rows and more on 10 threads (`[1e16, 1.0, -1e16, 1.0]` repeated: 850 of 1000 rows, 68 000 of 80 000). `cum_prod` on streaming is cut the same way. The change is Polars \#31062 ('parallel streaming cumulative aggregations').

sverify's translation reads `cum_sum().over(partition)` for a window frame that starts at the partition's first row (polars-window-agg), which stays sequential; a window without `PARTITION BY` is a bare `cum_sum()`, which on the streaming engine is the block sum above. Each value is still a sum of exactly the frame's values, in another association than row order.

The reference: A window `SUM` of doubles is a sum of the frame's values in an order the profile's `sum_order` allows (`WinFn.AllowedP`); `Profile.polars` allows `window_sum_algo` `RUNNING_ADD` and `TREE`, and `sum_order` `SEQUENTIAL` and `ANY`. Whether the block sum is read under them is the profile's to state (#2900).

Options: `window_sum_algo`.

Rows of the choice tables: `win.agg` `window_sum_algo` (any).

Constructs: `cum_sum`, `over`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: supersedes [polars-cum-sum-float](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/polars-facts.md#polars-cum-sum-float).

Provenance:

- 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64 (10 threads)
  - `xs = ([1e16, 1.0, -1e16, 1.0] * (n // 4)); pl.LazyFrame({'x': xs}).select(pl.col('x').cum_sum()).collect(engine=e) against itertools.accumulate(xs), 20 runs each, n in (8, 1000, 80000, 300000), e in ('in-memory', 'streaming')` gives `2.2.0: in memory equal in every run; streaming equal at n = 8, and in every run different in 850, 68 000 and 255 000 rows at n = 1000, 80 000 and 300 000. 2.1.0: equal in every run on both engines`
  - `n = 100 000 on streaming under POLARS_MAX_THREADS=1, 4, the default 10, and POLARS_IDEAL_MORSEL_SIZE=1000, against a model: blocks of B rows, each a running sum from 0.0, plus the earlier blocks' total` gives `the model matches every row with B = 100 000 (sequential) on 1 thread, 25 000 on 4, 10 000 on 10, 1000 with morsels of 1000; the first differing row is 10 002, 25 002 and 1002`
  - `cum_sum().over('g') with one partition and with two interleaved partitions, group_by('g').agg(cum_sum), on both engines; cum_prod of [1.0000001, 0.9999999] * 50000` gives `2.2.0: over and group_by equal the per-partition sequential sums on both engines; cum_prod differs from the sequential product on streaming only. 2.1.0: all sequential`
- 2026-11-30, docs, by Claude session for \#2900 (Polars 2.2.0 facts)
  - <https://github.com/pola-rs/polars/releases/tag/py-2.2.0> Highlights: 'Parallel streaming cumulative aggregations (#31062)'


## polars-rank: `rank`: `average` by default; NULL ranks are NULL


Engine: polars py-2.2.0; area: windows; status: open; evidence: probe.


Verdict: `rank('min')` is `RANK`, `'dense'` is `DENSE_RANK`, `'ordinal'` is `ROW_NUMBER`

`rank()` gives tied rows their average rank as a double; the methods `min`, `max`, `dense` and `ordinal` give integers. A NULL's rank is NULL (SQL ranks NULLs with the other rows), and `descending=True` reverses the order with NaN first. There is no `ntile`, `percent_rank` or `cume_dist` expression.

`rank` sorts with a stable `arg_sort` (NULLs last, then dropped), so `ordinal` numbers tied rows in input order; `min`, `max`, `dense` and `average` give a run of equal values one rank. NULL rows keep a NULL rank (the input's validity).

The expression API has no `ntile`, `percent_rank` or `cume_dist`; polars-sql (`pl.sql`, `SQLContext`) has `NTILE`, `PERCENT_RANK` and `CUME_DIST`, built from expressions. Its `NTILE(k)` over `n` rows gives the first `n % k` buckets one row more, the SQL standard's spread. The order of tied rows within it follows `over`'s `order_by` sort, unchecked here.

The reference: `rank`, `dense_rank`, `row_number` over the window's order, NULLs placed by the key's direction; `percent_rank`, `cume_dist`, `ntile` as SQL.

Options: `default_window_frame`, `ntile_spread`, `tie_order`.

Rows of the choice tables: `win.rank` `tie_order` (any); `win.ntile` `ntile_spread` (any); `win.ntile` `tie_order` (any; evidence probe).

Constructs: `rank`.

Settings: `{"engine": ["streaming", "in-memory"]}`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `rank-methods` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `rank-descending-nan` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, docs, by characterization pipeline round 1 (windows): `rank('ordinal')`, Polars's `ROW_NUMBER`, breaks ties by input order, so `over` with a pre-sorted frame keeps a stable sort's order of ties. `rank('min')` and `rank('dense')` give tied rows one rank. There is no NTILE, so `ntile_spread` and its tie order have no Polars counterpart: a plan with `ntile` is refused.

The docs at `stable` are those of Polars 2.1.0: their \[source\] links point at tag py-2.1.0. - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.rank.html> 'ordinal': every value gets a distinct rank, in the order the values occur in the Series; 'random': ties ranked independently of that order (seeded by `seed`); Notes: only non-null values are ranked and nulls are kept - <https://docs.pola.rs/api/python/stable/reference/expressions/window.html> the window functions listed are `over` and `rolling` - <https://docs.pola.rs/api/python/stable/genindex.html> the API index has no `ntile`, `percent_rank` or `cume_dist` - 2026-11-04, source-reading, by characterization pipeline round 2 (windows): Read at tag py-2.1.0 (commit 7f902bd3). Confirms the docs-level `win.rank` row and, through polars-sql, `ntile_spread`; the tie order of `NTILE` stays at the docs level. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/series/ops/rank.rs#L29-L155> `rank`: `arg_sort` with `nulls_last`, `Ordinal` in sorted order, the other methods per run of equal values; the input's validity kept - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/sort/arg_sort.rs#L53-L110> descending: a stable reverse - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/ops/sort/arg_sort.rs#L270-L285> `sort_by`/`par_sort_by`: stable sorts - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-sql/src/functions.rs#L910-L930> polars-sql's `PERCENT_RANK`, `CUME_DIST`, `NTILE` - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-sql/src/functions.rs#L2098-L2127> `NTILE`: `q = n / k`, the first `n % k` buckets of `q + 1` rows - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-sql/src/functions.rs#L3127-L3130> `window_row_index`: `int_range(0, len)` within the window - 2026-11-04, engine-test, by characterization pipeline round 3 (windows): Pins the bucket spread of polars-sql's `NTILE` against DuckDB on both engines. Both orderings of `test_ntile` are total (ties broken by `id`), so the order of tied rows within `NTILE` stays unpinned and the `win.ntile` `tie_order` row stays at the docs. The ranking functions match DuckDB on ties and NULLs.

Polars's CI runs the unit tests by default, where a lazy [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) without [engine](../reference/io.Stored.md#sverify.io.Stored.engine) runs the streaming engine (also once with `POLARS_IDEAL_MORSEL_SIZE=4`), and again with `POLARS_ENGINE_AFFINITY=in-memory` (.github/workflows/test-python.yml#L55-L78, \#L168-L178); eager `Series` and `DataFrame` calls run in memory. Read at tag py-2.1.0 (commit 7f902bd3), not run. - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/sql/test_rank_functions.py#L219-L235> `test_ntile`: SQL `NTILE(k)` for k = 1, 2, 3, 5, 9 over `ORDER BY id` and `PARTITION BY g ORDER BY x DESC, id` matches DuckDB, on `engines=['in-memory', 'streaming']`, dtypes checked - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/sql/test_rank_functions.py#L163-L198> `test_rank_funcs_nulls_and_ties`: `RANK`, `DENSE_RANK`, `PERCENT_RANK`, `CUME_DIST` with tied and NULL keys under eight orderings, with and without partitions, match DuckDB on both engines - 2026-11-04, source-reading, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/lower_expr.rs#L2784-L2800> streaming: rank has no lowering of its own; the generic fallback runs the in-memory kernel on the collected column - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/series/ops/rank.rs#L170-L273> `test_rank` (crate): ordinal \[2, 3, 6, 4, 5, 7, 1\], dense \[2, 3, 4, 3, 3, 4, 1\] for \[1, 2, 3, 2, 2, 3, 0\] - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/series/ops/rank.rs#L300-L310> `test_rank_reverse`: dense descending keeps NULL ranks NULL - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/test_rank.py#L35-L50> `test_rank_df`: average Float64 \[1.5, 1.5, 3.5, 3.5, 5.0\], max index type \[2, 2, 4, 4, 5\] (eager) - 2026-11-15, probe, by session \#746 (Polars evidence), sverify_dev.probe_polars observations, Polars 2.1.0, streaming engine with POLARS_MAX_THREADS=1 (the observations that depend on it set it; each equals the in-memory result, probes-streaming.json): No `ntile`, `percent_rank` or `cume_dist` expression; SQL `NTILE(2)` over 5 rows with ties gives the first bucket 3 rows, in input order within a tie. - in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json) construct ntile-sql-ties: \[(1, 1, 1), (2, 1, 1), (3, 1, 1), (4, 2, 2), (5, 2, 2)\] - in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json) construct ntile-expression: \[False, False, False\] - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `ntile-expression` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `ntile-expression` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `ntile-sql-ties` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `ntile-sql-ties` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `rank-descending-nan` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `rank-descending-nan` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `rank-methods` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `rank-methods` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-rolling-sum-float: `rolling_sum`, `rolling_mean` and their `_by` forms of doubles: a sliding sum with Kahan compensation, no sum of the window


Engine: polars py-2.2.0; area: windows; status: no-finding; evidence: probe.


Verdict: adds the entering values and subtracts the leaving ones on one running state, each side Kahan-compensated; not a sum of the window's values in any order

`rolling_sum` and `rolling_mean` (no weights) run `SumWindow` (`MeanWindow` wraps one with an `f64` state and divides by the window's length). Moving to the next window, `update` subtracts the values that left and adds the ones that entered; it starts over only when the windows do not overlap. Finite values go through `add_finite_kahan` and `sub_finite_kahan`, each with its own compensation (`err_add`, `err_sub`); NaN and ±∞ are counted apart, and the window is NaN, `+∞` or `-∞` by those counts.

`rolling_sum_by` and `rolling_mean_by` (windows by a key's values) run the same `SumWindow` and `MeanWindow` through `rolling_agg_by`, with windows of varying length.

On the streaming engine, a fixed-length rolling function is a `RollingFixedWindowNode`, which applies the same kernel to overlapping batches of rows and keeps each row's output from the batch where its window is whole, so the running state also starts over at each batch.

The result is no sum of the window's values in any order: over `[5.692038748222123e31, -2550690257394217.0, -5.326737114388029, -4.561150809059341]` with a window of 2, the last window gives -10.061150809059342, where its two values sum to -9.88788792344737; no ordering of two values is off by 0.17. Its error depends on every value the state has seen since it last started over, not on the window's own values.

sverify's translation does not use these functions for doubles (polars-window-agg).

The reference: A window `SUM` of doubles is a sum of the frame's own values in an order `sum_order` allows (`WinFn.AllowedP`); a sliding sum (`window_sum_algo = SLIDING`) may give any value.

Options: `window_sum_algo`.

Constructs: `rolling_sum`, `rolling_mean`, `rolling_sum_by`, `rolling_mean_by`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-08, source-reading, by session vigilant-brattain-703421 (native windows, \#1266): Read at tag py-2.1.0 (commit 7f902bd3).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/rolling/sum.rs#L52-L66> `add_finite_kahan`, `sub_finite_kahan`: one compensation per direction on one sum
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/rolling/sum.rs#L68-L110> `add`/`sub`: non-finite values counted apart; `get_sum` by the counts
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/rolling/sum.rs#L130-L150> `update`: subtract the rows leaving, add the rows entering; reset only when the windows do not overlap
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/rolling/mean.rs#L6-L57> `MeanWindow`: a `SumWindow<T, f64>`, divided by the window's length
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/rolling/no_nulls/sum.rs#L5-L35> `rolling_sum` without weights: `SumWindow`
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-time/src/chunkedarray/rolling_window/dispatch.rs#L228-L290> `rolling_mean_by`, `rolling_sum_by`: `MeanWindow`, `SumWindow` through `rolling_agg_by`
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-time/src/chunkedarray/rolling_window/rolling_kernels/shared.rs#L149-L180> `rolling_apply_agg_window`: one window state, `update(start, end)` per row
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/nodes/rolling_fixed_window.rs#L48-L140> `RollingFixedWindowNode`: the kernel on overlapping batches
- 2026-11-08, probe, by session vigilant-brattain-703421 (native windows, \#1266): `pl.Series([5.692038748222123e31, -2550690257394217.0, -5.326737114388029, -4.561150809059341]).rolling_sum(window_size=2, min_samples=1)` gave `[5.692038748222123e31, 5.692038748222123e31, -2550690257394222.5, -10.061150809059342]`; DuckDB and sverify's translation give -9.88788792344737 for the last window. Found by a random search over 20 000 six-value inputs. `rolling_sum` of `[1e16] + [1.0] * 1000 + [-1e16]` over the whole length gave 1000.0. Polars 2.1.0 (Python), macOS arm64.
  - in [`python/tools/sverify_dev/probe_window_sums.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/probe_window_sums.py) `rolling_sum` of `[1e16, 1, 1, 1, 1]`, window 2: 1e16, 1e16, 2.0, 2.0, 2.0 (the compensation recovers this one)
- 2026-11-30, manual-repro, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: The same output on 2.2.0 as on 2.1.0.
  - the repros of this fact's earlier provenance, rerun on 2.1.0 and on 2.2.0 by one script, in memory and streaming where the fact says so


## polars-rolling-var: `rolling_var` is an algorithm of its own, not the grouped `var` of each window


Engine: polars py-2.2.0; area: windows; status: open; evidence: probe.


Verdict: a sliding state over the window; differs from the grouped `var` of the same values in a quarter of the windows, with a larger error

`pl.col('x').rolling_var(3, min_samples=1, ddof).over(k)` keeps one state as the window slides, adding the new value and removing the old one, where the grouped `var` (polars-var-std-streaming) computes each group's moments from its own values. Of 17 232 windows of up to three rows, 4 057 to 4 204 differ in their bits from the grouped `var` of the same values, on either engine.

Its error against the exact variance reaches 2.1e-6 relative on values near 1e8 that differ by less than 1, where the grouped `var` of the same windows stays within 5.2e-8 (streaming) and 3.6e-9 (in memory): the removed value's rounding stays in the state. No stated `stat_algo` describes it, and no bound is proved for it.

sverify's Polars translation does not use it.

The reference: `VAR_*` and `STDDEV_*` over a frame are the aggregate of the frame's rows (`WinFn.agg`, `Measure.eval`), so they meet `stat_algo` as a grouped aggregate does: within the plan's bound of the exact moments rounded once (D30).

Options: `stat_algo`.

Constructs: `rolling_var`, `rolling_std`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-29, probe, by Claude session for \#2540 (P4), winvar_probe.py, laptop (macOS arm64): 240 groups of 0, 1, 2, 3, 4, 7, 127, 128, 129 or 300 rows, about 8 % NULLs, in four kinds: uniform in \[-100, 100\]; 1e8 plus uniform in \[-1, 1\] (cancellation); ±1e300, 1e-300 and 3.0 times uniform in \[0.5, 2\]; and plain values with NaN, ±inf and ±0.0. ddof 0 and 1, `collect(engine='in-memory')` and `collect(engine='streaming')`. Each result's bits are compared with the grouped `group_by(k).agg(pl.col('x').var(ddof))` on the same engine (of the whole group, or of each frame's values as a group of its own), and its error with the exact variance (Python fractions, rounded once).
  - rolling_var(3, min_samples=1) vs the grouped var of each window's values: in-memory ddof=0 4059, ddof=1 4204; streaming ddof=0 4057, ddof=1 4202 mismatches of 17232. Worst relative error against the exact variance 2.065e-6 on every setting; the grouped var's 3.550e-9 (in memory) and 5.244e-8 (streaming).
  - `pl.DataFrame({'x': [99999999.4614831, 99999999.91666932, 100000000.27633308]}).select(pl.col('x').rolling_var(3, min_samples=1, ddof=1)).tail(1) # streaming` gives `0.1667555008459718, where the grouped var of the three values is 0.1667554964705672 and the exact 0.1667554979290354`
- 2026-11-30, manual-repro, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: The three-value example gives 0.1667554964705672 on both versions (the recorded 0.1667555008459718 did not reproduce on 2.1.0); it equals `group_by().agg(var)`. A seeded sweep of `rolling_var(3).over(k)` against the grouped `var` of each frame (80 groups, 5608 rows) gives bit-identical results on both versions, and the worst relative error is the same for both (9.361e-6).
  - the repros of this fact's earlier provenance, rerun on 2.1.0 and on 2.2.0 by one script, in memory and streaming where the fact says so


## polars-var-over: `var().over(k)` is not the grouped `var` of the partition


Engine: polars py-2.2.0; area: windows; status: open; evidence: probe.


Verdict: in memory half the rows differ from `group_by(k).agg(var)`; streaming, one group of 300 values at ddof 0

`pl.col('x').var(ddof).over(k)` gives each row its partition's variance, but not the bits of `group_by(k).agg(pl.col('x').var(ddof))` on the same engine: in memory 8 728 (ddof 0) and 8 734 (ddof 1) of 17 232 rows differ; streaming, the 300 rows of one group (300 values near 1e8, 29 NULLs) at ddof 0, and none at ddof 1. So the window runs another path than the grouped aggregation whose algorithm `stat_algo` states and whose bound is proved (polars-var-std-streaming, polars-var-bound).

sverify's Polars translation does not use it.

The reference: `VAR_*` and `STDDEV_*` over a frame are the aggregate of the frame's rows (`WinFn.agg`, `Measure.eval`), so they meet `stat_algo` as a grouped aggregate does: within the plan's bound of the exact moments rounded once (D30).

Options: `stat_algo`.

Constructs: `var`, `std`, `over`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-29, probe, by Claude session for \#2540 (P4), winvar_probe.py, laptop (macOS arm64): 240 groups of 0, 1, 2, 3, 4, 7, 127, 128, 129 or 300 rows, about 8 % NULLs, in four kinds: uniform in \[-100, 100\]; 1e8 plus uniform in \[-1, 1\] (cancellation); ±1e300, 1e-300 and 3.0 times uniform in \[0.5, 2\]; and plain values with NaN, ±inf and ±0.0. ddof 0 and 1, `collect(engine='in-memory')` and `collect(engine='streaming')`. Each result's bits are compared with the grouped `group_by(k).agg(pl.col('x').var(ddof))` on the same engine (of the whole group, or of each frame's values as a group of its own), and its error with the exact variance (Python fractions, rounded once).
  - var(ddof).over('k') vs group_by('k').agg(var(ddof)): in-memory ddof=0 8728, ddof=1 8734; streaming ddof=0 300 (group 133: 300 rows, 29 NULLs, values 1e8 ± 1: over 0.3280823578568017, grouped 0.32808235779011236), ddof=1 0 mismatches of 17232.
- 2026-11-30, manual-repro, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: With seeded data shaped as the description (240 groups, 16401 rows), `var().over(k)` and `group_by(k).agg(var)` give the same on both versions: in memory no row differs (the recorded 8728 and 8734 did not reproduce on 2.1.0 either); streaming, none with sorted keys, and with shuffled keys 40 to 62 groups that change from run to run (2.1.0: 5949, 6420 rows; 2.2.0: 6951, 7290).
  - the repros of this fact's earlier provenance, rerun on 2.1.0 and on 2.2.0 by one script, in memory and streaming where the fact says so


## polars-window-agg: Windowed `SUM`/`AVG` of doubles: a running sum or blocks of the frame's own values, never Polars's sliding `rolling_sum`


Engine: polars py-2.2.0; area: windows; status: no-finding; evidence: probe.


Verdict: a running sum from the partition's first row, read at the frame's last row; else blocks of 2ᵏ rows, each a balanced tree, added in frame order

sverify's Polars translation computes window functions with Polars expressions (`Windows`, `sverify_polars/engine.py`). Each row's frame is a run of positions `lo..hi` of its partition. A double `SUM` or `AVG` whose frame starts at the partition's first row (`UNBOUNDED PRECEDING`) reads `cum_sum().over(partition)` of the values (NULLs as 0.0) at `hi`. That is one sequential `+=` from 0.0 in row order, in memory, streaming and per partition (polars-cum-sum-float), so the value at `hi` is the frame's values added in frame order, the sum the former row-by-row translation gave, bit for bit.

Any other frame is cut into blocks of 2ᵏ rows by the bits of its width, largest first. Each block's sum is a balanced tree built with elementwise `+` of `gather`ed columns (`T_k[i] = T_{k-1}[i] + T_{k-1}[i + 2^{k-1}]`, IEEE additions, polars-fp-ieee), and the blocks are added in frame order from 0.0: a tree of the frame's own values.

Polars's own `rolling_sum`, `rolling_mean` and `rolling_*_by` keep one sliding state with Kahan compensation, which is no sum of the window's values (polars-rolling-sum-float). The translation does not use them for doubles.

Order class: `RUNNING_ADD` (frames from the partition's first row) and `TREE` (the others). Both are sums of the frame's values in an order Polars's `sum_order` allows (`SEQUENTIAL`, `ANY`), so the value is a member of the Polars profile's `Allowed` (`WinFn.AllowedP`) with no bound of its own. Against the reference's correctly rounded sum (`EXACT`, D25) the plan's bound of `floatSumCR` for the input's row cap applies, as for every engine (`StdModel.epsilon_sum_cr`).

Variances and `STRING_AGG` over a frame are no fold: each distinct frame `lo..hi` becomes its positions, which read the values, grouped by frame (`Windows.framewise`). A variance is the streaming grouped `var` of the frame's values with the grouped shims, the algorithm `stat_algo` states (Polars's own `rolling_var` and `var().over` are others: polars-rolling-var, polars-var-over); `STRING_AGG` joins the frame's values in its order. Frames whose widths grow with the partition (an unbounded end, or RANGE offsets) are refused: their values are quadratically many, 14 times the output for `STRING_AGG` at 10⁴ rows in one partition.

The reference: `WinFn.valueIn` sums each frame's values (`window_sum_algo = RECOMPUTE`); `WinFn.AllowedP` admits the frame's values in any order the profile's `sum_order` allows. The reference's `SUM` and `AVG` are `floatSumCR` and `floatAvgCR` (D25).

Options: `window_sum_algo`.

Rows of the choice tables: `win.agg` `window_sum_algo` (any).

Constructs: `sum OVER`, `avg OVER`.

Settings: `{"engine": "streaming"}`.

See: issues [\#1032](https://github.com/AlexanderNenninger/substrait-lean/issues/1032).

Provenance:

- 2026-11-07, source-reading, by session local_974f7865 side session (#1032): The former translation (`python_windows`, row by row in Python), replaced by Polars expressions in \#1269. A fact about sverify's translation on Polars py-2.1.0, not about a Polars kernel: Polars' own `rolling_sum` is not used.
  - in [`engines/polars/src/sverify_polars/engine.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/src/sverify_polars/engine.py) `Engine.window` sends aggregates to `window_spec` and `python_windows`; `_aggregate` adds `fsum`/`avg` values in turn
- 2026-11-07, probe, by session local_974f7865 side session (#1032): The former translation (`python_windows`, row by row in Python), replaced by Polars expressions in \#1269. Polars py-2.1.0 through sverify's translation (a verified plan run on engine='polars'). Polars' own `rolling_sum` (window 2), which the translation does not use, also gave 1e16, 1e16, 2.0, 2.0, 2.0. A sliding accumulator (add the entering row, subtract the leaving one) would carry 1e16 and give 0.0 for the frames \[1, 1\]; summing the frame's own values gives 2.0.
  - in [`python/tools/sverify_dev/probe_window_sums.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/probe_window_sums.py) python -m sverify_dev.probe_window_sums -spark
  - `SELECT i, sum(v) OVER (ORDER BY i ROWS BETWEEN 1 PRECEDING AND CURRENT ROW) AS s FROM (VALUES (0, 1e16), (1, 1.0), (2, 1.0), (3, 1.0), (4, 1.0)) AS t(i, v) ORDER BY i` gives `1e16, 1e16, 2.0, 2.0, 2.0`
- 2026-11-08, source-reading, by session vigilant-brattain-703421 (native windows): Read at tag py-2.1.0 (commit 7f902bd3).
  - in [`engines/polars/src/sverify_polars/engine.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/src/sverify_polars/engine.py) `Windows.fold`: `cum_sum().over(partition)` read at `hi` for frames from `UNBOUNDED PRECEDING`, blocks of 2ᵏ rows otherwise
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/series/ops/cum_agg.rs#L30-L76> `det_sum`: `*state += v`, one state in row order; `cum_scan_numeric`
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/rolling/sum.rs#L52-L66> `rolling_sum`'s `SumWindow`: Kahan-compensated add of the entering value and subtract of the leaving one
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-compute/src/rolling/sum.rs#L132-L150> `update`: subtracts the rows leaving, adds the rows entering, resets only when the windows do not overlap
- 2026-11-08, probe, by session vigilant-brattain-703421 (native windows): Polars py-2.1.0 through sverify's translation (a verified plan run on engine='polars'), macOS arm64; DuckDB gave the same four values. Polars's own `pl.Series(v).rolling_sum(window_size=2, min_samples=1)` gave -10.061150809059342 for the last frame.
  - in [`python/tools/sverify_dev/probe_window_sums.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/probe_window_sums.py) python -m sverify_dev.probe_window_sums: sverify 1e16, 1e16, 2.0, 2.0, 2.0
  - in [`engines/polars/tests/test_polars_windows.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/tests/test_polars_windows.py) test_native_windows_match_the_row_by_row_oracle: every window function against the former row-by-row translation, double sums within 2γₙΣ\|x\|
  - `SELECT i, sum(v) OVER (ORDER BY i ROWS BETWEEN 1 PRECEDING AND CURRENT ROW) AS s FROM (VALUES (0, 5.692038748222123e31), (1, -2550690257394217.0), (2, -5.326737114388029), (3, -4.561150809059341)) AS t(i, v) ORDER BY i` gives `5.692038748222123e31, 5.692038748222123e31, -2550690257394222.5, -9.88788792344737`
  - in [`engines/polars/facts/polars-cum-sum-float.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/polars-cum-sum-float.json) the running sum's order, from the source
  - in [`engines/polars/facts/polars-rolling-sum-float.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/polars-rolling-sum-float.json) why `rolling_sum` is not used
- 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions.
  - test `engines/polars/tests` sverify's Polars tests on 2.2.0, sverify's version gate lifted for the run: 568 of 570 pass, the 2 others being test_probe_polars's checks that probes.json and probes-streaming.json are 2.1.0's; all 570 pass on 2.1.0
- 2026-11-30, manual-repro, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: The same output on 2.2.0 as on 2.1.0.
  - the repros of this fact's earlier provenance, rerun on 2.1.0 and on 2.2.0 by one script, in memory and streaming where the fact says so


## polars-window-values: Windows: `over` keeps the input order inside a partition


Engine: polars py-2.2.0; area: windows; status: no-finding; evidence: probe.


Verdict: `first().over`, `shift(1).over`, `cum_sum().over` in input order

An expression `.over(g)` runs per partition in input order: `first().over('g')` is the partition's first row, `shift(1).over('g')` the previous row (NULL at the start), `cum_sum().over('g')` the running sum. A window order is a sort before (or `order_by=` in `over`).

The reference: `lag`, `lead`, `first_value` and windowed aggregates over the window's order and frame; ties in any order (`tie_order`).

Options: `default_window_frame`, `tie_order`.

Rows of the choice tables: `win.value` `tie_order` (any).

Constructs: `over`, `shift`, `first`, `cum_sum`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `window-lag-first` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

window-lag-first has three rows; s-window-order checks `shift(1)`, `first()` and `cum_count()` `.over('g')` on 100 000 rows in 7 partitions, lazily on each engine: input order inside each partition on both.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `window-lag-first` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `s-window-order` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `s-window-order` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `window-lag-first` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `window-lag-first` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


# relations


## polars-clustered: No clustering-only sort; `sort` clusters


Engine: polars py-2.2.0; area: relations; status: no-finding; evidence: probe.


Verdict: a sort on the keys

Polars has no operation that only brings equal keys together; `sort` on the keys does (with `maintain_order=True` the rows of a key keep their order).

The reference: `SORT_DIRECTION_CLUSTERED`: equal keys adjacent, groups in any order; the parser refuses it for now.

Options: `clustered`.

Rows of the choice tables: `clustered` (any).

Constructs: `sort`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `clustered` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

The streaming sort with `maintain_order=True` keeps ties in input order above its partition threshold too (polars-sort-stability-streaming).

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `clustered` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `clustered` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `clustered` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-join-where: `join_where`: the rows of a cross join and a filter, and slower than them on the streaming engine


Engine: polars py-2.2.0; area: relations; status: no-finding; evidence: probe.


Verdict: the pairs a cross join and a filter keep; one or two inequalities run as a streaming range join, an equality with an inequality as a hash join with a fused predicate; keyless, slower and larger than cross join plus filter

`left.join_where(right, *predicates)` keeps the pairs of rows for which every predicate is true: the rows of `left.join(right, how="cross")` filtered by the predicates. A NULL operand never matches (its comparison is NULL, not true). On doubles Polars compares as everywhere else: NaN is above every number and equal to itself (polars-nan-order, polars-nan-equality), and the probes compare canonical keys, so `-0.0` and `0.0` do not arise.

Physical plan under the streaming engine (`show_graph(engine="streaming", plan_stage="physical")`): one inequality, and two inequalities, run as a `range-join` node, which streams; an equality with an inequality runs as an `equi-join` with the inequality as a fused predicate; `join(how="cross")` is a `cross-join` node. None is an in-memory fallback (polars-exec-streaming-fallback).

Measured 2026-11-19, Polars 2.1.0, streaming engine, on homelab (AMD Ryzen 5 3600X, 12 threads, Linux), through sverify's Polars translation, the rows equal in each case: one inequality over 2.5·10⁷ pairs, cross join plus filter 0.38 s and 1,028 MB peak, `join_where` 0.62 s and 1,217 MB; over 10⁸ pairs 1.26 s and 3,689 MB against 3.55 s and 4,420 MB; a band of two inequalities over 10⁸ pairs 0.49 s and 404 MB against 0.58 s and 589 MB; an equality with an inequality 0.03 s either way (the hash join's path). The streaming cross join filters as it goes, so it does not hold the pairs.

sverify's Polars translation keeps a cross join and a filter for a join without an equality key because of these numbers (#1447, rulings 162, 164 and 170).

The reference: `Rel.join` keeps the pairs whose condition is TRUE (`isTrue_and3`); `join_where` keeps the same pairs.

Constructs: `LazyFrame.join_where`, `join`.

Settings: `{"engine": "streaming"}`.

Provenance:

- 2026-11-19, probe, by cleanup session, \#1447 item 6 (Polars 2.1.0; rows on macOS arm64, timings on homelab): Timings by a homelab-run -exclusive benchmark of the translation on two random tables of 5,000 and 10,000 rows, one process per case for the peak RSS.
  - `l = pl.LazyFrame({'a': [1.0, 2.0, None, nan, 5.0, 2.0], 'k': [1, 1, None, 2, 2, 1]}).with_row_index('_l'); r = pl.LazyFrame({'b': [1.5, None, nan, 4.0, 2.0], 'c': [0.0, 1.0, 2.0, 9.0, None], 'kr': [1, 1, 2, 2, None]}).with_row_index('_r'); for each of (a > b), (a > b, a <= c + 3), (k == kr, a >= b): l.join_where(r, *preds).collect(engine='streaming') against l.join(r, how='cross').filter(*preds).collect(), both sorted by _l, _r; and show_graph(engine='streaming', plan_stage='physical')` gives `equal rows in all three (8, 3 and 5 rows); physical nodes range-join, range-join and equi-join; join(how='cross') is a cross-join node`
  - Hypothesis, 1,000 cases on branch claude/polars-join-where (unmerged): the translation through join_where against its cross join and filter on NULL, NaN, both zeros, infinities, duplicates and empty sides, for inner, left, semi and anti joins; equal rows in every case
- 2026-11-30, manual-repro, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: The same output on 2.2.0 as on 2.1.0.
  - the repros of this fact's earlier provenance, rerun on 2.1.0 and on 2.2.0 by one script, in memory and streaming where the fact says so


## polars-null-order: `sort`: NULLs first, ascending and descending


Engine: polars py-2.2.0; area: relations; status: no-finding; evidence: probe.


Verdict: `NULLS_FIRST` by default in both directions

`sort` puts NULLs first by default, ascending and descending; `nulls_last=True` puts them last, per key when given a list. So Polars's default is the same NULL placement in both directions, where SQL's convention flips it with the direction.

The reference: The key's direction states the NULL placement; `SORT_DIRECTION_UNSPECIFIED` is `NULLS_LAST` (D8). Polars is native for every stated direction with `nulls_last`; its default differs from DuckDB's `NULLS_LAST` (duckdb-F2).

Options: `null_order`.

Rows of the choice tables: `null_order` (any).

Constructs: `sort`, `top_k`, `rank`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: upstream ledger [ST-7](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/spec-gaps.md#ST-7).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `sort-doubles` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `sort-null-default` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

The observations' frames hold a few rows, which streaming runs as one-row morsels; the probes' 6000-row columns cover morsels of many rows.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `sort-doubles` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `sort-null-default` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `sort-doubles` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `sort-doubles` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `sort-null-default` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `sort-null-default` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-set-operations: Set operations are concatenation, [unique](../reference/unique.md#sverify.unique) and semi/anti joins


Engine: polars py-2.2.0; area: relations; status: no-finding; evidence: probe.


Verdict: `UNION ALL` is `concat`; `INTERSECT`, `EXCEPT` need `nulls_equal=True` and [unique](../reference/unique.md#sverify.unique)

Polars has no set-operation node: `pl.concat` is `UNION ALL`, and [unique](../reference/unique.md#sverify.unique) after it is `UNION`. `INTERSECT` and `EXCEPT` are a semi and an anti join on every column with `nulls_equal=True`, then [unique](../reference/unique.md#sverify.unique): without `nulls_equal` NULL rows never match (a semi join drops them, an anti join keeps them).

`INTERSECT ALL` and `EXCEPT ALL` have no direct form; the reference's numbering of equal rows (a `cum_count` over every column) would write them.

The reference: `UNION ALL` is bag union and `UNION DISTINCT` its `distinct`; `INTERSECT` and `EXCEPT` are semi and anti joins with NULLs equal, then `DISTINCT`, and the `ALL` forms number equal rows (#344).

Options: `set_operations`, `null_join_keys`.

Constructs: `concat`, [unique](../reference/unique.md#sverify.unique), `join`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: issues [\#344](https://github.com/AlexanderNenninger/substrait-lean/issues/344).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `set-operations` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

`pl.concat` of two frames runs eagerly, in memory; s-set-operations runs the union, intersect and except lazily on each engine, on 6000 and 6000 rows. `UNION ALL` keeps both inputs in order on both engines, and the results hold the same rows. The intersect's two rows came out in another order (in memory NULL first, streaming 1 first), which the fact does not pin.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `set-operations` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `s-set-operations` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `s-set-operations` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `set-operations` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `set-operations` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-sort-stability: `sort` is stable on the probe, guaranteed only with `maintain_order`


Engine: polars py-2.1.0; area: relations; status: no-finding; evidence: probe.


Verdict: ties keep input order (guaranteed with `maintain_order=True`)

Sorting 200 000 rows on a key with 7 values kept the input order within each key, in memory and streaming, with and without `maintain_order`. Polars documents order among ties only for `maintain_order=True`.

`top_k` keeps 2 of 3 tied rows; which ones is not documented.

The streaming sort buffers its input. Up to `POLARS_SORT_PARTITION_THRESHOLD_BYTES` (32 MiB, at most half the out-of-core memory budget) it concatenates the morsels in sequence order and sorts them with the in-memory sort. Above it, it splits the rows into key-range buckets: with `maintain_order` each task reads a contiguous run of frames, which keeps input order within a bucket; without it the frames are dealt to the tasks in turn, and the source does not keep input order among ties. The 200 000-row probe stayed below the threshold. With the threshold lowered to 100 000 bytes, a sort of 200 000 rows on 7 keys still kept input order among ties, with and without `maintain_order`, so the unordered path is unconfirmed.

Superseded for sverify by polars-sort-stability-streaming at the same version: this fact records the in-memory engine, a setting sverify does not run. Sverify runs Polars's streaming engine and refuses `engine_affinity` 'in-memory' (`sverify_polars.SETTINGS`, test_engine_settings.py::test_polars_engine_affinity).

The reference: `tie_order`: any order of the ties, and any rows of a tie for a `fetch`. Every behaviour is allowed.

Options: `tie_order`.

Rows of the choice tables: `tie_order` (any).

Constructs: `sort`, `top_k`.

Settings: `{"POLARS_IDEAL_MORSEL_SIZE": ["100000 (default)", "64"], "POLARS_SORT_PARTITION_THRESHOLD_BYTES": ["33554432 (default)", "1024"], "engine": "in-memory"}`.

See: superseded by [polars-sort-stability-streaming](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/polars-facts.md#polars-sort-stability-streaming).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `sort-stable` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `sort-zero-sign` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
  - probe `top-k-ties` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, source-reading, by characterization pipeline round 2 (relations): Read at tag py-2.1.0 (commit 7f902bd3).
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/nodes/sort/mod.rs#L121-L165> below the partition threshold: linearized morsels, in-memory sort
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/nodes/sort/mod.rs#L200-L215> above it: contiguous frame runs per task with `maintain_order`, round-robin without
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/nodes/sort/mod.rs#L493-L535> `partition_frames`: with `maintain_order` a whole frame is stored after the bucket's builder
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/nodes/sort/tuning.rs#L5-L64> `DEFAULT_PARTITION_THRESHOLD_BYTES` 32 MiB, `POLARS_SORT_PARTITION_THRESHOLD_BYTES`, capped at half the budget
- 2026-11-04, manual-repro, by characterization pipeline round 2 (relations): Polars 2.1.0 (Python), macOS arm64.
  - 200 000 rows, k = i % 7: lf.sort('k', maintain_order=…) kept i increasing within each k, for maintain_order False and True, streaming and in memory, with the default threshold and with POLARS_SORT_PARTITION_THRESHOLD_BYTES=100000 (POLARS_MAX_THREADS=4)
- 2026-11-04, engine-test, by characterization pipeline round 3 (relations): Pins a stable streaming sort with `maintain_order=True`, also when the sort partitions and spills. Without `maintain_order` the streaming tests compare only the key columns (`assert_sort_matches_in_memory`, exact=False), so no test pins the order of ties there.

Polars's CI runs the unit tests by default, where a lazy [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) without [engine](../reference/io.Stored.md#sverify.io.Stored.engine) runs the streaming engine (also once with `POLARS_IDEAL_MORSEL_SIZE=4`), and again with `POLARS_ENGINE_AFFINITY=in-memory` (.github/workflows/test-python.yml#L55-L78, \#L168-L178); eager `Series` and `DataFrame` calls run in memory. Read at tag py-2.1.0 (commit 7f902bd3), not run. - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/streaming/test_streaming_sort.py#L462-L468> `test_sort_stability_with_duplicate_keys`: `sort('k', maintain_order=True)` over 517 rows with keys `i % 5` returns `idx` in (key, input index) order on the streaming engine, equal to the in-memory sort, in the in-memory, partitioned (morsels of 7, 1-byte partition threshold) and spilled sort modes - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/streaming/test_streaming_sort.py#L280-L395> `test_sort_direct_key_dtypes` with the `f32` key (517 rows with NaN, ±inf, -0.0, NULL), ascending and descending, `maintain_order=True`: the streaming sort must equal the in-memory sort exactly, with the in-memory and the partitioned (`POLARS_SORT_PARTITION_THRESHOLD_BYTES=1`, morsels of 7) sort modes - 2026-11-04, probe, by characterization pipeline round 4 (streaming probes): Narrowed to the in-memory engine; the streaming engine is in polars-sort-stability-streaming. Above the partition threshold its sort without `maintain_order` does not keep input order among ties, which this fact left unconfirmed.

`python -m sverify_dev.probe_polars --diff --write` runs each observation (`STREAMING_OBSERVATIONS`, python/tools/sverify_dev/probe_polars.py) with `collect(engine='in-memory')` and `collect(engine='streaming')` and records both results. Polars 2.1.0 (Python), macOS arm64. - probe `s-sort-ties-large` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, probe, by characterization pipeline round 5 (probe_polars -diff, small morsels): Rerun on small inputs (3,000 or 5,000 rows) in a subprocess with POLARS_IDEAL_MORSEL_SIZE=64 and POLARS_SORT_PARTITION_THRESHOLD_BYTES=1024, which Polars reads at start-up: the same behaviour as the large inputs at the defaults (the unstable streaming sort, sums and var varying by run), so the probes stay cheap. The variables only move the thresholds; the large-input results at the defaults stand. - probe `s-sort-ties-large` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json)


## polars-sort-stability-streaming: Streaming `sort` is unstable above the partition threshold without `maintain_order`


Engine: polars py-2.2.0; area: relations; status: no-finding; evidence: probe.


Verdict: ties keep input order with `maintain_order=True`; without it, not above 32 MiB

The streaming sort concatenates its morsels in order and runs the in-memory sort up to `POLARS_SORT_PARTITION_THRESHOLD_BYTES` (32 MiB). Above it, it splits rows into key-range buckets. With `maintain_order=True` each task reads a contiguous run of frames and ties keep input order (Polars's `test_sort_stability_with_duplicate_keys` checks it, also partitioned and spilled). Without it the frames are dealt to the tasks in turn, and ties come out in another order: a sort of 3 000 000 rows on `i % 3` returned the rows of key 1 out of input order (in memory in order).

Below the threshold ties kept input order on every probe, with and without `maintain_order`. Polars documents order among ties only for `maintain_order=True`.

The reference: `tie_order`: any order of the ties, and any rows of a tie for a `fetch`. Every behaviour is allowed.

Options: `tie_order`.

Rows of the choice tables: `tie_order` (any).

Constructs: `sort`, `top_k`.

Settings: `{"POLARS_IDEAL_MORSEL_SIZE": ["100000 (default)", "64"], "POLARS_SORT_PARTITION_THRESHOLD_BYTES": ["33554432 (default)", "1024"], "engine": "streaming", "maintain_order": [true, false]}`.

See: supersedes [polars-sort-stability](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/polars-facts.md#polars-sort-stability).

Provenance:

- 2026-11-04, probe, by characterization pipeline round 4 (streaming probes): s-sort-ties-large: `sort('k')` without `maintain_order` over 3 000 000 rows; the input indices of key 1 are increasing in memory (True) and not when streaming (False).

`python -m sverify_dev.probe_polars --diff --write` runs each observation (`STREAMING_OBSERVATIONS`, python/tools/sverify_dev/probe_polars.py) with `collect(engine='in-memory')` and `collect(engine='streaming')` and records both results. Polars 2.1.0 (Python), macOS arm64. - probe `s-sort-ties-large` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, source-reading, by characterization pipeline round 4 (streaming probes): Carried over from polars-sort-stability's round-2 reading, which the probe now confirms for the unordered path. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/nodes/sort/mod.rs#L121-L165> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/nodes/sort/mod.rs#L493-L535> - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/nodes/sort/tuning.rs#L5-L64> partition threshold - 2026-11-04, probe, by characterization pipeline round 5 (probe_polars -diff, small morsels): Rerun on small inputs (3,000 or 5,000 rows) in a subprocess with POLARS_IDEAL_MORSEL_SIZE=64 and POLARS_SORT_PARTITION_THRESHOLD_BYTES=1024, which Polars reads at start-up: the same behaviour as the large inputs at the defaults (the unstable streaming sort, sums and var varying by run), so the probes stay cheap. The variables only move the thresholds; the large-input results at the defaults stand. - probe `s-sort-ties-large` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `s-sort-ties-large` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)


# errors


## polars-raising-constant: A raising constant raises in any `when/then` branch, on any data, an empty frame included


Engine: polars 2.2.0; area: errors; status: no-finding; evidence: probe.


Verdict: agrees with the reference: a constant subexpression that raises raises the whole query

A strict cast of a string literal that fails, `pl.lit('a').cast(pl.Int32)`, raises the query wherever it sits in a `when/then/otherwise`: as a later `when` condition after a branch every row takes, as a `then` or `otherwise` branch no row takes, in a [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), under `group_by().agg` and under `over()`, on both engines, and on an empty frame.

This is the branch whose inputs are only literals that polars-exec-when-eager records as unmasked: Polars evaluates it once for the query, not per row, so no row's condition reaches it.

The reference: The reference counts a constant subexpression that raises as raising for the whole plan, in any `CASE` branch and on an empty table too (D21, `Rel.constIssues`, ruling 303). Polars gives the same: no precondition could rule the error out, since it depends on no row.

Options: `evaluation_order`.

Constructs: `when`, `then`, `otherwise`, `cast`, `group_by`, `over`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-29, probe, by \#754 docs session, for ruling 303: 36 runs (3 expressions × select, group_by().agg, over() × a frame where every row takes the first branch and an empty frame × in-memory and streaming); every one raised with the error above. Polars 2.1.0, the version python/uv.lock pins.
  - `pl.LazyFrame({'g': [1, 1, 2], 'x': [1, 2, 3]}).select(pl.when(pl.col('x') > 0).then(1).when(pl.lit('a').cast(pl.Int32) == 1).then(2)).collect(engine=E), E in {'in-memory', 'streaming'}` InvalidOperationError: conversion from `str` to `i32` failed in column 'scalar' for 1 out of 1 values: \["a"\]
  - `pl.LazyFrame({'g': [1, 1, 2], 'x': [1, 2, 3]}).select(pl.when(pl.col('x') < 0).then(pl.lit('a').cast(pl.Int32)).otherwise(0)).collect(engine=E)` InvalidOperationError: conversion from `str` to `i32` failed in column 'scalar' for 1 out of 1 values: \["a"\]
  - `pl.LazyFrame({'g': [1, 1, 2], 'x': [1, 2, 3]}).select(pl.when(pl.col('x') > 0).then(1).otherwise(pl.lit('a').cast(pl.Int32))).collect(engine=E)` InvalidOperationError: conversion from `str` to `i32` failed in column 'scalar' for 1 out of 1 values: \["a"\]
  - `the three expressions as .sum() under group_by('g').agg(...) and as .sum().over('g'), on both engines` InvalidOperationError: conversion from `str` to `i32` failed in column 'scalar' for 1 out of 1 values: \["a"\]
  - `every case above on an empty frame (schema g: Int64, x: Int64)` InvalidOperationError: conversion from `str` to `i32` failed in column 'scalar' for 1 out of 1 values: \["a"\]
- 2026-11-30, manual-repro, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: The same output on 2.2.0 as on 2.1.0.
  - the repros of this fact's earlier provenance, rerun on 2.1.0 and on 2.2.0 by one script, in memory and streaming where the fact says so


# execution


## polars-exec-cse-hoist: CSE hoists a cast shared by `when/then` branches onto every row


Engine: polars 2.2.0; area: execution; status: deviation; evidence: probe.


Verdict: deviation: a guarded strict cast raises when two branches share it (PL-6)

A lazy query collects with common-subexpression elimination on. When two expressions share a subexpression, CSE computes it once in a `WITH_COLUMNS` below the projection, on every row. That includes a strict cast inside `when(c).then(...)`: the cast now runs on the rows `c` excludes and raises there, although `when/then` alone masks the branch (polars-exec-when-eager). Two columns `when(x == '1').then(x.cast(Int64) + 1)` and `when(x == '1').then(x.cast(Int64) + 2)` over `x = ['1', 'a']` raise `InvalidOperationError` on both engines; with `comm_subexpr_elim=False` they give `[(2, 3), (None, None)]`, and so does an eager `DataFrame.select`, which skips CSE.

So whether a query raises depends on the optimizer. PL-6 records it upstream.

The docs are silent on common-subexpression elimination: the lazy optimizations guide lists common subplan elimination and leaves it out, and `comm_subexpr_elim` says only that it elides duplicate expressions: a docs gap. The `when` docstring says every branch runs on every row, which documents the CSE outcome; the masking CSE undoes is the undocumented part (PL-13).

No upstream test pins this; it may change between versions.

The reference: The reference evaluates a `CASE` branch only on the rows that reach it, so a plan whose casts are guarded by their conditions is error-free; sverify's Polars route collects lazily with CSE on, so such a plan can raise (ST-12, \#604).

Options: `evaluation_order`.

Constructs: `when/then/otherwise`, `cast(strict=True)`, `comm_subexpr_elim`.

Settings: `{"comm_subexpr_elim": [true, false], "engine": ["in-memory", "streaming"]}`.

See: upstream ledger [PL-6](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/upstream-bugs.md#PL-6), [PL-13](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/upstream-bugs.md#PL-13); issues [\#604](https://github.com/AlexanderNenninger/substrait-lean/issues/604).

Provenance:

- 2026-11-04, probe, by characterization pipeline round 4 (sverify_dev.probe_polars -diff): s-when-cse-lazy: raises with CSE on, in-memory and streaming; \[(2, 3), (None, None)\] with it off. s-when-cse-cast: the eager in-memory run (no CSE) masks; the streaming run (lazy, CSE on) raises. A single when/then with a cast (s-when-masks-cast) masks on both engines.
  - probe `s-when-cse-lazy` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json)
  - probe `s-when-cse-cast` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json)
  - probe `s-when-masks-cast` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-plan/src/plans/optimizer/cse/csee.rs#L74-L94> CSE visits ternary branches outside group-by contexts
- 2026-11-04, source-reading, by characterization pipeline reverse pass
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-plan/src/plans/optimizer/cse/csee.rs#L540-L620> Select/HStack: the common subexpressions go into a with_columns below the projection, computed on every input row
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-plan/src/plans/aexpr/mod.rs#L294-L355> is_fallible_top_level, used by predicate pushdown; csee.rs never consults it, so a strict cast is a CSE candidate like any other
- 2026-11-04, docs, by characterization pipeline reverse pass: Added to the description: CSE is missing from the optimizations guide's table, and the `when` warning documents the CSE outcome.
  - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.when.html> Warnings: all expressions are computed and filtered afterwards, each must be valid on its own; this documents the CSE outcome, not the masking
  - <https://docs.pola.rs/user-guide/lazy/optimizations/> the optimizations table omits common subexpression elimination
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/src/polars/lazyframe/opt_flags.py#L240-L244> comm_subexpr_elim: 'Elide duplicate expressions and caches their outputs', silent on errors
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/lazyframe/test_cse.py#L625-L644> test_cse_11958: CSE hoists a subexpression shared by a when condition and its then branch (lazy, both engines in CI); no upstream test of a fallible shared subexpression
- 2026-11-04, manual-repro, by characterization pipeline reverse pass
  - `lf = pl.LazyFrame({'x': ['1', 'a']}); q = lf.select(pl.when(pl.col('x') == '1').then(pl.col('x').cast(pl.Int64) + 1).alias('a'), pl.when(pl.col('x') == '1').then(pl.col('x').cast(pl.Int64) + 2).alias('b')); q.collect(engine=e) and q.collect(engine=e, optimizations=pl.QueryOptFlags(comm_subexpr_elim=False)) for e in ('in-memory', 'streaming'); POLARS_IDEAL_MORSEL_SIZE=64` gives `with CSE: InvalidOperationError on both engines; without: [(2, 3), (None, None)] on both; a single such column (no shared subexpression): [(2,), (None,)] (Polars 2.1.0, macOS arm64)`
- 2026-11-04, manual-repro, by characterization pipeline reverse pass: From the reverse pass's check of PL-6, which this fact records.
  - `PL-6's repro, collect(engine=e) for e in ('in-memory', 'streaming'), with and without comm_subexpr_elim; POLARS_IDEAL_MORSEL_SIZE=64` gives `with CSE: InvalidOperationError on both; without: [(2, 3), (None, None)] (Polars 2.1.0, macOS arm64)`
- 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions.
  - probe `s-when-cse-cast` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `s-when-cse-lazy` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
  - probe `s-when-masks-cast` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)


## polars-exec-engine: Engine choice: a lazy [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) runs on the streaming engine by default


Engine: polars py-2.2.0; area: execution; status: open; evidence: engine_test.


Verdict: `auto` is streaming for lazy queries, in memory for eager ones; four switches change it

`collect(engine="auto")`, the default, uses the engine set by `Config.set_engine_affinity` or `POLARS_ENGINE_AFFINITY`, and otherwise the streaming engine (docstring at py-2.1.0). The Rust side resolves `Engine::Auto` to the in-memory engine only for eager operations and to streaming for every lazy query (`polars-lazy/src/frame/mod.rs`); eager `DataFrame` methods always run in memory (`_eager_engine`). With `engine="streaming"` there is no whole-query fallback: `collect_with_engine` runs `polars_stream::run_query` and returns its error. The fallback is per node: the lowering hands operations it cannot stream to the in-memory engine inside the streaming plan (polars-exec-streaming-fallback). The only whole-query switch is `POLARS_AUTO_STREAMING=1`, which tries streaming first for a non-streaming engine.

sverify targets the streaming engine (#605 pins `collect(engine="streaming")`), so the settings that matter are those that move a query off it: `POLARS_ENGINE_AFFINITY` and `Config.set_engine_affinity` no longer apply to an explicit engine, while `POLARS_FORCE_STREAMING` only forces streaming. The risk is the per-node fallback: a node run in memory takes the in-memory engine's algorithms (its float sums, its row order) on a materialized frame. The probes behind polars-sum-float, polars-var-std, polars-cov and polars-mean-float called eager `DataFrame` methods, which run in memory, and need rerunning under `engine="streaming"`.

Switches that change the engine: `Config.set_engine_affinity(name)`, which writes `POLARS_ENGINE_AFFINITY`; `Config.set_engine_affinity(Engine object)`, which clears the variable and keeps the engine in a Python-side override; `POLARS_FORCE_STREAMING=1`, which forces streaming whatever the affinity; `POLARS_AUTO_STREAMING=1`, which tries streaming first for a non-streaming engine. `POLARS_MAX_THREADS`, read once at import, sets the thread pool. `pl.Config`'s other settings change display only.

The thread count changes results, not only speed: an ungrouped `corr` with a side of equal values is NaN, 0 or a number by `POLARS_MAX_THREADS` and `POLARS_IDEAL_MORSEL_SIZE` (polars-corr-degenerate-ungrouped), and the default thread count is the host's core count, so the result depends on the machine.

Next round: probe the engine-dependent facts under `engine="streaming"`, and the result of [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) with each switch.

The docs are silent on `POLARS_FORCE_STREAMING` and `POLARS_AUTO_STREAMING`: a docs gap.

No upstream test pins that a lazy [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) with `engine="auto"` and no affinity runs the streaming engine; it may change between versions.

The reference: The reference has no engine choice. A profile's facts hold under the settings they record (`sverify._engine_settings`, \#444); the Polars row accepts the affinity `auto` and `in-memory`.

Options: [settings](../reference/types.Route.md#sverify.types.Route.settings).

Constructs: `LazyFrame.collect`, `Config.set_engine_affinity`.

Settings: `{"POLARS_AUTO_STREAMING": "unset", "POLARS_ENGINE_AFFINITY": "auto", "POLARS_FORCE_STREAMING": "unset", "POLARS_MAX_THREADS": "the host's core count", "engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-04, docs, by characterization pipeline round 1 (execution)
  - <https://docs.pola.rs/api/python/stable/reference/lazyframe/api/polars.LazyFrame.collect.html>
  - <https://docs.pola.rs/api/python/stable/reference/config.html>
- 2026-11-04, source-reading, by characterization pipeline round 1 (execution)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/src/polars/lazyframe/frame.py#L2099-L2110> auto: the affinity, otherwise streaming
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-lazy/src/frame/mod.rs#L636-L656> Engine::Auto: in memory if eager, else streaming; POLARS_FORCE_STREAMING, POLARS_AUTO_STREAMING
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/src/polars/lazyframe/engine_config.py#L64-L101> eager operations in memory; an Engine-object override beats the variable
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/src/polars/config.py#L1590-L1606> set_engine_affinity writes or clears POLARS_ENGINE_AFFINITY
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-config/src/lib.rs#L29-L40> POLARS_MAX_THREADS, POLARS_ENGINE_AFFINITY defaults
  - in [`engines/polars/src/sverify_polars/engine.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/src/sverify_polars/engine.py) collect calls lf.collect with no engine
- 2026-11-04, source-reading, by characterization pipeline round 2 (execution): Corrects round 1's 'a query the streaming engine cannot run falls back to the in-memory engine': the fallback is per node, inside the streaming plan.
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-lazy/src/frame/mod.rs#L634-L700> collect_with_engine: Streaming runs polars_stream::run_query, no whole-query fallback
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/mod.rs#L265-L273> InMemoryMap: per-node fallback to the in-memory engine
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/lazyframe/test_engine.py#L141-L155> affinity streaming makes auto streaming, an explicit engine wins; eager operations always in memory (Python-side selection)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/lazyframe/test_engine.py#L106-L127> test_select_engine: auto is passed to Rust unresolved; no upstream test pins that Rust resolves a lazy auto to streaming, or POLARS_FORCE_STREAMING
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://docs.pola.rs/user-guide/concepts/streaming/> engine='streaming'; POLARS_FORCE_STREAMING and POLARS_AUTO_STREAMING are undocumented
- 2026-12-05, source-reading, by Claude session for \#2900 (Polars 2.2 profile): polars 2.2.0 from PyPI, macOS arm64: Every cited range of py-2.1.0 is the same at py-2.2.0, some moved by one to seven lines (`frame.py` L2104, `polars-lazy/src/frame/mod.rs` L641 and L643, `polars-config/src/lib.rs` L30, `physical_plan/mod.rs` L266); the tests cited are unchanged.
  - <https://github.com/pola-rs/polars/compare/py-2.1.0...py-2.2.0> each cited file read at both tags


## polars-exec-platform: Platform dependence: undocumented


Engine: polars py-2.2.0; area: execution; status: open; evidence: probe.


Verdict: elementary functions use Rust's f64 methods, so the platform's libm; integer powers below 10 by repeated multiplication

The Polars docs say nothing about platform-dependent results.

Source at py-2.1.0: the trigonometric, hyperbolic, `exp`, `log` and `pow` kernels call `num_traits::Float` methods (`v.sin()`, `v.exp()`, `v.log(base)`, `Pow::pow`), which for `f64` are Rust's standard methods and lower to the platform's libm. The `libm` crate is a dependency of polars-ops but only for `scalbn` in `round`, which is exact. So the last bits of the elementary functions may differ between macOS arm64 (probes) and Linux x86_64 (CI).

`pow` with a scalar exponent takes shortcuts: 1 returns the base, 0.5 calls `sqrt` (so `(-inf) ** 0.5` is NaN and `(-0.0) ** 0.5` is -0.0, where IEEE `pow` gives inf and +0), and an integral exponent from 2 to 9 multiplies the base by itself, which rounds after each product (PL-17). A column exponent calls `pow` for every row. These are platform-independent but can differ from `pow` in the last bits.

Next round: rerun engines/polars/probes/probes.json on homelab and diff.

Platform: on Linux x86_64 a NaN that an operation creates is negative, on macOS arm64 positive. DuckDB 2.0.0 gives `signbit(sin('inf'::DOUBLE))` and `signbit('inf'::DOUBLE - 'inf'::DOUBLE)` true and prints `-nan` on Linux, false and `nan` on macOS; Polars 2.1.0's `sin(inf)` has the bits fff8000000000000 on Linux and 7ff8000000000000 on macOS, on both engines. The sign comes from the CPU's default NaN (x86's is negative) and libm. The reference has one NaN, so only `nan_kind` and anything that shows a NaN's sign (signbit, text) depend on the platform.

No upstream test pins this; it may change between versions.

The reference: The reference treats the elementary functions as black boxes with stated laws, so a last-bit difference is allowed.

Options: `platform`.

Constructs: `sin`, `pow`, `exp`, `log`, `sqrt`.

Settings: `{"engine": ["in-memory", "streaming"], "platform": ["macOS arm64", "Linux x86_64"]}`.

See: upstream ledger [PL-17](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/upstream-bugs.md#PL-17).

Provenance:

- 2026-11-04, docs, by characterization pipeline round 1 (execution): Silent on platform. The libm claim is general knowledge of Rust's standard library and goes to source next round.
  - <https://docs.pola.rs/api/python/stable/reference/expressions/computation.html> the computation expressions; no platform note
- 2026-11-04, source-reading, by characterization pipeline round 2 (execution)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/dispatch/trigonometry.rs#L90-L145> trigonometric kernels: Float methods
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/series/ops/log.rs#L60-L75> log(base): Float::log
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/series/ops/log.rs#L110-L120> exp: Float::exp
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/dispatch/pow.rs#L37-L70> pow: shortcuts for scalar exponents 1, 0.5 and 2..9
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/series/ops/round.rs#L110> libm::scalbn, the only libm crate use
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/Cargo.toml#L31> libm dependency
- 2026-11-04, probe, by characterization pipeline round 4 (streaming probes): Confirms the shortcut on both engines: `(-inf) ** 0.5` is NaN when 0.5 is a literal and +inf, IEEE `pow`'s result, when it is a column. It is the probe's only differing row of 144.

The reference gives IEEE +inf with no domain error: `nanCase` for `fpow` (analysis/Sverify/Analysis/Safety.lean) raises only for a finite negative base to a finite non-integer exponent, and the `-inf` base is excluded; an infinity from the data passes through (docs/reference-semantics.md, the rows on creating NaN and `±∞`). So a literal 0.5 exponent on Polars gives NaN where the reference gives +inf: the writer should not emit `** 0.5` for a base that may be `-inf`, or should guard it.

`python -m sverify_dev.probe_polars --diff --write` runs each observation (`STREAMING_OBSERVATIONS`, python/tools/sverify_dev/probe_polars.py) with `collect(engine='in-memory')` and `collect(engine='streaming')` and records both results. Polars 2.1.0 (Python), macOS arm64. - probe `Float64 ** Float64` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) row \[-inf, 0.5\]: NaN with a literal exponent (the 0.5 → sqrt shortcut), inf with a column exponent (`pow`), on the in-memory and the streaming engine alike - 2026-11-04, probe, by characterization pipeline platform run (homelab, Linux x86_64, glibc 2.39-0ubuntu8.9; scratchpad ulp_probe.py -n 3000 -seed 1, the same inputs as the macOS run): scratchpad platform_repros.py, run on both machines. Also: integer AVG of (2^53+1, 0, 0) is 3002399751580330.5 and BIGINT var_samp/var_pop of 2^53+1..3 are 6.0/4.0 on both platforms (no long double difference seen); tan(1.0391439199447632) is 1.7002787929535204 on macOS and the correctly rounded 1.7002787929535208 on Linux. - `SELECT signbit(sin('inf'::DOUBLE)), sin('inf'::DOUBLE)::VARCHAR, signbit(('inf'::DOUBLE) - ('inf'::DOUBLE))` gives `Linux x86_64: true, -nan, true; macOS arm64: false, nan, false` - Polars: pl.DataFrame({'x': \[inf, -inf, 1.039…\] \* 2000}).lazy().select(pl.col('x').sin()).collect(engine=e) for in-memory and streaming: bits fff8000000000000 on Linux, 7ff8000000000000 on macOS - 2026-11-04, docs, by characterization pipeline reverse pass - <https://doc.rust-lang.org/nightly/std/primitive.f64.html#method.sin> Rust std: the precision of sin (and the other libm-backed methods) 'varies by platform, Rust version' and between invocations; it corresponds to the libc function. - <https://github.com/pola-rs/polars/blob/py-2.1.0/rust-toolchain.toml#L1-L2> Polars py-2.1.0 builds with nightly-2026-09-01. - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/.github/workflows/test-python.yml#L168-L179> The suite runs per OS with float comparisons at rel_tol 1e-5; no upstream test pins platform-specific bits of sin, exp, log or pow. - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `Float64 ** Float64` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `Float64 ** Float64` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-exec-predicate-pushdown: Strict casts raise on the rows left after predicate pushdown


Engine: polars py-2.1.0; area: execution; status: open; evidence: probe.


Verdict: which rows a raising expression sees depends on the optimizer; sverify turns predicate pushdown off

The `cast` docstring says `strict` raises if the cast is invalid on the rows after predicates are pushed down. So the rows a strict cast sees are those the optimized plan reaches, which the optimizer decides: predicate pushdown applies filters as early as possible, at the scan (lazy optimizations guide). Neither page says whether a pushed filter can move above or below a raising expression, or whether the conditions of one `filter` are evaluated in order.

sverify collects every translated plan with `predicate_pushdown=False` (`sverify_polars.engine.collect`), because pushdown would move its guards and filters below the filters before them, onto rows the plan never evaluates there. The other optimizations (simplify expressions, common subexpressions, slice pushdown) stay on.

Round 2 (source): with pushdown on, Polars classifies each conjunct (`ExprPushdownGroup`): strict casts of a non-literal, `list.get`/`arr.get` with `null_on_oob=False`, `list.gather`, `replace_strict`, decimal and truncating arithmetic and strict `strptime` are fallible; non-elementwise expressions are barriers. A `filter(a & b)` is split into one filter per infallible conjunct below one filter of the fallible ones, so the fallible ones see fewer rows. A fallible predicate is not pushed past a filter, a join or any node that removes rows (`ir_removes_rows`); it may pass a projection that keeps every row. A fallible projection (`with_columns(x.cast(t))`) does not stop other predicates from moving below it, so the cast then raises on fewer rows; `POLARS_PUSHDOWN_OPT_MAINTAIN_ERRORS=1` keeps them above. The optimizer is shared by both engines; the streaming engine applies the optimized plan's filters per morsel. Gap: the list is closed, so raising functions outside it count as pushable, for example `str.to_integer(strict=True)` (a `FunctionOptions::elementwise()` string function). Such a predicate can move below a filter onto rows the plan removes there. sverify's `predicate_pushdown=False` avoids all of this; a probe of `filter(s != 'x').filter(s.str.to_integer() == 1)` with pushdown on goes to the next round.

Polars's fallible list (`is_fallible_top_level`) holds strict casts and strict `strptime` among string parsers, so `str.to_integer(strict=True)` is pushed: `filter(s != 'x').filter(s.str.to_integer() == 1)` becomes one filter whose `&` parses every row and raises on the row the first filter removes, on both engines. With pushdown off it returns the row. PL-7 records it upstream.

The docs are silent on a raising expression other than a cast moving onto rows an earlier `filter` removed: a docs gap.

No upstream test pins a fallible function outside the fallible list; it may change between versions.

The reference: The reference evaluates an expression only on the rows its operator sees: a `CASE` branch on the rows that reach it, a filter's condition on the rows below it, a join condition on the pairs it forms. Its issue analysis (`Rel.HasIssue`, `analysis/Sverify/Analysis/Safety.lean`; docs/how-it-works.md) trusts the engine's evaluation order: `CASE` is lazy, `AND`/`OR` are not, and filter and join conditions may run before the filters below them. A plan [verify](../reference/verify.md#sverify.verify) reports error-free must run without error, so an engine that evaluates a raising expression on rows outside that model breaks the guarantee.

Options: `evaluation_order`.

Constructs: `filter`, `cast`, `with_columns`.

Settings: `{"engine": ["in-memory", "streaming"], "predicate_pushdown": false}`.

See: upstream ledger [PL-7](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/upstream-bugs.md#PL-7), [ST-12](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/spec-gaps.md#ST-12); superseded by [polars-exec-predicate-pushdown-2](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/polars-facts.md#polars-exec-predicate-pushdown-2).

Provenance:

- 2026-11-04, docs, by characterization pipeline round 1 (execution)
  - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.cast.html>
  - <https://docs.pola.rs/user-guide/lazy/optimizations/>
- 2026-11-04, source-reading, by characterization pipeline round 1 (execution)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/src/polars/expr/expr.py#L2254> strict: on rows after predicates are pushed down
  - in [`engines/polars/src/sverify_polars/engine.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/src/sverify_polars/engine.py) collect: predicate_pushdown=False
- 2026-11-04, source-reading, by characterization pipeline round 2 (execution)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-plan/src/plans/aexpr/properties/general.rs#L264-L345> ExprPushdownGroup: Pushable, Fallible, Barrier; blocks_pushdown
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-plan/src/plans/aexpr/mod.rs#L294-L355> is_fallible_top_level: the closed list of fallible expressions
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-plan/src/plans/conversion/dsl_to_ir/mod.rs#L349-L382> filter: pushable conjuncts first, fallible ones in a filter above
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-plan/src/plans/conversion/convert_utils.rs#L27-L82> SplitPredicates
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-plan/src/plans/optimizer/predicate_pushdown/utils.rs#L357-L635> pushdown_eligibility: fallible predicates kept local above nodes that remove rows
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-plan/src/plans/optimizer/predicate_pushdown/utils.rs#L638-L668> ir_removes_rows: joins and filters remove rows
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-plan/src/plans/optimizer/mod.rs#L93-L95> POLARS_PUSHDOWN_OPT_MAINTAIN_ERRORS
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-plan/src/plans/aexpr/function_expr/strings.rs#L263> str.to_integer is plain elementwise, not in the fallible list
  - in [`engines/polars/src/sverify_polars/engine.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/src/sverify_polars/engine.py) collect: predicate_pushdown=False, other optimizations (CSE) on
- 2026-11-04, engine-test, by characterization pipeline round 3 (execution): The tests confirm the round-2 reading: conjuncts are split, fallible ones stay above row-removing nodes, and a fallible projection does not stop other filters from moving below it. All of them use a lazy [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) without [engine](../reference/io.Stored.md#sverify.io.Stored.engine), so CI runs them on the streaming engine and again in memory.

Lead: the contradiction test shows a strict cast that would raise is dropped by `FilterConstraintRule`, which runs under `simplify_expr`, not under `predicate_pushdown`. sverify turns only `predicate_pushdown` off and keeps `simplify_expression` on, so a translated plan whose filter is a contradiction over a raising expression returns no rows where the reference raises. `POLARS_PUSHDOWN_OPT_MAINTAIN_ERRORS=1` (or `simplify_expression=False`) keeps the error. `SimplifyBooleanRule` takes the same flag. To probe next round.

Polars's CI runs the unit tests by default, where a lazy [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) without [engine](../reference/io.Stored.md#sverify.io.Stored.engine) runs the streaming engine (also once with `POLARS_IDEAL_MORSEL_SIZE=4`), and again with `POLARS_ENGINE_AFFINITY=in-memory` (.github/workflows/test-python.yml#L55-L78, \#L168-L178); eager `Series` and `DataFrame` calls run in memory. Read at tag py-2.1.0 (commit 7f902bd3), not run. - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/lazyframe/test_predicates.py#L1091-L1217> `test_predicate_pushdown_split_pushable`: `filter(a == 1, a.cast(Int8) == 1)` on 1, 999 places the strict cast's filter above the pushed `a == 1`, so it returns the row 1; with `POLARS_PUSHDOWN_OPT_MAINTAIN_ERRORS=1` it raises `conversion from i64 to i8 failed`. Not pushed past a join - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/lazyframe/test_predicates.py#L1007-L1076> `test_predicate_pushdown_fallible_exprs_22284`: a fallible filter stays above the filter before it; a filter after `with_columns(str.to_datetime(strict=True))` moves below the projection, so the cast skips the bad row; with MAINTAIN_ERRORS it raises - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/lazyframe/test_predicates.py#L1722-L1737> `test_filter_contradiction_fallible_error_handling`: `filter((cast_a > 0) & (cast_a <= 0))` with `cast_a = a.cast(Int8, strict=True)` on a = 1000 returns an empty frame (the contradiction is dropped and the cast never runs); with MAINTAIN_ERRORS it raises `InvalidOperationError` - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-plan/src/plans/optimizer/mod.rs#L298-L311> `FilterConstraintRule` and `SimplifyBooleanRule` run under `simplify_expr`, with `maintain_errors` from `POLARS_PUSHDOWN_OPT_MAINTAIN_ERRORS`, not under `predicate_pushdown` - 2026-11-04, manual-repro, by characterization pipeline round 4 (execution): Confirms the round-3 lead on both engines: `FilterConstraintRule` turns a contradiction such as `(c > 0) & (c <= 0)` into `false` and drops the filter, so a strict cast inside it that would raise never runs. It runs under `simplify_expression`, so sverify's `predicate_pushdown=False` does not stop it; `simplify_expression=False` or `POLARS_PUSHDOWN_OPT_MAINTAIN_ERRORS=1` keeps the error. A literal `false` conjunct does not drop the cast (the second control raises).

Informational: here the engine raises less than the reference, returning no rows where the reference raises. A verified plan already shows its expressions cannot raise on the rows they see, so dropping a raising branch cannot change its result; only a plan the checker leaves unverified could notice the difference.

Polars 2.1.0 (Python), macOS arm64. - `c = pl.col('a').cast(pl.Int8, strict=True); pl.LazyFrame({'a': [1000]}).filter((c > 0) & (c <= 0)).collect(engine=e, optimizations=o) for e in ('in-memory', 'streaming')` gives `default flags: [] on both engines; predicate_pushdown=False: [] on both; predicate_pushdown=False, simplify_expression=False: InvalidOperationError (conversion from i64 to i8 failed) on both; with POLARS_PUSHDOWN_OPT_MAINTAIN_ERRORS=1 and predicate_pushdown=False: InvalidOperationError` - `controls with predicate_pushdown=False, streaming: filter(c > 0); filter(pl.lit(False) & (c > 0))` gives `both raise InvalidOperationError` - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-plan/src/plans/optimizer/mod.rs#L298-L311> `FilterConstraintRule` runs under `simplify_expr` - 2026-11-04, manual-repro, by characterization pipeline reverse pass: Added to the description: `str.to_integer(strict=True)` is missing from the fallible list (PL-7). - `pl.LazyFrame({'s': ['1', 'x']}).filter(pl.col('s') != 'x').filter(pl.col('s').str.to_integer() == 1).collect(engine=e, optimizations=pl.QueryOptFlags(predicate_pushdown=pd)) for e in ('in-memory', 'streaming'), pd in (True, False); POLARS_IDEAL_MORSEL_SIZE=64` gives `pushdown on: ComputeError 'strict integer parsing failed for 1 value(s): ["x"]' on both engines; off: [('1',)] on both; explain(): FILTER (col("s") != "x") & (col("s").str.to_integer([dyn int: 10]) == 1) (Polars 2.1.0, macOS arm64)` - 2026-11-04, source-reading, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-plan/src/plans/optimizer/predicate_pushdown/mod.rs#L266-L300> a Filter's predicate joins the accumulated predicates and is pushed into the filter below unless pushdown_eligibility keeps it local; str.to_integer is not fallible, so it is pushed and merged with & - 2026-11-04, docs, by characterization pipeline reverse pass - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.str.to_integer.html> strict raises ParseError as ComputeError; no caveat that predicate pushdown can evaluate it on rows an earlier filter removed


## polars-exec-predicate-pushdown-2: Strict casts raise on the rows left after predicate pushdown


Engine: polars py-2.2.0; area: execution; status: open; evidence: probe.


Verdict: which rows a raising expression sees depends on the optimizer; sverify turns predicate pushdown off

The `cast` docstring says `strict` raises if the cast is invalid on the rows after predicates are pushed down. So the rows a strict cast sees are those the optimized plan reaches, which the optimizer decides: predicate pushdown applies filters as early as possible, at the scan (lazy optimizations guide). Neither page says whether a pushed filter can move above or below a raising expression, or whether the conditions of one `filter` are evaluated in order.

sverify collects every translated plan with `predicate_pushdown=False` (`sverify_polars.engine.collect`), because pushdown would move its guards and filters below the filters before them, onto rows the plan never evaluates there. The other optimizations (simplify expressions, common subexpressions, slice pushdown) stay on.

Round 2 (source): with pushdown on, Polars classifies each conjunct (`ExprPushdownGroup`): strict casts of a non-literal, `list.get`/`arr.get` with `null_on_oob=False`, `list.gather`, `replace_strict`, decimal and truncating arithmetic and strict `strptime` are fallible; non-elementwise expressions are barriers. A `filter(a & b)` is split into one filter per infallible conjunct below one filter of the fallible ones, so the fallible ones see fewer rows. A fallible predicate is not pushed past a filter, a join or any node that removes rows (`ir_removes_rows`); it may pass a projection that keeps every row. A fallible projection (`with_columns(x.cast(t))`) does not stop other predicates from moving below it, so the cast then raises on fewer rows; `POLARS_PUSHDOWN_OPT_MAINTAIN_ERRORS=1` keeps them above. The optimizer is shared by both engines; the streaming engine applies the optimized plan's filters per morsel. Gap, as read at py-2.1.0: the list is closed, so raising functions outside it count as pushable and can move below a filter onto rows the plan removes there. sverify's `predicate_pushdown=False` avoids all of this. The source was not read again at py-2.2.0.

On 2.2.0 `str.to_integer(strict=True)` is treated as fallible too: `filter(s != 'x').filter(s.str.to_integer() == 1)` keeps the two filters apart (`explain()`: `FILTER (col("s").str.to_integer(…) == 1) FROM FILTER col("s") != "x"`) and returns `[('1',)]` on both engines with pushdown on, as with pushdown off. On 2.1.0 it became one filter that parsed every row and raised (polars-exec-predicate-pushdown, PL-7). A strict cast in the second filter, and in a `filter(a & b)`, stays above the infallible filter on both versions.

The docs are silent on a raising expression other than a cast moving onto rows an earlier `filter` removed: a docs gap.

No upstream test pins a fallible function outside the fallible list; it may change between versions.

The reference: The reference evaluates an expression only on the rows its operator sees: a `CASE` branch on the rows that reach it, a filter's condition on the rows below it, a join condition on the pairs it forms. Its issue analysis (`Rel.HasIssue`, `analysis/Sverify/Analysis/Safety.lean`; docs/how-it-works.md) trusts the engine's evaluation order: `CASE` is lazy, `AND`/`OR` are not, and filter and join conditions may run before the filters below them. A plan [verify](../reference/verify.md#sverify.verify) reports error-free must run without error, so an engine that evaluates a raising expression on rows outside that model breaks the guarantee.

Options: `evaluation_order`.

Constructs: `filter`, `cast`, `with_columns`.

Settings: `{"engine": ["in-memory", "streaming"], "predicate_pushdown": false}`.

See: supersedes [polars-exec-predicate-pushdown](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/polars-facts.md#polars-exec-predicate-pushdown).

Provenance:

- 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64
  - `c = pl.col('a').cast(pl.Int8, strict=True); pl.LazyFrame({'a': [1000]}).filter((c > 0) & (c <= 0)).collect(engine=e, optimizations=o) for e in ('in-memory', 'streaming'), o default, predicate_pushdown=False, and predicate_pushdown=False with simplify_expression=False; controls filter(c > 0) and filter(pl.lit(False) & (c > 0)) with pushdown off` gives `2.2.0 as 2.1.0: [] and [] with default flags and with pushdown off; InvalidOperationError with simplify_expression off too, and for both controls, on both engines`
  - `pl.LazyFrame({'s': ['1', 'x']}).filter(pl.col('s') != 'x').filter(pl.col('s').str.to_integer() == 1).collect(engine=e, optimizations=pl.QueryOptFlags(predicate_pushdown=pd)) for e in ('in-memory', 'streaming'), pd in (True, False)` gives `2.2.0: [('1',)] on both engines with pushdown on and off; explain(): FILTER (col("s").str.to_integer([dyn int: 10]) == 1) FROM FILTER col("s") != "x". 2.1.0: ComputeError with pushdown on`
  - `the same with pl.col('s').cast(pl.Int64) in the second filter, and in one filter((s != 'x') & (s.cast(pl.Int64) == 1))` gives `[('1',)] on both engines and versions; the cast's filter stays above the other`
  - `docs/upstream/bugs/PL-7.json's repro` gives `2.2.0: no error; the query returns [('1',)]`


## polars-exec-row-order: Row order: groups, joins and [unique](../reference/unique.md#sverify.unique) keep no order unless asked


Engine: polars py-2.2.0; area: execution; status: open; evidence: probe.


Verdict: order only with `maintain_order`; a join's default order may change between runs

`group_by` keeps the order of the groups consistent with the input only with `maintain_order=True` (which the streaming engine runs: its group_by adds a row index, takes its first value per group and sorts the groups by it); rows within a group always keep their order. A join's `maintain_order` defaults to `"none"`: the ordering might differ across Polars versions or between runs, and the docs say not to rely on an observed order.

Float sums depend on the summation tree: pairwise, Kahan when grouped, plain across chunks (polars-sum-float), so chunking and the thread count can change their last bits. The docs do not say so; `sum` only documents that small integers are cast to Int64.

Round 2 (source), streaming engine: a grouped `sum` is a `NumSumReducer` whose `combine` adds the partial sums; within a morsel a float column is summed pairwise (`ChunkAgg::sum`), per group row by row. The reducer is marked `ORDER_INDEPENDENT`, which the trait documents as "changing the result by at most floating-point rounding" when the values of a group are split into several states. The group-by sink builds pre-aggregates per pipeline and combines them partition by partition in the order they were produced, so the morsel distribution over threads decides the order of the float additions. Probes at POLARS_MAX_THREADS 1 and N go to the next round.

No upstream test pins the float sums' variation with the thread count; it may change between versions.

The reference: The reference compares results as bags, so row order outside a sort is free; `sum_order` is open and allowed within the plan's bound (polars-sum-float).

Options: `parallel_nondeterminism`.

Constructs: `group_by`, `join`, [unique](../reference/unique.md#sverify.unique), `sum`.

Settings: `{"POLARS_IDEAL_MORSEL_SIZE": ["100000 (default)", "64"], "POLARS_MAX_THREADS": "the host's core count", "POLARS_SORT_PARTITION_THRESHOLD_BYTES": ["33554432 (default)", "1024"], "engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-04, docs, by characterization pipeline round 1 (execution)
  - <https://docs.pola.rs/api/python/stable/reference/dataframe/api/polars.DataFrame.group_by.html>
  - <https://docs.pola.rs/api/python/stable/reference/dataframe/api/polars.DataFrame.join.html>
  - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.sum.html>
- 2026-11-04, source-reading, by characterization pipeline round 2 (execution)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/mod.rs#L250-L256> ORDER_INDEPENDENT: at most floating-point rounding
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/sum.rs#L70-L112> NumSumReducer: combine adds, floats summed pairwise per morsel
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/nodes/group_by/table.rs#L97-L114> pre-aggregates combined into the partition's table
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/nodes/group_by/mod.rs#L281-L313> partitions built from the pre-aggregates in order
- 2026-11-04, probe, by characterization pipeline round 4 (streaming probes): s-group-order: the first group keys of `group_by('g').len()` over 100 000 rows were \[274, 396, 39, …\] in memory and \[0, 919, 838, …\] streaming, and neither is the input order; both engines give an arbitrary order. s-group-fsum-runs: five runs of a grouped sum over 300 000 rows gave several results on both engines. s-fsum-runs and s-var-runs: the ungrouped streaming sum and variance vary between runs (polars-sum-float-streaming, polars-var-std-streaming); in memory they did not.

`python -m sverify_dev.probe_polars --diff --write` runs each observation (`STREAMING_OBSERVATIONS`, python/tools/sverify_dev/probe_polars.py) with `collect(engine='in-memory')` and `collect(engine='streaming')` and records both results. Polars 2.1.0 (Python), macOS arm64. - probe `s-group-order` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `s-group-fsum-runs` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `s-fsum-runs` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `s-var-runs` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, probe, by characterization pipeline round 5 (probe_polars -diff, small morsels): Rerun on small inputs (3,000 or 5,000 rows) in a subprocess with POLARS_IDEAL_MORSEL_SIZE=64 and POLARS_SORT_PARTITION_THRESHOLD_BYTES=1024, which Polars reads at start-up: the same behaviour as the large inputs at the defaults (the unstable streaming sort, sums and var varying by run), so the probes stay cheap. The variables only move the thresholds; the large-input results at the defaults stand. - probe `s-fsum-runs` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `s-group-fsum-runs` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `s-var-runs` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, source-reading, by characterization pipeline reverse pass: Corrected the description: it said `maintain_order=True` blocks the streaming engine. At py-2.1.0 the streaming group_by handles it (lower_group_by.rs#L930-L941, \#L1190-L1205); the docs' "blocks the possibility to run partitioned" is about the distributed engine. - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/lower_group_by.rs#L930-L941> streaming group_by with maintain_order: row index added, first(row index) aggregated - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/lower_group_by.rs#L1190-L1205> then the groups are sorted by it: maintain_order runs on the streaming engine - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/lower_group_by.rs#L1279-L1289> only the sorted-keys fast path declines unsorted keys with maintain_order - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/aggregation/test_aggregations.py#L1036-L1057> `test_agg_empty_sum_after_filter_14734`: in-memory group order varies between runs without maintain_order - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/streaming/test_streaming_sort.py#L638-L646> streaming group_by(maintain_order=True) equals in memory exactly - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/streaming/test_streaming.py#L199-L214> `test_streaming_9776`: maintain_order=True keeps first-occurrence group order - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `s-fsum-runs` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `s-group-fsum-runs` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `s-group-order` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `s-var-runs` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)


## polars-exec-shared-subplan: A LazyFrame read twice in one query is evaluated per reference


Engine: polars 2.2.0; area: execution; status: open; evidence: probe.


Verdict: a subplan joined with itself is computed twice, in memory and streaming

A LazyFrame with a column pl.int_range(0, 1000).shuffle() joined with itself on its key gives rows whose two reads differ (999, 1000 and 999 of 1000 rows in memory; 998, 1000, 999 streaming; 1000 with comm_subplan_elim off). Common subplan elimination does not make the two reads one evaluation here.

So a check root and a sink root over one LazyFrame may read two evaluations of a double SUM in it, in two orders (polars-sum-float, polars-sum-float-streaming): within the plan's bound of each other's reference, so a check needs a margin of 2ε, as \#929's does.

The reference: The reference evaluates a shared subplan once (Rel.eval).

Options: `parallel_nondeterminism`.

Constructs: `join`, `LazyFrame`.

See: issues [\#929](https://github.com/AlexanderNenninger/substrait-lean/issues/929).

Provenance:

- 2026-11-08, probe, by \#929 margin check design (session tolerance-step-a)
  - `(Polars) lf = pl.LazyFrame({'i': list(range(1000))}).with_columns(r=pl.int_range(0, 1000).shuffle()); lf.join(lf, on='i').filter(pl.col('r') != pl.col('r_right')).select(pl.len()).collect(engine=...)` gives `in-memory 999, 1000, 999; streaming 998, 1000, 999; comm_subplan_elim=False: 1000, 1000`
- 2026-11-30, manual-repro, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: A self-join of a shuffled `int_range`, three runs per engine and version: the matched counts are random (999 or 1000) on both versions, so the subplan is still computed twice; with `comm_subplan_elim=False` likewise.
  - the repros of this fact's earlier provenance, rerun on 2.1.0 and on 2.2.0 by one script, in memory and streaming where the fact says so


## polars-exec-size-limits: Size limits: decimal precision 38; strings 4 GiB - 1 (panic past it); rows 2^32 - 1 by default


Engine: polars py-2.2.0; area: execution; status: open; evidence: engine_test.


Verdict: Decimal: at most 38 digits; a string or binary over u32::MAX bytes panics; the default runtime caps a frame at 2^32 - 1 rows

`Decimal` is a 128-bit type with at most 38 digits of precision (also the default when the precision is not given) and a non-negative scale. The page does not say what an overflow does; Polars's tests pin that it raises `ComputeError: overflow in decimal …`.

Source at py-2.1.0: strings and binaries are binary views whose `length` is a `u32`. The builder asserts `bytes.len() <= u32::MAX` (`push_value_into_buffer`), so a longer value panics (a `PanicException` in Python) where it would be an error elsewhere. Lists are `ListArray<i64>`, with 64-bit offsets checked on push (`Offsets::try_push` returns an `overflow` error). Row indices are `IdxSize`, a `u32` in the default `polars-runtime-32` that `pip install polars` brings; `polars[rt64]` switches to `u64` (`bigidx`). Past 2^32 - 1 rows the default runtime reports "Polars' maximum length reached. Consider installing 'polars\[rt64\]'.", as an error at most sites and a panic at some (`expect(LENGTH_LIMIT_MSG)`).

Leads: py-polars/tests/unit/datatypes/test_decimal.py for decimal overflow (polars-decimal-arith covers arithmetic).

The docs are silent on the `u32` string length and the `u32` row limit of the default runtime: a docs gap.

No upstream test pins a string over `u32::MAX` bytes or a list offset overflow; it may change between versions.

The reference: The reference caps decimals at 38 digits and raises past them; it has no limit on string, blob or list lengths.

Options: `size_limits`.

Constructs: `Decimal`, `String`, `Binary`, `List`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-04, docs, by characterization pipeline round 1 (execution)
  - <https://docs.pola.rs/api/python/stable/reference/api/polars.datatypes.Decimal.html>
- 2026-11-04, source-reading, by characterization pipeline round 2 (execution)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-arrow/src/array/binview/view.rs#L20-L29> View: u32 length, buffer index and offset
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-arrow/src/array/binview/mutable.rs#L299-L301> assert!(bytes.len() \<= u32::MAX)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-arrow/src/array/binview/mod.rs#L55> one data buffer holds at most i32::MAX bytes
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/datatypes/mod.rs#L250-L256> ListType: ListArray
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-arrow/src/offset.rs#L125-L139> offset overflow is an error
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-utils/src/index.rs#L8-L11> IdxSize: u32 unless bigidx
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-python/Cargo.toml#L337-L338> rt64 and rtcompat turn on bigidx
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/pyproject.toml#L36-L48> polars depends on polars-runtime-32; rt64 is an extra
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-error/src/constants.rs#L12-L17> LENGTH_LIMIT_MSG
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/datatypes/test_decimal.py#L683-L687> `test_decimal_raise_oob_precision`: Decimal(76, 38) raises InvalidOperationError
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/datatypes/test_decimal.py#L1345-L1363> Decimal(38, 0) +, -, \* past 38 digits raise ComputeError 'overflow in decimal' (eager)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/datatypes/test_decimal.py#L1118-L1126> `test_decimal_sum_overflow_28585`, streaming and in-memory: sum overflow raises
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/io/test_iceberg.py#L6070-L6078> row count 2^32 raises ComputeError with the rt64 hint (default runtime). No test of over-long strings or list offset overflow
- 2026-12-05, source-reading, by Claude session for \#2900 (Polars 2.2 profile): polars 2.2.0 from PyPI, macOS arm64: Every cited range of py-2.1.0 is the same at py-2.2.0 or moved (`datatypes/mod.rs` L251, `polars-python/Cargo.toml` L355, `test_decimal.py` L1124 and L1389, `test_iceberg.py` L8033), but two: `binview/mutable.rs` gains an `#[inline]`, its assert `bytes.len() <= u32::MAX` now at L302, and `py-polars/pyproject.toml` pins `polars-runtime-32 == 2.2.0`, with `rt64` still an extra.
  - <https://github.com/pola-rs/polars/compare/py-2.1.0...py-2.2.0> each cited file read at both tags


## polars-exec-streaming-fallback: Streaming engine: operations handed to the in-memory engine


Engine: polars py-2.2.0; area: execution; status: open; evidence: probe.


Verdict: per-node fallback for opaque UDFs, some joins, some group-bys, keep-last unique, median and implode, cumulative eval and non-elementwise functions

The streaming engine lowers the optimized plan node by node (`lower_ir`, `lower_expr`, `lower_group_by` in crates/polars-stream). What it cannot stream it wraps in a fallback node that sinks its whole input into a `DataFrame` and runs the in-memory engine on it: `InMemoryMap`, `InMemoryJoin` and `ColumnarFunction`, which the plan visualizer colours as "in-memory engine fallback". The rest of the query keeps streaming; there is no whole-query fallback (polars-exec-engine).

Relations that fall back: a `MapFunction` that is not streamable (`rechunk`, a fast count, an opaque Python or Rust UDF not marked streamable, such as `LazyFrame.map_batches`); a join that is not an equi, semi, anti, cross or range join, an as-of join whose `by` keys are not known sorted the same way, a join with a non-equality condition other than a fused predicate, and any join with `validate`; `unique(keep="last", maintain_order=True)`; a group-by with an [apply](../reference/io.StaticSource.md#sverify.io.StaticSource.apply), with rolling or dynamic options (when not handled by the sorted rolling node), over object columns, or whose aggregations the streaming group-by cannot split (more than one non-elementwise input to one aggregation, non-elementwise post-processing, all expressions input-independent); an anonymous scan.

Expressions that fall back, each computed over the full input in its own node: `median` and `implode` as plain aggregations, a cumulative `eval`, a window `over` that cannot be lowered to a streaming group-by, and every non-elementwise function or UDF without its own streaming rule (`ColumnarFunction`), such as `map_batches` without `is_elementwise=True`.

What changes in a fallback node: the in-memory engine's algorithms (float sums, `group_by` row order) apply to that node's materialized input, so a fact probed in memory holds there, and one probed streaming may not. Evaluation order is the same in both: both evaluate expressions with polars-expr's physical expressions, so the masking of elementwise `when/then` branches (polars-exec-when-eager) applies in a fallback node too; a non-elementwise branch is computed over every row in either engine.

sverify's Polars translation reaches several of these: `map_batches` without `is_elementwise` (`_on_days`, the measure results), `search_sorted` over a whole column (a RANGE frame's bounds without PARTITION BY; per partition, under `over`, it streams), `implode` in an ungrouped aggregation, and `over`. Probes of `explain(engine="streaming")` for each translated construct go to the next round.

The docs are silent on which constructs fall back and a fallback node's results differing: a docs gap.

No upstream test pins the fallback of `map_batches`, `LazyFrame.map_batches` or `implode`; it may change between versions.

The reference: The reference has no engines. A profile's facts hold for the engine they were probed on; sverify pins the streaming engine (#605), so a fact whose construct falls back must hold for the in-memory engine as well, and a probe must check which engine ran it.

Options: `streaming_fallback`.

Constructs: `LazyFrame.collect`, `map_batches`, `join`, `join_asof`, `group_by`, [unique](../reference/unique.md#sverify.unique), `median`, `over`, `cum_sum`.

Settings: `{"engine": "streaming"}`.

Provenance:

- 2026-11-04, source-reading, by characterization pipeline round 2 (execution)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/mod.rs#L265-L273> InMemoryMap: sink everything, map with the in-memory engine
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/mod.rs#L572-L582> InMemoryJoin
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/fmt.rs#L31-L37> InMemoryMap, InMemoryJoin, ColumnarFunction, Recursive: in-memory fallback
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/lower_ir.rs#L630-L710> MapFunction: streamable functions as Map, the rest as InMemoryMap
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-plan/src/plans/functions/mod.rs#L164-L180> is_streamable
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/lower_ir.rs#L1463-L1508> join: streaming kinds, as-of sortedness, match condition, validation
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/lower_ir.rs#L1722-L1730> otherwise InMemoryJoin
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/lower_ir.rs#L1854-L1895> unique keep=last with maintain_order: in-memory
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/lower_ir.rs#L2202-L2250> lower_subtree_to_inmem_engine (anonymous scans)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/lower_group_by.rs#L1440-L1575> group-by: objects, rolling, sorted, streaming, else build_group_by_fallback
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/lower_group_by.rs#L893-L930> try_build_streaming_group_by refuses apply, dynamic/rolling, input-independent
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/lower_group_by.rs#L1100-L1110> more than one non-elementwise input to an aggregation
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/lower_group_by.rs#L1210-L1216> non-elementwise post-select
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/lower_expr.rs#L408-L490> build_fallback_node_with_ctx
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/lower_expr.rs#L1763-L1768> cumulative eval falls back
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/lower_expr.rs#L2276-L2279> median, implode fall back
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/lower_expr.rs#L2755-L2782> over: streaming group-by or fallback
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/lower_expr.rs#L2784-L2851> generic ColumnarFunction for non-elementwise functions and UDFs; over falls back
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/reduce/convert.rs#L118-L119> median and implode have no streaming reduction
  - in [`engines/polars/src/sverify_polars/engine.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/src/sverify_polars/engine.py) map_batches without is_elementwise (L746, L1667), LazyFrame.map_batches (L1876), implode (L2239), over (L2078)
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://docs.pola.rs/user-guide/concepts/streaming/> operations not implemented for streaming fall back to the in-memory engine; lists none, says the user does not have to know (silent on result differences)
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/streaming/test_streaming_group_by.py#L520-L540> nested aggregation falls back and gives the in-memory result (streaming)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/streaming/test_streaming_scalar_window.py#L208-L226> over forms that are not lowered to a scalar window match the in-memory result; no upstream test for map_batches, LazyFrame.map_batches or implode fallbacks
- 2026-11-08, probe, by session vigilant-brattain-703421 (native windows): `show_graph(engine='streaming', plan_stage='physical')` on Polars 2.1.0, macOS arm64: `cum_sum`, `cum_min`, `cum_max`, `forward_fill`, `shift`, `gather` with an index column, and `min`, `max`, `cum_sum`, `search_sorted` under `over(...)` stream; `cum_sum(reverse=True)` is a `columnar-function` fallback, and under `over` an `in-memory-map`; `search_sorted` without `over` is a `columnar-function` fallback; `join_asof` with `by` is an `in-memory-join`.

Polars divides by a column broadcast from a scalar (`g.max()` in `with_columns`) through its reciprocal, as by a literal (polars-double-scalar-divisor): 10 / 11 gave 0.9090909090909092, and 0.9090909090909091 once the divisor is a computed column. - in [`engines/polars/tests/test_polars_windows.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/tests/test_polars_windows.py) test_window_plans_stream_without_python: a windowed AVG over a RANGE frame, partitioned, has no fallback node - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - test `engines/polars/tests` sverify's Polars tests on 2.2.0, sverify's version gate lifted for the run: 568 of 570 pass, the 2 others being test_probe_polars's checks that probes.json and probes-streaming.json are 2.1.0's; all 570 pass on 2.1.0 - 2026-11-30, manual-repro, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: The streaming physical graph (`show_graph(raw_output=True)`) of each construct the notes name is the same on both versions. `cum_sum(reverse=True).over('g')` is a streaming `window` node on both, not the recorded `in-memory-map`; its values are right. - the repros of this fact's earlier provenance, rerun on 2.1.0 and on 2.2.0 by one script, in memory and streaming where the fact says so


## polars-exec-strict-false: Non-raising forms: `strict=False` and `wrap_numerical`


Engine: polars py-2.2.0; area: execution; status: open; evidence: probe.


Verdict: `strict=False` gives NULL for an invalid cast; `wrap_numerical` wraps

`cast(strict=False)` gives NULL where the cast is invalid; `wrap_numerical=True` wraps overflowing numeric casts instead of marking them invalid (`cast` page). The probes confirm both for integer and double casts (polars-cast-int, polars-cast-double-to-int) and strict parsing for strings (polars-cast-string).

Polars has no general `TRY(expr)`. String parsers (`str.to_integer`, `str.strptime`, `str.to_date`) take their own `strict` flag; which errors they turn into NULL, and whether a non-strict cast of nested types nulls the field or the row, goes to source and tests (py-polars/tests/unit/operations/test_cast.py: `test_nested_strict_casts_failing`, `test_strict_cast_nested`).

Round 2 (source): a strict cast is the non-strict cast followed by a check (`handle_casting_failures`) that raises when the output has more NULLs than the input; for nested targets the strictness is passed down to the children. So `strict=False` returns whatever the non-strict kernel produced: NULL for every value it cannot represent, with no classification of error kinds. Errors raised before the kernel (an unsupported pair of types, raised when the plan is typed) are not affected. `CastOptions` has three modes: `Strict` (the default), `NonStrict` and `Overflowing` (`wrap_numerical=True`).

The docs are silent on nested targets, where the field becomes NULL: a docs gap.

The reference: Substrait's cast has `failure_behavior: RETURN_NULL`; the reference honours it on DuckDB only, and other engines refuse it until \#271 (`docs/reference-semantics.md`).

Options: `try_variants`.

Constructs: `cast`, `str.to_integer`, `str.strptime`, `str.to_date`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-04, docs, by characterization pipeline round 1 (execution)
  - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.cast.html>
- 2026-11-04, source-reading, by characterization pipeline round 2 (execution): The string parsers' own strict flags were not read in this round.
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/series/mod.rs#L490-L507> strict: cast non-strictly, then handle_casting_failures; nested types keep Strict inside
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/utils/series.rs#L67-L72> handle_casting_failures
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/chunked_array/cast.rs#L19-L27> CastOptions: Strict, NonStrict, Overflowing
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/test_cast.py#L1075-L1085> test_strict_cast_nested: \['42', '10a'\] to Struct({x: Int32}) raises strict; strict=False gives \[{x: 42}, {x: None}\] (eager, in memory)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/test_cast.py#L797-L812> test_nested_strict_casts_failing: strict nested casts raise 'conversion from'
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/test_cast.py#L995-L1011> time-unit overflow: strict raises, strict=False gives NULL (DataFrame.select, in memory)
- 2026-12-05, probe, by Claude session for \#2900 (Polars 2.2 profile): polars 2.2.0 from PyPI, macOS arm64: Polars 2.2.0: `strict=False` gives NULL for the invalid cast, the strict cast raises, `wrap_numerical` wraps. The cited source ranges and tests are unchanged at py-2.2.0 (`series/mod.rs` and `utils/series.rs` moved by one and 43 lines).
  - `pl.LazyFrame({'s': ['42', '10a']}).select(pl.col('s').cast(pl.Int32, strict=False)).collect(engine='streaming'); the same with strict=True; pl.LazyFrame({'i': [300, -129]}, schema={'i': pl.Int64}).select(pl.col('i').cast(pl.Int8, wrap_numerical=True)).collect(engine='streaming')` gives `[(42,), (None,)]; InvalidOperationError; [(44,), (127,)]`


## polars-exec-when-eager: `when/then/otherwise` masks elementwise branches; `&`, `|` and `coalesce` evaluate every operand


Engine: polars py-2.2.0; area: execution; status: open; evidence: probe.


Verdict: an elementwise branch sees NULL on the rows its condition excludes; other branches, `&`, `|` and `coalesce` run on every row

The `when` docstring warns that Polars computes all expressions passed to `when-then-otherwise` in parallel and filters afterwards, so each expression must be valid on its own. The code at py-2.1.0 does better for most branches.

Masking (in memory and streaming): when a `then` or `otherwise` operand is elementwise and is not a bare column or literal, the planner records its input columns, and `TernaryExpr` evaluates it on a frame where those columns are NULL on the rows the condition does not send to it; a branch no row takes is skipped unless needed for broadcasting. The streaming engine keeps an elementwise expression whole in a select node, so the same code runs there. So `pl.when(c).then(x.cast(t))` does not raise on rows `c` excludes; Polars's tests check this on both engines, also for multi-chunk structs (#29799).

Still eager: a non-elementwise branch (aggregations, windows, `map_batches` without `is_elementwise=True`), which both engines compute on every row; every branch under `group_by().agg` or `over()`, where `evaluate_on_groups` runs all three operands with no masking; a branch whose inputs are only literals; and an elementwise branch that turns NULL into a raising value, such as `x.fill_null('bad').cast(t)`.

`coalesce` is an ordinary function whose arguments are all evaluated on every row before it folds them, and `&` and `|` evaluate both sides on every row (in parallel). This is the operand order ST-12 records, and the soundness bug \#604.

The raising expressions in Polars are strict casts (polars-cast-int, polars-cast-double-to-int, polars-cast-string), string parsing and temporal errors (polars-temporal-errors); integer division by zero gives NULL and integer overflow wraps (polars-int-divide, polars-int-arith).

To probe: common subexpression elimination descends into ternary branches outside group_by and may hoist a subexpression that occurs twice into a column computed on every row, which would undo the masking; and a strict cast in a `then` branch, a later `coalesce` argument and under `group_by().agg`, on the streaming engine.

The docs are stricter than the code, and Polars's own tests pin the masking (test_when_then.py#L916-L960): PL-13 asks Polars to document it.

No upstream test pins an unmasked branch under `group_by().agg` or `over`; it may change between versions.

The reference: The reference evaluates an expression only on the rows its operator sees: a `CASE` branch on the rows that reach it, a filter's condition on the rows below it, a join condition on the pairs it forms. Its issue analysis (`Rel.HasIssue`, `analysis/Sverify/Analysis/Safety.lean`; docs/how-it-works.md) trusts the engine's evaluation order: `CASE` is lazy, `AND`/`OR` are not, and filter and join conditions may run before the filters below them. A plan [verify](../reference/verify.md#sverify.verify) reports error-free must run without error, so an engine that evaluates a raising expression on rows outside that model breaks the guarantee. sverify's Polars translation would need its `CASE` written so that a raising branch only sees its rows, or the issue analysis to treat Polars's `CASE` as eager.

Options: `evaluation_order`.

Constructs: `when`, `then`, `otherwise`, `&`, `|`, `coalesce`, `cast`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: upstream ledger [PL-6](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/upstream-bugs.md#PL-6), [PL-13](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/upstream-bugs.md#PL-13), [ST-12](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/spec-gaps.md#ST-12); issues [\#604](https://github.com/AlexanderNenninger/substrait-lean/issues/604), [\#1719](https://github.com/AlexanderNenninger/substrait-lean/issues/1719).

Provenance:

- 2026-11-04, docs, by characterization pipeline round 1 (execution)
  - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.when.html>
  - <https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.coalesce.html>
- 2026-11-04, source-reading, by characterization pipeline round 1 (execution)
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/src/polars/functions/whenthen.py#L49-L51> computes all expressions, then filters
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/src/polars/functions/whenthen.py#L80> when-then always executes all expressions
- 2026-11-04, engine-test, by characterization pipeline round 1 (execution): Read, not replayed.
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/functions/test_when_then.py#L925-L960> \#29799: strict cast after masking a struct field
- 2026-11-04, source-reading, by characterization pipeline round 2 (execution): Contradicts the title and verdict. At py-2.1.0 the in-memory and streaming engines mask an elementwise branch: before evaluating a `then`/`otherwise` that is elementwise and not a bare column or literal, they null its input columns on the rows the condition does not send to it, and skip a branch no row takes. So `pl.when(c).then(x.cast(t))` does not raise on rows `c` excludes. Still eager: a non-elementwise branch (aggregations, windows, `map_batches` without is_elementwise), every branch under group_by().agg or over() (evaluate_on_groups), a branch whose leaves are only literals, and an elementwise branch that turns NULL into a raising value (`x.fill_null('bad').cast(t)`). `coalesce` and `&`/`|` evaluate every operand on every row (ST-12, \#604 for AND/OR). Lead to probe: CSE can hoist a subexpression that occurs twice, also inside a branch, into a column computed on every row before the select, which would undo the masking. The docstring's warning predates the masking. See the round 2 report for the proposed corrected fact.
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/expressions/ternary.rs#L110-L203> evaluate: a branch with mask columns runs on a frame whose columns are nulled where the condition does not select it; a branch no row selects is skipped unless needed for broadcasting
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/planner.rs#L475-L528> mask columns: the leaf columns of an elementwise branch that is not a bare column or literal
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/expressions/ternary.rs#L212-L227> evaluate_on_groups (group_by agg, over): all three operands on every row, no masking
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/lower_expr.rs#L629-L636> streaming: an elementwise expression stays whole in a select node, so the same TernaryExpr masks
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-stream/src/physical_plan/lower_expr.rs#L1971-L1984> streaming: a ternary with a non-elementwise operand has its operands lowered to separate streams over the full input
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-ops/src/series/ops/horizontal.rs#L341-L366> coalesce receives every argument fully evaluated
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/expressions/apply.rs#L434-L445> function inputs (coalesce's arguments) are all evaluated before the call
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/expressions/binary.rs#L312-L344> & and \|: both sides evaluated on every row, in parallel
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-plan/src/plans/optimizer/cse/csee.rs#L74-L94> CSE descends into ternary branches outside group_by
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/functions/test_when_then.py#L916-L960> engine tests, in memory and streaming: a strict cast in an unselected branch does not raise
- 2026-11-04, source-reading, by characterization pipeline round 2 (execution): Corrected title, verdict and description: round 1 read only the docstring and stated every operand runs on every row; the source reading above shows elementwise branches are masked. Kept the eager cases, `&`, `|` and `coalesce`. Status stays open.
  - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-expr/src/expressions/ternary.rs#L110-L227> masking in evaluate; none in evaluate_on_groups
- 2026-11-04, engine-test, by characterization pipeline round 3 (execution): Pins on both engines that a branch a scalar condition never takes is not evaluated.

Polars's CI runs the unit tests by default, where a lazy [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) without [engine](../reference/io.Stored.md#sverify.io.Stored.engine) runs the streaming engine (also once with `POLARS_IDEAL_MORSEL_SIZE=4`), and again with `POLARS_ENGINE_AFFINITY=in-memory` (.github/workflows/test-python.yml#L55-L78, \#L168-L178); eager `Series` and `DataFrame` calls run in memory. Read at tag py-2.1.0 (commit 7f902bd3), not run. - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/functions/test_when_then.py#L916-L921> `test_when_then_scalar_condition_masks_unselected_branch`, [engine](../reference/io.Stored.md#sverify.io.Stored.engine) in-memory and streaming: `when(lit(False)).then(col('x').cast(Int64)).otherwise(0)` over 'bad', 'worse' is 0, 0 without raising - 2026-11-04, probe, by characterization pipeline round 4 (streaming probes): Streaming agrees with memory: `when(x == '1').then(x.cast(Int64))` does not raise on the masked rows; `&` and `coalesce` evaluate the strict cast on every row and raise on both engines (only the error's counts differ, per morsel); a cast after a filter sees the filtered rows only. The CSE cases are in polars-exec-cse-hoist and PL-6.

`python -m sverify_dev.probe_polars --diff --write` runs each observation (`STREAMING_OBSERVATIONS`, python/tools/sverify_dev/probe_polars.py) with `collect(engine='in-memory')` and `collect(engine='streaming')` and records both results. Polars 2.1.0 (Python), macOS arm64. - probe `s-when-masks-cast` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `s-and-eager-cast` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `s-coalesce-eager-cast` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `s-filter-then-cast` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, docs, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/src/polars/functions/whenthen.py#L48-L51> docs say every branch is computed on every row; the code masks elementwise branches (ternary.rs#L110-L203), and test_when_then.py#L916-L960 pins the masking on both engines: the docs are stricter than the code - 2026-11-19, probe, by sverify_dev.guarded_columns (worker 4), branch claude/d50d-probes, Polars 2.1.0 on macOS arm64 and homelab: The class 'a branch whose inputs are only literals' extends to a raising constant inside a branch that reads a column (`x > CAST('bad' AS BIGINT)`): the constant subtree is evaluated while the plan is resolved, whatever the condition and the rows it excludes, on the streaming and the in-memory engine, with the default optimizations and with none. The checker of main folds the same constants and reports them (`1 // 0`, `sqrt(-1.0)`, `ln(0.0)`, overflow) or refuses them (a cast of `'bad'` or of 300 to TINYINT) whatever guards them, also under a precondition that makes the branch unreachable (D21, ruling 100). Issue \#1719. - in [`python/tools/sverify_dev/guarded_columns.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/guarded_columns.py) `python -m sverify_dev.guarded_columns p1 --engine polars`, cases const_operand, const_operand_column_reach, const_in_column_operand, folded_const, folded_const_filter. - `pl.LazyFrame({'x': [-1, -2]}).select(pl.when(pl.col('x') > 0).then(pl.lit(300).cast(pl.Int8, strict=True))).collect(engine='streaming')` InvalidOperationError: conversion from `i128` to `i8` failed in column 'scalar' (at plan resolution; unchanged with optimizations=pl.QueryOptFlags.none(), and on the in-memory engine) - `pl.LazyFrame({'x': [-1, -2]}).select(pl.when(pl.col('x') > 0).then(pl.col('x') > pl.lit('bad').cast(pl.Int64, strict=True))).collect(engine='streaming')` InvalidOperationError: conversion from `str` to `i64` failed in column 'scalar' (same with optimizations off) - in [`docs/decisions.md`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/docs/decisions.md) D21: a raising constant subexpression fails the whole plan on any data, in any branch, so a verified plan carries none to Polars. - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `s-and-eager-cast` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `s-coalesce-eager-cast` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `s-filter-then-cast` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `s-when-masks-cast` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)


## polars-guarded-chain-no-inlining: Stacked guarded levels are not inlined into a 2^k tree


Engine: polars py-2.2.0; area: execution; status: no-finding; evidence: probe.


Verdict: plan and run stay small at 40 levels

Forty stacked projections, each appending a reach and a guarded column that read the previous reach twice (so an optimizer that merges projections by substitution would build a tree of 2^40 copies), plan and run in well under a second of engine time and under 100 MB of extra memory. Optimized plan text by levels (5, 10, 20, 40): 2,377, 6,266, 17,724 and 55,044 characters (`LazyFrame.explain()`); planning 3 ms to 7 ms; running 4 ms to 11 ms; process peak 38 MB to 44 MB. The text grows about quadratically, not exponentially, for the same reason. The result matches the reference at every level.

The reference: No reference counterpart: the reference has no plan size. D50-d needs the plan of a chain of k guarded levels to cost time and memory linear in k.

Constructs: `CASE WHEN`, `project`.

Settings: `{"engine": "streaming", "optimizations": ["default", "none"]}`.

See: issues [\#1719](https://github.com/AlexanderNenninger/substrait-lean/issues/1719).

Provenance:

- 2026-11-19, probe, by sverify_dev.guarded_columns (worker 4), on homelab, branch claude/d50d-probes: Issue \#1719 (D50-d). Probe rows: 3000, every third one the text `bad`, which a strict cast rejects.
  - in [`python/tools/sverify_dev/guarded_columns.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/guarded_columns.py) `python -m sverify_dev.guarded_columns p2 --engine polars`: Polars 2.1.0 (Python), streaming engine, Linux x86_64 (homelab); the P1 cases also ran on macOS arm64 for DuckDB and Polars with the same result.
- 2026-11-30, manual-repro, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: `sverify_dev.guarded_columns p2 --engine polars`: the same plan sizes (2377, 6266, 17724, 55044 characters) and results on both versions; planning and running take at most 3 and 4 ms on both.
  - the repros of this fact's earlier provenance, rerun on 2.1.0 and on 2.2.0 by one script, in memory and streaming where the fact says so


## polars-guarded-column-lazy: A guarded column is lazy over column operands


Engine: polars py-2.2.0; area: execution; status: no-finding; evidence: probe.


Verdict: passes for operands that read a column

`pl.when(r).then(p).otherwise(None)` over stacked `with_columns`, on the streaming engine with the default optimizations: `p` (a strict cast of the text `bad`) raises on no row where `r` is FALSE, for every case probed with a column operand: a stacked chain of 4 levels read plainly, under a selective filter on `id`, under a filter on the chain's value, under an aggregate, and with a reach that is FALSE on every row by data only (`s IS NULL AND s IS NOT NULL`). The rows match the reference. A constant-only operand is the exception: see polars-exec-when-eager.

The reference: `CASE WHEN r THEN p END` evaluates `p` only where `r` holds, also over stacked projections (`Expr.issues`: an `ifThen` raises what its taken branch raises). A guarded column of the D50-d chain therefore raises on no row whose reach is FALSE.

Constructs: `CASE WHEN`, `project`.

Settings: `{"engine": "streaming", "optimizations": ["default", "none"]}`.

See: issues [\#1719](https://github.com/AlexanderNenninger/substrait-lean/issues/1719).

Provenance:

- 2026-11-19, probe, by sverify_dev.guarded_columns (worker 4), on homelab, branch claude/d50d-probes: Issue \#1719 (D50-d). Probe rows: 3000, every third one the text `bad`, which a strict cast rejects.
  - in [`python/tools/sverify_dev/guarded_columns.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/guarded_columns.py) `python -m sverify_dev.guarded_columns p1 --engine polars`: Polars 2.1.0 (Python), streaming engine, Linux x86_64 (homelab); the P1 cases also ran on macOS arm64 for DuckDB and Polars with the same result.
- 2026-11-30, manual-repro, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: The same output on 2.2.0 as on 2.1.0.
  - the repros of this fact's earlier provenance, rerun on 2.1.0 and on 2.2.0 by one script, in memory and streaming where the fact says so


# frontend


## polars-implicit-casts: Type promotion: the wider type; literals adopt the column's


Engine: polars py-2.2.0; area: frontend; status: open; evidence: probe.


Verdict: supertypes; a literal that fits keeps the column's type

Arithmetic on two columns promotes to the wider type (`Int32 + Int64` is `Int64`, `UInt64 + Int64` is `Int128`). A Python literal takes the column's type where it fits (`Int32 + 1` is `Int32`, and wraps there, polars-int-arith) and widens it where it does not (`Int32 + 2⁴⁰` is `Int64`, `Int32 + 1.5` is `Float64`). Numbers and strings do not mix (`InvalidOperationError`).

The docs are silent on the supertype rules and on how a literal takes a column's type: a docs gap.

The reference: A Substrait call takes the types its plan declares; casts are explicit.

Options: `implicit_casts`.

Constructs: `+`, `==`, `lit`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `implicit-casts` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

The result types are the plan's schema, the same on both engines.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `implicit-casts` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-04, source-reading, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/utils/supertype.rs#L246> (Int64, UInt64) =\> Int128 - <https://github.com/pola-rs/polars/blob/py-2.1.0/crates/polars-core/src/utils/supertype.rs#L511-L571> dynamic literals: a float column keeps its type; an integer literal takes the smallest fitting type, then the supertype - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/operations/arithmetic/test_arithmetic.py#L39-L112> test_arithmetic_supertype: Int32+Int64 → Int64, Int64+UInt64 → Int128 (lazy, both engines) - <https://github.com/pola-rs/polars/blob/py-2.1.0/py-polars/tests/unit/datatypes/test_datatypes.py#L277-L325> dynamic literals: lit(2\*\*40) → Int64; UInt32 \* -2 → Int64 - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: The cited probes give the same on 2.2.0. Beyond them: an `Int32` column plus a literal outside the `Int64` and `UInt64` ranges (`2**64`, `-2**63 - 1`) widens to `Int128` on 2.2.0 (`[Int128, Int128]`, the exact sums), as the verdict says; on 2.1.0 it gave a NULL `Int32` (Polars \#30593, \#30765). - probe `implicit-casts` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `implicit-casts` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


## polars-literal-types: Literal types: `Int32` up to 2³¹, then `Int64`, `UInt64`, `Int128`


Engine: polars py-2.2.0; area: frontend; status: no-finding; evidence: probe.


Verdict: the narrowest of `Int32`, `Int64`, `UInt64`, `Int128`

`pl.lit(1)` is `Int32`, `2⁴⁰` is `Int64`, `2⁶³` is `UInt64`, `2⁶⁴` is `Int128`; `1.5` is `Float64`, `None` is `Null`, a `Decimal` is `Decimal(38, s)`.

The reference: Substrait literals carry their type; the frontends (the SQL lift, the Ibis producer) choose it.

Options: `literal_types`.

Constructs: `lit`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `literal-types` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

literal-types runs `pl.select` eagerly, in memory; s-literal-types collects the same literals from a lazy [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select) on each engine and gives the same types.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `literal-types` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - probe `s-literal-types` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `literal-types` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `literal-types` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json) - probe `s-literal-types` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)


## polars-type-names: Polars's names of the types


Engine: polars py-2.2.0; area: frontend; status: no-finding; evidence: probe.


Verdict: `Int8` … `Int128`, `UInt*`, `Float32`, `Float64`, `String`, `Decimal(precision, scale)`, …

Polars names its types `Int8`, `Int16`, `Int32`, `Int64`, `Int128`, `UInt8` … `UInt64`, `Float32`, `Float64`, `Boolean`, `String`, `Binary`, `Date`, `Time`, `Datetime(time_unit, time_zone)`, `Duration(time_unit)`, `Decimal(precision, scale)`, `List(T)`, `Array(T, shape)`, `Struct({...})`, `Null`, `Categorical`.

The reference: `typeof` folds to DuckDB's names whichever engine runs the plan (duckdb-typeof-names).

Options: `type_names`.

Constructs: `dtype`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `type-names` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

The observation prints data types (`str(pl.Int8)`, …), which no engine runs.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `type-names` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json) - 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: Each probe and observation the fact cites gives on 2.2.0 what it gives on 2.1.0 (`engines/polars/probes/py-2.2.0/`, against Lean's outcomes; streaming against in-memory), but for the runs that vary from run to run on both versions. - probe `type-names` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json) - probe `type-names` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)


# io


## polars-io: I/O: scans and sinks, object stores by `storage_options`, a Unity catalog client


Engine: polars py-2.1.0; area: io; status: no-finding; evidence: probe.


Verdict: Parquet, CSV, IPC, NDJSON, Delta, Iceberg; cloud via `storage_options`; `pl.Catalog`

Polars scans Parquet, CSV, IPC, NDJSON, lines, Delta, Iceberg, Lance and PyArrow datasets lazily (`scan_*`), sinks Parquet, CSV, IPC, NDJSON, Delta and Iceberg from a lazy query (`sink_*`), and writes those and Avro, Excel, JSON and databases from a frame (`write_*`).

Object stores (S3, GCS, Azure, HTTP) are reached through `storage_options` or a `credential_provider` on the scans. `pl.Catalog` is a client for Unity Catalog.

The reference: I/O is outside what a plan computes; sverify's `io` modules read and write the formats.

Options: `io_formats`, `object_stores`, `catalogs`.

Constructs: `scan_*`, `sink_*`, `write_*`, `Catalog`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: superseded by [polars-io-2](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/polars-facts.md#polars-io-2).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe_polars (session brave-borg-41f7cc): `sverify_dev.probe_polars` runs each expression on edge cases (0, ±1, ±2, 3, ±7, the bounds of the integer width; 0.5, ±2.5, 7, 1e308, ±inf, NaN; NULL), one row at a time, and compares each row with Lean's outcome of the Substrait call under each candidate option (`substrait-check --outcomes`). Observations are Polars programs whose result is recorded as it is. Polars 2.1.0 (Python), Rust crates at tag py-2.1.0 (commit 7f902bd3), on macOS arm64.
  - probe `io-functions` in [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes.json)
- 2026-11-04, probe, by characterization pipeline round 5 (streaming engine): Streaming gives what in memory gives on every probe and observation cited here.

The observation reads the Python API (`dir`, `hasattr`, `pl.scan_parquet`'s signature), which both engines share; `sink_*` runs on the streaming engine.

`python -m sverify_dev.probe_polars --diff --write` runs each probe one row at a time and on a 6000-row column with `collect(engine='in-memory')` and `collect(engine='streaming')`, and each observation twice: its `df(...)` frame's [select](../reference/cli.Discovery.md#sverify.cli.Discovery.select), `with_columns`, `filter`, `sort`, [unique](../reference/unique.md#sverify.unique), `join` and `group_by` go through the streaming engine the second time (`StreamingFrame`); the `s-` observations collect a lazy query on each engine themselves. Polars 2.1.0 (Python), macOS arm64. - probe `io-functions` in [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/probes-streaming.json)


## polars-io-2: I/O: scans and sinks, a database scan, object stores by `storage_options`, a Unity catalog client


Engine: polars py-2.2.0; area: io; status: no-finding; evidence: probe.


Verdict: Parquet, CSV, IPC, NDJSON, Delta, Iceberg, databases; cloud via `storage_options`; `pl.Catalog`

As on 2.1.0 (polars-io), Polars scans Parquet, CSV, IPC, NDJSON, lines, Delta, Iceberg, Lance and PyArrow datasets lazily (`scan_*`), sinks Parquet, CSV, IPC, NDJSON, Delta and Iceberg from a lazy query (`sink_*`), and writes those and Avro, Excel, JSON and databases from a frame (`write_*`). 2.2.0 adds `scan_database`, a lazy scan of a database query.

Object stores (S3, GCS, Azure, HTTP) are reached through `storage_options` or a `credential_provider` on the scans. `pl.Catalog` is a client for Unity Catalog.

The reference: I/O is outside what a plan computes; sverify's `io` modules read and write the formats.

Options: `io_formats`, `object_stores`, `catalogs`.

Constructs: `scan_*`, `sink_*`, `write_*`, `Catalog`.

Settings: `{"engine": ["in-memory", "streaming"]}`.

See: supersedes [polars-io](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/facts/polars-facts.md#polars-io).

Provenance:

- 2026-11-30, probe, by Claude session for \#2900 (Polars 2.2.0 facts): polars 2.2.0 from PyPI beside 2.1.0, one script for both, macOS arm64: `io-functions` lists `scan_database` among `pl`'s `scan_*` functions on 2.2.0, beside the eleven of 2.1.0; the `write_*` and `sink_*` methods, `pl.Catalog` and the scans' `storage_options` and `credential_provider` are the same.
  - probe `io-functions` in [`engines/polars/probes/py-2.2.0/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes.json)
  - probe `io-functions` in [`engines/polars/probes/py-2.2.0/probes-streaming.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/py-2.2.0/probes-streaming.json)
