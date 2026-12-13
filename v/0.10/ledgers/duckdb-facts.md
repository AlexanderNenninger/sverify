# DuckDB facts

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


## duckdb-F1: `/` and `//` on integers


Engine: duckdb 2.0.0; area: integers; status: no-finding; evidence: probe.


Verdict: frontend

In DuckDB, `/` on integers is float division and `//` is integer division; the setting `integer_division` switches `/`.

The reference: The lift reads `/` as DuckDB does: it divides as doubles, and `//` divides integers.

Options: `implicit_casts`.

Constructs: `/`, `//`.

Settings: `{"integer_division": false}`.

Provenance:

- 2026-11-01, replay, by commit 20b02e9: Recorded from the replay's translation of DuckDB's SQL to DataFusion's (`sverify_dev.slt.translate`).
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what the fact states.
  - `SELECT 7 / 2, -7 / 2, 7 // 2, -7 // 2, typeof(7 / 2), typeof(7 // 2)` gives `[(3.5, -3.5, 3, -3, 'DOUBLE', 'INTEGER')]` in [`engines/duckdb/probes/facts_2_0_1.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_2_0_1.py)


## duckdb-F3: Integer literal types


Engine: duckdb 2.0.0; area: integers; status: no-finding; evidence: probe.


Verdict: frontend

DuckDB types an integer literal as the narrowest type that holds it (duckdb-R1).

The reference: `100::TINYINT + 50` is an `i8` addition in DuckDB, and an `i64` one in DataFusion's plan.

Options: `literal_types`.

Constructs: `integer literal`.

Provenance:

- 2026-11-01, replay, by commit 20b02e9: Recorded from the replay's translation of DuckDB's SQL to DataFusion's (`sverify_dev.slt.translate`).
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what the fact states.
  - `SELECT typeof(1), typeof(2147483647), typeof(2147483648), typeof(9223372036854775807), typeof(9223372036854775808)` gives `[('INTEGER', 'INTEGER', 'BIGINT', 'BIGINT', 'HUGEINT')]` in [`engines/duckdb/probes/facts_2_0_1.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_2_0_1.py)


## duckdb-R1: Integer overflow of `+ - *` and negation


Engine: duckdb 2.0.0; area: integers; status: deviation; evidence: fuzz.


Verdict: deviation: unbounded, and reported as a warning

DuckDB raises `Out of Range Error: Overflow …` at the declared width, `TINYINT` included, which is the reference (native). If a plan asks for `SILENT` or `SATURATE`, it needs a shim: compute in `HUGEINT` and wrap, `((x::HUGEINT + y + 2^(w-1)) % 2^w + 2^w) % 2^w - 2^(w-1)`, or clamp, `LEAST(GREATEST(x::HUGEINT + y, MIN_w), MAX_w)`, then cast back. `HUGEINT` holds every `i64` product, so both are exact. The written plan must emit the arithmetic at its declared width (S2 in the [README](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/README.md)).

Frontend (duckdb-F3): DuckDB gives an integer literal the narrowest type that holds it, so `100::TINYINT + 50` is an `i8` addition in DuckDB, and an `i64` one in DataFusion's plan.

The docs are silent on integer arithmetic raising at the operands' declared width: a docs gap.

The reference: Substrait and the reference: `add`, `subtract`, `multiply`, `negate` and [abs](../reference/types.Within.md#sverify.types.Within.abs) on `i8`/`i16`/`i32`/`i64` return the same type; `divide` on integers overflows for `MIN / -1`. With `overflow` omitted, the reference raises when the result does not fit the declared type.

Lean, `+ - *` and negation: deviation. `Rel.eval`'s integers are unbounded, and `UnFn.wrap n`, which marks arithmetic narrower than 64 bits, is the identity ([`Expr.lean:134`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/core/Sverify/Core/Expr.lean#L134)). [verify](../reference/verify.md#sverify.verify) reports the overflow only as a warning (`may wrap around`, not an error), and the parser accepts only `SILENT` for `+ - *` ([`Parse.lean:770`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/frontend/Sverify/Frontend/Parse.lean#L770)). So `9223372036854775800 + 5000` and `100::TINYINT + 50::TINYINT` answer `9223372036854780800` and `150`, with no error, where the reference raises. The fix: report overflow at the declared width as an error, and accept `overflow: ERROR` (and the omitted option) rather than only `SILENT`.

Options: `overflow`.

Rows of the choice tables: `int.arith` `overflow` (i8, i16, i32, i64).

Constructs: `+`, `-`, `*`, `unary -`, `add`, `subtract`, `multiply`, `negate`.

See: about 80 entries of the replay ledger; issues [\#185](https://github.com/AlexanderNenninger/substrait-lean/issues/185).

Provenance:

- 2026-11-01, replay, by sverify_dev.slt on DataFusion 51's plans (commit 7dbf2f7)
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/overflow/integer_overflow.test>
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/overflow/bigint_overflow.test>
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/overflow/table_overflow.test>
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/overflow/test_overflow.test>
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/function/operator/test_division_overflow.test>
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/optimizer/expression/test_negation_limits.test>
  - in [`engines/duckdb/replay/overflow.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/overflow.json)
- 2026-11-01, fuzz, by sverify_dev.duckdb_fuzz on homelab (commit 7dbf2f7): `+`, `-`, `*`, negation, `abs(-2⁶³)`, `-2⁶³ / -1`
  - in [`engines/duckdb/replay/fuzz__int_overflow.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/fuzz__int_overflow.json)
  - in [`engines/duckdb/replay/fuzz__int_division.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/fuzz__int_division.json)
- 2026-11-02, probe, by sverify_dev.probe (#242, commit d5efa18): `overflow: ERROR` matches, under every setting. `sverify_dev.probe` runs the function at each signature on edge cases (0, ±1, ±2, 3, ±7, the 64-bit bounds, 0.5, ±2.5, 1e308, ±inf, NaN, NULL), one row at a time from columns, under every combination of `error_on_division_by_zero` and `ieee_floating_point_ops`. Lean evaluates the Substrait call on the same rows once per candidate value of its option (`substrait-check --outcomes`), and the candidates whose outcomes all match are DuckDB's options. No input is -0.0 (duckdb-R14).
  - probe `BIGINT + BIGINT` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `BIGINT - BIGINT` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `BIGINT * BIGINT` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `-BIGINT` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
- 2026-11-04, source-reading, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/arithmetic.cpp#L508-L515> integer + binds AddOperatorOverflowCheck at the argument type
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/include/duckdb/common/operator/add.hpp#L85-L95> AddOperatorOverflowCheck throws Overflow in addition when TryAddOperator fails
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/add.cpp#L182-L205> TryAddOperator for int8..int64: checked at the declared width
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/cast_rules.cpp#L418-L434> INTEGER_LITERAL casts implicitly to any integer type it fits (F3)
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/data_types/literal_types.html> integer literals are INTEGER_LITERAL, implicitly convertible to any integer type that holds them
  - <https://duckdb.org/docs/2.0/sql/data_types/numeric.html> storing values outside the range raises; silent on arithmetic overflow at the operand width
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/overflow/integer_overflow.test#L5-L22> 100::TINYINT + 50::TINYINT and -2::TINYINT + -127::TINYINT → Out of Range Error: Overflow


## duckdb-R1-min: `abs(MIN)` and `divide(MIN, -1)`


Engine: duckdb 2.0.0; area: integers; status: no-finding; evidence: fuzz.


Verdict: no finding ([verify](../reference/verify.md#sverify.verify): overflow error)

DuckDB raises `Out of Range Error: Overflow …` for `abs(-2⁶³)` and `-2⁶³ // -1` (native).

The reference: Substrait and the reference: [abs](../reference/types.Within.md#sverify.types.Within.abs) and `divide` on `i8`…`i64` return the same type; with `overflow` omitted, `abs(MIN)` and `MIN / -1` raise.

Lean: no finding. [verify](../reference/verify.md#sverify.verify) reports `overflow` as an error for both.

Options: `overflow`.

Rows of the choice tables: `int.abs` `overflow` (i64); `int.div` `overflow` (i8, i16, i32, i64); `int.abs` `overflow` (i8, i16, i32; evidence engine_test).

Constructs: [abs](../reference/types.Within.md#sverify.types.Within.abs), `/`, `//`, `divide`.

See: issues [\#185](https://github.com/AlexanderNenninger/substrait-lean/issues/185).

Provenance:

- 2026-11-01, replay, by sverify_dev.slt on DataFusion 51's plans (commit 7dbf2f7): Counted with duckdb-R1.
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/function/operator/test_division_overflow.test>
  - in [`engines/duckdb/replay/function__operator.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/function__operator.json)
- 2026-11-01, fuzz, by sverify_dev.duckdb_fuzz on homelab (commit 7dbf2f7)
  - in [`engines/duckdb/replay/fuzz__int_overflow.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/fuzz__int_overflow.json)
  - in [`engines/duckdb/replay/fuzz__int_division.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/fuzz__int_division.json)
- 2026-11-04, source-reading, by characterization pipeline round 2 (integers): `abs(MIN)` raises on every signed width; each width has its own specialisation, so the reading covers i8, i16 and i32 as well.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/include/duckdb/common/operator/abs.hpp#L42-L87> TryAbsOperator: int8_t, int16_t, int32_t, int64_t and hugeint_t specialisations raise `Overflow on abs` at the minimum
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/math/numeric.cpp#L247-L290> abs on TINYINT … HUGEINT binds TryAbsOperator
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/math/numeric.cpp#L121-L223> PropagateAbsStats swaps in the unchecked AbsOperator only when the input's statistics exclude the minimum
- 2026-11-04, engine-test, by characterization pipeline round 3 (integers): The abs test runs every signed width, so it pins `int.abs` overflow at i8, i16 and i32 as at i64.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/fuzzer/sqlsmith/test_abs_overflow.test#L7-L20> abs of test_all_types()'s tinyint, smallint, int, bigint and hugeint columns (their first row is the type's minimum) raises `Overflow on abs`; `WHERE {type} > 0` runs
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/operator/test_division_overflow.test#L5-L39> `MIN // -1` raises at TINYINT, SMALLINT, INTEGER and BIGINT; `(MIN + 1) // -1` gives the maximum
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what the fact states.
  - `SELECT abs((-9223372036854775808)::BIGINT)` gives `OutOfRangeException: Out of Range Error: Overflow on abs(-9223372036854775808)` in [`engines/duckdb/probes/facts_2_0_1.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_2_0_1.py)
  - `SELECT (-9223372036854775808)::BIGINT // -1` gives `OutOfRangeException: Out of Range Error: Overflow in division of -9223372036854775808 / -1` in [`engines/duckdb/probes/facts_2_0_1.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_2_0_1.py)


## duckdb-R15-int-arith: `BIGINT + - *` and `-BIGINT`


Engine: duckdb 2.0.0; area: integers; status: no-finding; evidence: probe.


Verdict: matches `overflow: ERROR`

Raises on overflow at 64 bits, under every setting (duckdb-R1).

The reference: `add`, `subtract`, `multiply`, `negate` with `overflow: ERROR`.

Options: `overflow`.

Rows of the choice tables: `int.arith` `overflow` (i64).

Constructs: `+`, `-`, `*`, `unary -`.

Settings: `{"error_on_division_by_zero": [true, false], "ieee_floating_point_ops": [true, false]}`.

See: issues [\#242](https://github.com/AlexanderNenninger/substrait-lean/issues/242).

Provenance:

- 2026-11-02, probe, by sverify_dev.probe (#242, commit d5efa18): `sverify_dev.probe` runs the function at each signature on edge cases (0, ±1, ±2, 3, ±7, the 64-bit bounds, 0.5, ±2.5, 1e308, ±inf, NaN, NULL), one row at a time from columns, under every combination of `error_on_division_by_zero` and `ieee_floating_point_ops`. Lean evaluates the Substrait call on the same rows once per candidate value of its option (`substrait-check --outcomes`), and the candidates whose outcomes all match are DuckDB's options. No input is -0.0 (duckdb-R14).
  - probe `BIGINT + BIGINT` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `BIGINT - BIGINT` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `BIGINT * BIGINT` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `-BIGINT` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)


## duckdb-R15-int-divide: `BIGINT // BIGINT`


Engine: duckdb 2.0.0; area: integers; status: no-finding; evidence: probe.


Verdict: matches `on_division_by_zero: ERROR`

Raises on a zero divisor; gives NULL with `error_on_division_by_zero` off (duckdb-R2).

The reference: `divide` with `on_division_by_zero: ERROR`; `NULL` matches with `error_on_division_by_zero` off.

Options: `on_division_by_zero`, `overflow`, `division_type`.

Rows of the choice tables: `int.div` `on_division_by_zero` (i64); `int.div` `division_type` (i64).

Constructs: `//`.

Settings: `{"error_on_division_by_zero": [true, false], "ieee_floating_point_ops": [true, false]}`.

See: issues [\#242](https://github.com/AlexanderNenninger/substrait-lean/issues/242).

Provenance:

- 2026-11-02, probe, by sverify_dev.probe (#242, commit d5efa18): `sverify_dev.probe` runs the function at each signature on edge cases (0, ±1, ±2, 3, ±7, the 64-bit bounds, 0.5, ±2.5, 1e308, ±inf, NaN, NULL), one row at a time from columns, under every combination of `error_on_division_by_zero` and `ieee_floating_point_ops`. Lean evaluates the Substrait call on the same rows once per candidate value of its option (`substrait-check --outcomes`), and the candidates whose outcomes all match are DuckDB's options. No input is -0.0 (duckdb-R14).
  - probe `BIGINT // BIGINT` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)


## duckdb-R15-int-modulus: `BIGINT % BIGINT`


Engine: duckdb 2.0.0; area: integers; status: shimmed; evidence: probe.


Verdict: no option matches: `MIN % -1` raises

`MIN % -1` raises `Overflow in division` (duckdb-R3) (DD-18); the SQL writes that case out.

Round 4 (probes): at TINYINT and SMALLINT `%` keeps the type and truncates (`-7 % 3 = -1`, `7 % -3 = 1`, `MIN % 1 = 0`), and `MIN % -1` raises `Out of Range Error: Overflow in division of MIN / -1` at all four widths, from table columns.

The docs are silent on the sign of `%` and on `MIN % -1`: a docs gap. No upstream test pins `MIN % -1` below HUGEINT; it may change between versions.

The reference: `modulus`: `MIN % -1` is 0.

Options: `min_mod_neg_one`, `division_type`, `raise_set`, `overflow`.

Rows of the choice tables: `int.mod` `min_mod_neg_one` (i8, i16, i32, i64); `int.mod` `division_type` (i8, i16, i64); `int.mod` `division_type` (i32; evidence engine_test); `int.mod` `overflow` (i8, i16, i32, i64).

Constructs: `%`.

Settings: `{"error_on_division_by_zero": [true, false], "ieee_floating_point_ops": [true, false]}`.

See: upstream ledger [DD-18](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/upstream-bugs.md#DD-18); issues [\#242](https://github.com/AlexanderNenninger/substrait-lean/issues/242).

Provenance:

- 2026-11-02, probe, by sverify_dev.probe (#242, commit d5efa18): `sverify_dev.probe` runs the function at each signature on edge cases (0, ±1, ±2, 3, ±7, the 64-bit bounds, 0.5, ±2.5, 1e308, ±inf, NaN, NULL), one row at a time from columns, under every combination of `error_on_division_by_zero` and `ieee_floating_point_ops`. Lean evaluates the Substrait call on the same rows once per candidate value of its option (`substrait-check --outcomes`), and the candidates whose outcomes all match are DuckDB's options. No input is -0.0 (duckdb-R14).
  - probe `BIGINT % BIGINT` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
- 2026-11-04, source-reading, by characterization pipeline round 2 (integers): `%` shares `//`'s wrapper, one template instantiated per width, so `MIN % -1` raises at i8, i16 and i32 as at i64, and the remainder truncates (C++ `%`, the dividend's sign). `MIN % -1` is also the only overflow of `%`: every other remainder fits.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/include/duckdb/common/operator/numeric_binary_operators.hpp#L40-L46> ModuloOperator: left % right, C++'s truncating remainder
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/arithmetic.cpp#L1182-L1202> BinaryNumericDivideWrapper: MIN and -1 raise `Overflow in division` before OP runs; a zero divisor raises or gives NULL
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/arithmetic.cpp#L1252-L1284> INT8 … INT64 all take BinaryNumericDivideWrapper
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/arithmetic.cpp#L1452-L1469> % on integral types binds BindDivisionByZero
- 2026-11-04, engine-test, by characterization pipeline round 3 (integers): No test takes a remainder of a negative TINYINT, SMALLINT or BIGINT, or `MIN % -1` at i8 … i64, so `division_type` at i8 and i16, and `min_mod_neg_one` and `overflow` at i8 … i32, stay at the source reading (i64 at the probe). The HUGEINT test raises as the shared wrapper does.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/types/hugeint/test_hugeint_arithmetic.test#L185-L193> `-90 % 20, 90 % -20, -90 % -20` → -10, 10, -10 on INTEGER literals (and on HUGEINT): the remainder truncates and takes the dividend's sign (i32)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/operator/test_division_by_zero.test#L11-L18> `7 % 2` → 1 for TINYINT … BIGINT (non-negative operands only)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/types/hugeint/test_hugeint_arithmetic.test#L464-L467> `HUGEINT MIN % -1` raises `Out of Range Error`; HUGEINT only
- 2026-11-04, probe, by characterization pipeline round 4 (probes; duckdb 2.0.0, Python, macOS arm64): `python -m sverify_dev.probe --observations --write` runs each query on a fresh connection under `TimeZone = 'UTC'` (or its own setup) and records the rows or the error as they come; `tests/test_probe.py::test_observations_are_current` checks they are current.
  - probe `int-mod-narrow` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `int-mod-min-i8` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `int-mod-min-i16` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `int-mod-min-i32` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `int-mod-min-i64` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/functions/numeric.html> % 'Modulo (remainder)'; zero divisor raises; silent on the sign and on MIN % -1
- 2026-11-20, probe, by session for \#2045, `sverify_dev.probe` at duckdb 2.0.1: Re-probed at 2.0.1: every row of BIGINT agrees with 2.0.0 except `MIN % -1`, which returns 0 at every width (`duckdb-int-modulus-min-neg-one`). The `min_mod_neg_one` row of this fact holds at 2.0.0.
  - probe `BIGINT % BIGINT` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)


## duckdb-R15-shift-left: `BIGINT << BIGINT`


Engine: duckdb 2.0.0; area: integers; status: shimmed; evidence: probe.


Verdict: no option matches

Raises on a negative operand, on bits shifted out, and on shifts below 0 or beyond 63 (but `0 << y` is 0 for any `y`).

The docs are silent on negative operands, shifted-out bits and out-of-range shifts: a docs gap.

The reference: `shift_left` drops the bits shifted out, and raises on shifts below 0 or beyond 63.

Options: `shift_range`, `raise_set`.

Rows of the choice tables: `int.shift` `shift_range` (i64); `int.shift` `shift_range` (i8, i16, i32; evidence engine_test).

Constructs: `<<`, `shift_left`.

Settings: `{"error_on_division_by_zero": [true, false], "ieee_floating_point_ops": [true, false]}`.

See: upstream ledger [ST-1](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/spec-gaps.md#ST-1); issues [\#242](https://github.com/AlexanderNenninger/substrait-lean/issues/242).

Provenance:

- 2026-11-02, probe, by sverify_dev.probe (#242, commit d5efa18): `sverify_dev.probe` runs the function at each signature on edge cases (0, ±1, ±2, 3, ±7, the 64-bit bounds, 0.5, ±2.5, 1e308, ±inf, NaN, NULL), one row at a time from columns, under every combination of `error_on_division_by_zero` and `ieee_floating_point_ops`. Lean evaluates the Substrait call on the same rows once per candidate value of its option (`substrait-check --outcomes`), and the candidates whose outcomes all match are DuckDB's options. No input is -0.0 (duckdb-R14).
  - probe `BIGINT << BIGINT` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
- 2026-11-04, source-reading, by characterization pipeline round 2 (integers): One template for every width, with the range relative to the width: at i8 a shift of 8 or more raises (`0 << 8` is 0), and `1::TINYINT << 7` raises since 128 does not fit. sverify's reference states the range for 64 bits.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/operators/bitwise.cpp#L247-L276> BitwiseShiftLeftOperator: max_shift is the type's bit width; a negative operand, a shift below 0 or at least the width (unless the input is 0), and lost bits raise
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/operators/bitwise.cpp#L300-L312> instantiated for every integral type
- 2026-11-04, engine-test, by characterization pipeline round 3 (integers): The error is per statement, so the test does not name the expression that raised; `>>` gives 0 out of range (duckdb-R15-shift-right), so it is `<<`, at i8, i16 and i32 as at i64. `shift_right`'s out-of-range result has no test at these widths.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/operator/test_bitwise_ops.test#L34-L50> for TINYINT, SMALLINT, INT and BIGINT, a statement of `1 << -1`, `1 >> -1`, `1 << w` and `1 >> w` with w past the width (12, 20, 40, 1000) raises
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/operator/test_bitwise_ops.test#L81-L90> `0::UBIGINT << 64` and `0::BIGINT << 64` → 0
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/operator/test_bitwise_ops_types.test#L5-L27> in-range shifts of TINYINT (and SMALLINT, INTEGER, BIGINT below): `1 << 1` → 2, `1 >> 1` → 0
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/functions/numeric.html> \<\< 'Bitwise shift left'; error cases unstated


## duckdb-R15-shift-right: `BIGINT >> BIGINT`


Engine: duckdb 2.0.0; area: integers; status: shimmed; evidence: probe.


Verdict: no option matches

0 for shifts below 0 or beyond 63 (`-5 >> 64` too).

The docs are silent on out-of-range shifts: a docs gap. No upstream test pins this below HUGEINT (DuckDB's test puts it in one `statement error` with `<<`); it may change between versions.

The reference: `shift_right` raises on shifts below 0 or beyond 63.

Options: `shift_range`.

Rows of the choice tables: `int.shift` `shift_range` (i64); `int.shift` `shift_range` (i8, i16, i32; evidence source).

Constructs: `>>`, `shift_right`.

Settings: `{"error_on_division_by_zero": [true, false], "ieee_floating_point_ops": [true, false]}`.

See: upstream ledger [ST-1](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/spec-gaps.md#ST-1); issues [\#242](https://github.com/AlexanderNenninger/substrait-lean/issues/242).

Provenance:

- 2026-11-02, probe, by sverify_dev.probe (#242, commit d5efa18): `sverify_dev.probe` runs the function at each signature on edge cases (0, ±1, ±2, 3, ±7, the 64-bit bounds, 0.5, ±2.5, 1e308, ±inf, NaN, NULL), one row at a time from columns, under every combination of `error_on_division_by_zero` and `ieee_floating_point_ops`. Lean evaluates the Substrait call on the same rows once per candidate value of its option (`substrait-check --outcomes`), and the candidates whose outcomes all match are DuckDB's options. No input is -0.0 (duckdb-R14).
  - probe `BIGINT >> BIGINT` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
- 2026-11-04, source-reading, by characterization pipeline round 2 (integers): One template for every width, with the range relative to the width: at i8, `x >> 8` is 0 (also for a negative `x`), and inside the range the shift is arithmetic (a narrow operand is promoted to `int` first). sverify's reference states the range for 64 bits.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/operators/bitwise.cpp#L319-L329> BitwiseShiftRightOperator: input \>\> shift for shift in \[0, width), else 0
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/operators/bitwise.cpp#L350-L362> instantiated for every integral type
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/functions/numeric.html> \>\> 'Bitwise shift right'; out-of-range shifts unstated
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/operator/test_bitwise_ops.test#L35-L50> out-of-range \>\> shares a statement error with \<\<, so its 0 result is not pinned
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/types/hugeint/test_hugeint_bitwise.test#L71-L99> HUGEINT only: \>\> -1 → 0, negative \>\> 200 → 0
- 2026-11-04, probe, by characterization pipeline reverse pass
  - `SELECT -5::BIGINT >> 64, -5::BIGINT >> -1` gives `0, 0`


## duckdb-R2: Integer division by zero


Engine: duckdb 2.0.0; area: integers; status: no-finding; evidence: fuzz.


Verdict: no finding ([verify](../reference/verify.md#sverify.verify): division by zero error)

Native, under `error_on_division_by_zero = true`, the 2.0 default. With the setting off, DuckDB returns NULL, so it needs a guard, `CASE WHEN y = 0 THEN error('division by zero') ELSE x // y END`. A plan that asks for `NULL` needs `CASE WHEN y = 0 THEN NULL ELSE x // y END`.

Truncation is native: `-7 // 2 = -3`, in every agreeing entry and fuzz case.

The reference: Substrait and the reference: `divide` on integers truncates toward zero; with `on_division_by_zero` omitted, a zero divisor raises.

Lean: no finding. [verify](../reference/verify.md#sverify.verify) reports `division by zero` as an error, so on those rows the plan may raise, which is the reference. `Rel.eval`'s NULL there ([`Expr.lean:195`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/core/Sverify/Core/Expr.lean#L195)) is not an answer anyone sees. It is the reference value for `NULL`, should a plan ask for it.

Options: `on_division_by_zero`, `division_type`.

Rows of the choice tables: `int.div` `on_division_by_zero` (i8, i16, i32, i64); `int.div` `division_type` (i64).

Constructs: `//`, `divide`.

Settings: `{"error_on_division_by_zero": true}`.

See: about 23 entries of the replay ledger; issues [\#185](https://github.com/AlexanderNenninger/substrait-lean/issues/185).

Provenance:

- 2026-11-01, replay, by sverify_dev.slt on DataFusion 51's plans (commit 7dbf2f7)
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/function/operator/test_division_by_zero.test>
  - in [`engines/duckdb/replay/function__operator.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/function__operator.json)
- 2026-11-01, fuzz, by sverify_dev.duckdb_fuzz on homelab (commit 7dbf2f7)
  - in [`engines/duckdb/replay/fuzz__int_division.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/fuzz__int_division.json)
- 2026-11-02, probe, by sverify_dev.probe (#242, commit d5efa18): `on_division_by_zero: ERROR` matches; `NULL` with `error_on_division_by_zero` off. `sverify_dev.probe` runs the function at each signature on edge cases (0, ±1, ±2, 3, ±7, the 64-bit bounds, 0.5, ±2.5, 1e308, ±inf, NaN, NULL), one row at a time from columns, under every combination of `error_on_division_by_zero` and `ieee_floating_point_ops`. Lean evaluates the Substrait call on the same rows once per candidate value of its option (`substrait-check --outcomes`), and the candidates whose outcomes all match are DuckDB's options. No input is -0.0 (duckdb-R14).
  - probe `BIGINT // BIGINT` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)


## duckdb-R3: Integer `modulus`: zero divisor and sign


Engine: duckdb 2.0.0; area: integers; status: open; evidence: fuzz.


Verdict: no finding; `division_type` open, no diff

Native, except `MIN % -1`. `%` raises on zero and truncates (`-7 % 2 = -1`, `7 % -2 = 1`), as Lean does, so `division_type` makes no difference between the two. But `MIN % -1` raises `Overflow in division`, where the reference gives 0 (found by the probes, duckdb-R15-int-modulus), so the SQL writes that case out.

If the reference picks `FLOOR`, DuckDB needs a shim, `x % y + CASE WHEN x % y <> 0 AND (x % y < 0) <> (y < 0) THEN y ELSE 0 END`. With `error_on_division_by_zero` off, the guard of duckdb-R2.

The docs are silent on the sign of `%` and on `MIN % -1`: a docs gap. No upstream test pins `MIN % -1` below HUGEINT; it may change between versions.

The reference: Substrait and the reference: `modulus` on integers raises on a zero divisor (the decided default for division by zero). Its `division_type: [TRUNCATE, FLOOR]`, the remainder's sign, is open. The parser accepts an explicit `TRUNCATE`, which is what it models, and refuses `FLOOR`.

Lean: no finding. [verify](../reference/verify.md#sverify.verify) reports `division by zero` as an error. The remainder truncates (`Int.tmod`).

Options: `division_type`, `on_division_by_zero`.

Rows of the choice tables: `int.mod` `on_division_by_zero` (i8, i16, i32, i64); `int.mod` `division_type` (i64).

Constructs: `%`, `modulus`.

Settings: `{"error_on_division_by_zero": true}`.

See: issues [\#185](https://github.com/AlexanderNenninger/substrait-lean/issues/185), [\#209](https://github.com/AlexanderNenninger/substrait-lean/issues/209).

Provenance:

- 2026-11-01, replay, by sverify_dev.slt on DataFusion 51's plans (commit 7dbf2f7): Counted with duckdb-R2.
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/function/operator/test_division_by_zero.test> lines 28,39,64
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/function/numeric/test_mod.test> line 17
  - in [`engines/duckdb/replay/function__operator.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/function__operator.json)
- 2026-11-01, fuzz, by sverify_dev.duckdb_fuzz on homelab (commit 7dbf2f7)
  - in [`engines/duckdb/replay/fuzz__int_division.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/fuzz__int_division.json)
- 2026-11-02, probe, by sverify_dev.probe (#242, commit d5efa18): `MIN % -1` raises. `sverify_dev.probe` runs the function at each signature on edge cases (0, ±1, ±2, 3, ±7, the 64-bit bounds, 0.5, ±2.5, 1e308, ±inf, NaN, NULL), one row at a time from columns, under every combination of `error_on_division_by_zero` and `ieee_floating_point_ops`. Lean evaluates the Substrait call on the same rows once per candidate value of its option (`substrait-check --outcomes`), and the candidates whose outcomes all match are DuckDB's options. No input is -0.0 (duckdb-R14).
  - probe `BIGINT % BIGINT` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/functions/numeric.html> % is 'Modulo (remainder)', 5 % 4 = 1; no sign rule, nothing on MIN % -1
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/types/hugeint/test_hugeint_arithmetic.test#L185-L193> -90 % 20, 90 % -20 → -10, 10: truncating
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/operator/test_division_overflow.test#L5-L39> MIN // -1 raises at TINYINT..BIGINT; no test of MIN % -1 below HUGEINT


## duckdb-coerce-boolean-integer: A BOOLEAN against an integer is cast to the integer


Engine: duckdb 2.0.0; area: integers; status: no-finding; evidence: probe.


Verdict: `b = i` casts the boolean to an integer; CASE and UNION of the two are INTEGER; sverify refuses them

`true = 1::INTEGER` is true; `CASE WHEN b THEN i ELSE b END` and `SELECT b UNION ALL SELECT i` are INTEGER columns.

The reference: The lift refuses: `equal of boolean, int32`, `CASE of int32, boolean`, `UNION of boolean, int32`.

Options: `implicit_casts`.

Constructs: `=`, `CASE`, `UNION`.

See: issues [\#1484](https://github.com/AlexanderNenninger/substrait-lean/issues/1484).

Provenance:

- 2026-11-19, probe, by sverify_dev.probe observations (duckdb 2.0.0, Python, macOS arm64; session claude/duckdb-coercions, \#1484 census): `python -m sverify_dev.probe --observations` records each query as it comes.
  - probe `coerce-boolean-integer` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
- 2026-11-19, manual-repro, by session claude/duckdb-coercions (sverify.sql_lift.lift, semantics="duckdb", on origin/main b28e14ff): `lift` on `b = i32`, `i32 = true`, `CASE WHEN b THEN i32 ELSE b END`, `b UNION ALL i32`: each `SqlUnsupported`.


## duckdb-coerce-int-literal-width: An integer literal next to a narrower integer operand takes that operand's type where it fits, and the sum raises at that width


Engine: duckdb 2.0.0; area: integers; status: open; evidence: probe.


Verdict: `tinyint_col + 100` is a TINYINT and raises past 127; `tinyint_col + 200` is an INTEGER; the lift types both INTEGER and never raises at 8 bits

DuckDB's binder types an integer literal node as `INTEGER_LITERAL`, which casts to any integer type the value fits at a low cost and otherwise follows the preferred type's rules. So an integer literal next to an integer operand takes that operand's type when it fits, on either side: with `i8 = i16 = i32 = i64 = 100`, `i8 + 100`, `100 - i8`, `i8 * 2`, `i8 % 100`, `i8 // 3` and `i8 + 100 + 100` are TINYINT, `i16 + 10000` is SMALLINT, `i64 + 100` BIGINT. A literal that does not fit keeps its own type and the operand widens: `i8 + 200` and `i16 + 40000` are INTEGER, `i8 + 3000000000` BIGINT (never the narrowest type that fits). The sign belongs to the literal (`i8 + (-100)`, `i8 - -128` are TINYINT). Only a literal node counts: `i8 + (50 + 50)` is an INTEGER and returns 200, `i8 + CAST(100 AS INTEGER)` is an INTEGER, and `100 + 100 + i8` is an INTEGER (left to right). A TINYINT of 100 plus 100 raises `Overflow in addition of INT8`, and so does `100 - (-i8)`. The rule holds in COALESCE, CASE, GREATEST and NULLIF (`COALESCE(i8, 100)` TINYINT, `COALESCE(i8, 200)` INTEGER). Next to a DECIMAL the literal has its own type (`d + 1` with `d DECIMAL(10,2)` is `DECIMAL(13,2)`, `i8 + 1.5` is `DECIMAL(5,1)`). `i8 = 200` and `i8 IN (1, 200)` are false.

The docs do not state it: a docs gap.

The reference: The lift types an integer literal INTEGER or BIGINT (`sql_lift/core.py` `_number`) and `_Lift.common` takes the widest integer, so `i8 + 100` plans as `CAST(i8 AS INTEGER) + 100` (int32, 1 cast) and `i8 * 2`, `i16 + 10000`, `i16 * 2` plan as int32. The model then raises at 32 bits where DuckDB raises at 8 or 16: a proved plan can raise on DuckDB. INTEGER and BIGINT columns match. The Ibis producer was not checked. Open until the lift follows the rule on an allowlist of probed contexts (and refuses an unprobed context next to TINYINT or SMALLINT).

Options: `implicit_casts`.

Constructs: `+`, `-`, `*`, `%`, `//`, `COALESCE`, `CASE`, `GREATEST`, `NULLIF`.

See: issues [\#1484](https://github.com/AlexanderNenninger/substrait-lean/issues/1484).

Provenance:

- 2026-11-19, probe, by sverify_dev.probe observations (duckdb 2.0.0, Python, macOS arm64; session claude/duckdb-coercions, \#1484 census): `python -m sverify_dev.probe --observations` records each query as it comes.
  - probe `coerce-integer-literal-width` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `coerce-literal-fits` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `coerce-literal-too-wide` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `coerce-literal-not-a-node` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `coerce-literal-raise` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `coerce-literal-contexts` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `coerce-literal-decimal` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
- 2026-11-19, manual-repro, by session claude/duckdb-coercions (sverify.sql_lift.lift, semantics="duckdb", on origin/main b28e14ff): `lift` over `t(i8 int8, i16 int16, i32 int32)` on `i8 + 100`, `i8 * 2`, `i16 + 10000`, `i16 * 2`: output int32 (plans with a cast to i32). DuckDB on `t = (100, 30000, 2000000000)`: `i8 + 100`, `i8 * 2`, `i16 + 10000`, `i16 * 2` raise at their column's width.
- 2026-11-19, source-reading, by session claude/duckdb-coercions (DuckDB v2.0.0 source)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/cast_rules.cpp#L418-L433> `CastRules::ImplicitCast`: an `INTEGER_LITERAL` casts to any integer type it fits (cost `TargetTypeCost - 90`), else by its preferred type's rules
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/common/types.cpp#L1976-L1989> `IntegerLiteral::FitsInType`: always to FLOAT and DOUBLE; to an integral type if the value casts to it
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/planner/binder/expression/bind_comparison_expression.cpp#L143-L153> `ExpressionBinder::GetExpressionReturnType`: only a `BOUND_CONSTANT` of an integral type is an `INTEGER_LITERAL`, so a folded `50 + 50` is not


## duckdb-int-div-domain: Integer `//` has no domain error


Engine: duckdb 2.0.0; area: integers; status: no-finding; evidence: probe.


Verdict: no finding: only a zero divisor and `MIN // -1` fail

`//` on TINYINT, SMALLINT, INTEGER and BIGINT runs C++ `/` behind one wrapper, `BinaryNumericDivideWrapper`, instantiated per width. The wrapper has two failure paths: `MIN // -1` raises `Overflow in division` (duckdb-R1-min) and a zero divisor raises or gives NULL by `error_on_division_by_zero` (duckdb-R2). No other input fails, so no domain error occurs.

`/` of two integers is float division while `integer_division` is false (the default), which the lift reads as a `divide` of doubles.

The reference: `divide` on integers: `on_domain_error` never applies (docs/core-semantics.md, `int.div`).

Options: `on_domain_error`, `division_type`.

Rows of the choice tables: `int.div` `on_domain_error` (i8, i16, i32, i64); `int.div` `division_type` (i8, i16, i32, i64; evidence probe).

Constructs: `//`, `divide`.

Settings: `{"error_on_division_by_zero": [true, false], "integer_division": false}`.

Provenance:

- 2026-11-04, source-reading, by characterization pipeline round 2 (integers): One template for every width, so the reading covers i8 to i64.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/arithmetic.cpp#L1182-L1202> BinaryNumericDivideWrapper: MIN / -1 raises, a zero divisor raises or sets NULL, else OP
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/arithmetic.cpp#L1252-L1284> INT8, INT16, INT32 and INT64 take the same wrapper
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/arithmetic.cpp#L1395-L1410> // on integral types binds BindDivisionByZero
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/include/duckdb/common/operator/numeric_binary_operators.hpp#L17-L23> DivideOperator: left / right
- 2026-11-04, engine-test, by characterization pipeline round 3 (integers): The tests run `//` at every signed width on both failure paths of BinaryNumericDivideWrapper and expect no other error. A test cannot show that no input fails; with the source reading it pins that the two failures are the only ones.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/operator/test_division_by_zero.test#L11-L56> for TINYINT … BIGINT: `7 // 2` → 3; `// 0` raises `Division by zero`, constant or from a column; TRY gives NULL
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/operator/test_division_overflow.test#L5-L39> `MIN // -1` raises `Overflow in division` at each width, `(MIN + 1) // -1` gives the maximum
- 2026-11-15, probe, by session \#746 (DuckDB evidence), sverify_dev.probe observations, duckdb 2.0.0 Python package
  - `SELECT (-7)::TINYINT // 2::TINYINT, (-7)::SMALLINT // 2::SMALLINT, (-7)::INTEGER // 2::INTEGER, (-7)::BIGINT // 2::BIGINT, 7::TINYINT // (-2)::TINYINT, 7::SMALLINT // (-2)::SMALLINT, 7::INTEGER // (-2)::INTEGER, 7::BIGINT // (-2)::BIGINT, (-7)::TINYINT % 2::TINYINT, (-7)::SMALLINT % 2::SMALLINT, (-7)::INTEGER % 2::INTEGER, (-7)::BIGINT % 2::BIGINT` -3 for every `//` at every width; -1 for every `%`: quotients truncate toward zero
  - in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json) constructs int-div-truncates (row int.div division_type, i8 to i64)


## duckdb-int-modulus-min-neg-one: `MIN % -1` returns 0 at 2.0.1; it raised at 2.0.0


Engine: duckdb 2.0.1; area: integers; status: shimmed; evidence: probe.


Verdict: `MIN % -1` is 0 at every integer width at 2.0.1, as the reference says; at 2.0.0 it raised `Overflow in division`; the SQL writes the case out at both versions

The probe of `BIGINT % BIGINT` (`engines/duckdb/replay/probes.json`) over the 64-bit bounds finds one row that moved: `-9223372036854775808 % -1` raised `Out of Range Error: Overflow in division of -9223372036854775808 / -1` at 2.0.0 (`duckdb-R15-int-modulus`) and is 0 at 2.0.1 (DD-18). At 2.0.1 the candidate [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) of `on_division_by_zero` matches all 121 rows of the probe (the NULL candidate for the rows where `error_on_division_by_zero` is off), where at 2.0.0 none did. The probes `int-mod-min-i8`, `int-mod-min-i16`, `int-mod-min-i32` and `int-mod-min-i64` (observations of `probes.json`) each raised at 2.0.0 and give 0 at 2.0.1.

The change is error-side (D70): DuckDB raises less than at 2.0.0, and gives the reference's value. The profile's `min_mod_neg_one` row still says [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR), which stays a safe bound at 2.0.1 (a plan verified under the engine's own semantics is not claimed to avoid a raise that no longer happens). The lowering writes the case out (`MIN % -1 written out`), so a plan runs the same at both versions.

The reference: `modulus`: `MIN % -1` is 0.

Options: `min_mod_neg_one`.

Rows of the choice tables: `int.mod` `min_mod_neg_one` (i8, i16, i32, i64).

Constructs: `%`.

Settings: `{"error_on_division_by_zero": [true, false], "ieee_floating_point_ops": [true, false]}`.

See: issues [\#2045](https://github.com/AlexanderNenninger/substrait-lean/issues/2045).

Provenance:

- 2026-11-20, probe, by session for \#2045, `sverify_dev.probe` at duckdb 2.0.1
  - probe `BIGINT % BIGINT` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `int-mod-min-i8` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)


## duckdb-int-narrow: Narrowing casts and `INT`/`TINYINT` arithmetic past the width raise


Engine: duckdb 2.0.0; area: integers; status: no-finding; evidence: probe.


Verdict: `CAST(BIGINT AS INT)` out of range and `INT + INT` past 32 bits raise

A cast to a narrower integer that does not fit raises a `Conversion Error`; `+` of `INT` or `TINYINT` values past their width raises an `Out of Range Error` (no promotion to `BIGINT`).

The reference: `UnFn.narrow` and `UnFn.wrap` raise where the value does not fit (`badCast`, `wraps`; \#202): DuckDB raises natively.

Constructs: `CAST(BIGINT AS INT)`, `INT + INT`, `TINYINT + TINYINT`.

Provenance:

- 2026-11-08, probe, by \#1166 restatement probe (session youthful-margulis), duckdb 2.0.0, macOS arm64
  - `select cast(1099511627776 as int)` gives `Conversion Error: Type INT64 with value 1099511627776 can't be cast because the value is out of range for the destination type INT32`
  - `select cast(2147483647 as int) + cast(1 as int)` gives `Out of Range Error: Overflow in addition of INT32 (2147483647 + 1)!`
  - `select cast(127 as tinyint) + cast(1 as tinyint)` gives `Out of Range Error: Overflow in addition of INT8 (127 + 1)!`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 3 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-int-narrow


## duckdb-int-pow: `power` has no integer overload


Engine: duckdb 2.0.0; area: integers; status: shimmed; evidence: probe.


Verdict: shimmed: DuckDB's `power` is of doubles; sverify writes integer powers as checked products

`pow`, `power`, `**` and `^` are one function with a single signature, `(DOUBLE, DOUBLE) -> DOUBLE`. Integer arguments are cast to DOUBLE, so `2 ** 3` is the double `8.0`, a BIGINT above 2⁵³ loses digits on the way in, and a result outside 64 bits is a large double or `inf`. Nothing checks integer overflow.

The body is C's `std::pow`. With `ieee_floating_point_ops` on (the default) it raises nothing: a negative exponent gives a fraction (`2 ** -1 = 0.5`) and `0 ** -1` gives `inf`. With it off, `0 ** negative` raises `zero raised to a negative power is undefined` and the rest is unchanged.

So the `int.pow` rows have no native DuckDB answer: sverify's SQL never calls `POWER` for `BinFn.ipow`. It writes the power out as repeated checked BIGINT multiplication, which raises `Overflow in multiplication` exactly when a partial product leaves 64 bits (duckdb-R1), and raises on a negative exponent itself.

Round 4 (probes): `**` of TINYINT and of SMALLINT is a DOUBLE: `2 ** 7 = 128.0` and `2 ** 15 = 32768.0` leave the argument's range without an error, `2 ** -1 = 0.5` and `0 ** -1 = inf`.

The numeric functions page shows `3 ** 4` as `81` and `pow(2, 3)` as `8` and never states the DOUBLE result: a docs bug, DD-9.

The reference: `power` on integers keeps the integer type; a result outside the width raises (`overflow: ERROR`), and `on_domain_error` never applies (docs/core-semantics.md). Lean's `BinFn.ipow` raises on a negative exponent. The SQL lift reads DuckDB's `**` as the double `power` (`sql_lift/core.py`, `_pow`), as DuckDB computes it.

Options: `overflow`, `on_domain_error`.

Rows of the choice tables: `int.pow` `overflow` (i8, i16); `int.pow` `overflow` (i64; evidence engine_test); `int.pow` `overflow` (i32; evidence probe); `int.pow` `on_domain_error` (i8, i16); `int.pow` `on_domain_error` (i32; evidence engine_test); `int.pow` `on_domain_error` (i64; evidence probe).

Constructs: `power`, `pow`, `**`, `^`.

Settings: `{"ieee_floating_point_ops": [true, false]}`.

See: upstream ledger [DD-9](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/upstream-bugs.md#DD-9).

Provenance:

- 2026-11-04, source-reading, by characterization pipeline round 2 (integers): The signature is generic in nothing: no per-width instantiation exists, so the reading covers i8 to i64 alike.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/math/numeric.cpp#L1327-L1342> PowOperator (0 to a negative power raises) and IEEEPowOperator: std::pow on the arguments
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/math/numeric.cpp#L1402-L1408> PowOperatorFun: one ScalarFunction, arguments and result DOUBLE, bound by BindIEEEFloatingBinary
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/math/numeric.cpp#L33-L42> BindIEEEFloatingBinary: ieee_floating_point_ops picks the IEEE or the raising operator, both on double
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/include/core_functions/scalar/math_functions.hpp#L34-L60> pow, power and ^ are aliases of \*\*
  - in [`python/src/sverify/sql/core/_base.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/src/sverify/sql/core/_base.py) Dialect.int_pow and int_pow_var: checked products, a negative exponent raises
  - in [`python/src/sverify/sql_lift/core.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/src/sverify/sql_lift/core.py) \_pow: DuckDB's power is of doubles, whatever its arguments
- 2026-11-04, engine-test, by characterization pipeline round 3 (integers): These pin the kind of result (a fraction, a double past 2⁶³, an error only for 0 to a negative power with IEEE off), not its last digits. The runner compares FLOAT and DOUBLE results within 1 % and counts NaN equal to NaN of either sign and `-0.0` equal to `0.0` (`test/sqlite/result_helper.cpp`, `ApproxEqual` in `src/common/types.cpp`); infinities, integers, booleans and strings compare exactly. No test raises a TINYINT or SMALLINT base, so i8 and i16 stay at the source reading.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/numeric/test_pow.test#L5-L19> powerme(a DOUBLE, b INTEGER) holds b = 3: `pow(b, -2)` → 0.111111, an INTEGER base to a negative exponent gives a fraction and raises nothing (i32)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/optimizer/power_zonemap_pruning.test#L20-L42> `power(x, 2)` and `power(x, 3)` of an INTEGER column have DOUBLE statistics (0.0 … 9.0, -27.0 … 8.0): the result is a double
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/optimizer/power_zonemap_pruning.test#L72-L88> with ieee_floating_point_ops = false, `power(x, -2)` of INTEGER 0 raises `zero raised to a negative power is undefined`
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/numeric/test_pow.test#L36-L60> `power(0.0::float8, -2.0::float8)` and `0.0::float8 ^ -1.0::float8` → inf; with ieee_floating_point_ops = false both raise
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/types/bignum/test_bignum_hugeint.test#L15-L31> `(10 * power(10, i))::HUGEINT` for BIGINT i in 0 … 37 runs without error and every value up to 10³⁸ round-trips through BIGNUM: a power past 2⁶³ is a double, no overflow error (i64)
- 2026-11-04, probe, by characterization pipeline round 4 (probes; duckdb 2.0.0, Python, macOS arm64): `python -m sverify_dev.probe --observations --write` runs each query on a fresh connection under `TimeZone = 'UTC'` (or its own setup) and records the rows or the error as they come; `tests/test_probe.py::test_observations_are_current` checks they are current.
  - probe `int-pow-narrow` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/functions/numeric.html> examples 3 \*\* 4 → 81 and pow(2, 3) → 8, no result type; the engine returns DOUBLE (draft docs entry)
- 2026-11-04, probe, by characterization pipeline reverse pass
  - `SELECT 3 ** 4, typeof(3 ** 4), pow(2,3), typeof(pow(2,3))` gives `81.0, DOUBLE, 8.0, DOUBLE`
- 2026-11-15, probe, by session \#746 (DuckDB evidence), sverify_dev.probe observations, duckdb 2.0.0 Python package
  - `SELECT typeof(power(2147483647::INTEGER, 2::INTEGER)), power(2147483647::INTEGER, 2::INTEGER), power(65536::INTEGER, 2::INTEGER), power(0::BIGINT, -1::BIGINT), power(9223372036854775807::BIGINT, 2::BIGINT)` gives `DOUBLE, 4.6116860141324206e+18, 4294967296.0, inf, 8.507059173023462e+37`
  - in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json) constructs int-pow-doubles: INTEGER and BIGINT powers are doubles, past 64 bits a large double, `0 ** -1` is `inf`; nothing raises (rows int.pow overflow i32, on_domain_error i64)
- 2026-11-21, probe, by D71 session (power is strict), duckdb 2.0.0 Python package
  - `SELECT power(NULL::DOUBLE, 0), power(NULL::BIGINT, 0), NULL::DOUBLE ** 0` gives `NULL, NULL, NULL: a NULL base with a zero exponent is NULL, not 1 (D71)`


# decimals


## duckdb-coerce-int-decimal: An integer against a decimal is cast to the decimal's width, and raises where it does not fit


Engine: duckdb 2.0.0; area: decimals; status: open; evidence: probe.


Verdict: an integer next to a DECIMAL is cast to the common DECIMAL(38, s) type; a value too wide for it raises

A comparison or `+` of an integer and a decimal casts the integer to a DECIMAL wide enough for the decimal's scale: `BIGINT + DECIMAL(18,3)` is `DECIMAL(23,3)`, `INTEGER + DECIMAL(18,3)` is `DECIMAL(19,3)`, `TINYINT + DECIMAL(3,2)` is `DECIMAL(6,2)`, `INTEGER + DECIMAL(38,37)` is `DECIMAL(38,37)`. Where the integer has more digits than `38 - s`, the cast raises: `9223372036854775807::BIGINT = 1::DECIMAL(38,30)` and `9007199254740993::BIGINT + 1.5::DECIMAL(38,30)` raise `Could not cast value ... to DECIMAL(38,30)`, while `5::INTEGER < 5.5::DECIMAL(38,37)` is true. Two decimals of 38 digits behave alike: `1000000000000000000000000000::DECIMAL(28,0) + 1.5::DECIMAL(38,10)` is exact, with 31 integer digits it raises. A decimal against a double is a double.

The docs are silent on the common type: a docs gap (see duckdb-decimal-compare-scale for two decimals).

The reference: The reference compares and adds the exact values. A comparison of an integer with a decimal is written through [Dialect.decimal_compare](../reference/sql.Dialect.md#sverify.sql.Dialect.decimal_compare), which treats an integer as scale 0 and compares as integers, so no cast runs. The lift writes no cast for a decimal operation (`i32 + d18_3`, `d18_3 + d38_10` plan with 0 casts), so the SQL of `+` and `-` leaves the common-type cast to DuckDB, which raises on a wide operand. The model checks the result only, which misses a cancelling sum: see `duckdb-decimal-addsub-operand-cast`. No test compares the two at the digit limits yet.

Options: `implicit_casts`.

Constructs: `=`, `<`, `+`, `CAST`.

See: issues [\#1484](https://github.com/AlexanderNenninger/substrait-lean/issues/1484).

Provenance:

- 2026-11-19, probe, by sverify_dev.probe observations (duckdb 2.0.0, Python, macOS arm64; session claude/duckdb-coercions, \#1484 census): `python -m sverify_dev.probe --observations` records each query as it comes.
  - probe `coerce-int-decimal-compare-raise` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `coerce-int-decimal-compare-ok` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `coerce-int-decimal-arith-types` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `coerce-int-decimal-arith-raise` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `coerce-decimal-digits-limit` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `coerce-decimal-digits-limit-raise` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `coerce-int-double-compare` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
- 2026-11-19, manual-repro, by session claude/duckdb-coercions (sverify.sql_lift.lift, semantics="duckdb", on origin/main b28e14ff): `lift("SELECT i32 + d18_3 ...")` and `d18_3 + d38_10`, `d38_0 + i64`, `d18_3 = i64` plan with 0 casts; the output types match DuckDB's (19,3), (38,10), (38,0). `i32 BETWEEN 0.5 AND 2` plans an INT32 against a decimal literal without a cast.


## duckdb-decimal-addsub-operand-cast: Decimal + and - cast each operand to the result type and raise there, also where the exact sum fits


Engine: duckdb 2.0.0; area: decimals; status: fixed; evidence: probe.


Verdict: `DECIMAL(38,0) + DECIMAL(38,10)` casts the first operand to `DECIMAL(38,10)` and raises when it has more than 28 integer digits, though `a + b` may fit

`ResolveDecimalArithmeticTypes` gives `+` and `-` the type `DECIMAL(max(pᵢ - sᵢ) + max s + 1, max s)`, capped at 38 digits, and casts every operand to it. With `a DECIMAL(38,0) = 10^28` and `b DECIMAL(38,10) = -0.0000000001` the result is `DECIMAL(38,10)`; `a + b`, and `a - b` with `b = 0.0000000001`, raise `Casting value "10000000000000000000000000000" to type DECIMAL(38,10) failed`, although the exact sum, 9999999999999999999999999999.9999999999, has 38 digits. It can happen only where the precision is capped and the scales differ: an operand with `pᵢ + (s - sᵢ) > 38`. Large operands that do not cancel raise in any model.

The reference: The model checks the result only: `Parse.decimalCall` upscales both operands as exact integers and wraps the sum in `UnFn.decimal p s`, so it returns the exact value and reports no overflow where DuckDB raises (#1498's shape for `+` and `-`). D56 checks the operand: `Parse.decimalCall` wraps an operand with `pᵢ + (s - sᵢ) > 38` in `UnFn.decimal 38 s`, so the reference raises where DuckDB does, and the inferred precondition is `|a| < 10^(38 - s)`. Explicit casts in the writer would not help, since DuckDB raises on the cast written or implied.

Options: `implicit_casts`.

Constructs: `+`, `-`.

See: upstream ledger [ST-18](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/spec-gaps.md#ST-18); issues [\#1484](https://github.com/AlexanderNenninger/substrait-lean/issues/1484).

Provenance:

- 2026-11-19, probe, by sverify_dev.probe observations (duckdb 2.0.0, Python, macOS arm64; session claude/duckdb-coercions, \#1484 census): `python -m sverify_dev.probe --observations` records each query as it comes.
  - probe `coerce-decimal-cancel-type` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `coerce-decimal-cancel-raise` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `coerce-decimal-cancel-sub-raise` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `coerce-decimal-digits-limit` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `coerce-decimal-digits-limit-raise` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `coerce-int-decimal-arith-raise` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
- 2026-11-19, source-reading, by session claude/duckdb-coercions (DuckDB v2.0.0 source)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/arithmetic.cpp#L328-L362> `DecimalArithmeticResultType`: width `max(scale + width-over-scale, width) + 1`, capped at 38 with `check_overflow`
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/arithmetic.cpp#L365-L388> `ResolveDecimalArithmeticTypes`: "we cast all input types to the specified type"


## duckdb-decimal-arith: Decimal result types: its own, capped at 18 digits while the operands fit 64 bits; rescaling rounds half away from zero


Engine: duckdb 2.0.0; area: decimals; status: shimmed; evidence: probe.


Verdict: `decimal_rescale: TIE_AWAY_FROM_ZERO` native; result types its own, compensated

`+` and `-` give `DECIMAL(max(p₁−s₁, p₂−s₂) + max(s₁, s₂) + 1, max(s₁, s₂))`, at most 38 digits: `DECIMAL(18,2) + DECIMAL(18,2)` is `DECIMAL(19,2)`, `DECIMAL(38,0) + DECIMAL(38,0)` stays `DECIMAL(38,0)` and raises past 38 digits (`Overflow in addition of DECIMAL(38)`).

`*` gives `DECIMAL(p₁ + p₂, s₁ + s₂)`, but where both operands fit 64 bits (`p ≤ 18`) and the sum of the precisions does not, the result is capped at `DECIMAL(18, s₁ + s₂)` and raises when a value needs more: `DECIMAL(10,2) * DECIMAL(10,2)` is `DECIMAL(18,4)`, and `9999999999999.99 * 9999999999999.99` (`DECIMAL(15,2)`) raises `Overflow in multiplication of DECIMAL(18)`. Wider operands give up to `DECIMAL(38, s₁ + s₂)` (`DECIMAL(20,10) * DECIMAL(20,10)` is `DECIMAL(38,20)`); a scale above 38 raises (`Needed scale 74 …`).

`/` of decimals is a `DOUBLE` (`1.00 / 8` is 0.125, `10 / 3` is 3.3333333333333335). `sum` is `DECIMAL(38, s)` and raises past 38 digits (`Overflow in SUM of DECIMAL`); `avg` is a `DOUBLE`; `min` keeps the type; `round(x, d)` is `DECIMAL(p, d)`.

Every drop of decimal places rounds half away from zero: a cast to a smaller scale (1.25 → 1.3, -1.25 → -1.3, 0.125 → 0.13, ±2.5 → ±3), `round` (±2.5 → ±3, ±1.25 → ±1.3 at one digit), a cast to an integer (±2.5 → ±3, 3.5 → 4) and a cast of a double to a decimal (0.625 → 0.63, -0.125 → -0.13, 2.675 → 2.68: the double just below 2.675 is scaled in doubles first).

The docs are silent on the result widths, the 18-digit cap of `*` and the tie rule of `round`, of a cast to a smaller scale and of a double to a DECIMAL: a docs gap. No upstream test pins the double-to-DECIMAL tie; it may change between versions.

The writer's rendering of a decimal product ([Dialect.decimal_arith](../reference/sql.Dialect.md#sverify.sql.Dialect.decimal_arith)) casts the left operand to `DECIMAL(38, s)` first and the product to the plan's type, so that DuckDB's own result type cannot overflow before the reference's.

The reference: The reference's types are the YAML's: `+`, `-` as DuckDB's; `×` is `DECIMAL(p₁ + p₂ + 1, s₁ + s₂)` up to 38 digits, exact; `/` refused; `SUM` is `DECIMAL(min(38, p + 10), s)`, `AVG` a `DECIMAL(min(38, p + 4), s + 4)` rounded half away from zero (reference-semantics.md, Decimals). A result past its precision raises in both.

`decimal_rescale` is `TIE_AWAY_FROM_ZERO`, DuckDB's own. Decimal to integer truncates in the reference. The translation compensates for the rest (engine-profiles.md, Decimals (#27)): a cast to the plan's type around each operation, the left operand of `×` cast to `DECIMAL(38, s)`, `TRUNC` before a cast to an integer, `SUM` cast to `p + 10` digits, `AVG` as `SUM` and `COUNT` in `HUGEINT`. Double to decimal is `round(x · 10ˢ)` in doubles, half away from zero, as DuckDB's (2.675 → 2.68).

ST-8 records that Substrait leaves this rounding open.

Options: `decimal_result_type`, `decimal_rescale`, `raise_set`, `overflow`.

Rows of the choice tables: `dec.arith` `overflow` (decimal); `dec.arith` `decimal_rescale` (decimal); `cast.dec` `decimal_rescale` (decimal, fp64).

Constructs: `+`, `-`, `*`, `/`, `CAST`, `round`, `sum`, `avg`.

See: upstream ledger [IB-6](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/upstream-bugs.md#IB-6), [ST-8](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/spec-gaps.md#ST-8); issues [\#27](https://github.com/AlexanderNenninger/substrait-lean/issues/27), [\#2824](https://github.com/AlexanderNenninger/substrait-lean/issues/2824).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe observations (duckdb 2.0.0, Python, macOS arm64; session duckdb-characterization-gaps): `python -m sverify_dev.probe --observations` runs each query on a fresh connection under `TimeZone = 'UTC'` (or its own setup) and records the rows as they come; `tests/test_probe.py::test_observations_are_current` checks they are current.
  - probe `dec-result-types` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `dec-aggregate-types` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `dec-multiply-18` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `dec-multiply-scale-38` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `dec-add-overflow` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `dec-sum-overflow` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `dec-rescale` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `dec-round` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `dec-to-int` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `dec-from-double` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `dec-divide` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/src/function/scalar/operator/arithmetic.cpp> BindDecimalMultiply: a result over 18 digits from operands of 18 or fewer is capped at 18 (lines 1045-1048)
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/src/common/types/decimal.cpp>
- 2026-11-04, source-reading, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/arithmetic.cpp#L328-L361> +/- result: max integer digits + max scale + 1, capped at 38 with overflow check
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/arithmetic.cpp#L1022-L1056> \* result: p1+p2, s1+s2; scale \> 38 raises; capped at 18 when both inputs fit int64
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/common/operator/cast_operators.cpp#L2908-L2921> double to DECIMAL: round(input \* 10^scale), C round, half away from zero
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/math/numeric.cpp#L977-L987> round: RoundHalfAwayFromZero, std::round
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/data_types/numeric.html> width limit 38 and overflow error stated; result widths, the 18 cap and the round tie rule unstated
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/types/decimal/decimal_overflow.test#L52-L62> DECIMAL(18,1) \* DECIMAL(2,0) past 18 digits → Overflow in multiplication of DECIMAL
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/numeric/test_round.test#L65-L78> round half away from zero for DECIMAL and DOUBLE
- 2026-11-20, probe, by features-m4 session (#322), duckdb 2.0.0, Python 3.12, macOS arm64
  - `SELECT CAST(2.5::DECIMAL(3,1) AS BIGINT), CAST(-2.5::DECIMAL(3,1) AS BIGINT), CAST(1.25::DECIMAL(4,2) AS DECIMAL(4,1)), CAST(-0.125::DECIMAL(4,3) AS DECIMAL(4,2))` gives `3, -3, 1.3, -0.13`
  - in [`engines/duckdb/probes/decimal_rescale.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/decimal_rescale.py) 12300 random cases, 0 mismatches: CAST(dec AS DECIMAL(p,t)) for t \< s and CAST(dec AS BIGINT), p up to 38 and shapes (4,3) to (38,38): every result is half away from zero, as `ROUND_HALF_UP`. The SQL lift reads a decimal cast to an integer as the rescale to scale 0 and the exact cast.
- 2026-11-23, probe, by session Types and casts (ruling 278, \#2523), duckdb 2.0.1, Python 3.12, macOS arm64
  - in [`engines/duckdb/probes/double_to_decimal.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/double_to_decimal.py) Exact ties: CAST(x::DOUBLE AS DECIMAL(3,2)) of 0.125, -0.125 and 0.375 is 0.13, -0.13 and 0.38; to DECIMAL(2,0), 2.5, -2.5 and 3.5 are 3, -3 and 4; ±(2^51 + 0.5) to DECIMAL(17,0) is ±2251799813685249. The same values as decimals, rescaled to the same scale, round the same way: half away from zero.
  - in [`engines/duckdb/probes/double_to_decimal_near_ties.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/double_to_decimal_near_ties.py) Near-ties: -2.675 and 2.675 to DECIMAL(4,2) are -2.68 and 2.68; 1.005 and 0.285 to DECIMAL(3,2) are 1.00 and 0.28; 8.345 to DECIMAL(4,2) is 8.35: the double product x · 10^s is rounded, as the reference's `FloatCode.toDecimal?`. `Profile.duckdb`'s cast is the reference's, so the lowering's native entry stays proved.
- 2026-12-05, probe, by session quantile-2983 (#2824, ruling 314)
  - in [`engines/duckdb/tests/test_duckdb_renderings.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/tests/test_duckdb_renderings.py) test_a_decimal_product_past_64_bits: DECIMAL(15, 2) products up to 9999999999999.99 squared equal the reference.


## duckdb-decimal-compare-scale: A comparison of decimals of different scales casts both sides to one DECIMAL(38, s) and raises on a value that does not fit


Engine: duckdb 2.0.0; area: decimals; status: shimmed; evidence: probe.


Verdict: `overflow: ERROR` native; the writer does not emit the native comparison across scales

`DECIMAL(38,0) > DECIMAL(38,10)` casts both sides to `DECIMAL(38,10)`, the larger scale at 38 digits. A value with more than `38 - s` integer digits does not fit: `99999999999999999999999999999999999999::DECIMAL(38,0) > 1.5::DECIMAL(38,10)` raises `Conversion Error: Casting value ... to type DECIMAL(38,10) failed: value is out of range!`, for `=` as for `>`. Values that fit compare exactly (`1.5 > 1` and `1 = 1.0` are true).

The docs are silent on the common type of a comparison across scales: a docs gap.

The writer's rendering (`DuckDBDialect.decimal_compare`) of `=` and `<` between decimals, or a decimal and an integer, of different scales compares unscaled integers, the finer side divided by the scale gap with its remainder, so it casts neither side to the other's type.

The reference: The reference compares the exact values, with no issue (D31 does not apply: decimals have one representation). DuckDB's own comparison raises where the common type does not fit, so the writer does not emit it across scales (below).

The DuckDB writer does not emit the native comparison across scales: [Dialect.decimal_compare](../reference/sql.Dialect.md#sverify.sql.Dialect.decimal_compare) brings both sides to integers (the integer part times `10ˢ` plus the fraction times `10ˢ`, in `HUGEINT`) and compares those with floor division, so no implicit cast runs (#1498).

Options: `overflow`.

Rows of the choice tables: `dec.arith` `overflow` (decimal).

Constructs: `=`, `<`, `>`, `CAST`.

See: issues [\#1498](https://github.com/AlexanderNenninger/substrait-lean/issues/1498), [\#2824](https://github.com/AlexanderNenninger/substrait-lean/issues/2824).

Provenance:

- 2026-11-17, probe, by sverify_dev.probe observations (duckdb 2.0.0, Python, macOS arm64; \#1498): `python -m sverify_dev.probe --observations` runs each query on a fresh connection and records the rows or the error as they come; `tests/test_probe.py::test_observations_are_current` checks they are current.
  - probe `dec-compare-scale-ok` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `dec-compare-scale-raise` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `dec-compare-scale-raise-eq` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
- 2026-12-05, probe, by session quantile-2983 (#2824, ruling 314)
  - in [`engines/duckdb/tests/test_duckdb_renderings.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/tests/test_duckdb_renderings.py) test_decimals_of_different_scales_compare_past_what_one_cast_holds: 38 nines of either sign at scale 0 against scale 10, with =, \<, \>, \<=, \>= both ways and NULLs, equal the reference.


## duckdb-decimal-div-rendering: [decimal_div](../reference/sql.Dialect.md#sverify.sql.Dialect.decimal_div): a decimal by an integer in HUGEINT steps, rounded half away from zero


Engine: duckdb 2.0.1; area: decimals; status: shimmed; evidence: probe.


Verdict: The rendering gives `roundDivInt?` of the unscaled values on every edge class probed, steps of up to 19 places and dividends of up to 38 digits; the writer refuses a wider step or divisor

What `DuckDBDialect.decimal_div` writes for `BinFn.ddiv` (a decimal `AVG`, and `sverify_decimal_div`): the dividend's unscaled integer `u` as a HUGEINT (`_unscaled`, without a product past 38 digits), the divisor `n` as a HUGEINT, and the magnitude `(|u| // |n|)·f + ((|u| % |n|)·f + |n| // 2) // |n|` with `f = 10ᵏ` the scale step, which is `⌊(2·|u|·f + |n|) / 2|n|⌋`; the sign from the operands' signs, NULL for a zero divisor.

With a divisor of at most 64 bits, `r·f + |n|/2` stays below `2⁶³·10¹⁹`, within a HUGEINT, for every step of up to 19 places; `q·f` fits wherever the result does. The writer refuses a step of more than 19 places, and a decimal divisor of more than 18 digits (`_Writer.decimal`).

Before \#2824 the tail was `(2·r·f + |n|) // 2|n|`: it overflowed a HUGEINT at a step of 19 places with a 64-bit divisor, and at any step with a decimal divisor near 10³⁸, on plans the reference evaluates; and a result at scale 38 wrote a `DECIMAL(39, 38)` literal, which DuckDB's binder rejects.

The reference: `BinFn.ddiv`: `roundDivInt?` of the unscaled operands (`core/Sverify/Core/Expr.lean`), NULL for a zero divisor.

Constructs: `HUGEINT`, `//`, `%`, `ABS`, `CASE`, `TRUNC`, `CAST AS DECIMAL`.

See: issues [\#2824](https://github.com/AlexanderNenninger/substrait-lean/issues/2824).

Provenance:

- 2026-11-29, probe, by session templates-opus (#2824, ruling 314): DuckDB 2.0.1 (Python), macOS arm64.
  - in [`engines/duckdb/tests/test_duckdb_decimal_div.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/tests/test_duckdb_decimal_div.py) Six (precision, scale, result) shapes up to 38 digits and steps of 0, 4 and 19 places; dividends 0, ±1, ±5, 3, -9, 10^(p-1) + 1, ±(10^p - 1) and the largest remainder of each divisor; divisors ±1, ±2, 3, -7, 0, 10^18 + 1 and the bounds of 64 bits; every quotient is roundDivInt?'s. On main's writer five of its nine tests fail.


## duckdb-decimal-int-literal-digits: An integer literal next to a decimal counts as INTEGER (10 digits), or BIGINT (19) where it needs it; `*` stays at 18 digits when both operands fit 18


Engine: duckdb 2.0.1; area: decimals; status: decided; evidence: probe.


Verdict: the literal's digits are its integer type's: 10 for 1 or 100, 19 for 2147483648

An integer literal beside a decimal is typed as the narrowest of INTEGER and BIGINT that holds it, and that integer type counts as DECIMAL(10,0) or DECIMAL(19,0) in the decimal rule: for `d DECIMAL(15,2)`, `1 - d` and `d - 1` are DECIMAL(16,2) (`1::INTEGER - d` too), `1::BIGINT - d` and `d + 2147483648` DECIMAL(22,2). For `e DECIMAL(5,2)`, `1 - e` is DECIMAL(13,2): the literal counts 10 digits, not its own one.

`*` adds the precisions, but where both operands have at most 18 digits the result stays at DECIMAL(18, s₁+s₂) and raises past it: `d * 1`, `100 * d` are DECIMAL(18,2), `d * (1 - d)` DECIMAL(18,4), which raises `Overflow in multiplication of DECIMAL(18)` for d = -9999999999999.99. `e * 100` is DECIMAL(15,2) and `e * e` DECIMAL(10,4) (the sums, under 18).

A literal with a point is a decimal of its own digits: `d - 1.5` is DECIMAL(16,2), `e - 1.5` DECIMAL(6,2).

The reference: D79 (ruling 336): the reference types a decimal `+`, `-`, `*` and `%` with an integer literal counted at its own digits, DECIMAL(max(1, digits \|v\|), 0), and any other integer operand as DECIMAL(19,0). For `d DECIMAL(15,2)`, `1 - d` is DECIMAL(16,2), `100 * d` DECIMAL(19,2), `d * (1 - d)` DECIMAL(32,4) and `d - 1.5` DECIMAL(16,2), from the Ibis producer and the SQL lift alike. Each writer casts to the plan's type, so the values agree where the plan's type holds them. Spark's writer casts every integer constant to BIGINT, a DECIMAL(20,0) there (`CAST(1 AS BIGINT) - d`), and its refusals read that type.

Options: `decimal_result_type`.

Constructs: `+`, `-`, `*`.

Provenance:

- 2026-11-29, probe, by lift audit session (duckdb 2.0.1, Python, macOS arm64)
  - in [`engines/duckdb/probes/decimal_int_literal_digits.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/decimal_int_literal_digits.py)
  - `1 - d` gives `DECIMAL(16,2) [Decimal('-11.34'), Decimal('10000000000000.99')]`
  - `d * (1 - d)` gives `OutOfRangeException: Out of Range Error: Overflow in multiplication of DECIMAL(18) (-999999999999999 * 1000000000000099). You might`
  - `100 * d` gives `DECIMAL(18,2) [Decimal('1234.00'), Decimal('-999999999999999.00')]`
  - `d - 1.5` gives `DECIMAL(16,2) [Decimal('10.84'), Decimal('-10000000000001.49')]`
  - `1 - e` gives `DECIMAL(13,2) [Decimal('-0.50'), None]`
  - `e * 100` gives `DECIMAL(15,2) [Decimal('150.00'), None]`
  - `e - 1.5` gives `DECIMAL(6,2) [Decimal('0.00'), None]`
  - `d * 1` gives `DECIMAL(18,2) [Decimal('12.34'), Decimal('-9999999999999.99')]`
  - `e * e` gives `DECIMAL(10,4) [Decimal('2.2500'), None]`
  - `d + 2147483648` gives `DECIMAL(22,2) [Decimal('2147483660.34'), Decimal('-9997852516351.99')]`
  - `1::INTEGER - d` gives `DECIMAL(16,2) [Decimal('-11.34'), Decimal('10000000000000.99')]`
  - `1::BIGINT - d` gives `DECIMAL(22,2) [Decimal('-11.34'), Decimal('10000000000000.99')]`


## duckdb-decimal-modulus: Decimal `%`: truncated, the dividend's sign; the operands' common decimal type, a DOUBLE past 38 digits; raises by zero


Engine: duckdb 2.0.0; area: decimals; status: shimmed; evidence: probe.


Verdict: truncated remainder, native; result type its own (compensated by a cast); a zero divisor raises as in the reference

`a % b` of two decimals is exact and takes the dividend's sign: `7.50 % 2.0` is 1.50, `-7.50 % 2.0` and `-7.50 % -2.0` are -1.50, `7.50 % -2.0` is 1.50 (the truncated remainder, `division_type` TRUNCATE).

The result type is the operands' common decimal type, `DECIMAL(max(p₁−s₁, p₂−s₂) + max(s₁, s₂), max(s₁, s₂))`: `DECIMAL(10,2) % DECIMAL(5,1)` is `DECIMAL(10,2)`, `DECIMAL(10,3) % DECIMAL(3,1)` is `DECIMAL(10,3)`, `DECIMAL(28,6) % DECIMAL(28,6)` is `DECIMAL(28,6)`, and `DECIMAL(10,1) % INTEGER` is `DECIMAL(11,1)`. Where that sum exceeds 38 the result is a `DOUBLE` (exactly: `DECIMAL(37,9) % DECIMAL(10,10)` is `DECIMAL(38,10)`, `DECIMAL(38,9) % DECIMAL(10,10)` a `DOUBLE`) (`DECIMAL(38,36) % DECIMAL(38,0)` gives 1.1234567890123457), so the operand check of D56 does not apply: DuckDB neither raises nor stays exact there.

A zero divisor raises `Division by zero in expression` unless `error_on_division_by_zero` is off; a NULL operand gives NULL.

The reference: D62 (ruling 181): `a % b` on decimals is the truncated remainder of the two values at scale max(s₁, s₂): it takes the dividend's sign, its type is DECIMAL(min(p₁−s₁, p₂−s₂) + max(s₁, s₂), max(s₁, s₂)), a NULL operand gives NULL, and a zero divisor raises (`Issue.divByZero`, as `imod`). The reference's type is narrower than DuckDB's (`DECIMAL(10,2) % DECIMAL(5,1)` is DECIMAL(6,2)); the value is the same, and the translation casts to the plan's type.

Options: `decimal_result_type`, `division_type`, `on_division_by_zero`.

Rows of the choice tables: `dec.mod` `on_division_by_zero` (decimal); `dec.mod` `division_type` (decimal).

Constructs: `%`.

Provenance:

- 2026-11-20, manual-repro, by lift-dates session (duckdb 2.0.0, Python, macOS arm64)
  - `select typeof(a%b), a%b from (select 7.50::decimal(10,2) a, 2.0::decimal(5,1) b)` gives `[('DECIMAL(10,2)', Decimal('1.50'))]`
  - `select (-7.50::decimal(10,2)) % 2.0::decimal(5,1), 7.50::decimal(10,2) % (-2.0::decimal(5,1)), (-7.50::decimal(10,2)) % (-2.0::decimal(5,1))` gives `-1.50, 1.50, -1.50`
  - `select 7.50::decimal(10,2) % 0.0::decimal(5,1)` gives `Invalid Input Error: Division by zero in expression (7.50 % 0.00)`
  - `select 7.50::decimal(10,2) % NULL::decimal(5,1), NULL::decimal(10,2) % 2.0::decimal(5,1)` gives `(None, None)`
  - `select typeof(a%b), a%b from (select 1234567.123::decimal(10,3) a, 3.7::decimal(3,1) b)` gives `('DECIMAL(10,3)', Decimal('2.923'))`
  - `select typeof(a%b), a%b from (select 99999999999999999999999999999999999999::decimal(38,0) a, 7::decimal(38,0) b)` gives `('DECIMAL(38,0)', Decimal('1'))`
  - `select typeof(a%b), a%b from (select 1.123456789012345678901234567890123456::decimal(38,36) a, 3::decimal(38,0) b)` gives `('DOUBLE', 1.1234567890123457)`
  - `select typeof(a%b), a%b from (select 12345.678901::decimal(28,6) a, 7.5::decimal(28,6) b)` gives `('DECIMAL(28,6)', Decimal('0.678901'))`
  - `select typeof(a%b), a%b from (select 7.5::decimal(10,1) a, 2::integer b)` gives `('DECIMAL(11,1)', Decimal('1.5'))`
  - `select typeof(x%y), x%y from (select 1::decimal(37,9) x, 0.5::decimal(10,10) y)` gives `('DECIMAL(38,10)', Decimal('0E-10')) -- max(p₁−s₁, p₂−s₂) + max(s₁, s₂) = 38`
  - `select typeof(x%y), x%y from (select 1::decimal(38,9) x, 0.5::decimal(10,10) y)` gives `('DOUBLE', 0.0) -- the same bound is 39`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 11 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-decimal-modulus


## duckdb-decimal-trunc: `trunc(x)` of a decimal: exact, toward zero, a `DECIMAL(p', 0)` for every type


Engine: duckdb 2.0.1; area: decimals; status: open; evidence: probe.


Verdict: `trunc` of a decimal is the truncated integer at scale 0, never a DOUBLE; `CAST(trunc(x) AS HUGEINT)` is exact on 38 digits

`trunc(x)` of a `DECIMAL(p, s)` is `x` truncated toward zero, as a decimal of scale 0, for every one of the 779 types (1 ≤ p ≤ 38, 0 ≤ s ≤ p): 38 result types `DECIMAL(p', 0)`, never a DOUBLE, `DECIMAL(38,38)` included, where `x % 1` falls back to DOUBLE (duckdb-decimal-modulus). `trunc` of `0.99…9` (38 nines) at `DECIMAL(38,38)` is `0`.

`CAST(trunc(x) AS HUGEINT)` is the truncated integer, exactly, at ±0.5, ±1.5, ±2.5, -0.0 and each type's largest and smallest values, and NULL for NULL: 38 digits fit a HUGEINT, so the cast never raises.

The reference: `dtrunc k` (`UnFn.dtrunc`) is the unscaled value divided by 10^k, truncating toward zero. The lowering's template `dtrunc k (dsub x (dmod x 10^k))` (ruling 284, as amended) is rendered as `CAST(trunc(x) AS HUGEINT)`: `trunc(x)` is `x - x tmod 1` at every scale, and DuckDB's own cast of a decimal to an integer rounds half away from zero (duckdb-R9), which keeps an integer.

Options: [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int).

Rows of the choice tables: `cast.num` [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) (any; evidence probe).

Constructs: `trunc`, `CAST(… AS HUGEINT)`.

Provenance:

- 2026-11-28, probe, by \#2572 session (duckdb 2.0.1, Python, 7 410 cases over 779 types): For every DECIMAL(p, s): typeof(trunc(x)) (a DECIMAL(p', 0) for each, 38 kinds), and CAST(trunc(x) AS HUGEINT) at ±0.5, ±1.5, ±2.5, -0.0, the largest and smallest values of the type, and NULL, against Python's ROUND_DOWN: 0 mismatches.
  - in [`engines/duckdb/probes/decimal_trunc.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/decimal_trunc.py)


# doubles


## duckdb-R12: `fp32`


Engine: duckdb 2.0.0; area: doubles; status: fixed; evidence: probe.


Verdict: fixed (#208): `fp32` arithmetic refused until modelled

DuckDB's `FLOAT` is 32 bits (native): `inf`, and `1e308::FLOAT` fails to convert.

The reference: Substrait: `fp32` and `fp64` are distinct types with their own impls.

Lean: one double kind, so `2e38::FLOAT / 0.1` was `2e39`. A deviation of width (principle 3). Fixed (#208) by refusing what is not modelled: arithmetic on `FLOAT` values (`+ - * /`, `sqrt`, …) and casts to `FLOAT` round to 32 bits, so they are refused ("cast them to DOUBLE first"). Reading a `FLOAT`, comparing it, and widening it to `DOUBLE` (`UnFn.widen`) are exact, as is a `FLOAT` literal, which is the single-precision value of its digits. Modelling binary32 arithmetic is left for later.

Options: `fp32`.

Rows of the choice tables: `fp32` (fp32).

Constructs: `FLOAT`, `+`, `-`, `*`, `/`, `sqrt`, `CAST`.

See: about 5 entries of the replay ledger; issues [\#208](https://github.com/AlexanderNenninger/substrait-lean/issues/208).

Provenance:

- 2026-11-01, replay, by sverify_dev.slt on DataFusion 51's plans (commit 7dbf2f7)
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/overflow/double_float_overflow.test> line 43
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/cast/double_float_cast.test>
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/overflow/test_numeric_overflow.test> line 11
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/optimizer/expression/test_float_identity.test> line 123
  - in [`engines/duckdb/replay/overflow.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/overflow.json)
- 2026-11-02, source-reading, by commit cc1f880 (#208): FLOAT arithmetic is refused until binary32 is modelled.
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what the fact states.
  - `SELECT typeof(1.5::FLOAT), 'inf'::FLOAT, 3.4028234663852886e38::FLOAT` gives `[('FLOAT', inf, 3.4028234663852886e+38)]` in [`engines/duckdb/probes/facts_2_0_1.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_2_0_1.py)
  - `SELECT 1e308::FLOAT` gives `ConversionException: Conversion Error: Type DOUBLE with value 1e+308 can't be cast because the value is out of range for the destination type FLOAT` in [`engines/duckdb/probes/facts_2_0_1.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_2_0_1.py)


## duckdb-R14: `-0.0` and `0.0`


Engine: duckdb 2.0.0; area: doubles; status: decided; evidence: probe.


Verdict: decided: values raw; one zero at every identity boundary; no shim

DuckDB keeps `-0.0` through `ORDER BY` and sorts it as a peer of `0.0`: both zeros get the same sort key, so the next key or the input order decides. `1.0 / -0.0 = -inf` natively. (Corrected 2026-11-04: this said `-0.0` sorts before `0.0`; the cited test sorts by `v, id`, so `id` broke the tie.)

sverify's SQL prints raw values and no canon (D31, \#1461): DuckDB's `=`, `<`, hashing and sort keys read the zeros as one.

Round 4 (probes): `ORDER BY v` alone keeps the zeros in their input order, both signs kept: -0.0, 0.0, -0.0 and 0.0, -0.0, 0.0 come out as they went in, ascending and descending, for DOUBLE and FLOAT. So they are peers.

The docs are silent on how `ORDER BY` treats `-0.0`, NaN and ties: a docs gap. No upstream test pins that the two zeros are peers; it may change between versions.

The reference: Substrait: `fp64` is IEEE. The spec says nothing about grouping or ordering `-0.0`.

Lean: the reference is IEEE on the full code set (D31's correction, 2026-11-09): `1.0 / -0.0` raises as `1.0 / 0.0` does (D36), and under `on_division_by_zero = IEEE` (D39, `BinFn.fdivIeee`) it is `-inf`, as DuckDB gives. Values stay raw; `-0.0` equals `0.0` at the identity boundaries.

Options: `zero_sign`, `nan_zero_grouping`.

Rows of the choice tables: `fp.div` `zero_sign` (fp64; evidence engine_test).

Constructs: `ORDER BY`, `/`, `-0.0`.

See: upstream ledger [ST-4](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/spec-gaps.md#ST-4); about 2 entries of the replay ledger; issues [\#209](https://github.com/AlexanderNenninger/substrait-lean/issues/209); pull requests [\#89](https://github.com/AlexanderNenninger/substrait-lean/pull/89).

Provenance:

- 2026-11-01, replay, by sverify_dev.slt on DataFusion 51's plans (commit 7dbf2f7)
  - `SELECT v, 1.0 / v FROM zero_probe ORDER BY v, id;` <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/order/order_by_negative_zero.test> line 28
  - in [`engines/duckdb/replay/order.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/order.json)
- 2026-11-02, source-reading, by commit 5b168e0 (#209): Decided: one zero.
- 2026-11-04, source-reading, by characterization pipeline round 2 (doubles, aggregates): Contradicts the earlier reading that -0.0 sorts first; the description is corrected. A probe of ORDER BY v alone, with -0.0 after 0.0 in the input, is on the probe round's list.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/include/duckdb/common/radix.hpp#L49-L160> EncodeFloat/EncodeDouble give -0.0 and 0.0 the same key
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/common/sort/sort.cpp#L79-L86> FLOAT/DOUBLE columns carried separately to keep their sign
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/order/order_by_negative_zero.test#L28> orders by v, id with -0.0 at id 1: the tie is broken by id
- 2026-11-04, probe, by characterization pipeline round 4 (probes; duckdb 2.0.0, Python, macOS arm64): `python -m sverify_dev.probe --observations --write` runs each query on a fresh connection under `TimeZone = 'UTC'` (or its own setup) and records the rows or the error as they come; `tests/test_probe.py::test_observations_are_current` checks they are current. Confirms round 2's correction: `ORDER BY v` alone leaves the zeros in their input order.
  - probe `zero-order-negative-first` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `zero-order-positive-first` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `zero-order-desc` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `zero-order-float` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/query_syntax/orderby.html> silent on -0.0, NaN and the order of ties
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/order/order_by_negative_zero.test#L8-L32> signbit kept through ORDER BY v, id; the peer order of the zeros is not pinned


## duckdb-R15-atan2: `atan2(0, 0)`


Engine: duckdb 2.0.0; area: doubles; status: shimmed; evidence: probe.


Verdict: no option matches: 0, where the reference raises

`atan2(0.0, 0.0)` is 0. With signed zeros it is C's `std::atan2`, which `ieee_floating_point_ops` does not change: `atan2(-0.0::DOUBLE, -0.0::DOUBLE)` is -π (-3.141592653589793). sverify's SQL normalizes `-0.0` to `0.0` on every read (duckdb-R14). (Corrected 2026-11-04: this said `atan2(0, 0)` is 0 for every zero.)

With `ieee_floating_point_ops` off, a zero divisor of doubles raises, and so do the elementary functions outside their domains (as the reference does), and `power(0, negative)` raises; the NaN of `inf - inf`, `0 * inf` and `inf / inf`, `atan2(0, 0)` and the shifts are unchanged.

The docs are silent on `atan2` of zeros: a docs gap. No upstream test pins this; it may change between versions.

The reference: `atan2(0, 0)` raises.

Options: `on_domain_error`, `round_zero_sign`.

Rows of the choice tables: `fp.atan2` `on_domain_error` (fp64); `fp.atan2` `round_zero_sign` (fp64, fp32; evidence probe).

Constructs: `atan2`.

Settings: `{"error_on_division_by_zero": [true, false], "ieee_floating_point_ops": [true, false]}`.

See: upstream ledger [ST-2](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/spec-gaps.md#ST-2); issues [\#242](https://github.com/AlexanderNenninger/substrait-lean/issues/242).

Provenance:

- 2026-11-02, probe, by sverify_dev.probe (#242, commit d5efa18): `sverify_dev.probe` runs the function at each signature on edge cases (0, ±1, ±2, 3, ±7, the 64-bit bounds, 0.5, ±2.5, 1e308, ±inf, NaN, NULL), one row at a time from columns, under every combination of `error_on_division_by_zero` and `ieee_floating_point_ops`. Lean evaluates the Substrait call on the same rows once per candidate value of its option (`substrait-check --outcomes`), and the candidates whose outcomes all match are DuckDB's options. No input is -0.0 (duckdb-R14).
  - probe `atan2(DOUBLE, DOUBLE)` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
- 2026-11-04, source-reading, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/math/numeric.cpp#L1956-L1968> ATan2: std::atan2 on doubles; not bound through BindIEEEFloating, so the setting does not change it
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/functions/numeric.html> atan2: no word on (0, 0)
- 2026-11-04, probe, by characterization pipeline reverse pass: Corrected the description: `atan2(0, 0)` is 0 for +0, +0 only; `atan2(-0.0, -0.0)` is -π.
  - `SELECT atan2(0.0, 0.0), atan2(-0.0::DOUBLE, -0.0::DOUBLE)` gives `0.0, -3.141592653589793`
- 2026-11-30, probe, by ruling 317 session (python duckdb 2.0.1): `round_zero_sign` at `atan2`: DuckDB gives IEEE's `-0.0`, the reference's member (ruling 317). DuckDB 2.0.1.
  - `SELECT atan2(CAST('-0.0' AS DOUBLE), CAST('1.0' AS DOUBLE))` gives `-0.0 (sign bit set)`
  - `SELECT atan2(CAST('-1e-300' AS DOUBLE), CAST('1e+300' AS DOUBLE))` gives `-0.0 (sign bit set)`
  - `SELECT atan2(CAST('1.0' AS DOUBLE), CAST('-0.0' AS DOUBLE))` gives `1.5707963267948966`
  - `SELECT atan2(CAST('-0.0' AS FLOAT), CAST('1.0' AS FLOAT)), typeof(atan2(CAST('-0.0' AS FLOAT), CAST('1.0' AS FLOAT)))` gives `-0.0 (sign bit set), DOUBLE: a FLOAT is promoted, and keeps its zero's sign`


## duckdb-R15-double-arith: `DOUBLE + - * /`


Engine: duckdb 2.0.0; area: doubles; status: shimmed; evidence: fuzz.


Verdict: no option matches: NaN from ±inf; `/` by zero is IEEE

Operations on ±inf that have no value give NaN (`inf - inf`, `0 * inf`, `inf / inf`), where the reference raises a domain error (#257); `/` by zero is IEEE (duckdb-R5).

With `ieee_floating_point_ops` off, a zero divisor of doubles raises, and so do the elementary functions outside their domains (as the reference does), and `power(0, negative)` raises; the NaN of `inf - inf`, `0 * inf` and `inf / inf`, `atan2(0, 0)` and the shifts are unchanged.

`FLOAT` behaves the same by the docs (2.0, PostgreSQL Compatibility): `'Infinity'::FLOAT / 'Infinity'::FLOAT` and `'Infinity'::FLOAT - 'Infinity'::FLOAT` are NaN, and DuckDB follows IEEE 754 for division by zero and operations on infinities. `inf / inf` is the reference's domain error of `divide` (`on_domain_error`), which DuckDB answers with NaN.

Round 4 (probes): on FLOAT, `inf / inf`, `0 * inf`, `inf - inf` and `0 / 0` are NaN, `1 / 0` is `inf` and `-1 / 0` is `-inf`, with a FLOAT result: as on DOUBLE.

The reference: `add` … `divide`: no operation creates a NaN (#257); a zero divisor raises unless the plan asks otherwise.

Options: `nan_creation`, `on_division_by_zero`, `on_domain_error`.

Rows of the choice tables: `fp.arith` `nan_creation` (fp64); `fp.arith` `nan_creation` (fp32; evidence probe); `fp.div` `nan_creation` (fp64); `fp.div` `nan_creation` (fp32; evidence probe); `fp.div` `on_division_by_zero` (fp64); `fp.div` `on_division_by_zero` (fp32; evidence probe); `fp.div` `on_domain_error` (fp64); `fp.div` `on_domain_error` (fp32; evidence probe).

Constructs: `+`, `-`, `*`, `/`.

Settings: `{"error_on_division_by_zero": [true, false], "ieee_floating_point_ops": [true, false]}`.

See: upstream ledger [ST-5](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/spec-gaps.md#ST-5); issues [\#242](https://github.com/AlexanderNenninger/substrait-lean/issues/242), [\#257](https://github.com/AlexanderNenninger/substrait-lean/issues/257).

Provenance:

- 2026-11-02, probe, by sverify_dev.probe (#242, commit d5efa18): `sverify_dev.probe` runs the function at each signature on edge cases (0, ±1, ±2, 3, ±7, the 64-bit bounds, 0.5, ±2.5, 1e308, ±inf, NaN, NULL), one row at a time from columns, under every combination of `error_on_division_by_zero` and `ieee_floating_point_ops`. Lean evaluates the Substrait call on the same rows once per candidate value of its option (`substrait-check --outcomes`), and the candidates whose outcomes all match are DuckDB's options. No input is -0.0 (duckdb-R14).
  - probe `DOUBLE + DOUBLE` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `DOUBLE - DOUBLE` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `DOUBLE * DOUBLE` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `DOUBLE / DOUBLE` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
- 2026-11-04, docs, by characterization pipeline round 1 (doubles): https://duckdb.org/docs/stable/ redirects to the 2.0 docs. The fp32 rows rest on these pages: their infinity examples are `FLOAT`, the zero divisors in the table are DECIMAL literals (so DOUBLE), and the IEEE statement covers both floating-point types. The fp64 `on_domain_error` row (`inf / inf`) rests on the probe above too.
  - <https://duckdb.org/docs/2.0/sql/dialect/postgresql_compatibility.html> Floating-Point Arithmetic: DuckDB conforms to IEEE 754 for division by zero and operations involving infinity; table: 1.0 / 0.0 = Infinity, 0.0 / 0.0 = NaN, 'Infinity'::FLOAT / 'Infinity'::FLOAT = NaN, 'Infinity'::FLOAT - 'Infinity'::FLOAT = NaN
  - <https://duckdb.org/docs/2.0/configuration/overview.html> ieee_floating_point_ops (default true): use IEEE 754 behavior for supported floating point operations, returning NAN/INF instead of errors/NULL
- 2026-11-04, source-reading, by characterization pipeline round 2 (doubles): FLOAT takes the same code path as DOUBLE at its own width, which raises the fp32 rows from docs to source.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/arithmetic.cpp#L1317-L1330> BindBinaryFloatingPoint: with ieee_floating_point_ops the bare operation, else a zero check that raises or gives NULL
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/arithmetic.cpp#L1380-L1393> FLOAT and DOUBLE / bind the same
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/add.cpp#L17-L27> float and double + are the C++ operator, so inf - inf and 0 \* inf are NaN at either width
- 2026-11-04, engine-test, by characterization pipeline round 3 (doubles): These settle `fp.arith` `nan_creation` and `fp.div` `on_division_by_zero` at fp32. No test divides an infinity by an infinity or multiplies 0 by an infinity, at either width, so `fp.div` `nan_creation` and `on_domain_error` at fp32 stay at the source reading. The runner compares FLOAT and DOUBLE results within 1 % and counts NaN equal to NaN of either sign and `-0.0` equal to `0.0` (`test/sqlite/result_helper.cpp`, `ApproxEqual` in `src/common/types.cpp`); infinities, integers, booleans and strings compare exactly.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/types/float/nan_arithmetic.test#L70-L137> for FLOAT and DOUBLE: `'inf' - 'inf'` → nan; `inf + inf`, `inf * inf` → inf; `inf * -inf` → -inf; `1 / inf` → 0
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/types/float/ieee_floating_points.test#L5-L21> for FLOAT and DOUBLE, `val / 0`: 1 → inf, -1 → -inf, 0 → nan, nan → nan, inf → inf
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/types/float/ieee_floating_points.test#L33-L59> with ieee_floating_point_ops = false `val / 0` raises `Division by zero`, and with error_on_division_by_zero = false too it gives NULL
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/operator/test_division_by_zero.test#L81-L85> `-7.5::FLOAT / 0` → -inf, `7.5::DOUBLE / 0` → inf
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sqlite/result_helper.cpp#L543-L594> CompareValues: numeric results are cast to the column type and compared with Value::ValuesAreEqual
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/common/types.cpp#L1384-L1393> ApproxEqual: NaN equals NaN, non-finite values compare exactly, finite ones within 1 %
- 2026-11-04, probe, by characterization pipeline round 4 (probes; duckdb 2.0.0, Python, macOS arm64): `python -m sverify_dev.probe --observations --write` runs each query on a fresh connection under `TimeZone = 'UTC'` (or its own setup) and records the rows or the error as they come; `tests/test_probe.py::test_observations_are_current` checks they are current.
  - probe `float-div-nonfinite` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
- 2026-11-04, fuzz, by characterization pipeline round 5 (sverify_dev.duckdb_fuzz on homelab, Linux x86_64, budget 900 s per target): float_special: 16810 random DuckDB queries over DOUBLE columns and literals holding ±0, NaN, ±inf, 1.7e308, 0.1 and a subnormal, with + - \* / %, negation, abs, CASE, COALESCE and comparisons; Rel.eval under DuckDB's semantics agreed with DuckDB on every one (doubles compared to six decimals, so zero and NaN signs are not seen). The one disagreement is integer `i // i` at 0 (DuckDB raises).
  - in [`engines/duckdb/replay/fuzz__float_special.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/fuzz__float_special.json)


## duckdb-R15-double-modulus: `DOUBLE % DOUBLE`


Engine: duckdb 2.0.0; area: doubles; status: shimmed; evidence: fuzz.


Verdict: no option matches: NaN for a zero divisor or an infinite dividend

NaN for a zero divisor or an infinite dividend (duckdb-R4).

Round 4 (probes): FLOAT `%` is a FLOAT and truncates like `fmod` (`-7 % 3 = -1`, `7 % -3 = 1`, `-7.5 % 2 = -1.5`); `1 % 0` and `inf % 1` are NaN.

The numeric functions page says `%` raises on a zero divisor, which FLOAT and DOUBLE `%` do not: a docs bug, DD-8. The page is also silent on `%` of doubles truncating while its `fmod` floors (`-7.5::DOUBLE % 2` is -1.5, `fmod(-7.5, 2)` 0.5): a docs gap. No upstream test pins the sign of a negative dividend's `%` on doubles; it may change between versions.

The reference: `modulus` of doubles is `fmod` (duckdb-R4); a zero divisor and an infinite dividend raise.

Options: `nan_creation`, `division_type`.

Rows of the choice tables: `fp.mod` `nan_creation` (fp64); `fp.mod` `nan_creation` (fp32; evidence probe); `fp.mod` `division_type` (fp32, fp64; evidence probe).

Constructs: `%`.

Settings: `{"error_on_division_by_zero": [true, false], "ieee_floating_point_ops": [true, false]}`.

See: upstream ledger [DD-8](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/upstream-bugs.md#DD-8); issues [\#242](https://github.com/AlexanderNenninger/substrait-lean/issues/242).

Provenance:

- 2026-11-02, probe, by sverify_dev.probe (#242, commit d5efa18): `sverify_dev.probe` runs the function at each signature on edge cases (0, ±1, ±2, 3, ±7, the 64-bit bounds, 0.5, ±2.5, 1e308, ±inf, NaN, NULL), one row at a time from columns, under every combination of `error_on_division_by_zero` and `ieee_floating_point_ops`. Lean evaluates the Substrait call on the same rows once per candidate value of its option (`substrait-check --outcomes`), and the candidates whose outcomes all match are DuckDB's options. No input is -0.0 (duckdb-R14).
  - probe `DOUBLE % DOUBLE` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
- 2026-11-04, source-reading, by characterization pipeline round 2 (doubles): `%` on FLOAT is `std::fmod` at float, as on DOUBLE. The function named `fmod` is a different thing: a macro that floors (`fmod(-7.5, 2) = 0.5`, where `-7.5 % 2 = -1.5`) and computes through `/`, `*`, `floor` and `-`, so it rounds. The docs describe that macro correctly; facts that call `%` C's fmod mean `std::fmod`. The lift reads only `%` as `sverify_fmod`.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/arithmetic.cpp#L1432-L1442> ModuloOperator, : std::fmod, truncating, NaN for a zero divisor or an infinite dividend
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/arithmetic.cpp#L1452-L1469> % of FLOAT and of DOUBLE: BindBinaryFloatingPoint
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/catalog/default/default_functions.cpp#L150> the SQL function fmod is a macro, x - y \* floor(x / y): floored, and inexact
  - <https://duckdb.org/docs/2.0/sql/functions/numeric.html> fmod: the floored definition, always DOUBLE
- 2026-11-04, engine-test, by characterization pipeline round 3 (doubles): No test takes `%` of a negative FLOAT or DOUBLE, so `division_type` at fp32 stays at the source reading. The runner compares FLOAT and DOUBLE results within 1 % and counts NaN equal to NaN of either sign and `-0.0` equal to `0.0` (`test/sqlite/result_helper.cpp`, `ApproxEqual` in `src/common/types.cpp`); infinities, integers, booleans and strings compare exactly.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/types/float/nan_arithmetic.test#L122-L130> for FLOAT and DOUBLE: `'inf' % 1` → nan, `1 % 'inf'` → 1
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/types/float/nan_arithmetic.test#L162-L165> `'-inf' % 1` → nan
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sqlite/result_helper.cpp#L543-L594> CompareValues: numeric results are cast to the column type and compared with Value::ValuesAreEqual
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/common/types.cpp#L1384-L1393> ApproxEqual: NaN equals NaN, non-finite values compare exactly, finite ones within 1 %
- 2026-11-04, probe, by characterization pipeline round 4 (probes; duckdb 2.0.0, Python, macOS arm64): `python -m sverify_dev.probe --observations --write` runs each query on a fresh connection under `TimeZone = 'UTC'` (or its own setup) and records the rows or the error as they come; `tests/test_probe.py::test_observations_are_current` checks they are current.
  - probe `float-mod` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
- 2026-11-04, fuzz, by characterization pipeline round 5 (sverify_dev.duckdb_fuzz on homelab, Linux x86_64, budget 900 s per target): float_special: 16810 random DuckDB queries over DOUBLE columns and literals holding ±0, NaN, ±inf, 1.7e308, 0.1 and a subnormal, with + - \* / %, negation, abs, CASE, COALESCE and comparisons; Rel.eval under DuckDB's semantics agreed with DuckDB on every one (doubles compared to six decimals, so zero and NaN signs are not seen). The one disagreement is integer `i // i` at 0 (DuckDB raises).
  - in [`engines/duckdb/replay/fuzz__float_special.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/fuzz__float_special.json)
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/functions/numeric.html> 'modulo (%) … throw an Invalid Input Error on division by zero' -- contradicted for FLOAT/DOUBLE (NaN); fmod documented as floored, % sign rule unstated
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/types/float/ieee_floating_points.test#L23-L31> FLOAT and DOUBLE: val % 0 → nan for 1, -1, 0, nan, inf
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/numeric/test_fdiv_fmod.test#L14-L25> fmod is floored: fmod(10, -3) → -2, fmod(-10, 3) → 2
- 2026-11-04, probe, by characterization pipeline reverse pass
  - `SELECT 1.0::DOUBLE % 0, 0.0::DOUBLE % 0, 1.0::FLOAT % 0` gives `nan, nan, nan`
  - `SELECT -7.5::DOUBLE % 2, fmod(-7.5, 2)` gives `-1.5, 0.5`


## duckdb-R15-elementary: [abs](../reference/types.Within.md#sverify.types.Within.abs), `floor`, `ceil`, `exp`, `atan`


Engine: duckdb 2.0.0; area: doubles; status: no-finding; evidence: probe.


Verdict: the reference

Gives the reference's value on every probed row.

The reference: The functions of `functions_arithmetic.yaml` and `functions_rounding.yaml`.

Options: `rounding`.

Rows of the choice tables: `fp.elem` `rounding` (fp64).

Constructs: [abs](../reference/types.Within.md#sverify.types.Within.abs), `floor`, `ceil`, `exp`, `atan`.

Settings: `{"error_on_division_by_zero": [true, false], "ieee_floating_point_ops": [true, false]}`.

See: issues [\#242](https://github.com/AlexanderNenninger/substrait-lean/issues/242).

Provenance:

- 2026-11-02, probe, by sverify_dev.probe (#242, commit d5efa18): `sverify_dev.probe` runs the function at each signature on edge cases (0, ±1, ±2, 3, ±7, the 64-bit bounds, 0.5, ±2.5, 1e308, ±inf, NaN, NULL), one row at a time from columns, under every combination of `error_on_division_by_zero` and `ieee_floating_point_ops`. Lean evaluates the Substrait call on the same rows once per candidate value of its option (`substrait-check --outcomes`), and the candidates whose outcomes all match are DuckDB's options. No input is -0.0 (duckdb-R14).
  - probe `abs(BIGINT)` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `floor(DOUBLE)` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `ceil(DOUBLE)` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `exp(DOUBLE)` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `atan(DOUBLE)` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)


## duckdb-R15-math-domain: `power`, `sqrt`, `ln`, `log10`, `log2`, `asin`, `acos`, `sin`, `cos`, `tan`


Engine: duckdb 2.0.0; area: doubles; status: shimmed; evidence: probe.


Verdict: no option matches: NaN outside the domain, `-inf` for a logarithm of 0

NaN outside the domain, `-inf` for a logarithm of 0.

With `ieee_floating_point_ops` off, a zero divisor of doubles raises, and so do the elementary functions outside their domains (as the reference does), and `power(0, negative)` raises; the NaN of `inf - inf`, `0 * inf` and `inf / inf`, `atan2(0, 0)` and the shifts are unchanged.

The docs are silent on the domains of `ln`, `log`, `sqrt`, `asin` and the others (the setting is documented): a docs gap.

Two-argument `log(b, x)` (`fp.log`) is `ln(x) / ln(b)` in doubles with `ieee_floating_point_ops` on (the default): NaN for a negative or NaN argument, `-inf` for `log(2, 0)`, `±inf` at base 1 (`log(1, 0)` is `-inf`, `log(1, 2)` and `log(1, inf)` are `inf`, `log(1, 1)` is NaN), `-0.0` at base 0 (`log(0, 1)`, `log(0, 2)`), `0.0` at base `inf` and NaN for `log(inf, inf)`. With the setting off it raises for a value `≤ 0` or `-inf` and for a base `≤ 0`, `1` or `-inf` (`Out of Range Error`: negative number, zero, or division by zero in based logarithm), and is the same quotient otherwise, a NaN argument giving NaN.

The reference: Outside the domain, the reference raises.

Options: `on_domain_error`, `on_log_zero`.

Rows of the choice tables: `fp.elem` `on_domain_error` (fp64); `fp.pow` `on_domain_error` (fp64); `fp.log` `on_domain_error` (fp64); `fp.log` `on_log_zero` (fp64).

Constructs: `power`, `sqrt`, `ln`, `log10`, `log2`, `log`, `asin`, `acos`, `sin`, `cos`, `tan`.

Settings: `{"error_on_division_by_zero": [true, false], "ieee_floating_point_ops": [true, false]}`.

See: upstream ledger [ST-16](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/spec-gaps.md#ST-16); issues [\#242](https://github.com/AlexanderNenninger/substrait-lean/issues/242).

Provenance:

- 2026-11-02, probe, by sverify_dev.probe (#242, commit d5efa18): `sverify_dev.probe` runs the function at each signature on edge cases (0, ±1, ±2, 3, ±7, the 64-bit bounds, 0.5, ±2.5, 1e308, ±inf, NaN, NULL), one row at a time from columns, under every combination of `error_on_division_by_zero` and `ieee_floating_point_ops`. Lean evaluates the Substrait call on the same rows once per candidate value of its option (`substrait-check --outcomes`), and the candidates whose outcomes all match are DuckDB's options. No input is -0.0 (duckdb-R14).
  - probe `power(DOUBLE, DOUBLE)` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `sqrt(DOUBLE)` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `ln(DOUBLE)` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `log10(DOUBLE)` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `log2(DOUBLE)` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `asin(DOUBLE)` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `acos(DOUBLE)` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `sin(DOUBLE)` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `cos(DOUBLE)` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `tan(DOUBLE)` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
- 2026-11-04, source-reading, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/math/numeric.cpp#L23-L42> BindIEEEFloatingUnary/Binary: the setting picks the bare std:: operator or the raising one
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/math/numeric.cpp#L1468-L1494> ln: LnOperator raises on 0 and negatives; IEEELnOperator is std::log
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/math/numeric.cpp#L1414-L1439> sqrt: raising and IEEE operators
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/types/float/ieee_floating_points.test#L127-L157> FLOAT and DOUBLE: sqrt/ln/log10/log2(-1) → nan, ln/log10/log2(0) → -inf, asin/acos/atanh(2) → nan, gamma(-1) → nan
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/functions/numeric.html> no domain stated for ln, log, log10, log2, sqrt, asin
- 2026-11-21, probe, by lean-d session (#1985), DuckDB 2.0.0 Python, macOS arm64
  - `SELECT log(b::DOUBLE, x::DOUBLE)` over b, x in {NULL, NaN, 0.0, -0.0, 1.0, -1.0, 2.0, inf, -inf}, `ieee_floating_point_ops` true and false. On, rows b = 0.0/-0.0: \[NULL, nan, nan, nan, -0.0, nan, -0.0, nan, nan\]; b = 1.0: \[NULL, nan, -inf, -inf, nan, nan, inf, inf, nan\]; b = 2.0: \[NULL, nan, -inf, -inf, 0.0, nan, 1.0, inf, nan\]; b = inf: \[NULL, nan, nan, nan, 0.0, nan, 0.0, nan, nan\]; b negative, -inf or NaN: NULL then nan. Off, b = 2.0: \[NULL, nan, raise, raise, 0.0, raise, 1.0, inf, raise\]; b = inf: \[NULL, nan, raise, raise, 0.0, raise, 0.0, nan, raise\]; b = NaN: \[NULL, nan, raise, raise, nan, raise, nan, nan, raise\]; b in {0.0, -0.0, 1.0, -1.0, -inf}: NULL then raise. A NULL argument gives NULL.


## duckdb-R15-power-neginf: `power(-inf, y)` for a finite non-integer `y`: IEEE's `+inf` or `0`


Engine: duckdb 2.0.0; area: doubles; status: shimmed; evidence: probe.


Verdict: IEEE value where the reference raises

`power(-inf, y)` for a finite `y` that is not an integer gives IEEE 754's value under either setting of `ieee_floating_point_ops`: `+inf` for `y > 0` (`0.5`, `1.5`) and `0.0` for `y < 0` (`-0.5`). Integer exponents give `+inf` (`2.0`) and `-inf` (`3.0`), and an infinite exponent `+inf` or `0.0`. A finite negative base to a non-integer power is NaN (duckdb-R15-elementary).

The reference: `power(-inf, y)` for a finite non-integer `y` raises a domain error (`negInfPow` in `analysis/Sverify/Analysis/Safety.lean`), as a finite negative base does; Polars's `** 0.5` gives NaN there. `Profile.duckdb` states DuckDB's value (`duckNegInfPow`).

Constructs: `power`.

Settings: `{"ieee_floating_point_ops": [true, false]}`.

Provenance:

- 2026-11-04, probe, by session wonderful-taussig-b9376c, duckdb Python 2.0.0: Polars 2.1.0 on the same inputs: NaN for 0.5 (a square root), inf for 1.5, 0.0 for -0.5.
  - `SELECT power('-inf'::DOUBLE, 0.5), power('-inf'::DOUBLE, 1.5), power('-inf'::DOUBLE, -0.5), power('-inf'::DOUBLE, 2.0), power('-inf'::DOUBLE, 3.0)` gives `inf, inf, 0.0, inf, -inf`
  - `SET ieee_floating_point_ops = false; SELECT power('-inf'::DOUBLE, 0.5), power('-inf'::DOUBLE, -0.5)` gives `inf, 0.0`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 2 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-R15-power-neginf


## duckdb-R15-round: `round(DOUBLE)`


Engine: duckdb 2.0.0; area: doubles; status: no-finding; evidence: probe.


Verdict: matches `rounding: TIE_AWAY_FROM_ZERO`

Rounds half away from zero. A negative value that rounds to zero gives `-0.0` (`round(-0.4)`), as IEEE 754 does; `ceil(-0.4)` is `-0.0` too.

The reference: `round` with `rounding: TIE_AWAY_FROM_ZERO`.

Options: `rounding`.

Rows of the choice tables: `fp.round` `rounding` (fp64).

Constructs: `round`.

Settings: `{"error_on_division_by_zero": [true, false], "ieee_floating_point_ops": [true, false]}`.

See: issues [\#242](https://github.com/AlexanderNenninger/substrait-lean/issues/242).

Provenance:

- 2026-11-02, probe, by sverify_dev.probe (#242, commit d5efa18): `sverify_dev.probe` runs the function at each signature on edge cases (0, ±1, ±2, 3, ±7, the 64-bit bounds, 0.5, ±2.5, 1e308, ±inf, NaN, NULL), one row at a time from columns, under every combination of `error_on_division_by_zero` and `ieee_floating_point_ops`. Lean evaluates the Substrait call on the same rows once per candidate value of its option (`substrait-check --outcomes`), and the candidates whose outcomes all match are DuckDB's options. No input is -0.0 (duckdb-R14).
  - probe `round(DOUBLE)` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
- 2026-11-09, probe, by canon PR session (claude/canon-congruence), Python 3.12 in python/.venv: DuckDB 2.0.0. The sign of a zero result, for the round-to-zero sign option (Fable's ruling of 2026-11-09).
  - `SELECT round(x, 0), round(x, 1), ceil(x), round(x) FROM (VALUES (-0.4::DOUBLE), (-0.04::DOUBLE), (-0.6::DOUBLE)) t(x)` gives `(-0.0, -0.4, -0.0, -0.0), (-0.0, -0.0, -0.0, -0.0), (-1.0, -0.6, -0.0, -1.0)`


## duckdb-R15-round-digits: `round(DOUBLE, d)` for `d` from -1000 to 400


Engine: duckdb 2.0.0; area: doubles; status: no-finding; evidence: probe.


Verdict: the reference (DuckDB's formula since \#335)

DuckDB rounds to `d` digits; below zero it computes `round(x / 10^-d) · 10^-d`, and 0 where that is not finite. A negative value that rounds to zero keeps its sign: `round(-0.04, 1)` is `-0.0`. Its non-finite case is wrong: duckdb-round-digits-2 corrects it, and the zero sign is duckdb-R15-round's.

The reference: `round` with a digit count: DuckDB's formula since \#335, so the outcomes match on every probed `d`.

Options: `rounding`.

Rows of the choice tables: `fp.round` `rounding` (fp64).

Constructs: `round`.

Settings: `{"error_on_division_by_zero": [true, false], "ieee_floating_point_ops": [true, false]}`.

See: issues [\#242](https://github.com/AlexanderNenninger/substrait-lean/issues/242), [\#335](https://github.com/AlexanderNenninger/substrait-lean/issues/335); superseded by [duckdb-round-digits-2](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/duckdb-facts.md#duckdb-round-digits-2).

Provenance:

- 2026-11-02, probe, by sverify_dev.probe (#335, commit 4b8d8bb): `sverify_dev.probe` runs the function at each signature on edge cases (0, ±1, ±2, 3, ±7, the 64-bit bounds, 0.5, ±2.5, 1e308, ±inf, NaN, NULL), one row at a time from columns, under every combination of `error_on_division_by_zero` and `ieee_floating_point_ops`. Lean evaluates the Substrait call on the same rows once per candidate value of its option (`substrait-check --outcomes`), and the candidates whose outcomes all match are DuckDB's options. No input is -0.0 (duckdb-R14).
  - probe `round(DOUBLE, -1000)` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `round(DOUBLE, -309)` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `round(DOUBLE, -308)` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `round(DOUBLE, -20)` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `round(DOUBLE, -1)` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `round(DOUBLE, 1)` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `round(DOUBLE, 2)` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `round(DOUBLE, 16)` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `round(DOUBLE, 308)` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `round(DOUBLE, 309)` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `round(DOUBLE, 400)` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
- 2026-11-09, probe, by canon PR session (claude/canon-congruence), Python 3.12 in python/.venv: DuckDB 2.0.0. The sign of a zero result, for the round-to-zero sign option.
  - `SELECT round(x, 0), round(x, 1), ceil(x), round(x) FROM (VALUES (-0.4::DOUBLE), (-0.04::DOUBLE), (-0.6::DOUBLE)) t(x)` gives `(-0.0, -0.4, -0.0, -0.0), (-0.0, -0.0, -0.0, -0.0), (-1.0, -0.6, -0.0, -1.0)`


## duckdb-R4: `modulus` on doubles


Engine: duckdb 2.0.0; area: doubles; status: fixed; evidence: fuzz.


Verdict: fixed (#203): C's `fmod` (no such Substrait function)

DuckDB's `%` on doubles is `fmod` (native): `7.5 % 2 = 1.5`, `% 0.0` is NaN, or an error with `error_on_division_by_zero`. sverify raises on a zero divisor and writes out the NaN and infinite cases, so only finite operands reach `%`.

Changed (#257): an infinite dividend with a non-NaN divisor now raises a domain error instead of giving NaN, since no operation creates a NaN.

Polars' `%` floors (the sign of the divisor); numpy's `fmod` covers it.

The reference: Substrait: `functions_arithmetic.yaml` has no `fp32`/`fp64` impl of `modulus`. DataFusion writes `modulus` with `fp64` arguments anyway.

Lean: `"modulus"` always parsed to integer `imod` ([`Parse.lean:956`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/frontend/Sverify/Frontend/Parse.lean#L956)); `mkFloatCall` ([`Parse.lean:1032`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/frontend/Sverify/Frontend/Parse.lean#L1032)) had no case for it. On doubles, `imod` worked on the float codes: `7.5 % 2.0` evaluated to a 300-digit integer, `d % 0.0` to NULL. A deviation, and a soundness bug, since the plan was accepted and the result was wrong.

Fixed (#203): a `modulus` of doubles is C's `fmod` (`FloatCode.fmod` in [`Float.lean`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/core/Sverify/Core/Float.lean)), as DuckDB, DataFusion and Spark compute `%`: the sign of the dividend (`-7.5 % 2.0 = -1.5`); NaN for a NaN or an infinite dividend; the dividend for an infinite divisor. It is exact, computed on the codes. A zero divisor is an error, as on integers and as \#185 decides for an omitted `on_division_by_zero`, so [verify](../reference/verify.md#sverify.verify) can prove it absent. Substrait has no such impl; the reference takes the plan DataFusion writes as `fmod`.

Since \#256 it is sverify's own function `sverify_fmod`, which Lean writes and the frontends emit; Lean still reads DataFusion's `modulus` of doubles as the same function.

Options: `on_division_by_zero`, `nan_creation`.

Rows of the choice tables: `fp.mod` `on_division_by_zero` (fp64); `fp.mod` `nan_creation` (fp64); `fp.mod` `on_division_by_zero` (fp32; evidence engine_test).

Constructs: `%`, `modulus`, `sverify_fmod`.

Settings: `{"error_on_division_by_zero": true, "ieee_floating_point_ops": true}`.

See: about 30 entries of the replay ledger; issues [\#203](https://github.com/AlexanderNenninger/substrait-lean/issues/203), [\#256](https://github.com/AlexanderNenninger/substrait-lean/issues/256), [\#257](https://github.com/AlexanderNenninger/substrait-lean/issues/257).

Provenance:

- 2026-11-01, replay, by sverify_dev.slt on DataFusion 51's plans (commit 7dbf2f7)
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/function/numeric/decimal_mod.test> lines 5,10,16
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/function/numeric/test_mod.test> line 11
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/types/float/ieee_floating_points.test> line 24
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/types/float/nan_arithmetic.test> line 51
  - in [`engines/duckdb/replay/function__numeric.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/function__numeric.json)
  - in [`engines/duckdb/replay/types__float.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/types__float.json)
- 2026-11-01, fuzz, by sverify_dev.duckdb_fuzz on homelab (commit 7dbf2f7)
  - in [`engines/duckdb/replay/fuzz__float_arith.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/fuzz__float_arith.json)
  - in [`engines/duckdb/replay/fuzz__int_division.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/fuzz__int_division.json)
- 2026-11-01, source-reading, by commit e8b4144 (#203): Compute modulus of doubles as C fmod; a zero divisor raises (commit 8e400f6).
- 2026-11-02, source-reading, by commits 5b5afba (#256) and cb9e558 (#257): `sverify_fmod`; an infinite dividend raises a domain error.
- 2026-11-02, probe, by sverify_dev.probe (#242, commit d5efa18): NaN for a zero divisor or an infinite dividend (duckdb-R15-double-modulus).
  - probe `DOUBLE % DOUBLE` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
- 2026-11-04, source-reading, by characterization pipeline round 2 (doubles): FLOAT `%` by zero is NaN under `ieee_floating_point_ops` (the default), as DOUBLE's is.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/arithmetic.cpp#L1317-L1330> BindBinaryFloatingPoint: NaN from std::fmod with ieee_floating_point_ops, else BinaryZeroCheckWrapper raises or gives NULL
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/arithmetic.cpp#L1204-L1222> BinaryZeroCheckWrapper: a zero divisor raises `Division by zero` or sets NULL by error_on_division_by_zero
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/arithmetic.cpp#L1452-L1469> FLOAT % binds as DOUBLE % does
- 2026-11-04, engine-test, by characterization pipeline round 3 (doubles): The test loops over FLOAT and DOUBLE, so it settles `on_division_by_zero` of `%` at fp32.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/types/float/ieee_floating_points.test#L23-L31> for FLOAT and DOUBLE, `val % 0` → nan for 1, -1, 0, nan and inf
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/types/float/ieee_floating_points.test#L42-L45> with ieee_floating_point_ops = false `val % 0` raises `Division by zero`
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/types/float/ieee_floating_points.test#L61-L69> and with error_on_division_by_zero = false too it gives NULL
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/operator/test_division_by_zero.test#L87-L90> `isnan(7.5::DOUBLE % 0)` → true


## duckdb-R5: Double division by zero


Engine: duckdb 2.0.0; area: doubles; status: fixed; evidence: fuzz.


Verdict: fixed (#204): an error unless the plan asks for IEEE, LIMIT or NULL

IEEE, under DuckDB's default settings (corrected by the probes, duckdb-R15). `error_on_division_by_zero` is about integers; doubles follow `ieee_floating_point_ops`, on by default, under which `x / 0.0` is `±inf` and `0.0 / 0.0` NaN, whatever `error_on_division_by_zero` says.

So the reference default ([ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR)) needs the guard of duckdb-R2, and so does `IEEE` where the dividend is infinite (`inf / inf` is NaN in DuckDB, a domain error in the reference). With `ieee_floating_point_ops` off, a zero divisor raises, which is the reference. `NULL` and `LIMIT` need a `CASE`.

The reference: Substrait and the reference: `divide` on `fp32`/`fp64` takes `on_division_by_zero: [IEEE, LIMIT, NULL, ERROR]`. With it omitted, a zero divisor raises, `0.0 / 0.0` included.

Lean: deviation, fixed (#204). `Rel.eval` gave IEEE values (`1.0 / 0.0 = inf`, `0.0 / 0.0 = NaN`), [verify](../reference/verify.md#sverify.verify) reported nothing for a double divisor, and the parser accepted only `IEEE`. So `7.5::DOUBLE / 0` answered `inf` where the reference raises. Now [verify](../reference/verify.md#sverify.verify) reports `division by zero` as an error when the option is omitted or [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR). The parser writes `IEEE`, `LIMIT` and `NULL` as a `CASE` on the divisor (`Parse.divByZero`): IEEE gives `±inf` by the dividend's sign and NaN for `0 / 0`, LIMIT gives `±inf` for `0 / 0` too (the one zero is positive), NULL gives NULL, and a NaN dividend stays NaN. `inf / inf` raises a domain error under every mode (#257), as no operation creates a NaN; only `IEEE`'s `0 / 0`, which the plan asks for, is NaN.

Options: `on_division_by_zero`.

Rows of the choice tables: `fp.div` `on_division_by_zero` (fp64).

Constructs: `/`, `divide`.

Settings: `{"ieee_floating_point_ops": true}`.

See: about 10 entries of the replay ledger; issues [\#204](https://github.com/AlexanderNenninger/substrait-lean/issues/204), [\#257](https://github.com/AlexanderNenninger/substrait-lean/issues/257).

Provenance:

- 2026-11-01, replay, by sverify_dev.slt on DataFusion 51's plans (commit 7dbf2f7): The first draft said DuckDB raises under `error_on_division_by_zero`; the probes corrected it.
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/function/operator/test_division_by_zero.test> lines 73,98,108,181,186
  - in [`engines/duckdb/replay/function__operator.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/function__operator.json)
- 2026-11-01, fuzz, by sverify_dev.duckdb_fuzz on homelab (commit 7dbf2f7): `d / d` with `d = 0.0`
  - in [`engines/duckdb/replay/fuzz__float_arith.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/fuzz__float_arith.json)
- 2026-11-01, source-reading, by commit 6ab8289 (#204): The division options, mirrored in the SQL reader.
- 2026-11-02, probe, by sverify_dev.probe (#242, commit d5efa18): No option matches: `/` by zero is IEEE. `sverify_dev.probe` runs the function at each signature on edge cases (0, ±1, ±2, 3, ±7, the 64-bit bounds, 0.5, ±2.5, 1e308, ±inf, NaN, NULL), one row at a time from columns, under every combination of `error_on_division_by_zero` and `ieee_floating_point_ops`. Lean evaluates the Substrait call on the same rows once per candidate value of its option (`substrait-check --outcomes`), and the candidates whose outcomes all match are DuckDB's options. No input is -0.0 (duckdb-R14).
  - probe `DOUBLE / DOUBLE` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)


## duckdb-double-overflow: Double operations that overflow give `±inf`


Engine: duckdb 2.0.0; area: doubles; status: shimmed; evidence: probe.


Verdict: IEEE: `±inf` where the reference raises

No double operation raises "Overflow": every one whose result is too large for a double gives `inf` or `-inf`, from finite inputs: `1e308 * 10`, `1e308 + 1e308`, `-1e308 - 1e308`, `1e308 / 1e-10`, `power(10, 400)`, `10.0 ** 400`, `exp(1000)` (`exp(709.0)` is finite), `sinh(1000)`, `cosh(1000)`, `gamma(200)`, `lgamma(1e308)`, `degrees(1e308)`, and `power(0, -1)`.

Aggregates too: `sum` and `avg` of `1e308` and `1e308` are `inf`, grouped and over a window; `fsum` of them is NaN; `var_pop` of `1e308` and `-1e308` is `-inf`.

A cast of a double outside `FLOAT`'s range to `FLOAT` raises a conversion error, the one overflow that raises.

`FLOAT` arithmetic overflows the same way, in single precision: `3e38::FLOAT + 3e38::FLOAT`, `* 10` and `/ 1e-3` are `inf`, `-3e38 - 3e38` is `-inf`, and the result stays `FLOAT`. `sum` and `avg` of `FLOAT` accumulate and return a `DOUBLE` (duckdb-float-sum-order), so `sum` of `3e38` and `3e38` is the finite 6.0000000109955115e+38; grouped, `sum` and `avg` of `1e308` and `1e308` are `inf`.

The docs are silent on the DOUBLE-to-FLOAT conversion error: a docs gap. No upstream test pins it; it may change between versions.

A variance, deviation or covariance of finite doubles whose correctly rounded value overflows is `+inf` (`var_pop`, `var_samp`, `stddev_pop`, `covar_pop`, `covar_samp` of \[1e200, -1e200\], ungrouped and grouped), where the reference raises (`AggFn.infAgg`, \#1601). `corr` of the same values is NaN, `inf / inf`: its exact value, 1, is finite, so `float_overflow` does not apply to it, and outside `Stat.fits` (values above 2³⁹⁸) `StatProps` allows any double.

The reference: An operation on finite doubles whose result is `±inf` raises (`Issue.infinite`, \#575): an inferred precondition the written plan checks on the data (`CASE WHEN … THEN error('overflow to infinity')`), as for a `SUM` that leaves 64 bits. Under D25 (#915) the reference's `AVG` is the exact mean rounded once, so `AVG` of `1e308` and `1e308` is `1e308` there, where DuckDB's running sum overflows to `inf`: its guarded plan raises (`overflow to infinity`), which the reference allows, and the unguarded replay disagrees (`overflow/test_numeric_overflow.test:39`, `engines/duckdb/replay/overflow.json`). Likewise under D30 (#918) for a deviation: `STDDEV` of `1e301` and `-1e301` is `1.414213562373095e+301` in the reference, from the exact moments, where DuckDB's variance overflows to `inf` first (`aggregate/aggregates/test_stddev.test:148`, `engines/duckdb/replay/aggregate.json`).

Options: `float_overflow`.

Rows of the choice tables: `fp.arith` `float_overflow` (fp32, fp64); `fp.div` `float_overflow` (fp32, fp64); `agg.fsum` `float_overflow` (fp32, fp64); `agg.var` `float_overflow` (fp64); `agg.stat` `float_overflow` (fp64).

Constructs: `+`, `-`, `*`, `/`, `power`, `exp`, `sinh`, `cosh`, `gamma`, `degrees`, `sum`, `avg`, `var_pop`.

See: upstream ledger [ST-9](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/spec-gaps.md#ST-9); issues [\#575](https://github.com/AlexanderNenninger/substrait-lean/issues/575).

Provenance:

- 2026-11-04, probe, by session wonderful-taussig-b9376c (#575), duckdb Python 2.0.0: Run one statement at a time on an in-memory connection with the default settings (`ieee_floating_point_ops` on).
  - `SELECT 1e308::DOUBLE * 10, 1e308::DOUBLE + 1e308::DOUBLE, 1e308::DOUBLE / 1e-10::DOUBLE, power(10::DOUBLE, 400::DOUBLE), exp(1000::DOUBLE), exp(709.0::DOUBLE), sinh(1000::DOUBLE), gamma(200::DOUBLE), degrees(1e308::DOUBLE), power(0::DOUBLE, -1::DOUBLE)` gives `inf, inf, inf, inf, inf, 8.218407461554972e+307, inf, inf, inf, inf`
  - `SELECT sum(x), avg(x), fsum(x) FROM (VALUES (1e308::DOUBLE), (1e308::DOUBLE)) t(x)` gives `inf, inf, nan`
  - `SELECT var_pop(x) FROM (VALUES (1e308::DOUBLE), (-1e308::DOUBLE)) t(x)` gives `-inf`
  - `SELECT 1e308::DOUBLE * 1e308::FLOAT` gives `Conversion Error: Type DOUBLE with value 1e+308 can't be cast because the value is out of range for the destination type FLOAT`
- 2026-11-04, probe, by characterization pipeline session (float_overflow rows), duckdb Python 2.0.0: One statement at a time on an in-memory connection with the default settings.
  - `SELECT 3e38::FLOAT + 3e38::FLOAT, -3e38::FLOAT - 3e38::FLOAT, 3e38::FLOAT * 10::FLOAT, 3e38::FLOAT / 1e-3::FLOAT, typeof(3e38::FLOAT * 10::FLOAT)` gives `inf, -inf, inf, inf, 'FLOAT'`
  - `SELECT sum(x), avg(x), typeof(sum(x)), typeof(avg(x)) FROM (VALUES (3e38::FLOAT), (3e38::FLOAT)) t(x)` gives `6.0000000109955115e+38, 3.0000000054977558e+38, 'DOUBLE', 'DOUBLE'`
  - `SELECT g, sum(x), avg(x) FROM (VALUES (1, 1e308::DOUBLE), (1, 1e308::DOUBLE)) t(g, x) GROUP BY g` gives `1, inf, inf`
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/overflow/double_float_overflow.test#L8-L46> `1e308::DOUBLE + 1e308::DOUBLE`, `*`, `/ 0.1` → inf; `2e38::FLOAT + 2e38::FLOAT`, `*`, `/ 0.1` → inf
- 2026-11-04, source-reading, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/add.cpp#L17-L27> float/double +: C++ operator, no overflow check
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/include/duckdb/common/operator/numeric_cast.hpp#L186-L198> double to float fails when a finite value becomes infinite: the one raising overflow
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/data_types/numeric.html> out-of-range values usually become zero or infinity
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/overflow/double_float_overflow.test#L8-L46> DOUBLE and FLOAT +, -, \*, / past the range → ±inf
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/numeric/test_invalid_math.test#L43-L56> POW(1e300, 100), EXP(1e300), DEGREES(1e308) → inf
- 2026-11-04, probe, by characterization pipeline reverse pass
  - `SELECT 1e308::DOUBLE::FLOAT` gives `Conversion Error: Type DOUBLE with value 1e+308 can't be cast because the value is out of range for the destination type`
- 2026-11-07, replay, by sverify_dev.slt overflow, session api-additions-c36d61 (#915)
  - `SELECT AVG(i) FROM (VALUES (1e308), (1e308)) tbl(i)` gives `DuckDB inf; Lean (D25) 1e+308` test `overflow/test_numeric_overflow.test:39`
- 2026-11-07, replay, by sverify_dev.slt aggregate, session api-additions-c36d61 (#918, D30)
  - `select stddev(a) from (values (1e301), (-1e301)) tbl(a)` gives `DuckDB inf; Lean (D30) 1.414213562373095e+301` test `aggregate/aggregates/test_stddev.test:148`
- 2026-11-23, probe, by lean-c session (#1601), duckdb 2.0.1 Python package (the fact's 2.0.0 is the profile's probed version), macOS arm64: Probed for the agg.var and agg.stat float_overflow rows (#1601).
  - `SELECT var_pop(x), var_samp(x), stddev_pop(x), covar_pop(x, x), covar_samp(x, x), corr(x, x) FROM (VALUES (1e200::DOUBLE), (-1e200::DOUBLE)) t(x)` gives `(inf, inf, inf, inf, inf, nan)`


## duckdb-float-ieee: `FLOAT` and `DOUBLE` are IEEE 754 binary32 and binary64


Engine: duckdb 2.0.0; area: doubles; status: no-finding; evidence: probe.


Verdict: `rounding: TIE_TO_EVEN` for `+ - * /`: plain C++ float and double operations

`FLOAT` (`FLOAT4`, `REAL`) is single precision and `DOUBLE` (`FLOAT8`) double precision, in practice IEEE 754 "to the extent that the underlying processor, operating system, and compiler support it". Addition, subtraction and multiplication are approximate on them, so each result is the operands' IEEE result, rounded to nearest with ties to even, the default IEEE mode. The docs name no other rounding mode and no setting that changes it.

`/` of two integers is float division (`5 / 2 = 2.5`) while `integer_division` is false (the default); `//` divides integers. `ieee_floating_point_ops` (default true) selects IEEE results (NaN, `±inf`) over errors or NULL for supported floating-point operations; it does not touch rounding.

The source confirms it (round 2): `+ - * /` on FLOAT and DOUBLE are the C++ operators on `float` and `double`, so a FLOAT operation rounds to binary32 once and is not computed in double. The result is the platform's IEEE arithmetic in its default rounding mode; DuckDB sets no other.

The reference: `rounding: TIE_TO_EVEN` for `+ - × /` of doubles (exact, rounded once: docs/core-semantics.md D5, D31; the platform facts `duckdb-ieee-arith-*`). Lean refuses arithmetic on `FLOAT` values (duckdb-R12), so the fp32 rows matter only once binary32 is modelled.

Options: `rounding`.

Rows of the choice tables: `fp.arith` `rounding` (fp32, fp64; evidence source); `fp.div` `rounding` (fp32, fp64; evidence source).

Constructs: `+`, `-`, `*`, `/`, `FLOAT`, `DOUBLE`.

Settings: `{"ieee_floating_point_ops": true, "integer_division": false}`.

Provenance:

- 2026-11-04, docs, by characterization pipeline round 1 (doubles): https://duckdb.org/docs/stable/ redirects to the 2.0 docs.
  - <https://duckdb.org/docs/2.0/sql/data_types/numeric.html> Floating-Point Types: FLOAT and DOUBLE are usually implementations of IEEE 754 single and double precision; multiplication, addition and subtraction are only approximate on them
  - <https://duckdb.org/docs/2.0/configuration/overview.html> ieee_floating_point_ops (default true); integer_division (default false): whether / defaults to integer division
  - <https://duckdb.org/docs/2.0/sql/functions/numeric.html> Division and Modulo Operators: / and // are equivalent when an operand is FLOAT or DOUBLE
- 2026-11-04, source-reading, by characterization pipeline round 2 (doubles): Each operator has a `float` and a `double` specialisation that is the bare C++ operation; `ieee_floating_point_ops` only chooses whether `/` and `%` check for a zero divisor first (BindBinaryFloatingPoint).
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/add.cpp#L17-L27>
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/subtract.cpp#L15-L25>
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/multiply.cpp#L17-L27>
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/arithmetic.cpp#L1144-L1154> DivideOperator,
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/arithmetic.cpp#L516-L521> + on floating types binds GetScalarBinaryFunction at the type's own width
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/arithmetic.cpp#L1380-L1393> / of FLOAT and of DOUBLE: BindBinaryFloatingPoint
- 2026-11-04, engine-test, by characterization pipeline round 3 (doubles): A FLOAT sum past 3.4e38 is inf, so FLOAT arithmetic rounds at binary32. Overflow to ±inf in both directions rules out TRUNCATE, FLOOR and CEILING, which give ±max there, and leaves the two round-to-nearest modes; no test pins a tie. The runner compares FLOAT and DOUBLE results within 1 % and counts NaN equal to NaN of either sign and `-0.0` equal to `0.0` (`test/sqlite/result_helper.cpp`, `ApproxEqual` in `src/common/types.cpp`); infinities, integers, booleans and strings compare exactly. So the rows stay at the source reading.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/overflow/double_float_overflow.test#L8-L46> `1e308::DOUBLE + 1e308::DOUBLE`, `*`, `/ 0.1` → inf, `0 - 1e308 - 1e308` → -inf; `2e38::FLOAT + 2e38::FLOAT`, `*`, `/ 0.1` → inf
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/overflow/test_numeric_overflow.test#L55-L84> `-1e308 - 1e308` → -inf; `2e38::REAL + 2e38::REAL`, `2e38::REAL * 2`, `2e38::REAL / 0.1::REAL` → inf, `-2e38::REAL - 2e38::REAL` → -inf
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sqlite/result_helper.cpp#L543-L594> CompareValues: numeric results are cast to the column type and compared with Value::ValuesAreEqual
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/common/types.cpp#L1384-L1393> ApproxEqual: NaN equals NaN, non-finite values compare exactly, finite ones within 1 %
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what the fact states.
  - `SELECT a, b, a + b, a - b, a * b, a / b FROM p` gives `3005 pairs, 0 off Python's IEEE doubles` in [`engines/duckdb/probes/facts_2_0_1.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_2_0_1.py)


## duckdb-float-keys: Double keys at joins, grouping, `DISTINCT` and partitions: one zero and one NaN


Engine: duckdb 2.0.1; area: doubles; status: no-finding; evidence: probe.


Verdict: `-0.0` and `0.0` are one key, and every NaN is one key, at every relational boundary probed

Each pair of the keys `0.0` (0x0000000000000000), `-0.0` (0x8000000000000000), a quiet NaN (0x7FF8000000000000), a negative quiet NaN (0xFFF8000000000000), a quiet NaN with a payload (0x7FF8000000000001) and a signalling NaN (0x7FF0000000000001) was put at an inner, left, semi and anti join on `k = k`, `GROUP BY`, `DISTINCT` and a window `PARTITION BY`. At every boundary the two zeros are one key, and every NaN is one key with every other NaN, whatever its sign, payload or signalling bit. No key is unequal to itself.

A `GROUP BY` keeps the bits of the first member it sees: grouping `[0.0, -0.0]` gives `0.0`, `[-0.0, NaN]` keeps `-0.0`, and `[-NaN, NaN with a payload]` keeps `-NaN`'s bits. The input reached DuckDB with its bits (a signalling NaN read back unchanged).

This settles the left, semi and anti joins and the NaN window partitions, which duckdb-float-signs and duckdb-nan-equality left open (ruling 289, I1).

The reference: D31: keys compare by canonical codes, one zero and one NaN (`Row.canon`); a group's key is a member of its class or the class's canonical value (`IsReps`).

Options: `zero_sign`, `nan_equality`, `nan_zero_grouping`.

Constructs: `JOIN`, `LEFT JOIN`, `SEMI JOIN`, `ANTI JOIN`, `GROUP BY`, `DISTINCT`, `PARTITION BY`.

Provenance:

- 2026-11-29, probe, by sverify_dev.probe_float_keys (session parity-2539): DuckDB 2.0.1 (Python) on macOS arm64, tables registered from Arrow with exact bits.
  - in [`python/tools/sverify_dev/probe_float_keys.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/probe_float_keys.py) python -m sverify_dev.probe_float_keys \[-spark\]


## duckdb-float-math-double: Math functions compute in DOUBLE, also for FLOAT


Engine: duckdb 2.0.0; area: doubles; status: open; evidence: probe.


Verdict: fp32 inputs widen to DOUBLE and the result is DOUBLE; `round(FLOAT)` stays FLOAT

`sqrt`, `exp`, `sin`, `cos`, `tan`, `asin`, `acos`, `atan`, `atan2`, `power`, `ln`, `log`, `log10` and `log2` each have one signature, of DOUBLE to DOUBLE. A FLOAT argument is cast to DOUBLE, which is exact (`TryCastWithOverflowCheck(float, double)` is a plain conversion), and the result is a DOUBLE: one libm call on doubles, rounded once to binary64. DuckDB has no binary32 version of these functions, so a FLOAT input gets the fp64 answer.

The bodies are C++ `<cmath>` (`std::log`, `std::log10`, `std::log2`, `std::sqrt`, …) on doubles, so their rounding is the platform libm's, which is faithful but not always correctly rounded. `log(b, x)` is `log10(x) / log10(b)`, two roundings and a division.

Domain and log of zero for FLOAT inputs are those of DOUBLE (duckdb-R15-math-domain): with `ieee_floating_point_ops` on, NaN outside the domain and `-inf` for a logarithm of 0; with it off, `cannot take logarithm of zero`, `… of a negative number`, `ASIN is undefined outside [-1,1]`, and `sin`, `cos`, `tan` of `±inf` raise.

`round` has FLOAT overloads. `round(FLOAT)` rounds half away from zero, exact for a float; `round(FLOAT, d)` widens to double, computes `round(x · 10^d) / 10^d` there, and converts back to FLOAT, so it rounds twice (to binary64, then binary32). `inf` and NaN return the input.

The docs are silent on these functions' signatures and on a FLOAT argument giving a DOUBLE: a docs gap. No upstream test pins the DOUBLE result type of a FLOAT input; it may change between versions.

The reference: The elementary functions and logarithms of `fp32` would round to binary32 (`rounding: TIE_TO_EVEN`); `on_domain_error` and `on_log_zero` are [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR). Lean refuses arithmetic on FLOAT values (duckdb-R12), so a plan casts them to DOUBLE first, which is what DuckDB does itself. For `fp64` the reference is Lean's native `Float`, also a libm call.

Options: `rounding`, `on_domain_error`, `on_log_zero`.

Rows of the choice tables: `fp.elem` `rounding` (fp32; evidence source); `fp.pow` `rounding` (fp32; evidence source); `fp.atan2` `rounding` (fp32; evidence source); `fp.elem` `on_domain_error` (fp32); `fp.pow` `on_domain_error` (fp32); `fp.atan2` `on_domain_error` (fp32); `fp.log` `rounding` (fp32, fp64; evidence source); `fp.log` `on_domain_error` (fp32); `fp.log` `on_log_zero` (fp32); `fp.round` `rounding` (fp32; evidence source).

Constructs: `sqrt`, `exp`, `sin`, `cos`, `tan`, `asin`, `acos`, `atan`, `atan2`, `power`, `ln`, `log`, `log10`, `log2`, `round`.

Settings: `{"ieee_floating_point_ops": [true, false]}`.

Provenance:

- 2026-11-04, source-reading, by characterization pipeline round 2 (doubles)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/math/numeric.cpp#L22-L42> BindIEEEFloatingUnary/Binary: UnaryFunction\<double, double, …\>, BinaryFunction\<double, double, double, …\>
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/math/numeric.cpp#L1306-L1320> exp: DOUBLE only
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/math/numeric.cpp#L1414-L1439> sqrt: DOUBLE only; raises on a negative input with ieee_floating_point_ops off
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/math/numeric.cpp#L1468-L1608> ln, log10, log(b, x), log2: DOUBLE only; std::log, std::log10, std::log2; zero and negative inputs raise with ieee_floating_point_ops off
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/math/numeric.cpp#L1827-L1998> sin, cos, tan (NoInfiniteDoubleWrapper), asin, atan, atan2, acos: DOUBLE only
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/math/numeric.cpp#L1001-L1037> RoundOperatorPrecision and RoundOperator: computed in double, LossyNumericCast to the result type
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/math/numeric.cpp#L1152-L1231> round: FLOAT overloads instantiate the operators at float
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/include/duckdb/common/operator/numeric_cast.hpp#L174-L178> FLOAT to DOUBLE: result = double(input)
- 2026-11-04, engine-test, by characterization pipeline round 3 (doubles): The arguments are FLOAT in the first iteration (`-1::FLOAT`, `'inf'::FLOAT`), so these settle `on_domain_error` of `fp.elem` and `fp.log` and `on_log_zero` at fp32. The runner compares FLOAT and DOUBLE results within 1 % and counts NaN equal to NaN of either sign and `-0.0` equal to `0.0` (`test/sqlite/result_helper.cpp`, `ApproxEqual` in `src/common/types.cpp`); infinities, integers, booleans and strings compare exactly. No test pins a last digit, so the `rounding` rows stay at the source reading.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/types/float/ieee_floating_points.test#L74-L124> for FLOAT and DOUBLE with ieee_floating_point_ops = false: sqrt(-1), ln(-1), asin(2), acos(2), atanh(2), sin, cos, tan and cot of inf, cot(0), gamma(0) and lgamma(0) raise
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/types/float/ieee_floating_points.test#L126-L157> with it on: sqrt, ln, log10 and log2 of -1 → nan; ln, log10 and log2 of 0 → -inf; asin(2), acos(2), atanh(2) → nan; sin, cos, tan, cot of inf → nan
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sqlite/result_helper.cpp#L543-L594> CompareValues: numeric results are cast to the column type and compared with Value::ValuesAreEqual
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/common/types.cpp#L1384-L1393> ApproxEqual: NaN equals NaN, non-finite values compare exactly, finite ones within 1 %
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/functions/numeric.html> no signatures or result types for the elementary functions
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what the fact states.
  - `SELECT typeof(sqrt(2::FLOAT)), typeof(sin(1::FLOAT)), typeof(ln(2::FLOAT)), typeof(round(2.5::FLOAT)), sqrt(2::FLOAT) = sqrt(2::DOUBLE)` gives `[('DOUBLE', 'DOUBLE', 'DOUBLE', 'FLOAT', True)]` in [`engines/duckdb/probes/facts_2_0_1.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_2_0_1.py)


## duckdb-float-round-floor-fp32: `round`, `floor`, `ceil`, `atan2`, `sqrt` and `power` on FLOAT and DOUBLE: zero signs, types and `power(1, ±inf)`


Engine: duckdb 2.0.0; area: doubles; status: no-finding; evidence: probe.


Verdict: as the profile: `round_zero_sign` = `IEEE`, `zero_sign` = `IEEE`, `pow_one_inf` = `ONE`; no integer conversion ([float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) does not arise)

`round`, `ceil` and `floor` return the argument's own type, DOUBLE for DOUBLE and FLOAT for FLOAT, never an integer: [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) does not arise for them (past 2^63 the value stays a float: `round(1e30)` is 1e30). A negative value that reaches zero gives `-0.0` (`round(-0.4)`, `ceil(-0.4)`, `ceil(-0.6)`), and `-0.0` stays `-0.0` through all three, for FLOAT as for DOUBLE. NaN and ±inf come back unchanged.

`atan2` and `sqrt` keep the sign of a zero argument: `atan2(-0.0, 1)` and `sqrt(-0.0)` are `-0.0`, `atan2(0.0, -1)` is π and `atan2(±0.0, -0.0)` is -π. `atan2` of FLOATs is typed DOUBLE (the arguments are cast); `sqrt` and `power` of FLOATs likewise give DOUBLE.

`power(1, ±inf)`, `power(-1, ±inf)`, `power(1, NaN)` and `power(NaN, 0)` are 1.0 on FLOAT arguments, as on DOUBLE (duckdb-pow-one-inf).

The reference: The sign of a zero result of `round`, `floor` and `ceil` is `round_zero_sign`, left open by the reference (`eval` gives `+0.0`; the ruling of 2026-11-09 in duckdb-R15-round); `zero_sign` = `ONE_ZERO`; `pow_one_inf` = `ONE` (D40). `round`, `floor` and `ceil` return the double, so [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) does not arise.

Options: `round_zero_sign`, [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int), `zero_sign`, `pow_one_inf`.

Rows of the choice tables: `fp.round` `round_zero_sign` (fp32, fp64); `fp.floor` `round_zero_sign` (fp32, fp64); `fp.round` [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) (fp32, fp64); `fp.floor` [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) (fp32, fp64); `fp.elem` `zero_sign` (fp32, fp64); `fp.pow` `zero_sign` (fp32, fp64); `fp.atan2` `zero_sign` (fp32, fp64); `fp.pow` `pow_one_inf` (fp32).

Constructs: `round`, `ceil`, `floor`, `atan2`, `sqrt`, `power`.

See: issues [\#746](https://github.com/AlexanderNenninger/substrait-lean/issues/746).

Provenance:

- 2026-11-15, probe, by session optimistic-hopper-2d1785 (#746), duckdb Python 2.0.0
  - `SELECT typeof(round(x)), round(x), ceil(x), floor(x) FROM (VALUES (-0.4::DOUBLE),(-0.6::DOUBLE),(0.4::DOUBLE),(-0.0::DOUBLE)) t(x)` gives `DOUBLE -0.0 -0.0 -1.0; DOUBLE -1.0 -0.0 -1.0; DOUBLE 0.0 1.0 0.0; DOUBLE -0.0 -0.0 -0.0`
  - `SELECT typeof(round(x)), round(x), ceil(x), floor(x) FROM (VALUES (-0.4::FLOAT),(-0.6::FLOAT),(0.4::FLOAT),(-0.0::FLOAT)) t(x)` gives `FLOAT -0.0 -0.0 -1.0; FLOAT -1.0 -0.0 -1.0; FLOAT 0.0 1.0 0.0; FLOAT -0.0 -0.0 -0.0`
  - `SELECT round(x), ceil(x), floor(x) FROM (VALUES (1e30::DOUBLE),('inf'::DOUBLE),('-inf'::DOUBLE),('nan'::DOUBLE)) t(x)` gives `1e30 1e30 1e30; inf inf inf; -inf -inf -inf; nan nan nan (FLOAT the same, 1e30 as 1.0000000150474662e+30)`
  - `SELECT atan2(y,x), signbit(atan2(y,x)), sqrt(y), signbit(sqrt(y)), typeof(atan2(y,x)) FROM (VALUES (-0.0::FLOAT,1.0::FLOAT),(-0.0::FLOAT,-1.0::FLOAT),(0.0::FLOAT,-1.0::FLOAT),(-0.0::FLOAT,-0.0::FLOAT)) t(y,x)` gives `(-0.0, true, -0.0, true, DOUBLE), (-3.141592653589793, true, -0.0, true), (3.141592653589793, false, 0.0, false), (-3.141592653589793, true, -0.0, true); the DOUBLE case gives the same`
  - `SELECT power(a,b), typeof(power(a,b)) FROM (VALUES (1::FLOAT,'inf'::FLOAT),(1::FLOAT,'-inf'::FLOAT),(-1::FLOAT,'inf'::FLOAT),(-1::FLOAT,'-inf'::FLOAT),(1::FLOAT,'nan'::FLOAT),('nan'::FLOAT,0::FLOAT)) t(a,b)` gives `1.0 (DOUBLE) in all six rows`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 5 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-float-round-floor-fp32


## duckdb-float-signs: Signs of zero and NaN through FLOAT and DOUBLE operations


Engine: duckdb 2.0.0; area: doubles; status: decided; evidence: probe.


Verdict: IEEE in arithmetic; one zero in comparisons, hashing and sort keys; FLOAT [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least)/[greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest) canonicalise

Arithmetic is IEEE on both widths, so it keeps and makes `-0.0`. `+`, `-`, `*` and `/` on FLOAT and DOUBLE are the C++ operators on `float` and `double` (no promotion of `float`), unary `-` is `-x` (it flips the sign of `0.0` and of a NaN), and `%` is `std::fmod`, whose zero takes the dividend's sign (`-4.0 % 2.0 = -0.0`). The optimizer's arithmetic simplification rewrites only integer `x + 0`, `x * 1`, …, and for doubles only `x / 1`, which keeps the sign; so it does not change a zero's sign.

Comparisons see one zero. `=`, `<`, `>` and `>=` on floats are C++ `==`, `<`, `>` after the NaN cases, so `-0.0 = 0.0` is true and neither is below the other. Hashing (GROUP BY, joins, DISTINCT) maps `-0.0` to `+0.0` and every NaN to the quiet NaN, and the sort key encodes both zeros alike, so ORDER BY treats them as peers, and the next key or the input order decides. ORDER BY carries FLOAT and DOUBLE columns in the payload, since the key loses the sign.

[least](../reference/sql.Dialect.md#sverify.sql.Dialect.least) and [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest) on DOUBLE keep the first argument among equals (`least(-0.0, 0.0)` is `-0.0`, `least(0.0, -0.0)` is `0.0`). On FLOAT there is no direct instantiation: they compare sort keys and decode the winner from its key, so a zero comes out as `+0.0` and a NaN as the positive quiet NaN. Builds with `DUCKDB_SMALLER_BINARY` route DOUBLE the same way.

A NaN's sign survives arithmetic, negation and the FLOAT-to-DOUBLE cast (a plain conversion), and `signbit` has a FLOAT overload that reads it (`std::signbit`). Hashing and the FLOAT [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least)/[greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest) drop it.

DuckDB's own test notes that a checkpoint loses the sign of zero in storage (DuckDB issue 25580), unrelated to ORDER BY.

Round 4 (probes): IEEE signs on both widths, from constants and from table columns: `-0.0 + -0.0 = -0.0`, `-0.0 + 0.0 = 0.0 - 0.0 = 1 - 1 = +0.0`, `-1 * 0 = -0.0`, `-0.0 * 1 = -0.0`, `d - d = +0.0` and `-d = +0.0` for `d = -0.0`; `%` takes the dividend's sign (`-4 % 2 = -0.0`, `4 % -2 = +0.0`, `-0.0 % 1 = -0.0`). ORDER BY treats the zeros as peers and keeps their signs (duckdb-R14). [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least) and [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest) on DOUBLE keep the first argument among equal zeros; on FLOAT they return `+0.0` for any zero winner and the positive NaN for `-NaN`, also from table columns (`least(f, g)` with both `-0.0`): DD-6. `least(f, f)` is simplified to `f` and keeps the sign.

Round 5 (probes, 2026-11-15, \#1461): `-0.0` and `0.0` are one key in a window `PARTITION BY` (`count(*) OVER (PARTITION BY a)` over -0.0, 0.0, -0.0 is 3 on each row), in `IN` and `IN (subquery)`, in list and struct `=` and `IN`, in `list_contains` and `list_distinct`, and tie in a window `ORDER BY` (`rank` is 1). `DISTINCT`, `GROUP BY`, joins and `INTERSECT` merge them and keep a present member. `sum`, `avg`, `var_pop`, `stddev_pop`, `var_samp` and `covar_pop` of `-0.0` values give `+0.0`; `min`, `max`, `quantile_cont` and `quantile_disc` keep `-0.0`. `CAST(-0.0 AS VARCHAR)` is `'-0.0'`.

The docs are silent on signed zero: a docs gap. No upstream test pins FLOAT [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least) and [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest) of zeros (DD-6); it may change between versions.

The reference: `zero_sign: ONE_ZERO` and `nan_kind: ONE_NAN` (#89, docs/core-semantics.md); Substrait is IEEE. sverify's SQL prints raw values, as the reference computes them (D31, \#1461), and DuckDB's identity boundaries read the zeros as one (duckdb-R14). Lean refuses FLOAT arithmetic (duckdb-R12).

Options: `zero_sign`, `nan_kind`.

Rows of the choice tables: `fp.arith` `zero_sign` (fp32, fp64); `fp.neg` `zero_sign` (fp32, fp64); `fp.mod` `zero_sign` (fp32, fp64); `cmp` `zero_sign` (fp32, fp64); `nan_kind` (fp32, fp64); `fp.div` `zero_sign` (fp32, fp64; evidence engine_test).

Constructs: `+`, `-`, `*`, `/`, `%`, `=`, `<`, [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least), [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest), `GROUP BY`, `ORDER BY`, `signbit`.

Settings: `{"ieee_floating_point_ops": true}`.

See: upstream ledger [DD-6](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/upstream-bugs.md#DD-6).

Provenance:

- 2026-11-04, source-reading, by characterization pipeline round 2 (doubles): The float and double specialisations are written out per type, so the reading covers fp32 and fp64 separately.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/add.cpp#L17-L27> AddOperator, : left + right
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/subtract.cpp#L15-L25> SubtractOperator, : left - right
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/multiply.cpp#L17-L27> MultiplyOperator, : left \* right
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/arithmetic.cpp#L1144-L1154> DivideOperator, : left / right
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/arithmetic.cpp#L1432-L1442> ModuloOperator, : std::fmod
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/include/duckdb/common/operator/negate.hpp#L18-L35> NegateOperator: -input; floats always negatable
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/optimizer/rule/arithmetic_simplification.cpp#L38-L48> only x / 1 is simplified for FLOAT/DOUBLE; +, -, \* only for integral results
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/common/vector_operations/comparison_operators.cpp#L24-L115> EqualsFloat, GreaterThanFloat, GreaterThanEqualsFloat, ComparatorFloat: NaN cases, then C++ comparisons
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/common/types/hash.cpp#L33-L58> FloatingPointEqualityTransform: -0.0 to 0.0, NaN to quiet_NaN, before hashing
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/include/duckdb/common/radix.hpp#L49-L160> EncodeFloat/EncodeDouble: x == 0 gives one key; every NaN the top key; DecodeFloat/DecodeDouble give +0.0 and quiet_NaN
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/common/sort/sort.cpp#L79-L86> the sort key is not injective around zero, so FLOAT/DOUBLE columns go through the payload
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/generic/least.cpp#L81-L110> SortKeyLeastGreatest: decodes the result from its sort key
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/generic/least.cpp#L113-L168> a later argument replaces the result only when strictly less (greater)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/generic/least.cpp#L267-L296> direct instantiations for integers, DOUBLE and VARCHAR; FLOAT falls back to sort keys
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/include/duckdb/common/operator/numeric_cast.hpp#L174-L178> FLOAT to DOUBLE: double(input)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/math/numeric.cpp#L1727-L1744> signbit: FLOAT and DOUBLE overloads, std::signbit
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/order/order_by_negative_zero.test#L5-L32> require noforcestorage: checkpointing loses the sign of zero (issue 25580); ORDER BY keeps signbit
- 2026-11-04, engine-test, by characterization pipeline round 3 (doubles): The runner compares FLOAT and DOUBLE results within 1 % and counts NaN equal to NaN of either sign and `-0.0` equal to `0.0` (`test/sqlite/result_helper.cpp`, `ApproxEqual` in `src/common/types.cpp`); infinities, integers, booleans and strings compare exactly. So only `signbit`, a `::text` cast, a comparison's boolean or an infinity pins a sign. No test runs [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least) or [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest) on FLOAT zeros or NaNs: their decoding to `+0.0` and the positive NaN rests on the source reading. No test makes a zero by `+`, `-`, `*` or `%`, or negates a DOUBLE zero and reads its sign, so those rows stay at the source reading. No test sorts -0.0 and 0.0 without a tiebreak key.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/numeric/test_sign_bit.test#L8-L38> in the FLOAT iteration `-0.0::float` is `-(0.0::FLOAT)`; stored, its signbit is true: negating a FLOAT zero gives -0.0 (fp32). In the DOUBLE iteration the same value cast to DOUBLE keeps the sign; `signbit(abs(x))` of -0.0 is false
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/optimizer/expression/test_float_identity.test#L8-L47> for FLOAT and DOUBLE under both ieee_floating_point_ops settings, `signbit(x / 1) = signbit(x)` for x in {'-0.0', 0}: `/ 1` keeps -0.0. The optimizer drops `/ 1` (the EXPLAIN plans match), so this pins the SQL result
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/order/order_by_negative_zero.test#L8-L32> DOUBLE and FLOAT -0.0 keep their signbit through ORDER BY v, id; `1.0 / v` → -inf for v = -0.0, inf for 0.0 (fp64)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/optimizer/rewrite_nan_null.test#L21-L75> `(-x) = 0` true, `(-x) > 0` and `(-x) < 0` false for x = 0.0 (VARCHAR results, fp64); `(-f) >= 0` over x::FLOAT counts both zeros (6, fp32)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/storage/compression/rle/rle_signed_zero.test#L10-L20> `WHERE x = 0` returns -0.0 and 0.0 (signbit false, true) from a DOUBLE column
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/optimizer/joins/join_on_floats.test#L5-L39> FLOAT '-0.0' joins '0.0' and '-NaN' joins 'NaN'; `b::text` prints `-0.0` and `-nan`: the column and the cast to VARCHAR keep both signs, equality ignores them (fp32)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/optimizer/joins/join_on_doubles.test#L5-L39> the same for DOUBLE (fp64)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/optimizer/test_fd_derived_groups.test#L33-L45> GROUP BY x, signbit(x) of 0e0 and -0e0 keeps two groups for DOUBLE and FLOAT; the comment states the zeros are equal keys
  - in [`engines/duckdb/replay/types__float.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/types__float.json) replay of nan_functions.test line 93: sin, cos and tan of 'inf'::DOUBLE come back as -nan on the replay's platform, where the test expects nan: libm's NaN sign passes through
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sqlite/result_helper.cpp#L543-L594> CompareValues: numeric results are cast to the column type and compared with Value::ValuesAreEqual
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/common/types.cpp#L1384-L1393> ApproxEqual: NaN equals NaN, non-finite values compare exactly, finite ones within 1 %
- 2026-11-04, probe, by characterization pipeline round 4 (probes; duckdb 2.0.0, Python, macOS arm64): `python -m sverify_dev.probe --observations --write` runs each query on a fresh connection under `TimeZone = 'UTC'` (or its own setup) and records the rows or the error as they come; `tests/test_probe.py::test_observations_are_current` checks they are current. Write `-0.0::DOUBLE` (the cast binds first, then the negation) or `'-0.0'::DOUBLE`: `(-0.0)::DOUBLE` negates the decimal 0.0, which is 0, and gives `+0.0`.
  - probe `zero-sign-arith` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `zero-sign-arith-columns` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `zero-sign-mod` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `zero-order-negative-first` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `zero-order-positive-first` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `zero-order-float` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `least-greatest-zero` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `least-greatest-zero-columns` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `least-greatest-nan-sign` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/data_types/numeric.html> silent on signed zero


## duckdb-ieee-arith-linux-x86-64: Double `+ - * /` are binary64, round to nearest even, on Linux x86_64 (D31)


Engine: duckdb 2.0.0; area: doubles; status: no-finding; evidence: probe.


Verdict: binary64, round to nearest even, no contraction, no flush to zero: native for D31

On Linux x86_64, C++ `double` operators, one vectorized kernel per operator: every result of `+ - * /` on doubles is the exact result rounded once to binary64, to nearest with ties to even, bit for bit, on 22432 operations (22432 per path).

The operands: every pair of a table of edge values (zeros, subnormals, the smallest normal, one and its neighbour, `2⁻⁵³`, `2⁵³`, the largest double, the infinities, NaN, and their negatives), pseudo-random operands at every exponent from 0 to 2046 paired with operands at random exponents, both ways round, and ties (`1 + 2⁻⁵³`, `1 + 3 · 2⁻⁵³`, subnormals times `0.5`).

No contraction: `a * b - c`, with `c` the rounded product of 2,000 random pairs whose product is inexact, is `0.0` for every pair; a fused multiply-add would give the residual. No flush to zero: every subnormal result is the subnormal.

Signed zeros and NaN agree with IEEE 754 on two columns; a NaN's sign is not compared (D31 leaves it open; polars-exec-platform records it per platform). Division by zero is left out: it is `on_division_by_zero` (the engine's `fp.div` facts).

No upstream test pins the platform's rounding; the probe is rerun per platform and engine version.

The reference: D31: `add`, `subtract`, `multiply` and `divide` of doubles are the exact result rounded once to binary64, to nearest, ties to even (`FloatCode.fadd` … in `core/Sverify/Core/FloatArith.lean`). The engine is native for D31 on this platform.

Options: `rounding`.

Rows of the choice tables: `fp.arith` `rounding` (fp64); `fp.div` `rounding` (fp64).

Constructs: `+`, `-`, `*`, `/`.

Settings: `{"ieee_floating_point_ops": true, "platform": ["Linux x86_64"]}`.

Provenance:

- 2026-11-07, probe, by sverify_dev.probe_float_arith -seed 929 (commit eb24c710), Python 3.12.3: Mismatches by class: \[{}\].
  - in [`python/tools/sverify_dev/probe_float_arith.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/probe_float_arith.py)


## duckdb-ieee-arith-macos-arm64: Double `+ - * /` are binary64, round to nearest even, on macOS arm64 (D31)


Engine: duckdb 2.0.0; area: doubles; status: no-finding; evidence: probe.


Verdict: binary64, round to nearest even, no contraction, no flush to zero: native for D31

On macOS arm64, C++ `double` operators, one vectorized kernel per operator: every result of `+ - * /` on doubles is the exact result rounded once to binary64, to nearest with ties to even, bit for bit, on 22432 operations (22432 per path).

The operands: every pair of a table of edge values (zeros, subnormals, the smallest normal, one and its neighbour, `2⁻⁵³`, `2⁵³`, the largest double, the infinities, NaN, and their negatives), pseudo-random operands at every exponent from 0 to 2046 paired with operands at random exponents, both ways round, and ties (`1 + 2⁻⁵³`, `1 + 3 · 2⁻⁵³`, subnormals times `0.5`).

No contraction: `a * b - c`, with `c` the rounded product of 2,000 random pairs whose product is inexact, is `0.0` for every pair; a fused multiply-add would give the residual. No flush to zero: every subnormal result is the subnormal.

Signed zeros and NaN agree with IEEE 754 on two columns; a NaN's sign is not compared (D31 leaves it open; polars-exec-platform records it per platform). Division by zero is left out: it is `on_division_by_zero` (the engine's `fp.div` facts).

No upstream test pins the platform's rounding; the probe is rerun per platform and engine version.

The reference: D31: `add`, `subtract`, `multiply` and `divide` of doubles are the exact result rounded once to binary64, to nearest, ties to even (`FloatCode.fadd` … in `core/Sverify/Core/FloatArith.lean`). The engine is native for D31 on this platform.

Options: `rounding`.

Rows of the choice tables: `fp.arith` `rounding` (fp64); `fp.div` `rounding` (fp64).

Constructs: `+`, `-`, `*`, `/`.

Settings: `{"ieee_floating_point_ops": true, "platform": ["macOS arm64"]}`.

Provenance:

- 2026-11-07, probe, by sverify_dev.probe_float_arith -seed 929 (commit eb24c710), Python 3.12.11: Mismatches by class: \[{}\].
  - in [`python/tools/sverify_dev/probe_float_arith.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/probe_float_arith.py)


## duckdb-literal-sign: A double literal keeps its sign, and a CASE returns its branch's bits


Engine: duckdb 2.0.1; area: doubles; status: no-finding; evidence: probe.


Verdict: no flip: CAST('-0.0' AS DOUBLE), NaN and -NaN come back bit for bit, directly and through a CASE branch

A double literal keeps its sign bit: `CAST('-0.0' AS DOUBLE)` is `0x8000000000000000`, `CAST('NaN' AS DOUBLE)` is `0x7ff8000000000000`, and `-(CAST('NaN' AS DOUBLE))` and `CAST('-NaN' AS DOUBLE)` are `0xfff8000000000000`, selected directly or as the value of a `CASE` branch.

A `CASE` returns the chosen branch's value unchanged: `CASE WHEN x = 0 THEN CAST('0.0' AS DOUBLE) ELSE x END` is +0.0 for x = 0.0 and x = -0.0, and `... THEN CAST('-0.0' AS DOUBLE) ...` is -0.0 for both, so the branch alone sets the zero's sign. x = 1.0 comes back as itself.

The bare SQL literal `-0.0` is a DECIMAL(2,1), not a double: a decimal has one zero, so it is 0.0 and converts to +0.0 (`0x0000000000000000`), also as a `CASE` branch beside a DOUBLE column, where the CASE converts it (duckdb-signbit). The double -0.0 is `CAST('-0.0' AS DOUBLE)` (`0x8000000000000000`), the form sverify's DuckDB SQL writes; `-(0.0::DOUBLE)` gives it too. sverify writes NaN as `CAST('NaN' AS DOUBLE)`.

The reference: One zero and one NaN (`zero_sign: ONE_ZERO`, `nan_kind: ONE_NAN`); an engine may return any member of a value's equivalence class (D47 amended, ruling 299). Each result here is the literal's own member.

Options: `zero_sign`, `nan_kind`.

Rows of the choice tables: `nan_kind` (fp64).

Constructs: `CASE`, `CAST AS DOUBLE`, `literal`.

Provenance:

- 2026-11-29, probe, by Claude session for \#2540 (ruling 301, item 2), duckdb 2.0.1 Python on macOS arm64: Raw bits from `struct.pack('>d', v).hex()` of the fetched Python floats. The same results through sverify's written plans (`run_plan(..., 'duckdb')` of `ibis.cases((x == 0, literal(-0.0)), else_=x)` and of `literal(nan)`).
  - `SELECT CASE WHEN x = 0 THEN CAST('0.0' AS DOUBLE) ELSE x END FROM t -- x = 0.0, -0.0, 1.0` gives `0000000000000000, 0000000000000000, 3ff0000000000000`
  - `SELECT CASE WHEN x = 0 THEN CAST('-0.0' AS DOUBLE) ELSE x END FROM t -- x = 0.0, -0.0, 1.0` gives `8000000000000000, 8000000000000000, 3ff0000000000000`
  - `SELECT CASE WHEN x = 0 THEN -0.0 ELSE x END FROM t -- x = 0.0, -0.0, 1.0; -0.0 is DECIMAL(2,1)` gives `0000000000000000, 0000000000000000, 3ff0000000000000`
  - `SELECT typeof(-0.0), CAST(-0.0 AS DOUBLE), typeof(CAST('-0.0' AS DOUBLE)), CAST('-0.0' AS DOUBLE)` gives `DECIMAL(2,1), 0000000000000000, DOUBLE, 8000000000000000`
  - `SELECT CAST('-0.0' AS DOUBLE), -(0.0::DOUBLE), -0.0` gives `8000000000000000, 8000000000000000, 0000000000000000`
  - `SELECT CAST('NaN' AS DOUBLE), -(CAST('NaN' AS DOUBLE)), CAST('-NaN' AS DOUBLE)` gives `7ff8000000000000, fff8000000000000, fff8000000000000`
  - `SELECT CASE WHEN x = 1 THEN CAST('NaN' AS DOUBLE) ELSE x END, CASE WHEN x = 1 THEN -(CAST('NaN' AS DOUBLE)) ELSE x END FROM t WHERE x = 1` gives `7ff8000000000000, fff8000000000000`


## duckdb-nan-equality: NaN equals NaN, of either sign: in `=`, `IN`, grouping, `DISTINCT`, joins and set operations


Engine: duckdb 2.0.0; area: doubles; status: no-finding; evidence: probe.


Verdict: `nan_equality: NAN_IS_NAN` natively

`'nan' = 'nan'` is true, `<>` false, and `'nan' = -'nan'` true: DuckDB compares doubles with NaN as one value above `+inf`, so the sign of a NaN never splits it. `IN`, `IS DISTINCT FROM`, `list_contains` and `list_position` find NaN; `FLOAT` behaves the same.

`GROUP BY`, `count(DISTINCT …)`, equi-joins and `INTERSECT` put `nan` and `-nan` in one group and match them; `-0.0` and `0.0` group and join together too (R14).

The reference: `NAN_IS_NAN` (#89, an override of IEEE equality) for `=`, grouping, `DISTINCT` and joins, with one NaN (`nan_kind: ONE_NAN`); docs/core-semantics.md lists DuckDB as `NAN_IS_NAN`. ST-4 records the gap in Substrait.

Options: `nan_equality`, `nan_zero_grouping`.

Rows of the choice tables: `cmp` `nan_equality` (fp32, fp64).

Constructs: `=`, `<>`, `IN`, `IS DISTINCT FROM`, `GROUP BY`, `DISTINCT`, `JOIN`, `INTERSECT`, `list_contains`.

See: upstream ledger [ST-4](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/spec-gaps.md#ST-4); issues [\#89](https://github.com/AlexanderNenninger/substrait-lean/issues/89).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe observations (duckdb 2.0.0, Python, macOS arm64; session duckdb-characterization-gaps): `python -m sverify_dev.probe --observations` runs each query on a fresh connection under `TimeZone = 'UTC'` (or its own setup) and records the rows as they come; `tests/test_probe.py::test_observations_are_current` checks they are current.
  - probe `nan-compare` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `nan-group` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `nan-distinct` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `nan-join` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `set-operations` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/types/float/nan_join.test>


## duckdb-nan-order: NaN compares greater than every other float


Engine: duckdb 2.0.0; area: doubles; status: no-finding; evidence: fuzz.


Verdict: `nan_order: GREATEST` natively (docs)

DuckDB departs from IEEE 754 in one point: NaN compares equal to NaN and greater than any other floating-point number, `+inf` included (`'nan' > sqrt(2)` is true). So `FLOAT` and `DOUBLE` have a total order, and [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest) and [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least) treat NaN as the largest value.

The docs state this for both floating-point types. They say nothing about the sign of a NaN in comparisons (duckdb-nan-equality: `nan = -nan` is true).

`min`, `max` and `quantile_cont` take the values in this order ("in the specified order"); the docs do not restate NaN's place for each aggregate. duckdb-quantile-disc probes `agg.order` for `fp64`.

Round 4 (probes): `median` and `quantile_cont` sort NaN above every number: of 1, 2, NaN, 3 the median is 2.5, `quantile_cont(x, 0.75)` and `quantile_cont(x, 1.0)` are NaN and `quantile_disc(x, 0.75)` is 3.0; of 1, NaN the median is NaN.

The reference: `nan_order: GREATEST`, NaN above `+inf`, for sorting, `MIN`, `MAX`, `<`, [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest) and [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least) (docs/core-semantics.md). Substrait's comparisons are IEEE (`NaN < x` false); ST-4 records the gap.

Options: `nan_order`.

Rows of the choice tables: `cmp` `nan_order` (fp64); `cmp` `nan_order` (fp32; evidence engine_test); `agg.order` `nan_order` (fp32; evidence engine_test); `agg.quant` `nan_order` (fp64; evidence probe).

Constructs: `<`, `>`, [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest), [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least), `min`, `max`, `quantile_cont`, `median`.

See: issues [\#89](https://github.com/AlexanderNenninger/substrait-lean/issues/89).

Provenance:

- 2026-11-04, docs, by characterization pipeline round 1 (doubles): https://duckdb.org/docs/stable/ redirects to the 2.0 docs.
  - <https://duckdb.org/docs/2.0/sql/data_types/numeric.html> Floating-Point Types: DuckDB follows IEEE 754 for Infinity, -Infinity and NaN with one exception, NaN compares equal to NaN and greater than any other floating point number; example `'nan' > sqrt(2)` is true
  - <https://duckdb.org/docs/2.0/sql/dialect/sql_quirks.html> NaN Values: 'NaN'::FLOAT = 'NaN'::FLOAT and 'NaN'::FLOAT \> 3 give floating point types a total order (beware the consequences for greatest / least)
- 2026-11-04, docs, by characterization pipeline round 1 (aggregates): The same sentence of the numeric types page, read for MIN, MAX and quantiles.
  - <https://duckdb.org/docs/2.0/sql/functions/aggregates> quantile_cont: the value at a position in the specified order; min and max
- 2026-11-04, source-reading, by characterization pipeline round 2 (doubles): Confirms `cmp` for fp32 and fp64; the aggregate rows stay at docs.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/common/vector_operations/comparison_operators.cpp#L24-L115> EqualsFloat, GreaterThanFloat, GreaterThanEqualsFloat, ComparatorFloat: NaN equals NaN and is greater than every other value, for float and double
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/include/duckdb/common/radix.hpp#L49-L160> sort keys: every NaN encodes to the top key, above +inf
- 2026-11-04, engine-test, by characterization pipeline round 3 (doubles): The comparisons and the sort put NaN above +inf at both widths. `quantile_cont` has no NaN test, so the `agg.quant` row stays at the docs.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/types/float/nan_test.test#L5-L115> for FLOAT and DOUBLE: `nan = nan` true; `f > 0` returns 1 and nan; `f > 'nan'` nothing; `f >= 'nan'` nan; `f < 'nan'` 1
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/types/float/nan_ordering.test#L8-L86> ORDER BY puts nan after inf ascending and first descending, also in top-n; `f > 0` counts the NaNs
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/optimizer/rewrite_nan_null.test#L35-L75> `(-x) > 0` and `>= 0` true, `< 0` false for NaN and -NaN (VARCHAR results); `(-f) >= 0` over x::FLOAT counts both NaNs
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/types/float/nan_minmax_order.test#L5-L39> MIN and MAX of FLOAT and DOUBLE: MAX is nan and MIN skips it, in any arrival order and grouped (agg.order, fp32)
- 2026-11-04, probe, by characterization pipeline round 4 (probes; duckdb 2.0.0, Python, macOS arm64): `python -m sverify_dev.probe --observations --write` runs each query on a fresh connection under `TimeZone = 'UTC'` (or its own setup) and records the rows or the error as they come; `tests/test_probe.py::test_observations_are_current` checks they are current.
  - probe `quantile-nan` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
- 2026-11-04, fuzz, by characterization pipeline round 5 (sverify_dev.duckdb_fuzz on homelab, Linux x86_64, budget 900 s per target): float_special: 16810 random DuckDB queries over DOUBLE columns and literals holding ±0, NaN, ±inf, 1.7e308, 0.1 and a subnormal, with + - \* / %, negation, abs, CASE, COALESCE and comparisons; Rel.eval under DuckDB's semantics agreed with DuckDB on every one (doubles compared to six decimals, so zero and NaN signs are not seen). The one disagreement is integer `i // i` at 0 (DuckDB raises).
  - in [`engines/duckdb/replay/fuzz__float_special.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/fuzz__float_special.json)


## duckdb-nested-float-compare: `=` and `<` of lists and structs: one zero and one NaN in their elements


Engine: duckdb 2.0.1; area: doubles; status: no-finding; evidence: probe.


Verdict: the zeros, and NaNs of either sign or payload, are equal element by element, and neither is less

Each pair of elements, `0.0` against `-0.0` (both ways), NaN against `-NaN`, NaN against a NaN with a payload, and the controls `0.0` and NaN against themselves, was put in a one-element list, a two-element list `[1.0, x]`, a list of lists `[[x]]`, a struct `{f: x}` and a struct holding a list `{f: [x]}`, and `a = b`, `a < b` and `b < a` were evaluated. In every shape `a = b` is true and neither `<` holds: element-wise, `=` and `<` hold the zeros equal and every NaN equal, as they do on doubles (duckdb-float-signs). The containers were registered from Arrow with exact bits.

This is the fact ruling 305 asked for before narrowing `zero_sign`'s scope at `=` and `<` of lists and structs.

The reference: `BinFn.apply .eq` of lists and structs compares their elements' canonical codes, and `.lt` orders them element by element by `Value.le`, one zero and one NaN (D31): the pairs are equal, and neither is less.

Options: `zero_sign`, `nan_equality`, `nan_order`.

Constructs: `=`, `<`, `LIST`, `STRUCT`.

Provenance:

- 2026-11-29, probe, by sverify_dev.probe_float_keys -compare (session parity-2539): DuckDB 2.0.1 (Python) on macOS arm64.
  - in [`python/tools/sverify_dev/probe_float_keys.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/probe_float_keys.py) python -m sverify_dev.probe_float_keys -compare \[-spark\]


## duckdb-pow-one-inf: `power(±1, ±inf)` and `power(1, NaN)` are 1, C's `pow`


Engine: duckdb 2.0.0; area: doubles; status: no-finding; evidence: probe.


Verdict: as the reference (`pow_one_inf` = `ONE`)

`power(1.0, 'inf')`, `power(1.0, '-inf')`, `power(-1.0, 'inf')`, `power(-1.0, '-inf')` and `power(1.0, 'nan')` are 1.0, C's `pow` (IEEE 754's `pow`, not its `powr`); `power('nan', 0.0)` is 1.0 too.

The reference: `pow_one_inf` = `ONE` (D40): `power` is C's `pow` on the raw doubles (`FloatCode.lift₂ Float.pow`). Spark's `StrictMath.pow` gives NaN there (spark-math-domain).

Options: `pow_one_inf`.

Rows of the choice tables: `fp.pow` `pow_one_inf` (fp64).

Constructs: `power`.

Provenance:

- 2026-11-09, probe, by session lowerings-271-7950fd, duckdb Python 2.0.0
  - `SELECT power(1.0, 'inf'::DOUBLE), power(1.0, '-inf'::DOUBLE), power(-1.0, 'inf'::DOUBLE), power(-1.0, '-inf'::DOUBLE), power(1.0, 'nan'::DOUBLE), power('nan'::DOUBLE, 0.0)` gives `1.0, 1.0, 1.0, 1.0, 1.0, 1.0`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 1 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-pow-one-inf


## duckdb-radians-degrees: `radians(x)` is `x * (pi / 180)` and `degrees(x)` is `x * (180 / pi)`, the constants multiplied


Engine: duckdb 2.0.0; area: doubles; status: no-finding; evidence: probe.


Verdict: no finding: the constants are rounded first, then one multiplication

`radians(x)` equals `x * (pi() / 180)` and `degrees(x)` equals `x * (180 / pi())` for every one of 100,000 random doubles in \[-500, 500). The other orders differ: `x * pi() / 180` equals `radians(x)` for 70,736 of them, `x * 180 / pi()` equals `degrees(x)` for 73,772. The SQL lift writes the first form (the constants of `math.pi / 180` and `180 / math.pi`).

The reference: The reference's elementary functions of doubles (`Functions.lean`) have no `radians` or `degrees`; the lift writes DuckDB's product (D54).

Constructs: `radians`, `degrees`.

Provenance:

- 2026-11-20, manual-repro, by lift-dates session (duckdb 2.0.0, Python, macOS arm64)
  - `select count(*) filter (radians(x)=x*(pi()/180)), count(*) filter (radians(x)=x*pi()/180), count(*) from (select random()*1000-500 x from range(100000))` gives `(100000, 70736, 100000)`
  - `select count(*) filter (degrees(x)=x*(180/pi())), count(*) filter (degrees(x)=x*180/pi()), count(*) from (select random()*1000-500 x from range(100000))` gives `(100000, 73772, 100000)`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 2 recorded queries (a multi-statement entry checked statement by statement). The second count reads unseeded `random()`, so its number differs from run to run; the stated equality held on 100,000 of 100,000.
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-radians-degrees


## duckdb-round-digits-2: `round(DOUBLE, d)`: an overflowing result keeps the input


Engine: duckdb 2.0.0; area: doubles; status: no-finding; evidence: probe.


Verdict: the reference (DuckDB 2.0's formula, \#335)

DuckDB rounds to `d` digits: `round(x · 10^d) / 10^d` for `d ≥ 0` and `round(x / 10^-d) · 10^-d` below zero, and gives `x` itself where that is not finite (`round(1.5e308, -308)` is `1.5e308`). Below zero, when `10^-d` is infinite, every finite `x` gives 0 (`round(1.5e308, -309)` is 0). DuckDB 1.4.1 gave 0 wherever a negative `d` left no finite result, which `duckdb-R15-round-digits` recorded.

The reference: `FloatCode.roundTo` (`core/Sverify/Core/Float.lean`) follows DuckDB 2.0's formula, and the Polars and SQL writers write it.

Options: `rounding`.

Rows of the choice tables: `fp.round` `rounding` (fp64).

Constructs: `round`.

Settings: `{"error_on_division_by_zero": [true, false], "ieee_floating_point_ops": [true, false]}`.

See: issues [\#242](https://github.com/AlexanderNenninger/substrait-lean/issues/242), [\#335](https://github.com/AlexanderNenninger/substrait-lean/issues/335); supersedes [duckdb-R15-round-digits](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/duckdb-facts.md#duckdb-R15-round-digits); superseded by [duckdb-round-digits-3](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/duckdb-facts.md#duckdb-round-digits-3).

Provenance:

- 2026-11-05, source-reading, by claude/api-to-sql-spark (#800): v2.0.0's `RoundOperatorPrecision` returns 0 when the modifier is infinite and the input when the rounded value is infinite or NaN; v1.4.1 returned 0 in both cases for a negative precision.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/math/numeric.cpp#L1002-L1026>
  - <https://github.com/duckdb/duckdb/blob/v1.4.1/extension/core_functions/scalar/math/numeric.cpp>
- 2026-11-05, probe, by claude/api-to-sql-spark (#800); tests/test_numeric.py::test_round_to_digits_is_duckdbs found it with xs=\[1.5e+308\], d=-308
  - `SELECT round(1.5e308::DOUBLE, -308), round(-1.5e308::DOUBLE, -308), round(1.5e308::DOUBLE, -309), round(5e307::DOUBLE, -308), round(42.0::DOUBLE, -1000)` gives `1.5e+308, -1.5e+308, 0.0, 1e+308, 0.0`
- 2026-11-29, probe, by ruling 292 session (duckdb 2.0.1, Python): The zero of `round(x, d)`, with its sign: a negative value that rounds to zero is IEEE's -0.0 where `10^|d|` is finite, (-0.004, 2), (-4.0, -1), (-0.4, 0) and (-5e-324, 300), and -0.0 stays -0.0 at (-0.0, 2). Where `10^|d|` is infinite (d = -1000, -309), every finite input gives +0.0, -0.0 and -42.0 included. NaN and ±inf stay; (-1.5e308, -308) is -1.5e308. The zero template over it, `CASE WHEN x < 0 AND round(x, d) = 0 THEN 0.0 ELSE round(x, d) END`, and sverify's written rendering give +0.0 at each negative input but -0.0 at d = 2, which stays -0.0.
  - in [`engines/duckdb/probes/round_digits_zero_sign.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/round_digits_zero_sign.py)


## duckdb-round-digits-3: `round(DOUBLE, d)` at 1 ≤ d ≤ 22: the exact product decides a midpoint


Engine: duckdb 2.0.1; area: doubles; status: open; evidence: probe.


Verdict: another value than the reference at a midpoint product, for 1 ≤ d ≤ 22

DuckDB 2.0.1 rounds to `d` digits as 2.0.0 does (`duckdb-round-digits-2`), except at `1 ≤ d ≤ 22`: where `x · 10^d` rounds onto a midpoint that the stored `x` is not on, the exact product decides. `round(2.675, 2)` is `2.67`, where `round(2.675 * 100) / 100` is `2.68`.

Over about 12,000 doubles near a half per digit count, 1,970 to 2,120 differ at each of d = 1, 2, 3, 6, 15 and 22, and none at d = -3, -1, 0, 23, 25, 30, 100 and 308. At d ≥ 309, where `10^d` is infinite, the formula leaves no finite result and DuckDB gives `x`, as 2.0.0 does.

The sign of a zero is as `duckdb-round-digits-2` records at 2.0.1.

The reference: `FloatCode.roundTo` (`core/Sverify/Core/FloatArith.lean`) is 2.0.0's formula, `round(x · 10^d) / 10^d`, which DuckDB 2.0.1 no longer computes at 1 ≤ d ≤ 22 (#2825).

Options: `rounding`.

Rows of the choice tables: `fp.round` `rounding` (fp64).

Constructs: `round`.

Settings: `{"error_on_division_by_zero": [true, false], "ieee_floating_point_ops": [true, false]}`.

See: issues [\#2825](https://github.com/AlexanderNenninger/substrait-lean/issues/2825); supersedes [duckdb-round-digits-2](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/duckdb-facts.md#duckdb-round-digits-2).

Provenance:

- 2026-11-29, source-reading, by strictness-audit (#2824, \#2825)
  - <https://github.com/duckdb/duckdb/blob/v2.0.1/extension/core_functions/scalar/math/numeric.cpp#L1028-L1041> `RoundOperatorPrecision`: for 1 ≤ d ≤ 22 a midpoint the product rounds onto, which the input is not on, is decided by the exact product; v2.0.0 has no such branch
- 2026-11-29, probe, by lift-audit session (#2825), DuckDB 2.0.1 (Python) on macOS arm64: The second query compares `round(x, d)` with the formula in DuckDB's own arithmetic, over doubles at and next to `(k + 0.5) / 10^d`.
  - `SELECT round(2.675::DOUBLE, 2), round(2.675::DOUBLE * 100) / 100, round(-2.675::DOUBLE, 2), round(527.55::DOUBLE, 1), round(37.485::DOUBLE, 2), round(858.3095::DOUBLE, 3), round(2.5::DOUBLE, 0), round(0.125::DOUBLE, 2), round(1.005::DOUBLE, 2), round(2.675e-21::DOUBLE, 23), round(2.675e-21::DOUBLE * 1e23) / 1e23` gives `(2.67, 2.68, -2.67, 527.5, 37.48, 858.309, 3.0, 0.13, 1.0, 2.6800000000000003e-21, 2.6800000000000003e-21)`
  - `import duckdb, math, random; random.seed(7); con = duckdb.connect(); for d in [-3, -1, 0, 1, 2, 3, 6, 15, 22, 23, 25, 30, 100, 308, 309, 400]: e = min(max(d, -300), 300); ks = [random.randint(-10**6, 10**6) for _ in range(4000)]; vs = [(k + 0.5) / 10**e if e >= 0 else (k + 0.5) * 10**(-e) for k in ks]; xs = [w for v in vs for w in (v, math.nextafter(v, math.inf), math.nextafter(v, -math.inf))] + [2.675, -2.675, 1.005, 0.125, 1e300, -1e-300, 5e-324]; con.execute('CREATE OR REPLACE TABLE t AS SELECT unnest(?::DOUBLE[]) x', [xs]); m = f'pow(10.0, {abs(d)})'; g = f'round(x * {m}) / {m}' if d >= 0 else f'round(x / {m}) * {m}'; print(d, con.execute(f'SELECT count(*) FILTER (WHERE NOT (r IS NOT DISTINCT FROM g OR isinf(g) OR isnan(g))), count(*) FILTER (WHERE isinf(g) OR isnan(g)) FROM (SELECT round(x, {d}) r, {g} g FROM t)').fetchone(), len(xs))` gives `-3 (0, 0); -1 (0, 0); 0 (0, 0); 1 (2013, 0); 2 (1968, 0); 3 (1973, 0); 6 (1974, 0); 15 (2122, 1); 22 (2001, 1); 23 (0, 1); 25 (0, 1); 30 (0, 1); 100 (0, 1); 308 (0, 3); 309 (0, 12007); 400 (0, 12007), of 12007 rows each: the rows that differ from the formula where it is finite, and the rows where it is not`


## duckdb-signbit: signbit reads the sign of -0.0 and of NaN


Engine: duckdb 2.0.0; area: doubles; status: decided; evidence: probe.


Verdict: recorded: signbit is a black box Lean evaluates away from NaN

`signbit(x)` is the IEEE sign bit of the double `x`: TRUE for `'-0.0'::DOUBLE`, `-(0.0::DOUBLE)` and `-'nan'::DOUBLE`, FALSE for `+0.0` and `'nan'::DOUBLE`. The literal `-0.0` is a DECIMAL, which converts to `+0.0`, so `signbit(-0.0)` is FALSE. An integer argument is converted to a double.

The docs are silent on the type of the literal `-0.0`, a DECIMAL that loses the sign: a docs gap. No upstream test pins `signbit(-0.0)` of the literal; it may change between versions.

The reference: The model's double codes keep a zero's sign (D31: `-0.0` is its own code) and have one NaN (`core/Sverify/Core/Float.lean`), so they determine `signbit` everywhere but at NaN. `signbit` is a black box (#328) whose only law is `nonNull`; Lean's evaluator gives `c < 0` for every code but NaN's and refuses to print rows at NaN (#2154).

Options: `nan_kind`, `zero_sign`.

Rows of the choice tables: `fp.neg` `zero_sign` (fp64); `nan_kind` (fp64).

Constructs: `signbit`.

See: upstream ledger [ST-4](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/spec-gaps.md#ST-4); issues [\#328](https://github.com/AlexanderNenninger/substrait-lean/issues/328).

Provenance:

- 2026-11-04, probe, by Claude session for \#328 (duckdb 2.0.0, Python)
  - `SELECT signbit(-0.0), signbit(0.0), signbit('nan'::DOUBLE), signbit(-1), signbit(NULL::DOUBLE), signbit(-'nan'::DOUBLE)` gives `false, false, false, true, NULL, true`
  - `SELECT signbit('-0.0'::DOUBLE), signbit(-(0.0::DOUBLE)), signbit(-'nan'::DOUBLE)` gives `true, true, true`
  - test `python/tests/test_black_box.py::test_signbit_keeps_its_laws_on_random_data`
- 2026-11-04, source-reading, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/math/numeric.cpp#L1724-L1744> signbit: FLOAT and DOUBLE overloads, std::signbit
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/functions/numeric.html> signbit: 'Returns whether the signbit is set or not'
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/numeric/test_sign_bit.test#L8-L38> FLOAT and DOUBLE: signbit(-3) true, stored -0.0 true, signbit(abs(-0.0)) false
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 2 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-signbit


## duckdb-ulp-arith: `+ - * /` on DOUBLE and FLOAT round once


Engine: duckdb 2.0.0; area: doubles; status: no-finding; evidence: probe.


Verdict: correctly rounded (≤ 0.5 ulp) in each type, also a division by a literal

`+`, `-`, `*` and `/` on DOUBLE are the C++ operators on `double`, on FLOAT the operators on `float`: one IEEE operation, rounded once to nearest, ties to even, in the operands' own type. A FLOAT operation stays in binary32 and returns FLOAT. A division by a literal is the same division.

Bounds in ulps of the result type: add, sub, mul, div ≤ 0.5 for fp64 and fp32 (correctly rounded); `x / c` for a literal `c` ≤ 0.5. Observed on macOS arm64, 3 000 inputs each: max 0.5000 and 0 results off the correctly rounded value, for every operation and type. These are hardware operations, so the bound holds on every platform; the Linux run should give the same.

The reference: `add`, `subtract`, `multiply` and `divide` on doubles round once, `rounding: TIE_TO_EVEN` (Lean's native `Float`). sverify's ε for them is 0.5 ulp (#85).

Options: `rounding`, `fp32`.

Rows of the choice tables: `fp.arith` `rounding` (fp32, fp64); `fp.div` `rounding` (fp32, fp64).

Constructs: `+`, `-`, `*`, `/`.

Settings: `{"platform": "macOS arm64"}`.

Provenance:

- 2026-11-04, source-reading, by characterization pipeline round 5 (ulp bounds)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/add.cpp#L17-L27> AddOperator: `left + right` on float and on double
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/multiply.cpp#L17-L27>
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/arithmetic.cpp#L1144-L1154> DivideOperator: `left / right` on float and on double
- 2026-11-04, probe, by characterization pipeline round 5 (ulp bounds): Probe script ulp_probe.py (session scratchpad, not in the repository), run from python/ as `uv run --with mpmath python ulp_probe.py --n 3000 --seed 1 --out ulp.json`: about 3 000 inputs per operation and type, random and hard cases, against mpmath at 256 bits. 'bad' counts results that differ from the correctly rounded value; the max is in ulps of the result type at the exact value's binade. DuckDB runs on a table loaded from Parquet, Polars on a LazyFrame with collect(engine='streaming'), so the column kernels run. DuckDB 2.0.0 and Polars 2.1.0 (Python wheels), macOS 26.6 arm64, Python 3.12.11, mpmath 1.3.0.
  - `SELECT a + b, a - b, a * b, a / b FROM t -- t(a DOUBLE, b DOUBLE), 3 000 rows: random signs and exponents in [-60, 60], every fifth pair nearly equal` gives `max 0.5000, 0.5000, 0.4994, 0.4999 ulp; 0 of 3 000 off the correctly rounded value for each`
  - `SELECT a + b, a - b, a * b, a / b FROM t -- t(a FLOAT, b FLOAT), the same pairs rounded to binary32` gives `max 0.5000, 0.5000, 0.5000, 0.5000 ulp of binary32; 0 of 3 000 off; result type FLOAT`
  - `SELECT a / CAST(c AS DOUBLE) FROM t -- c in 49, 3, 10, 0.1, 7.3; also with FLOAT` gives `max 0.4898, 0.3333, 0.4000, 0.5000, 0.4997 ulp (fp64), the same for fp32; 0 of 3 000 off`


## duckdb-ulp-libm: Elementary functions and logarithms: the platform libm on doubles


Engine: duckdb 2.0.0; area: doubles; status: open; evidence: probe.


Verdict: sqrt correctly rounded; macOS: tan 2.4 ulp, log(b, x) 1.4 ulp, the rest \< 1 ulp; Linux: glibc's bounds

Each function is one `<cmath>` call on `double` (`std::sqrt`, `std::exp`, `std::log`, `std::log10`, `std::log2`, `std::pow`, `std::sin`, …): the platform's libm, so every bound but sqrt's is platform-dependent. `log(b, x)` is `log10(x) / log10(b)`: two libm calls and a division. `pow` has no shortcuts. A FLOAT argument widens exactly to DOUBLE and the result is DOUBLE (duckdb-float-math-double), so an fp32 input gets the fp64 libm answer.

Max error in ulps of the DOUBLE result, measured on macOS arm64 (3 000 inputs each, fp64 inputs / FLOAT inputs widened): sqrt 0.5 / 0.5 (correctly rounded on every platform); exp 0.502 / 0.504; ln 0.500 / 0.500; log10 0.500 / 0.498; log2 0.502 / 0.498; log(b, x) 1.42 / 1.44; pow 0.504 / 0.503 (also with integer exponents 2 to 9: ≤ 0.505); sin 0.77 / 0.62; cos 0.83 / 0.77; tan 2.30 / 2.40; asin 0.61 / 0.61; acos 0.89 / 0.89; atan 0.72 / 0.64; atan2 0.56 / 0.51.

tan exceeds 1 ulp on macOS: 1 252 of 3 000 results miss the correctly rounded value, at moderate arguments too, e.g. tan(1.0391439199447632) = 1.7002787929535204 where the correctly rounded value is 1.7002787929535208 (1.9 ulp). log(b, x) misses on a quarter of the inputs. ln, log10 and log2 were correctly rounded on every probed input but log2 once (0.502); exp, pow, atan2 within 0.51.

Cast back to FLOAT, every FLOAT-input result above was within 0.5 ulp of binary32 (0 off the correctly rounded binary32 value for each function): the extra rounding from DOUBLE to FLOAT can only matter when the DOUBLE lies within its own error of a binary32 midpoint.

Linux x86_64 (glibc, version unknown; the bounds are the glibc 2.39 manual's): exp, ln, sin, cos, asin, acos, atan, pow 1 ulp; log10, log2 2 ulp; atan2, tan, sqrt no known error; log(b, x) then about 2 · 2 + 0.5 ulp by its formula. To be measured on homelab.

Linux x86_64 (glibc 2.39), same 3000 inputs per function: most functions are within about 0.5 ulp where macOS is not (sin 0.50 against 0.77, acos 0.50 against 0.89, tan at moderate arguments 0.51 against 2.4), but `cos` and `tan` of DOUBLE reach 7.95 and 14.36 ulp at x = 5.319372648326541e+255, near a zero of `cos` (glibc gives cos = -4.68716592425462e-19, the exact value is -4.6871659242546276e-19; macOS is within 0.05 ulp there, checked with mpmath at 3000 bits). `log10` reaches 1.35 ulp on Linux (0.50 on macOS) and `log(b, x)` 1.47 to 1.56. So no libm-backed function has a platform-independent bound below glibc's: take the larger of the two columns, and more for huge arguments of `cos` and `tan`.

The docs are silent on the math functions' accuracy: a docs gap. No upstream test pins this, and none can, since DuckDB's sqllogictests compare floating results within 1 %; it may change between versions.

The reference: The reference computes these with Lean's `Float`, which calls the same platform libm, and fixes `rounding: TIE_TO_EVEN`; the core leaves the last bits to each engine (#54). sverify's ε for a function is the engine's bound on the platform it runs on (#85), so the ε table needs a column per platform.

Options: `rounding`, `fp32`.

Rows of the choice tables: `fp.elem` `rounding` (fp32, fp64); `fp.pow` `rounding` (fp32, fp64); `fp.atan2` `rounding` (fp32, fp64); `fp.log` `rounding` (fp32, fp64).

Constructs: `sqrt`, `exp`, `ln`, `log10`, `log2`, `log`, `pow`, `power`, `sin`, `cos`, `tan`, `asin`, `acos`, `atan`, `atan2`.

Settings: `{"ieee_floating_point_ops": true, "platform": ["macOS arm64", "Linux x86_64"]}`.

Provenance:

- 2026-11-04, source-reading, by characterization pipeline round 5 (ulp bounds)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/math/numeric.cpp#L1306-L1320> exp: std::exp
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/math/numeric.cpp#L1327-L1342> pow: std::pow, a raise for 0 to a negative power unless ieee_floating_point_ops
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/math/numeric.cpp#L1414-L1439> sqrt: std::sqrt
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/math/numeric.cpp#L1468-L1608> ln, log10, log2: std::log, std::log10, std::log2
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/math/numeric.cpp#L1539-L1555> log(b, x): Log10Operator(x) / Log10Operator(b)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/math/numeric.cpp#L1827-L1998> sin, cos, tan, asin, atan, atan2, acos: std:: on double
- 2026-11-04, docs, by characterization pipeline round 5 (ulp bounds): For the Linux x86_64 column. The glibc version on a given Linux machine is unknown here (`ldd --version` gives it); the 2.39 table is the last that lists x86_64. macOS's libm documents no error bounds (the SDK's man pages for sin, tan, log, pow state special values only), so the macOS column rests on the probe.
  - <https://sourceware.org/glibc/manual/2.39/html_node/Errors-in-Math-Functions.html> glibc 2.39 manual, table 'Known Maximum Errors in Math Functions', x86_64 column, in ulps: double acos 1, asin 1, atan 1, atan2 -, cos 1, exp 1, log 1, log10 2, log2 2, pow 1, sin 1, sqrt -, tan -; float acosf 1, asinf 1, atanf 1, atan2f 2, cosf 1, expf 1, logf 1, log10f 2, log2f 1, powf 1, sinf 1, sqrtf -, tanf 1. '-' is no known error beyond correct rounding.
  - <https://sourceware.org/glibc/manual/latest/html_node/Errors-in-Math-Functions.html> The current manual drops the table: glibc aims at results 'within a few ulp' and correct rounding only for sqrt, fma, rint and string conversions; its test suite flags errors above 9 ulp. The numbers are the largest errors glibc's tests have found, not proved bounds.
- 2026-11-04, probe, by characterization pipeline round 5 (ulp bounds): Probe script ulp_probe.py (session scratchpad, not in the repository), run from python/ as `uv run --with mpmath python ulp_probe.py --n 3000 --seed 1 --out ulp.json`: about 3 000 inputs per operation and type, random and hard cases, against mpmath at 256 bits. 'bad' counts results that differ from the correctly rounded value; the max is in ulps of the result type at the exact value's binade. DuckDB runs on a table loaded from Parquet, Polars on a LazyFrame with collect(engine='streaming'), so the column kernels run. DuckDB 2.0.0 and Polars 2.1.0 (Python wheels), macOS 26.6 arm64, Python 3.12.11, mpmath 1.3.0.

Hard cases included: ln, log10, log2 at 1 ± k·2^-52 and 1 ± 1e-6; sin, cos, tan at multiples of π/2 ± 1e-6, at \|x\| up to 1e308 (1e22, 6381956970095103·2^797); asin, acos near 0.5 and ±1; exp near 0 and up to ±700. - `SELECT sqrt(x), exp(x), ln(x), log10(x), log2(x), sin(x), cos(x), tan(x), asin(x), acos(x), atan(x) FROM t -- t(x DOUBLE), one function per run on its own inputs` gives `max ulp (results off the correctly rounded value of 3 000): sqrt 0.49998 (0), exp 0.5015 (5), ln 0.5000 (0), log10 0.4999 (0), log2 0.5017 (1), sin 0.7687 (108), cos 0.8319 (118), tan 2.3017 (1 252), asin 0.6068 (121), acos 0.8857 (274), atan 0.7217 (13)` - `SELECT atan2(a, b), pow(a, b), log(a, b) FROM t -- t(a DOUBLE, b DOUBLE)` gives `atan2 0.5561 (10), pow 0.5044 (4), log(b, x) 1.4218 (741 of 3 000) at log(7.5, 6.433942787503329e-50)` - `SELECT pow(x, n) FROM t -- n = 2 … 9, x in ±[0.5, 2]` gives `max 0.4994 to 0.5053 ulp; at most 5 of 3 000 off` - `the same functions on t(x FLOAT)` gives `DOUBLE results: sqrt 0.5, exp 0.5036, ln 0.4999, log10 0.4977, log2 0.4984, sin 0.6240, cos 0.7690, tan 2.4028 (958 of 2 323), asin 0.6122, acos 0.8898, atan 0.6414, atan2 0.5104, pow 0.5030, log(b, x) 1.4368; CAST(… AS FLOAT) of each ≤ 0.5000 ulp of binary32, 0 off` - `SELECT tan(CAST(1.0391439199447632 AS DOUBLE))` gives `1.7002787929535204 (mpmath: 1.70027879295352078…, correctly rounded 1.7002787929535208); the same from Python's math.tan and libSystem's tan via ctypes` - 2026-11-04, probe, by characterization pipeline platform run (homelab, Linux x86_64, glibc 2.39-0ubuntu8.9; scratchpad ulp_probe.py -n 3000 -seed 1, the same inputs as the macOS run): Same seed and inputs as the macOS measurement. - ulp_probe.py output on homelab: cos fp64 max 7.954598 ulp, tan fp64 max 14.360645 ulp at 5.319372648326541e+255; sin 0.501170, asin 0.501869, acos 0.501590, atan 0.499671, atan2 0.499917, log10 1.347590 (DuckDB), log(b, x) 1.470205 (DuckDB), 2.132601 (Polars) - `python3 -c 'import math; x=5.319372648326541e+255; print(repr(math.cos(x)), repr(math.tan(x)))'` gives `-4.68716592425462e-19 -2.1334853857537075e+18` - 2026-11-04, docs, by characterization pipeline reverse pass - <https://duckdb.org/docs/2.0/sql/data_types/numeric.html> IEEE 754 to the extent the processor, OS and compiler support it; no accuracy stated for math functions - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sqlite/result_helper.cpp#L543-L594> float results compared approximately (1 %): no upstream test can pin ulps


## duckdb-ulp-round: `round(x, d)`: one rounding after the decimal pick


Engine: duckdb 2.0.0; area: doubles; status: no-finding; evidence: probe.


Verdict: result ≤ 0.5 ulp from the decimal it picks; the pick follows x·10^d, off the exact decimal on near-ties

`round(x, d)` for `d ≥ 0` computes `std::round(x · 10^d) / 10^d` in double (`10^d` from `std::pow(10, d)`, exact up to 10^22), and a FLOAT input widens to double and casts the quotient back to FLOAT. The product rounds once, then `std::round` picks an integer `n` (ties away from zero), and the division rounds `n / 10^d` once, correctly.

Bounds: the result is within 0.5 ulp of `n / 10^d` for fp64 (observed max 0.4998 for d up to 12), and for FLOAT within 0.5 ulp of binary32 in the probes (two roundings, double then float). The pick `n` is the exact decimal rounding of `x` except where `x · 10^d` rounds onto or across a tie: on random decimals with d to d + 4 digits, 0.6 to 4.6 % of the fp64 inputs (9 to 46 of 1 000), and on decimal-text ties such as 0.865 or 4.05, about half. Off by one unit in the d-th digit there. FLOAT inputs had no wrong pick (0 of 3 000 per d), since a binary32 value times 10^d is exact enough in double.

No libm beyond `pow(10, d)` and the hardware `round`, so the bound is platform-independent where `pow(10, d)` is exact (d ≤ 22).

The reference: The reference's `round` with digits is DuckDB's formula (#335, duckdb-R15-round-digits), `TIE_AWAY_FROM_ZERO`, so the pick matches; the error to the exact decimal is the formula's, and only the final division's 0.5 ulp is rounding error in the \#85 sense.

Options: `rounding`, `fp32`.

Rows of the choice tables: `fp.round` `rounding` (fp32, fp64).

Constructs: `round`.

Settings: `{"platform": "macOS arm64"}`.

Provenance:

- 2026-11-04, source-reading, by characterization pipeline round 5 (ulp bounds)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/math/numeric.cpp#L977-L987> RoundHalfAwayFromZero::Nearest: std::round
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/math/numeric.cpp#L1001-L1026> RoundOperatorPrecision: std::pow(10, d), Nearest(input \* modifier) / modifier, LossyNumericCast to the result type
- 2026-11-04, probe, by characterization pipeline round 5 (ulp bounds): Probe script ulp_probe.py (session scratchpad, not in the repository), run from python/ as `uv run --with mpmath python ulp_probe.py --n 3000 --seed 1 --out ulp.json`: about 3 000 inputs per operation and type, random and hard cases, against mpmath at 256 bits. 'bad' counts results that differ from the correctly rounded value; the max is in ulps of the result type at the exact value's binade. DuckDB runs on a table loaded from Parquet, Polars on a LazyFrame with collect(engine='streaming'), so the column kernels run. DuckDB 2.0.0 and Polars 2.1.0 (Python wheels), macOS 26.6 arm64, Python 3.12.11, mpmath 1.3.0.
  - `SELECT round(x, d) FROM t -- d in 0, 1, 2, 3, 5, 8, 12; t(x DOUBLE): 1 000 random decimals with d … d+4 digits, 1 000 decimal-text ties (k·10^-d ± 0.5·10^-d), 1 000 k/10^d + 5/10^(d+1)` gives `final rounding ≤ 0.4000, 0.4800, 0.4960, 0.4995, 0.4999, 0.4998 ulp (d = 1 … 12), 0 at d = 0; wrong pick 0, 703, 816, 862, 837, 785, 994 of 3 000 (0, 9, 15, 12, 9, 7, 46 of the 1 000 random decimals), e.g. round(4.05, 1) = 4.1 (the double is below 4.05)`
  - `the same on t(x FLOAT)` gives `≤ 0.5 ulp of binary32 from the exact decimal rounding; 0 wrong picks for every d`


# strings


## duckdb-F4: Collations, macros and identifiers


Engine: duckdb 2.0.0; area: strings; status: no-finding; evidence: probe.


Verdict: frontend

DuckDB has collations (`NOCASE`, `NOACCENT`), macros that shadow functions, and case-insensitive identifiers.

The reference: The replay skips queries under a collation or macro, and follows the identifiers.

Options: `case_sensitivity`, `type_names`.

Constructs: `COLLATE`, `CREATE MACRO`.

Provenance:

- 2026-11-01, replay, by commit 20b02e9: Recorded from the replay's translation of DuckDB's SQL to DataFusion's (`sverify_dev.slt.translate`).
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what the fact states.
  - `SELECT 'a' = 'A', 'a' COLLATE NOCASE = 'A', 'é' COLLATE NOACCENT = 'e'` gives `[(False, True, True)]` in [`engines/duckdb/probes/facts_2_0_1.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_2_0_1.py)
  - `SELECT MyCol FROM (SELECT 1 AS mycol)` gives `[(1,)]` in [`engines/duckdb/probes/facts_2_0_1.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_2_0_1.py)


## duckdb-R13: [substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring) with a negative start


Engine: duckdb 2.0.0; area: strings; status: fixed; evidence: probe.


Verdict: fixed (#209): `WRAP_FROM_END`

`WRAP_FROM_END` is native, but sverify's SQL normalizes the start for every engine (`CASE WHEN a < 0 THEN a + length + 1`, then the `LEFT_OF_BEGINNING` normalization it already had).

DataFusion's own [substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring) is `LEFT_OF_BEGINNING`, so a wrapping one whose start is not a constant ≥ 0 is refused there.

[substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring) counts code points from 1 (`ONE_BASED_CHARS`): DuckDB's tests take `substring(s, 1, 1)` and `substring(s, 2, 1)` of emoji strings, `substring('A3🦤u🦆f', -3, 3)` = `u🦆f` and `substring('🦤🦆f', -3, 2)` = `🦤🦆`, and the replay agrees with the reference on each.

The writer's rendering of the reference's substring (`Writer.substring`) calls [substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring) with starts of at least 1 only: from a start below 1 it takes the characters from 1 to `a + n - 1`, and without a length the whole string.

The reference: Substrait: `negative_start: [WRAP_FROM_END, LEFT_OF_BEGINNING, ERROR]`.

Lean: was `LEFT_OF_BEGINNING`, as DataFusion does (`substring('hello' FROM -2 FOR 2) = ''`). Fixed (#209): the reference is `WRAP_FROM_END` when the plan omits the option (`Text.substrWrap`: `'lo'`; a start that wraps past the beginning, or 0, is left of it, so `substring('hello', -10, 7) = 'he'`, as in DuckDB). A plan that sets `LEFT_OF_BEGINNING` gets that (sverify's Ibis producer sets it for the starts it computes); [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) is refused.

Options: `negative_start`, `string_positions`.

Rows of the choice tables: `str.sub` `negative_start` (string); `str.sub` `string_positions` (string; evidence engine_test).

Constructs: [substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring).

See: about 10 entries of the replay ledger; issues [\#209](https://github.com/AlexanderNenninger/substrait-lean/issues/209), [\#2824](https://github.com/AlexanderNenninger/substrait-lean/issues/2824).

Provenance:

- 2026-11-01, replay, by sverify_dev.slt on DataFusion 51's plans (commit 7dbf2f7)
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/function/string/test_substring.test> lines 129,207
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/types/string/test_unicode.test> lines 31-41
  - in [`engines/duckdb/replay/function__string.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/function__string.json)
- 2026-11-02, source-reading, by commit 5b168e0 (#209): substring counts a negative start from the end.
- 2026-11-04, replay, by characterization pipeline session (string_positions rows)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/types/string/test_unicode.test#L20-L41> substring of emoji strings, positive and negative starts: code points
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/string/test_substring.test#L14> substring('🦆ab', 1, 0) is ''
  - in [`engines/duckdb/replay/types__string.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/types__string.json) test_unicode.test lines 20, 31, 36, 41: agree
  - in [`engines/duckdb/replay/function__string.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/function__string.json) test_substring.test line 14: agree
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what the fact states.
  - `SELECT substring('hello', -3, 2), substring('hello', 0, 2), substring('héllo', 2, 2)` gives `[('ll', 'h', 'él')]` in [`engines/duckdb/probes/facts_2_0_1.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_2_0_1.py)
- 2026-12-05, probe, by session quantile-2983 (#2824, ruling 314)
  - in [`engines/duckdb/tests/test_duckdb_renderings.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/tests/test_duckdb_renderings.py) test_substring_from_a_start_below_one: starts from -2^31 to 2^31 - 1, below and past the string, by lengths 0, 1, 3, 10 and none, equal the reference.


## duckdb-R15-digests: `md5`, `sha256` of VARCHAR


Engine: duckdb 2.0.0; area: strings; status: no-finding; evidence: probe.


Verdict: the reference

Gives the reference's value on every probed row.

The reference: `md5`, `sha256`.

Options: [digests](../reference/io.Stored.md#sverify.io.Stored.digests).

Constructs: `md5`, `sha256`.

Settings: `{"error_on_division_by_zero": [true, false], "ieee_floating_point_ops": [true, false]}`.

See: issues [\#242](https://github.com/AlexanderNenninger/substrait-lean/issues/242), [\#50](https://github.com/AlexanderNenninger/substrait-lean/issues/50).

Provenance:

- 2026-11-02, probe, by sverify_dev.probe (#50, commit f1c86f3): `sverify_dev.probe` runs the function at each signature on edge cases (0, ±1, ±2, 3, ±7, the 64-bit bounds, 0.5, ±2.5, 1e308, ±inf, NaN, NULL), one row at a time from columns, under every combination of `error_on_division_by_zero` and `ieee_floating_point_ops`. Lean evaluates the Substrait call on the same rows once per candidate value of its option (`substrait-check --outcomes`), and the candidates whose outcomes all match are DuckDB's options. No input is -0.0 (duckdb-R14).
  - probe `md5(VARCHAR)` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `sha256(VARCHAR)` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)


## duckdb-R15-regexp: `regexp_extract`, `regexp_replace` of constant patterns, on ASCII text


Engine: duckdb 2.0.0; area: strings; status: no-finding; evidence: probe.


Verdict: the reference (RE2's meaning, \#50)

With and without `'g'`, DuckDB gives the reference's value on every probed row.

The reference: `regexp_extract`, `regexp_replace`: RE2's meaning (#50).

Options: `regex_dialect`, `non_ascii_text`.

Rows of the choice tables: `str.ascii` `non_ascii_text` (string).

Constructs: `regexp_extract`, `regexp_replace`.

Settings: `{"error_on_division_by_zero": [true, false], "ieee_floating_point_ops": [true, false]}`.

See: issues [\#242](https://github.com/AlexanderNenninger/substrait-lean/issues/242), [\#50](https://github.com/AlexanderNenninger/substrait-lean/issues/50).

Provenance:

- 2026-11-02, probe, by sverify_dev.probe (#50, commit f1c86f3): `sverify_dev.probe` runs the function at each signature on edge cases (0, ±1, ±2, 3, ±7, the 64-bit bounds, 0.5, ±2.5, 1e308, ±inf, NaN, NULL), one row at a time from columns, under every combination of `error_on_division_by_zero` and `ieee_floating_point_ops`. Lean evaluates the Substrait call on the same rows once per candidate value of its option (`substrait-check --outcomes`), and the candidates whose outcomes all match are DuckDB's options. No input is -0.0 (duckdb-R14).
  - probe `regexp_extract(VARCHAR, '^(a+)(b)?', 2)` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `regexp_replace(VARCHAR, 'a+', '<\0>')` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `regexp_replace(VARCHAR, 'a+', '<\0>', 'g')` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)


## duckdb-ascii: `ascii`: the first character's code point, also past ASCII


Engine: duckdb 2.0.0; area: strings; status: shimmed; evidence: engine_test.


Verdict: `ascii` of a non-ASCII first character is its code point; the reference raises (`non_ascii_text: ERROR`, D43)

`ascii(s)` is the Unicode code point of the first character of `s`, whether or not it is ASCII: `ascii('Ω')` and `ascii('ΩΩ')` are 937, `ascii('Ä')` is 196, `ascii('ABC')` is 65.

The reference: `ascii` of text with a character past ASCII raises `Issue.nonAscii` under `non_ascii_text: ERROR` (D43), where the engines can differ; on ASCII text it is the code point, as DuckDB's. The written SQL raises on the same predicate.

Options: `non_ascii_text`.

Rows of the choice tables: `str.ascii` `non_ascii_text` (string).

Constructs: `ascii`.

Provenance:

- 2026-11-24, engine-test, by claude/replay-2135-2443 (#2135): the 2.0.1 replay of function/string: Replayed at 2.0.1 by `sverify_dev.slt`: DuckDB's control gives the expected values; Lean raises nonAscii and the written plan's guard raises, so the ledger records the three queries as disagree (both), explained by this fact.
  - <https://github.com/duckdb/duckdb/blob/v2.0.1/test/sql/function/string/test_ascii.test#L20-L33> ASCII('Ω') → 937, ASCII('ΩΩ') → 937, ASCII('Ä') → 196; the file is the same at v2.0.0


## duckdb-case-mapping: [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper), [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower): Unicode's simple one-to-one case mappings


Engine: duckdb 2.0.0; area: strings; status: shimmed; evidence: probe.


Verdict: `char_set: UTF8` with simple mappings; sverify raises where the engines' mappings differ (`case_mapping`)

[upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper) and [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower) map each code point on its own with utf8proc's simple case mappings, so the length never changes: `upper('ß')` is `ẞ` (U+1E9E), `upper('straße')` is `STRAẞE`, `upper('ﬁ')` stays `ﬁ`, `lower('İ')` is `i` (one character), and `lower('ΣΑΣ')` is `σασ`, with no final sigma. Accented Latin and Greek letters map as expected (`éÿ` → `ÉŸ`, `ÀΩ` → `àω`); `ǆ` uppercases to `Ǆ`.

The docs are silent on simple against full case mappings: a docs gap. No upstream test pins `ß`, `ﬁ` or `İ`; it may change between versions.

The reference: [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper), [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower) with `char_set: UTF8` are black boxes defined as Rust's `str::to_uppercase` and `to_lowercase`: full mappings, which can change the length (`ß` → `SS`, `ﬁ` → `FI`, `İ` → `i̇`) and use a final sigma (`σας`). On ASCII text the two agree.

The written SQL raises on the scalars the engines map differently (`case_only`, D51), so DuckDB never returns its own mapping there. ST-10 records that Substrait's `UTF8` does not say which Unicode mapping.

Options: `char_set`, `case_mapping`.

Rows of the choice tables: `str.case` `char_set` (string); `str.case` `case_mapping` (string).

Constructs: [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper), [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower), `ucase`, `lcase`.

See: upstream ledger [ST-10](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/spec-gaps.md#ST-10); issues [\#70](https://github.com/AlexanderNenninger/substrait-lean/issues/70).

Provenance:

- 2026-11-18, probe, by sverify_dev.case_tables (D51 facts, duckdb 2.0.0, macOS arm64)
  - in [`engines/duckdb/probes/case-tables.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/case-tables.json) every Unicode scalar value (without surrogates) through [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper) and [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower) alone: 1451 values for [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper) and 1433 for [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower); simple one-to-one mappings, no context rule (`lower('ΑΣ')` is `ασ`); the context strings of `CONTEXT` are in the file's `context`
  - in [`engines/case-differences.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/case-differences.json) the values the three tier-1 engines map differently: 157 for [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper), 56 for [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower) (213 in all, none in both); Polars and Spark agree on every one-character string, so each is DuckDB's simple mapping against their full one, and the final sigma is a context rule apart from them
- 2026-11-04, probe, by sverify_dev.probe observations (duckdb 2.0.0, Python, macOS arm64; session duckdb-characterization-gaps): `python -m sverify_dev.probe --observations` runs each query on a fresh connection under `TimeZone = 'UTC'` (or its own setup) and records the rows as they come; `tests/test_probe.py::test_observations_are_current` checks they are current.
  - probe `case-unicode` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/src/function/scalar/string/caseconvert.cpp> Utf8Proc::CodepointToUpper / CodepointToLower, one code point at a time (lines 45, 62)
- 2026-11-04, source-reading, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/string/caseconvert.cpp#L31-L77> GetResultLength and CaseConvert: one code point at a time through Utf8Proc::CodepointToUpper/ToLower; ASCII through a byte table
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/third_party/utf8proc/utf8proc_wrapper.cpp#L257-L263> CodepointToUpper/ToLower: utf8proc_toupper/utf8proc_tolower, the simple case mappings
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/string/test_caseconvert.test#L13-L15> LOWER('… Σσς …') → 'σσς', UPPER → 'ΣΣΣ': no final sigma; ß, ﬁ, İ not pinned
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/functions/text#upperstring> upper: 'Converts string to upper case'; silent on simple vs full mappings (docs gap)


## duckdb-coerce-varchar-number: A VARCHAR against a number is cast to the number, and raises on a string that is not one


Engine: duckdb 2.0.0; area: strings; status: no-finding; evidence: probe.


Verdict: a string compared with an integer is cast to the integer (leading blanks and zeros accepted); a non-number raises; sverify refuses the comparison

`s = i` with `s = '01'` or `' 1'` and `i = 1` is true, and `s IN (1)` as well: the string is cast to the integer. A string that is not a number raises: `'abc' = 1` is `Could not convert string 'abc' to INT32`. `||` casts a number to text (`'01' || 1` is `'011'`), `UNION ALL` of an integer and a string is a VARCHAR column, and `CASE` mixing them is a binder error (`an explicit cast is required`).

The reference: Sverify refuses each of these: the lift says `equal of string, int32 is not supported`, `IN of string, int32, int32`, `CASE of int32, string`, `UNION of int32, string`, `|| of a int32`, `add of string and int32`. No plan carries the coercion.

Options: `implicit_casts`.

Constructs: `=`, `IN`, `||`, `CASE`, `UNION`.

See: issues [\#1484](https://github.com/AlexanderNenninger/substrait-lean/issues/1484).

Provenance:

- 2026-11-19, probe, by sverify_dev.probe observations (duckdb 2.0.0, Python, macOS arm64; session claude/duckdb-coercions, \#1484 census): `python -m sverify_dev.probe --observations` records each query as it comes.
  - probe `coerce-varchar-number` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `coerce-varchar-number-raise` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `coerce-varchar-case-union` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `coerce-varchar-case-raise` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
- 2026-11-19, manual-repro, by session claude/duckdb-coercions (sverify.sql_lift.lift, semantics="duckdb", on origin/main b28e14ff): Checked with `sverify.sql_lift.lift` on `SELECT s = i32, s IN (1, 2), CASE WHEN b THEN i32 ELSE s END, NULLIF(i32, s), i32 UNION ALL s`: each refused with `SqlUnsupported`. A string literal against a column (`s = 1`, `i32 = '1'`) is refused as well.


## duckdb-default-collation-matching: A NOCASE `default_collation` reaches `LIKE`, `contains`, `starts_with` and `strpos` at 2.0.1; sverify refuses the run


Engine: duckdb 2.0.1; area: strings; status: decided; evidence: probe.


Verdict: under a NOCASE `default_collation`, `LIKE`, `contains`, `starts_with` and `strpos` ignore case at 2.0.1 and match bytes at 2.0.0; [replace](../reference/sql.Dialect.md#sverify.sql.Dialect.replace) is unchanged; sverify refuses a session that sets it

The probes `default-collation-nocase` and `default-collation-nocase-literals` (`engines/duckdb/replay/probes.json`): after `SET default_collation = 'nocase'`, `'Hello' LIKE 'h%'` is false at 2.0.0 and true at 2.0.1, `contains('Hello', 'ELL')` false and true, `starts_with('Hello', 'he')` false and true, `strpos('Hello', 'EL')` 0 and 2. `=`, `ILIKE`, `ends_with`, `prefix` and [replace](../reference/sql.Dialect.md#sverify.sql.Dialect.replace) are as before, and the sort probe is unchanged.

Sverify refuses a run whose session has `default_collation` set, for every plan (`check_settings`, `python/src/sverify/routes.py`; the `Setting` of `engines/duckdb/src/sverify_duckdb/__init__.py` cites this fact; `tests/test_engine_settings.py`): the 2.0.1 change widens what the setting would affect, and the refusal covers it at both versions. `duckdb-string-match-case`'s rows are stated under the default `BINARY` collation, where nothing moved.

The reference: The reference compares and matches bytes (`case_sensitivity = CASE_SENSITIVE`).

Constructs: `LIKE`, `contains`, `starts_with`, `strpos`.

Settings: `{"default_collation": ["nocase"]}`.

See: issues [\#2045](https://github.com/AlexanderNenninger/substrait-lean/issues/2045).

Provenance:

- 2026-11-20, probe, by session for \#2045 (found by `sverify_dev.canary drift`, \#2053), duckdb 2.0.0 and 2.0.1 Python packages
  - probe `default-collation-nocase` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `default-collation-nocase-literals` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)


## duckdb-enum-order: An ENUM orders by declaration position


Engine: duckdb 2.0.0; area: strings; status: decided; evidence: probe.


Verdict: `ENUM` compares, orders and aggregates by declaration position, not by text

An `ENUM` column orders by the position of its value in the type's declaration. For `ENUM('sad', 'ok', 'happy')`, `ORDER BY` gives sad, ok, happy; `min` is sad and `max` happy; `'happy' < 'sad'` is false. Arrow exports the column as `dictionary<string>`, which a text model orders by spelling.

The reference: sverify refuses the column by its declared type (`sverify_duckdb.declared`, \#1253): Arrow exports it as another kind, and the lift would compare it as that kind. The exit is a cast to text in the source query.

See: issues [\#1253](https://github.com/AlexanderNenninger/substrait-lean/issues/1253).

Provenance:

- 2026-11-15, probe, by session \#1253, duckdb 2.0.0 Python package
  - `CREATE TYPE mood AS ENUM ('sad','ok','happy'); CREATE TABLE e(m mood); INSERT INTO e VALUES ('happy'),('sad'),('ok'); SELECT m::VARCHAR FROM e ORDER BY m` gives `sad, ok, happy`
  - `SELECT min(m)::VARCHAR, max(m)::VARCHAR FROM e` gives `sad, happy`
  - `SELECT 'happy'::mood < 'sad'::mood, 'sad'::mood < 'ok'::mood` gives `false, true`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 3 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-enum-order


## duckdb-printf: printf and format: strict, raise on a format that does not fit


Engine: duckdb 2.0.0; area: strings; status: decided; evidence: probe.


Verdict: recorded: printf and format are black boxes that may raise

`printf(fmt, …)` (C's format strings) and `format(fmt, …)` (`{}` fields) are NULL when any argument is NULL, the format included.

Both raise an Invalid Input Error when a field does not fit its value (`printf('%d', 'x')`, `format('{:d}', 'x')`) or has no value (`printf('%d')`, `format('{} {}', 1)`). A format without fields ignores its values: `printf('abc', 1)` is `abc`.

`printf` formats a signed integer as a BIGINT whatever its width: `printf('%x', -1::TINYINT)` is `ffffffffffffffff`, while `format('{:x}', -1)` is `-1`. A boolean is `true`/`false` under `%s` and `1` under `%d`.

The docs are silent on NULL arguments, errors, extra arguments and the BIGINT widening: a docs gap. No upstream test pins the widening of a negative TINYINT under `%x`; it may change between versions.

The reference: `printf` and [format](../reference/io.Contract.md#sverify.io.Contract.format) of a format and one value are black boxes (#328): strict, may raise (a domain error in [verify](../reference/verify.md#sverify.verify)), and a string where they do not. The value is an integer, string or boolean (`BlackBox.Ty.atom`): a double's code and a date are integers in the model, which the function could not tell apart. More values are refused.

Options: `cast_formatting`, `raise_set`.

Constructs: `printf`, [format](../reference/io.Contract.md#sverify.io.Contract.format).

See: issues [\#328](https://github.com/AlexanderNenninger/substrait-lean/issues/328).

Provenance:

- 2026-11-04, probe, by Claude session for \#328 (duckdb 2.0.0, Python)
  - `SELECT printf('%d', NULL), printf(NULL, 1), printf('%s', NULL), format('{}-{}', 1, NULL), format(NULL, 1)` gives `NULL, NULL, NULL, NULL, NULL`
  - `SELECT printf('%d', 'x')` gives `Invalid Input Error: Invalid type specifier "d" for formatting a value of type string`
  - `SELECT format('{} {}', 1)` gives `Invalid Input Error: Argument index "1" out of range`
  - `SELECT printf('abc', 1), format('abc', 1)` gives `abc, abc`
  - `SELECT printf('%x', -1::INTEGER), printf('%x', -1::TINYINT), printf('%x', 255::UTINYINT), format('{:x}', -1::INTEGER)` gives `ffffffffffffffff, ffffffffffffffff, ff, -1`
  - `SELECT printf('%s', true), printf('%d', true), format('{}', true)` gives `true, 1, true`
  - test `python/tests/test_black_box.py::test_printf_keeps_its_laws_on_random_data`
- 2026-11-04, source-reading, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/string/printf.cpp#L26-L70> PrintfResolveTypes: TINYINT … BIGINT bound as BIGINT, unsigned as UBIGINT, FLOAT/DECIMAL as DOUBLE
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/string/printf.cpp#L160-L167> a NULL format or argument → NULL
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/third_party/fmt/include/fmt/printf.h#L74-L130> printf integer conversion: %x/%o/%u cast to the unsigned type, so a BIGINT -1 prints 16 hex digits
- 2026-11-04, engine-test, by characterization pipeline reverse pass: Negative TINYINT under %x (BIGINT widening): no upstream test.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/string/test_printf.test#L17-L21> NULL argument or format → NULL
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/string/test_printf.test#L186-L209> too few arguments → error; extra ignored; printf('%d', 'hello') → error
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/string/test_format.test#L102-L123> format: too few arguments, '{:d}' of a string → error
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/functions/text#printf-syntax> booleans under %s print true/false; NULLs, errors and integer widening not stated (docs gap)
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 6 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-printf


## duckdb-repeat-nonpositive: `repeat(s, n)` is `''` for `n ≤ 0`


Engine: duckdb 2.0.0; area: strings; status: no-finding; evidence: probe.


Verdict: `repeat('ab', -1)` and `repeat('ab', 0)` are `''`

`repeat(s, n)` with `n ≤ 0` gives the empty string.

The reference: `UnFn.strRepeat`: `''` for `n ≤ 0` (`Text.repeatStr`).

Constructs: [repeat](../reference/sql.Dialect.md#sverify.sql.Dialect.repeat).

Provenance:

- 2026-11-08, probe, by \#1166 restatement probe (session youthful-margulis), duckdb 2.0.0, macOS arm64
  - `select repeat('ab', -1)` gives `''`
  - `select repeat('ab', 0)` gives `''`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 2 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-repeat-nonpositive


## duckdb-replace-empty-pattern: [replace](../reference/sql.Dialect.md#sverify.sql.Dialect.replace) with an empty pattern returns the string unchanged


Engine: duckdb 2.0.0; area: strings; status: decided; evidence: probe.


Verdict: the string unchanged; NULL for a NULL string or a NULL replacement

`replace(s, '', r)` is `s` in DuckDB: `replace('ab', '', 'x')` is `'ab'` and `replace('', '', 'x')` is `''`. A NULL string gives NULL, and so does a NULL replacement, also for an empty pattern (`replace('ab', '', NULL)` is NULL). The type is VARCHAR.

Polars and Rust's `str::replace` insert the replacement before every character and at the end (polars-string-natives, `Text.replace`), so the two disagree on a defined value. The model's [replace](../reference/sql.Dialect.md#sverify.sql.Dialect.replace) is Rust's.

The reference: D44: the reference's `replace(s, '', r)` is `s`, NULL for a NULL `r`, as DuckDB's (`Text.replace`). The SQL lift and the Ibis producer accept the empty pattern, the writers fold it to `s`, and Polars's own insertion at every character is not used (polars-string-natives).

Constructs: [replace](../reference/sql.Dialect.md#sverify.sql.Dialect.replace).

See: upstream ledger [ST-17](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/spec-gaps.md#ST-17); issues [\#1508](https://github.com/AlexanderNenninger/substrait-lean/issues/1508).

Provenance:

- 2026-11-17, probe, by \#1508 (duckdb 2.0.0, Python, macOS arm64): `python -m sverify_dev.probe --observations --write` runs each query on a fresh connection and records the rows as they come; `tests/test_probe.py::test_observations_are_current` checks they are current.
  - probe `replace-empty-pattern` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)


## duckdb-split-part: `split_part(s, t, 1)`: the prefix before the leftmost `t`, the first code point for an empty `t`


Engine: duckdb 2.0.1; area: strings; status: open; evidence: probe.


Verdict: `sverify_split_first` for `t ≠ ''`; for `t = ''` the first code point, `''` for `''`

`split_part(s, t, 1)` is the part of `s` before the leftmost occurrence of `t`, or `s` where `t` does not occur, counted in characters on non-ASCII text, with `t` read literally (`.` and `%` are not patterns). A NULL `s` or `t` gives NULL.

An empty `t` splits `s` into its code points, so the first part is the first code point: `'日本'` gives `'日'`, `'😀a'` `'😀'`, `'éx'` written as the single code point U+00E9 gives `'é'` whole, and `'éx'` written as `e` followed by U+0301 (a combining acute) gives `'e'`: code points, not graphemes. An empty `s` gives `''`.

The native call returns on every one of these inputs, an empty pattern included: it raises nowhere and gives a value or NULL (ruling 290's P6), so a lowering that evaluates it there and discards the value is safe.

The reference: `sverify_split_first(s, t)` (`Text.splitFirst`, ruling 286) is the prefix before the leftmost `t`, `s` where `t` does not occur, and `s` for an empty `t`. The two agree but for a non-empty string and an empty `t` (inside `Lowering.splitExcepted`), which `Profile.duckdb` keeps as the reference's: the lowering writes `if t = '' then s else split_part(s, t, 1)` and never reaches `split_part` there (ruling 290, `Lowering.split_native_not_excepted`).

Constructs: `split_part`.

Provenance:

- 2026-11-28, probe, by \#2586 session (duckdb 2.0.1, Python, 22 rows): 14 rows compared with a model of Text.splitFirst: non-ASCII text and needles, several and overlapping occurrences (the leftmost wins), a needle at the start, pattern metacharacters, an absent needle, one longer than s, the empty s, the whole string, NULLs: 0 mismatches. Eight rows with an empty t (first characters of three and four bytes, U+00E9 as one code point, e followed by U+0301, one character, the empty s, a NULL s, a NULL t) compared with the first code point: 0 mismatches.
  - in [`engines/duckdb/probes/split_part.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/split_part.py)


## duckdb-string-match-case: `LIKE`, `starts_with`, `strpos`, [replace](../reference/sql.Dialect.md#sverify.sql.Dialect.replace): case-sensitive


Engine: duckdb 2.0.0; area: strings; status: no-finding; evidence: probe.


Verdict: `CASE_SENSITIVE` under the default `BINARY` collation

`LIKE` and `like_escape` match case-sensitively; `ILIKE` and `ilike_escape` case-insensitively, "according to the active locale". Strings compare by their binary UTF-8 contents under the default `BINARY` collation, so `'hello' = 'hElLO'` is FALSE; the `NOCASE` collation, per expression, per column or as `default_collation`, compares regardless of case.

`contains` and `suffix` (`ends_with`) state that collations are not supported. For `starts_with`, `instr` (`strpos`, `position`) and [replace](../reference/sql.Dialect.md#sverify.sql.Dialect.replace) the docs say nothing about case or collations; their case sensitivity rests on the binary default. Whether `default_collation = NOCASE` reaches `LIKE` or these functions is for round 2 (source).

Round 2 (source): `LIKE` (`~~`) matches bytes (`LikeOperatorFunction`). `LIKE`, `NOT LIKE`, `like_escape`, `ILIKE`, `starts_with` (`^@`), `contains` and `instr` (`strpos`, `position`) push combinable collations (`PUSH_COMBINABLE_COLLATIONS`), so an argument typed `VARCHAR COLLATE NOCASE` wraps both sides in [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower) and the match ignores case (DD-14); the docs' note that `contains` supports no collation does not match this. `prefix`, `suffix` (`ends_with`) and [replace](../reference/sql.Dialect.md#sverify.sql.Dialect.replace) keep the default handling, which pushes nothing, so they compare bytes under any collation. The push reads only a collation carried by an argument's type and returns early when there is none, so by this reading `default_collation` alone does not reach these functions; a probe should confirm it.

Round 3 (engine tests): DuckDB's tests pin `strpos('HELLO', 'el') = 0`, `LIKE` matching case-sensitively without a collation, [replace](../reference/sql.Dialect.md#sverify.sql.Dialect.replace) keeping the other case, and `contains`, `starts_with`, `strpos` and `LIKE` ignoring case for a `NOCASE` argument. No test runs them under `default_collation` alone.

Round 4 (probes): under `SET default_collation = 'nocase'`, `'Hello' = 'hello'` is true (literals and a column), `ORDER BY` sorts A, a, b, B and `count(DISTINCT …)` of a, A, b, B is 2. `LIKE 'h%'`, `contains(v, 'ELL')`, `starts_with(v, 'he')`, `strpos(v, 'EL')` (0), `ends_with`, `prefix` and [replace](../reference/sql.Dialect.md#sverify.sql.Dialect.replace) still match bytes, case-sensitively, and `ILIKE` ignores case as always. So the setting changes equality, sorting and grouping, and leaves `LIKE` and the string functions case-sensitive.

Positions (round 5, replay): `strpos`, `instr` and `position` count code points from 1 and give 0 without a match (`ONE_BASED_CHARS`): `instr(s, 'ñ')` is 5 and `instr(s, '🦆 end')` 20 in `test_instr_utf8.test`, `instr(s, 'h')` is 0 where `s` has no `h`; the replay agrees with the reference on each.

DuckDB refuses a `LIKE` pattern that ends in a lone escape character. The writer's rendering (`DuckDBDialect.like_pattern`) appends a backslash to a computed pattern with an odd number of trailing backslashes, which reads as a literal backslash, as the reference reads a lone trailing one.

The reference: `case_sensitivity`: the reference is `CASE_SENSITIVE` (docs/core-semantics.md); [ilike](../reference/sql.Dialect.md#sverify.sql.Dialect.ilike) is a function of its own (`str.opaque`). F4 records that the replay skips queries under a collation.

Options: `case_sensitivity`, `string_positions`.

Rows of the choice tables: `str.match` `case_sensitivity` (string); `str.match` `string_positions` (string; evidence engine_test).

Constructs: `LIKE`, `like_escape`, `ILIKE`, `starts_with`, `prefix`, `ends_with`, `suffix`, `contains`, `strpos`, `instr`, `position`, [replace](../reference/sql.Dialect.md#sverify.sql.Dialect.replace).

Settings: `{"default_collation": ["BINARY (the default)", "nocase"]}`.

See: upstream ledger [DD-14](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/upstream-bugs.md#DD-14); issues [\#2824](https://github.com/AlexanderNenninger/substrait-lean/issues/2824).

Provenance:

- 2026-11-04, docs, by characterization pipeline round 1 (docs; aggregates, windows, relations, temporal, nested, strings): Docs for DuckDB 2.0 (duckdb.org/docs/2.0).
  - <https://duckdb.org/docs/2.0/sql/functions/pattern_matching> LIKE; ILIKE is case-insensitive
  - <https://duckdb.org/docs/2.0/sql/functions/text> like_escape: case-sensitive matching; contains, suffix: collations not supported; starts_with, instr, replace
  - <https://duckdb.org/docs/2.0/sql/expressions/collations> BINARY is the default; NOCASE; default_collation
- 2026-11-04, source-reading, by characterization pipeline round 2 (source; aggregates, windows, relations, temporal, nested, strings): Read at tag v2.0.0 (commit d54cbbe3).
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/string/like.cpp#L430-L435> LikeOperator: LikeOperatorFunction on the bytes
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/string/like.cpp#L708-L715> LikeFun: PUSH_COMBINABLE_COLLATIONS
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/string/like.cpp#L671-L757> NOT LIKE, ILIKE, NOT ILIKE, glob, the \_escape forms: PUSH_COMBINABLE_COLLATIONS
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/string/starts_with.cpp#L39-L48> starts_with (^@): PUSH_COMBINABLE_COLLATIONS
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/string/contains.cpp#L225-L234> contains: PUSH_COMBINABLE_COLLATIONS
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/string/instr.cpp#L50-L59> instr: PUSH_COMBINABLE_COLLATIONS
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/string/prefix.cpp#L64-L71> prefix: default handling
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/string/suffix.cpp#L71-L78> suffix: default handling
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/string/replace.cpp#L78-L85> replace: default handling
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/function_binder.cpp#L1084-L1133> PushCollations: returns early without a collation on the arguments' types; PROPAGATE_COLLATIONS (the default) pushes nothing
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/planner/collation_binding.cpp#L18-L36> default_collation is read for an uncollated VARCHAR on the comparison path
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/function.cpp#L263-L264> nocase (lower) and noaccent are combinable
- 2026-11-04, engine-test, by characterization pipeline round 3 (engine tests; aggregates, windows, relations, temporal, nested, strings, execution): Read at tag v2.0.0 (commit d54cbbe3); the tests were not run. The tests pin case-sensitive `strpos`, `LIKE` and [replace](../reference/sql.Dialect.md#sverify.sql.Dialect.replace) under the default `BINARY` collation, and the `NOCASE` push for `LIKE`, `strpos`, `contains` and `starts_with` (so the docs' note on `contains` is out of date). No test at v2.0.0 runs `LIKE` or these functions under `default_collation` alone (test_default_collations.test and settings/setting_collation.test check `=` and `ORDER BY`), so round 2's reading that it does not reach them still wants a probe.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/collate/test_strpos_collate.test#L120-L129> strpos('HELLO', 'el') → 0, strpos('HELLO', 'EL') → 2: case-sensitive without a collation
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/collate/collate_like.test#L41-L57> c1 LIKE pattern over ('A','a'), ('a','A'), ('AAAA','AaAa'), ('aaaa','baba') → no rows; LIKE pattern COLLATE NOCASE → A, a, AAAA
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/collate/collate_like.test#L5-L39> 'a' LIKE 'A' COLLATE NOCASE → true; the LIKE-to-prefix/suffix/contains rewrites ('A%', '%A', '%A%') keep the collation
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/collate/test_strpos_collate.test#L5-L84> strpos, instr, position, contains and starts_with of a NOCASE argument ignore case: contains('HELLO' COLLATE NOCASE, 'hEllO') → true
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/string/test_replace.test#L41-L50> REPLACE(a, 'l', '-') over 'Hello', 'HuLlD' → 'He-o', 'HuL-D': the upper-case L stays
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/string/test_ilike.test#L11-L14> 'aaa' ILIKE 'aAa' → true
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/collate/test_default_collations.test#L5-L29> default_collation = 'NOCASE' makes 'BlA' = 'bLa' true and s = 'hello' match 'hEllO'; the test checks = and ORDER BY only
- 2026-11-04, probe, by characterization pipeline round 4 (probes; duckdb 2.0.0, Python, macOS arm64): `python -m sverify_dev.probe --observations --write` runs each query on a fresh connection under `TimeZone = 'UTC'` (or its own setup) and records the rows or the error as they come; `tests/test_probe.py::test_observations_are_current` checks they are current. Confirms round 2's reading that `default_collation` alone does not reach the match functions.
  - probe `default-collation-nocase` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `default-collation-nocase-literals` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `default-collation-nocase-sort` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `default-collation-binary` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
- 2026-11-04, replay, by characterization pipeline session (string_positions rows)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/string/test_instr_utf8.test#L21-L83> INSTR and POSITION of 'á', 'ñ', '你好世界', '🦆 end' in UTF-8 strings: code point positions, 0 without a match
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/string/test_instr.test#L12-L74> instr, position: 1-based, 0 without a match, NULL for NULL
  - in [`engines/duckdb/replay/function__string.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/function__string.json) test_instr_utf8.test lines 21-83 and test_instr.test lines 12-74: agree
- 2026-11-20, probe, by session for \#2045, `sverify_dev.probe` at duckdb 2.0.1: Under the default `BINARY` collation nothing moved at 2.0.1. Under `default_collation = 'nocase'` `LIKE`, `contains`, `starts_with` and `strpos` now ignore case (`duckdb-default-collation-matching`).
  - probe `default-collation-nocase` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
- 2026-12-05, probe, by session quantile-2983 (#2824, ruling 314)
  - in [`engines/duckdb/tests/test_duckdb_renderings.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/tests/test_duckdb_renderings.py) test_like_of_a_pattern_ending_in_a_backslash: patterns ending in one, two and three backslashes, from a column, equal the reference.


## duckdb-string-order: Strings compare by code point; `FALSE` before `TRUE`


Engine: duckdb 2.0.0; area: strings; status: no-finding; evidence: probe.


Verdict: code point order, no collation

Under the default `BINARY` collation `<`, `BETWEEN`, `GREATEST` and `LEAST` order VARCHAR by its UTF-8 bytes, which is code point order (`'\uffff'` is below `'\U0001f600'`, as it is not in UTF-16 order), and BOOLEAN `FALSE < TRUE`. `default_collation` or a column's `COLLATE` changes the order of strings (duckdb-exec-settings, duckdb-string-match-case), so the session stays at the default and a collated column is a different type for the writer.

The reference: Strings in code point order (Lean's `String` order, `Value.ltB`); booleans `false < true`; `GREATEST` and `LEAST` skip NULL and keep the first of equal values (`Value.pick`).

Constructs: `<`, `BETWEEN`, `GREATEST`, `LEAST`.

Settings: `{"default_collation": ["BINARY (the default)"]}`.

Provenance:

- 2026-11-17, replay, by python/tests/test_text.py (Hypothesis rows, and `test_strings_order_by_code_point`): The plans of `s < t`, `s > t`, `s BETWEEN 'a' AND t`, [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest), [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least) of strings and of booleans give Lean's rows when DuckDB runs the SQL the writer prints, on random rows with NULLs and on rows that separate code point order from UTF-16 order.
  - test `python/tests/test_text.py::test_strings_order_by_code_point`
  - test `python/tests/test_text.py::test_engines_match_the_oracle`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what the fact states.
  - `SELECT '￿' < '😀', 'B' < 'a', 'a' < 'b', false < true, greatest('a', 'B'), least('😀', '￿')` gives `[(True, True, True, True, 'a', '\uffff')]` in [`engines/duckdb/probes/facts_2_0_1.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_2_0_1.py)


## duckdb-string-split-edges: `string_split` of two empty strings: one empty piece at 2.0.0, none at 2.0.1


Engine: duckdb 2.0.1; area: strings; status: no-finding; evidence: probe.


Verdict: `string_split` agrees at 2.0.0 and 2.0.1 but for two empty strings, which give `[""]` then and `[]` now; Lean leaves that cell unevaluated

Grid of `s` in NULL, `''`, `'a'`, `'a,b'` against `sep` in NULL, `''`, `','`. At both versions: NULL for a NULL `s`; `[s]` for a NULL `sep` (`['']` for `''`); the characters of `s` for `sep = ''` (`['a', ',', 'b']`); `s.split(sep)` otherwise (`['']` for `('', ',')`). The one cell that differs is `('', '')`: `['']` at 2.0.0 and `[]` at 2.0.1.

`string_split` is a black box (`engines/duckdb/Sverify/DuckDB/Boxes.lean`): its only law is `nonNull`, which both values meet, so no proof changes. The evaluator is the one place that states a value, so `evalScalar` returns `unevaluated` at `('', '')` (as `signbit` does at `±0.0`), and no writer shim is added: a black box means the engine's own function (ruling 208, C1).

Grid at 2.0.0: 2.0.0; string_split(NULL, NULL) = None; string_split(NULL, '') = None; string_split(NULL,',') = None; string_split('', NULL) = \[''\]; string_split('','') = \[''\]; string_split('',',') = \[''\]; string_split('a', NULL) = \['a'\]; string_split('a', '') = \['a'\]; string_split('a', ',') = \['a'\]; string_split('a,b', NULL) = \['a,b'\]; string_split('a,b', '') = \['a', ',', 'b'\]; string_split('a,b', ',') = \['a', 'b'\]. Grid at 2.0.1: 2.0.1; string_split(NULL, NULL) = None; string_split(NULL, '') = None; string_split(NULL,',') = None; string_split('', NULL) = \[''\]; string_split('','') = \[\]; string_split('',',') = \[''\]; string_split('a', NULL) = \['a'\]; string_split('a', '') = \['a'\]; string_split('a', ',') = \['a'\]; string_split('a,b', NULL) = \['a,b'\]; string_split('a,b', '') = \['a', ',', 'b'\]; string_split('a,b', ',') = \['a', 'b'\].

The reference: The reference has no `string_split`: a black box is the engine's own function, with its laws.

Constructs: `string_split`.

See: issues [\#2045](https://github.com/AlexanderNenninger/substrait-lean/issues/2045).

Provenance:

- 2026-11-20, probe, by session for \#2045, duckdb 2.0.0 and 2.0.1 Python packages (found by CI on \#2071: `tests/test_black_box.py::test_string_split_is_leans_on_random_data`)
  - `SELECT string_split('', ''), string_split('', ','), string_split('a,b', '')` gives `2.0.0: [''], [''], ['a', ',', 'b']; 2.0.1: [], [''], ['a', ',', 'b']`
  - test `python/tests/test_black_box.py::test_string_split_is_leans_on_random_data`


## duckdb-substring-range: [substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring) raises for an offset or a length outside 32 bits


Engine: duckdb 2.0.0; area: strings; status: fixed; evidence: probe.


Verdict: fixed (#336): the reference raises too

DuckDB's `substring(s, start, length)` raises "Substring offset outside of supported range" for a [start](../reference/types.SourceRefresh.md#sverify.types.SourceRefresh.start) outside `[-2³², 2³²)`, and "Substring length outside of supported range" for a `length` of `2³²` or more. With a NULL string, offset or length it gives NULL.

The reference: Was: no such error; `Rel.eval` returned rows, and [verify](../reference/verify.md#sverify.verify) reported nothing (#336).

Now: the same range is an error in the reference (`Text.substrInRange`, `Issue.domain`), reported by [verify](../reference/verify.md#sverify.verify) unless the offset's bounds rule it out. The size hypothesis for strings is 2³² characters (`Text.sizeCap`). DuckDB raises itself; the written plan guards the offset its wrap-around arithmetic shifts.

Options: `substring_range`.

Rows of the choice tables: `str.sub` `substring_range` (string).

Constructs: [substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring).

See: issues [\#336](https://github.com/AlexanderNenninger/substrait-lean/issues/336).

Provenance:

- 2026-11-03, probe, by session quick-fixes (#336), duckdb 2.0.0 Python package
  - `SELECT substring('hello', 4294967295, 2), substring('hello', -4294967296, 2), substring('hello', 1, 4294967295)` gives `'', '', 'hello'`
  - `SELECT substring('hello', 4294967296, 2)` gives `Out of Range Error: Substring offset outside of supported range`
  - `SELECT substring('hello', -4294967297, 2)` gives `Out of Range Error: Substring offset outside of supported range`
  - `SELECT substring('hello', 1, 4294967296)` gives `Out of Range Error: Substring length outside of supported range`
  - `SELECT substring(NULL::VARCHAR, -4294967297, 2), substring('abc', NULL::BIGINT, 4294967296)` gives `NULL, NULL`
- 2026-11-03, replay, by sverify_dev.slt (#240), reported in \#336
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/string/test_substring.test>
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 5 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-substring-range


## duckdb-uuid-text-order: UUID order equals the canonical text order


Engine: duckdb 2.0.0; area: strings; status: decided; evidence: probe.


Verdict: a `UUID` orders as its lower-case hyphenated text does

`ORDER BY`, `min` and `max` of a `UUID` column agree with the same over `CAST(id AS VARCHAR)`, including values whose first bit is set (`80000000-…`, `ffffffff-…`).

The reference: sverify refuses the column by its declared type (`sverify_duckdb.declared`, \#1253): Arrow exports it as another kind, and the lift would compare it as that kind. The exit is a cast to text in the source query.

See: issues [\#1253](https://github.com/AlexanderNenninger/substrait-lean/issues/1253).

Provenance:

- 2026-11-15, probe, by session \#1253, duckdb 2.0.0 Python package
  - `SELECT id::VARCHAR FROM u ORDER BY id -- u holds ffffffff-0000-…, 00000000-…-000000000001, 7fffffff-…, 80000000-…, 0a000000-…` gives `00000000-0000-0000-0000-000000000001, 0a000000-0000-0000-0000-000000000000, 7fffffff-ffff-ffff-ffff-ffffffffffff, 80000000-0000-0000-0000-000000000000, ffffffff-0000-0000-0000-000000000000`
  - `SELECT id::VARCHAR FROM u ORDER BY id::VARCHAR` gives `the same five rows in the same order`
  - `SELECT min(id)::VARCHAR, max(id)::VARCHAR, min(id::VARCHAR), max(id::VARCHAR) FROM u` gives `00000000-0000-0000-0000-000000000001, ffffffff-0000-0000-0000-000000000000, and the same two`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 3 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-uuid-text-order


# temporal


## duckdb-R10: Casts between date and timestamp literals


Engine: duckdb 2.0.0; area: temporal; status: fixed; evidence: probe.


Verdict: fixed (#206)

DuckDB's conversions are the standard ones (native).

The reference: Substrait: a `date` is a day, and a `precision_timestamp` a point in time. A cast from date to timestamp is that day at midnight.

Lean: a date or timestamp literal was an integer in the model (`argKind`, [`Parse.lean:833`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/frontend/Sverify/Frontend/Parse.lean#L833)), so `CAST(DATE '2020-05-05' AS TIMESTAMP)` took the `.int → .time` branch ([`Parse.lean:1248`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/frontend/Sverify/Frontend/Parse.lean#L1248)) and read 18387 days as 18387 µs. `(TIMESTAMP …)::DATE` kept the microsecond count as days. Then `ts >= DATE '1993-08-15'` compared microseconds with days, and `COALESCE(date, timestamp)` mixed both codes. A deviation and a soundness bug.

Fixed (#206): date and timestamp constants keep their kinds; a cast from a date is that day at midnight, a cast from a timestamp floors to its day, and a comparison of a date with a timestamp that the plan does not cast is refused. A cast of a date column to a timestamp is still refused, as before.

Options: `cast_parsing`, `timestamp_precision`.

Constructs: `CAST`, `cast`, `COALESCE`, `>=`.

See: about 60 entries of the replay ledger; issues [\#206](https://github.com/AlexanderNenninger/substrait-lean/issues/206).

Provenance:

- 2026-11-01, replay, by sverify_dev.slt on DataFusion 51's plans (commit 7dbf2f7)
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/types/date/date_implicit_cast.test> line 13
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/types/timestamp/test_timestamp.test> lines 119,139
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/function/generic/test_if_null.test> line 15
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/function/generic/test_if.test> line 20
  - in [`engines/duckdb/replay/types__date.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/types__date.json)
  - in [`engines/duckdb/replay/types__timestamp.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/types__timestamp.json)
- 2026-11-01, source-reading, by commit f861bdd (#206): Date and timestamp casts converted.
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what the fact states.
  - `SELECT CAST(DATE '2024-02-29' AS TIMESTAMP), CAST(TIMESTAMP '2024-02-29 23:59:59.999999' AS DATE), CAST(DATE '1969-12-31' AS TIMESTAMP)` gives `[(datetime.datetime(2024, 2, 29, 0, 0), datetime.date(2024, 2, 29), datetime.datetime(1969, 12, 31, 0, 0))]` in [`engines/duckdb/probes/facts_2_0_1.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_2_0_1.py)


## duckdb-calendar-range: Calendar parts and truncations agree with the reference from 0001 to 9999


Engine: duckdb 2.0.0; area: temporal; status: shimmed; evidence: probe.


Verdict: native in 0001-01-01 … 9999-12-31 on TIMESTAMP (µs); the written plan raises outside

At 0001-01-01, the leap days 0004-02-29, 1600-02-29 and 2000-02-29, 1900-02-28 and 1900-03-01 (1900 is not a leap year), both sides of the Gregorian switch (1582-10-04 and 1582-10-15, ten days apart in history and eleven in the proleptic calendar) and 9999-12-31, each at 23:59:59.999999, the engine gives the proleptic Gregorian values `core/Sverify/Core/Time.lean`'s `#guard`s give: 0001-01-01 is a Monday (its own week), the week of 9999-12-31 starts 9999-12-27, its ISO week is 52 and its weekday Friday.

sverify writes timestamps as DuckDB's `TIMESTAMP`, microseconds since 1970 (`sverify_duckdb/dialect.py`), which reaches beyond 0001 … 9999 (to 294247 AD, duckdb-date-range); `TIMESTAMP_NS` would cover only 1677 … 2262.

The reference: D32: the reference's timestamps are 0001-01-01 00:00:00 to 9999-12-31 23:59:59.999999 (`Time.tsMin`, `Time.tsMax`); [date_part](../reference/sql.Dialect.md#sverify.sql.Dialect.date_part), truncation to a week or longer, `date_bin`, `strftime` and adding months raise outside them (`Issue.overflow`), and the writers guard, since the engine computes there.

Constructs: [date_part](../reference/sql.Dialect.md#sverify.sql.Dialect.date_part), [date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc), `year`, `quarter`, `month`, `weekofyear`, `day`, `dayofweek`, `dayofyear`.

Settings: `{"timestamp type": "TIMESTAMP (microseconds)"}`.

Provenance:

- 2026-11-08, probe, by D32 probe (session youthful-margulis), duckdb 2.0.0, macOS arm64: Columns: date_trunc week, month, quarter, year; year, quarter, month, ISO week, day, dow (Sunday 0), doy.
  - `SELECT strftime(date_trunc('week', t), '%Y-%m-%d'), strftime(date_trunc('month', t), '%Y-%m-%d'), strftime(date_trunc('quarter', t), '%Y-%m-%d'), strftime(date_trunc('year', t), '%Y-%m-%d'), year(t), quarter(t), month(t), weekofyear(t), day(t), dayofweek(t), dayofyear(t) FROM (SELECT TIMESTAMP '0001-01-01 23:59:59.999999' AS t)` gives `["0001-01-01", "0001-01-01", "0001-01-01", "0001-01-01", 1, 1, 1, 1, 1, 1, 1]`
  - `SELECT strftime(date_trunc('week', t), '%Y-%m-%d'), strftime(date_trunc('month', t), '%Y-%m-%d'), strftime(date_trunc('quarter', t), '%Y-%m-%d'), strftime(date_trunc('year', t), '%Y-%m-%d'), year(t), quarter(t), month(t), weekofyear(t), day(t), dayofweek(t), dayofyear(t) FROM (SELECT TIMESTAMP '0004-02-29 23:59:59.999999' AS t)` gives `["0004-02-23", "0004-02-01", "0004-01-01", "0004-01-01", 4, 1, 2, 9, 29, 0, 60]`
  - `SELECT strftime(date_trunc('week', t), '%Y-%m-%d'), strftime(date_trunc('month', t), '%Y-%m-%d'), strftime(date_trunc('quarter', t), '%Y-%m-%d'), strftime(date_trunc('year', t), '%Y-%m-%d'), year(t), quarter(t), month(t), weekofyear(t), day(t), dayofweek(t), dayofyear(t) FROM (SELECT TIMESTAMP '1582-10-04 23:59:59.999999' AS t)` gives `["1582-10-04", "1582-10-01", "1582-10-01", "1582-01-01", 1582, 4, 10, 40, 4, 1, 277]`
  - `SELECT strftime(date_trunc('week', t), '%Y-%m-%d'), strftime(date_trunc('month', t), '%Y-%m-%d'), strftime(date_trunc('quarter', t), '%Y-%m-%d'), strftime(date_trunc('year', t), '%Y-%m-%d'), year(t), quarter(t), month(t), weekofyear(t), day(t), dayofweek(t), dayofyear(t) FROM (SELECT TIMESTAMP '1582-10-15 23:59:59.999999' AS t)` gives `["1582-10-11", "1582-10-01", "1582-10-01", "1582-01-01", 1582, 4, 10, 41, 15, 5, 288]`
  - `SELECT strftime(date_trunc('week', t), '%Y-%m-%d'), strftime(date_trunc('month', t), '%Y-%m-%d'), strftime(date_trunc('quarter', t), '%Y-%m-%d'), strftime(date_trunc('year', t), '%Y-%m-%d'), year(t), quarter(t), month(t), weekofyear(t), day(t), dayofweek(t), dayofyear(t) FROM (SELECT TIMESTAMP '1600-02-29 23:59:59.999999' AS t)` gives `["1600-02-28", "1600-02-01", "1600-01-01", "1600-01-01", 1600, 1, 2, 9, 29, 2, 60]`
  - `SELECT strftime(date_trunc('week', t), '%Y-%m-%d'), strftime(date_trunc('month', t), '%Y-%m-%d'), strftime(date_trunc('quarter', t), '%Y-%m-%d'), strftime(date_trunc('year', t), '%Y-%m-%d'), year(t), quarter(t), month(t), weekofyear(t), day(t), dayofweek(t), dayofyear(t) FROM (SELECT TIMESTAMP '1900-02-28 23:59:59.999999' AS t)` gives `["1900-02-26", "1900-02-01", "1900-01-01", "1900-01-01", 1900, 1, 2, 9, 28, 3, 59]`
  - `SELECT strftime(date_trunc('week', t), '%Y-%m-%d'), strftime(date_trunc('month', t), '%Y-%m-%d'), strftime(date_trunc('quarter', t), '%Y-%m-%d'), strftime(date_trunc('year', t), '%Y-%m-%d'), year(t), quarter(t), month(t), weekofyear(t), day(t), dayofweek(t), dayofyear(t) FROM (SELECT TIMESTAMP '1900-03-01 23:59:59.999999' AS t)` gives `["1900-02-26", "1900-03-01", "1900-01-01", "1900-01-01", 1900, 1, 3, 9, 1, 4, 60]`
  - `SELECT strftime(date_trunc('week', t), '%Y-%m-%d'), strftime(date_trunc('month', t), '%Y-%m-%d'), strftime(date_trunc('quarter', t), '%Y-%m-%d'), strftime(date_trunc('year', t), '%Y-%m-%d'), year(t), quarter(t), month(t), weekofyear(t), day(t), dayofweek(t), dayofyear(t) FROM (SELECT TIMESTAMP '2000-02-29 23:59:59.999999' AS t)` gives `["2000-02-28", "2000-02-01", "2000-01-01", "2000-01-01", 2000, 1, 2, 9, 29, 2, 60]`
  - `SELECT strftime(date_trunc('week', t), '%Y-%m-%d'), strftime(date_trunc('month', t), '%Y-%m-%d'), strftime(date_trunc('quarter', t), '%Y-%m-%d'), strftime(date_trunc('year', t), '%Y-%m-%d'), year(t), quarter(t), month(t), weekofyear(t), day(t), dayofweek(t), dayofyear(t) FROM (SELECT TIMESTAMP '9999-12-31 23:59:59.999999' AS t)` gives `["9999-12-27", "9999-12-01", "9999-10-01", "9999-01-01", 9999, 4, 12, 52, 31, 5, 365]`
  - test `python/tests/test_time.py::test_d32_probe_points`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 9 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-calendar-range


## duckdb-coerce-date-timestamptz: A DATE or TIMESTAMP against a TIMESTAMPTZ compares as instants in the session's TimeZone


Engine: duckdb 2.0.0; area: temporal; status: open; evidence: probe.


Verdict: `ts = tstz` and `date = tstz` are true under UTC and false under America/New_York for the same wall clock

`DATE '2020-01-01' = TIMESTAMP '2020-01-01 00:00:00'` is true and `DATE < TIMESTAMP '… 00:00:00.000001'` is true: a date is its midnight. Against a TIMESTAMPTZ the wall clock is read in the session's `TimeZone`: `TIMESTAMP '2020-01-01 00:00:00' = TIMESTAMPTZ '2020-01-01 00:00:00+00'` is true under `UTC` and false under `America/New_York`, and so is the DATE against it.

The reference: Time-zone-aware timestamps are refused by the model (`duckdb-time-zones`). The lift plans `ts = tstz` and `dt = tstz` with both sides cast to a naive `timestamp(6)` (2 casts) and does not refuse; whether the checker refuses the plan was not re-run here (the only local checker is from 2026-11-09). A DATE against a TIMESTAMP is written as the midnight cast (#807, 2 casts).

Options: `implicit_casts`.

Constructs: `=`, `<`.

See: issues [\#1484](https://github.com/AlexanderNenninger/substrait-lean/issues/1484).

Provenance:

- 2026-11-19, probe, by sverify_dev.probe observations (duckdb 2.0.0, Python, macOS arm64; session claude/duckdb-coercions, \#1484 census): `python -m sverify_dev.probe --observations` records each query as it comes.
  - probe `coerce-date-timestamp` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `coerce-date-timestamptz-utc` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `coerce-date-timestamptz-zone` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
- 2026-11-19, manual-repro, by session claude/duckdb-coercions (sverify.sql_lift.lift, semantics="duckdb", on origin/main b28e14ff): `lift` on `ts = tstz`, `dt = tstz`, `dt = ts`: each plans with two casts to precisionTimestamp 6; no refusal in the lift.


## duckdb-date-range: Dates past 9999 and before year 1: computed, up to DuckDB's own limits


Engine: duckdb 2.0.0; area: temporal; status: shimmed; evidence: probe.


Verdict: computes past 0001-01-01 … 9999-12-31; the written plan guards

Date arithmetic is not limited to 0001-01-01 … 9999-12-31: `DATE '9999-12-31' + 1` is `10000-01-01`, `DATE '0001-01-01' - 1` is `0001-12-31 (BC)` (year 0), and an interval of months or a second past a timestamp's last one carry on. `year(DATE '0001-01-01' - 1)` is 0.

DuckDB's dates run from 5877642-06-25 BC to 5881580-07-10; a day past either raises `Out of Range Error: Date out of range`. `DATE + INTERVAL` gives a timestamp, whose range is narrower (to 294247-01-10): past it, `Conversion Error: Date and time not in timestamp range`.

`TIMESTAMPTZ + INTERVAL` (and `-`) is the ICU extension's: it sets an ICU calendar (proleptic Gregorian, in the `TimeZone` setting) to the instant, adds months and days, then hours, minutes, seconds and milliseconds (lowest first when any part is negative), and reads the instant back. Nothing checks 0001-01-01 … 9999-12-31; it raises (`Conversion Error: ICU date overflows timestamp range`) only when the result leaves the 64-bit microsecond range, and an infinite timestamp passes through. Round 2 reading, not probed.

The docs are silent on the DATE range and the `Date out of range` error: a docs gap. No upstream test pins `DATE '9999-12-31' + 1`; it may change between versions.

The reference: `date_range`: date arithmetic whose operand or result leaves 0001-01-01 … 9999-12-31 raises (#251), reported by [verify](../reference/verify.md#sverify.verify). The written SQL checks the result against the reference's dates and raises "outside the reference's dates" (`sql/core/_base.py`), so DuckDB's wider range is never returned; with constant operands the check is made when the plan is written.

Options: `date_range`, `raise_set`.

Rows of the choice tables: `time.arith` `date_range` (date, timestamp); `time.arith` `date_range` (timestamp_tz; evidence engine_test).

Constructs: `DATE + INTEGER`, `DATE + INTERVAL`, `TIMESTAMP + INTERVAL`, `TIMESTAMPTZ + INTERVAL`, `date_diff`, `year`.

See: issues [\#251](https://github.com/AlexanderNenninger/substrait-lean/issues/251).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe observations (duckdb 2.0.0, Python, macOS arm64; session duckdb-characterization-gaps): `python -m sverify_dev.probe --observations` runs each query on a fresh connection under `TimeZone = 'UTC'` (or its own setup) and records the rows as they come; `tests/test_probe.py::test_observations_are_current` checks they are current.
  - probe `date-past-9999` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `date-limits` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `date-beyond-max` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `date-beyond-min` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `date-interval-beyond-timestamp` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `timestamp-beyond-max` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/types/date/date_limits.test>
- 2026-11-04, source-reading, by characterization pipeline round 2 (source; aggregates, windows, relations, temporal, nested, strings): Read at tag v2.0.0 (commit d54cbbe3). Whether the written plan's date guard covers `TIMESTAMPTZ` was not checked here.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/icu/icu-dateadd.cpp#L63-L127> ICUCalendarAdd for TIMESTAMPTZ + INTERVAL: no check against year 9999
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/icu/icu-datefunc.cpp#L140-L169> TryGetTime, GetTime: raise only past the int64 microsecond range
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/icu/icu-datefunc.cpp#L20-L35> the calendar: the Calendar setting (gregorian) in the TimeZone setting
- 2026-11-04, engine-test, by characterization pipeline round 3 (engine tests; aggregates, windows, relations, temporal, nested, strings, execution): Read at tag v2.0.0 (commit d54cbbe3); the tests were not run. `TIMESTAMPTZ + INTERVAL` computes far outside 0001-01-01 … 9999-12-31 (years BC around 290309) and raises only past the 64-bit microsecond range; infinities pass through. This confirms round 2's reading for `timestamp_tz`. The tests need the ICU extension and run in America/Los_Angeles.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/timestamp/test_icu_dateadd.test#L5-L12> require icu; Calendar = 'gregorian', TimeZone = 'America/Los_Angeles'
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/timestamp/test_icu_dateadd.test#L96-L116> 'epoch'::timestamptz + '9223372036854775000 microseconds' → 294247-01-09 20:00:54.775-08; one microsecond below the smallest instant → Conversion Error: ICU date overflows timestamp range
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/timestamp/test_icu_dateadd.test#L181-L200> ±infinity + 1 microsecond → ±infinity
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/timestamp/test_icu_dateadd.test#L301-L345> from 290309-12-22 (BC) 00:00:00Z: + 1 year → 290308-12-21 (BC) 16:07:02-07:52, + 32 days, + 1 hour, …; - 1 year, - 1 month, - 15 months → ICU date overflows timestamp range
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/timestamp/test_icu_dateadd.test#L346-L417> the other negative intervals from the minimum raise ICU date overflows timestamp range or Date out of range in timestamp conversion
- 2026-11-04, source-reading, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/add.cpp#L37-L44> date + int: TryAddOperator, else OutOfRangeException 'Date out of range'
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/add.cpp#L166-L178> TryAddOperator(date_t, int32_t): infinities pass through; only int32 overflow and an infinite result fail; no 9999 bound
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/types/date/date_limits.test#L46-L64> min date + 1 → 5877642-06-26 (BC); one below the minimum - 1, - 365, - 2147483647 → error
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/data_types/date> no DATE range stated (docs gap)
  - <https://duckdb.org/docs/2.0/sql/functions/date#date-operators> no range or 'Date out of range' error stated


## duckdb-instant-conversion: An instant and a timestamp convert at UTC by the epoch, with no session zone


Engine: duckdb 2.0.0; area: temporal; status: no-finding; evidence: probe.


Verdict: make_timestamptz(epoch_us(ts)) and make_timestamp(epoch_us(x)) keep the microseconds under any TimeZone

`make_timestamptz(epoch_us(ts))` is the instant whose microseconds since 1970-01-01 00:00 UTC are the timestamp's wall-clock microseconds, and `make_timestamp(epoch_us(x))` is the naive timestamp of an instant's UTC wall clock. Neither reads `TimeZone` or needs ICU: the values at the ends of the reference's range (`0001-01-01` and `9999-12-31 23:59:59.999999`) and across a DST change come back unchanged under `Asia/Kolkata` and `America/New_York`; NULL stays NULL.

`ts AT TIME ZONE 'UTC'` gives the same instant, and `CAST(x AS TIMESTAMP)` of an instant, `x::DATE` and `CAST(ts AS TIMESTAMPTZ)` use the session zone (`duckdb-time-zones`): the writer uses the epoch spellings and the lift refuses the casts.

The reference: `UnFn.atUtc` (D53) returns its argument: the microseconds are the same, only the kind changes. The writer spells it `make_timestamptz(epoch_us(ts))` and `make_timestamp(epoch_us(x))`, which read no zone.

Constructs: `make_timestamptz`, `make_timestamp`, [epoch_us](../reference/sql.Dialect.md#sverify.sql.Dialect.epoch_us), `TIMESTAMPTZ`, `TimeZone`.

Settings: `{"TimeZone": ["Asia/Kolkata", "America/New_York"]}`.

Provenance:

- 2026-11-19, probe, by sverify_dev.probe observations (duckdb 2.0.0, Python, macOS arm64; \#1725)
  - probe `instant-conversion` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `instant-conversion-new-york` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)


## duckdb-make-timestamp-ranges: `make_timestamp(y, m, d, h, mi, s)`: hours 0 to 24, minutes 0 to 59, seconds 0 to 60, at most a day


Engine: duckdb 2.0.0; area: temporal; status: no-finding; evidence: probe.


Verdict: no finding: the reference's `ibis.timestamp` of integer columns takes DuckDB's ranges

The date is `make_date`'s (a day outside the month raises `Date out of range`). The time raises `Time out of range` unless the hour is 0 to 24, the minute 0 to 59, the second 0 to 60 and the whole at most 24:00:00: `24:00:00` gives the next day's midnight, `23:59:60` too, while `24:00:01`, `24:01:00`, `0:60:0`, `0:0:61`, `25:0:0`, `-1:0:0` and `0:0:-1` raise. A fractional second is kept (`0:0:59.999999`).

The reference: `make_timestamp_json` (`plan_json.py`) writes the date plus the seconds, with these ranges and a raise outside them; a NULL argument gives NULL.

Constructs: `make_timestamp`.

Provenance:

- 2026-11-20, manual-repro, by lift-dates session (duckdb 2.0.0, Python, macOS arm64)
  - `select make_timestamp(2024,2,29,23,59,59), make_timestamp(2024,2,29,24,0,0), make_timestamp(2024,1,1,23,59,60)` gives `2024-02-29 23:59:59; 2024-03-01 00:00:00; 2024-01-02 00:00:00`
  - `select make_timestamp(2024,1,1,24,0,1)` gives `Conversion Error: Time out of range: 24:0:1.0`
  - `select make_timestamp(2024,1,1,24,1,0)` gives `Conversion Error: Time out of range: 24:1:0.0`
  - `select make_timestamp(2024,2,29,0,60,0)` gives `Conversion Error: Time out of range: 0:60:0.0`
  - `select make_timestamp(2024,1,1,0,0,61)` gives `Conversion Error: Time out of range: 0:0:61.0`
  - `select make_timestamp(2024,1,1,25,0,0), make_timestamp(2024,1,1,-1,0,0), make_timestamp(2024,1,1,0,0,-1)` gives `Time out of range`
  - `select make_timestamp(2024,2,30,0,0,0)` gives `Conversion Error: Date out of range: 2024-2-30`
  - `select make_timestamp(2024,2,29,0,0,59.999999)` gives `2024-02-29 00:00:59.999999`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 8 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-make-timestamp-ranges


## duckdb-temporal-renderings: The time bucket and `strftime` sverify composes give the reference's values


Engine: duckdb 2.0.1; area: temporal; status: no-finding; evidence: probe.


Verdict: native

The writer's rendering of the time bucket (`date_bin`) takes the timestamp's microseconds and subtracts `((us - origin) % k + k) % k`, a floor for negative offsets too, and raises outside the reference's timestamps.

The writer's rendering of `strftime` (`Writer.strftime`) concatenates the format's fields from the date parts, each padded with zeros and the year to four digits, and is NULL for a NULL timestamp (#2837).

The reference: `UnFn.bucket` (`Time.bucket`) and `UnFn.strftime` (`Time.strftime`).

Constructs: [epoch_us](../reference/sql.Dialect.md#sverify.sql.Dialect.epoch_us), `make_timestamp`, `%`, [date_part](../reference/sql.Dialect.md#sverify.sql.Dialect.date_part), `lpad`, `||`.

See: issues [\#2824](https://github.com/AlexanderNenninger/substrait-lean/issues/2824).

Provenance:

- 2026-12-05, probe, by session quantile-2983 (#2824, ruling 314)
  - in [`engines/duckdb/tests/test_duckdb_renderings.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/tests/test_duckdb_renderings.py) test_a_bucket_floors_before_the_epoch_too and test_strftime_is_written_from_the_date_parts: the ends of the reference's timestamps, instants either side of the epoch and of a 15-minute boundary, and NULL, equal the reference.


## duckdb-time-plus-interval: TIME ± INTERVAL wraps around midnight; no date_trunc of a TIME


Engine: duckdb 2.0.0; area: temporal; status: no-finding; evidence: probe.


Verdict: no-finding: the reference wraps too; months refused

`TIME + INTERVAL` wraps around midnight in both directions: the result is the time plus the interval's microseconds, modulo a day. `TIME '23:30' + INTERVAL 1 HOUR = 00:30`, `TIME '00:30' - INTERVAL 1 HOUR = 23:30`, and a negative interval subtracts.

The interval's days and months are dropped: `TIME '10:00' + INTERVAL 1 DAY` and `+ INTERVAL 1 MONTH` are `10:00`; `+ INTERVAL '1 day 2 hours'` is `12:00`. Its microseconds may exceed a day: `+ INTERVAL 25 HOUR` is `11:00`.

DuckDB has no [date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc) of a TIME (a binder error). sverify's SQL truncates it on 1970-01-01 and casts back: `CAST(date_trunc(u, DATE '1970-01-01' + t) AS TIME)` (`DuckDBDialect.time_trunc`).

`TIME - INTERVAL` negates the interval first, and raises where its microseconds are -2^63: `TIME '12:00:00' - INTERVAL '-4611686018427387904 microseconds -4611686018427387904 microseconds'` is `Out of Range Error: Interval micros value out of range` (DuckDB's `types/test_interval_negation_overflow.test`). `TIME +` the same interval wraps.

The reference: A time of day plus a constant interval of days or less is `Time.timeOfDay` (the microseconds modulo a day, Euclidean) of the sum, as DuckDB computes. An interval with months is refused (`temporalArith`): DuckDB drops them, which the model does not follow.

Truncating a time of day to an hour, minute, second, millisecond or microsecond is `Time.trunc`, a floor of the microseconds, which stays within the day. Coarser units are refused.

The SQL lift refuses `TIME - INTERVAL` with -2^63 microseconds, where DuckDB raises, and an interval beyond 64-bit microseconds. Plans from the Ibis producer reduce the interval modulo a day, so the written SQL never negates such an interval.

Options: `time_interval_months`.

Rows of the choice tables: `time.arith` `time_interval_months` (time).

Constructs: `TIME + INTERVAL`, `TIME - INTERVAL`, [date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc).

See: upstream ledger [IB-2](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/upstream-bugs.md#IB-2); issues [\#507](https://github.com/AlexanderNenninger/substrait-lean/issues/507).

Provenance:

- 2026-11-04, probe, by Claude session for \#507 (duckdb 2.0.0, Python)
  - `SELECT TIME '23:30' + INTERVAL 1 HOUR` gives `00:30:00`
  - `SELECT TIME '00:30' - INTERVAL 1 HOUR` gives `23:30:00`
  - `SELECT TIME '00:30' + INTERVAL (-1) HOUR` gives `23:30:00`
  - `SELECT TIME '00:30' + INTERVAL '-90 minutes'` gives `23:00:00`
  - `SELECT TIME '10:00' + INTERVAL (-49) HOUR` gives `09:00:00`
  - `SELECT TIME '23:59:59.999999' + INTERVAL 1 MICROSECOND` gives `00:00:00`
  - `SELECT TIME '10:00' + INTERVAL 1 DAY` gives `10:00:00`
  - `SELECT TIME '10:00' + INTERVAL 1 MONTH` gives `10:00:00`
  - `SELECT TIME '10:00' + INTERVAL 25 HOUR` gives `11:00:00`
  - `SELECT TIME '10:00' + INTERVAL '1 day 2 hours'` gives `12:00:00`
  - `SELECT TIME '10:00' + INTERVAL 9223372036 SECOND` gives `09:47:16`
  - `SELECT date_trunc('hour', TIME '10:37:12.5')` gives `Binder Error: No function matches the given name and argument types 'date_trunc(STRING_LITERAL, TIME)'`
  - `SELECT CAST(date_trunc('hour', DATE '1970-01-01' + TIME '10:37:12.5') AS TIME)` gives `10:00:00`
  - `SELECT TIME '12:00:00' - INTERVAL '-4611686018427387904 microseconds -4611686018427387904 microseconds'` gives `Out of Range Error: Interval micros value out of range`
  - `SELECT TIME '12:00:00' + INTERVAL '-4611686018427387904 microseconds -4611686018427387904 microseconds'` gives `07:59:05.224192`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 15 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-time-plus-interval


## duckdb-time-zones: Time zones: ICU, the session's `TimeZone`; a DST gap moves forward, an overlap takes standard time


Engine: duckdb 2.0.0; area: temporal; status: open; evidence: probe.


Verdict: time zones outside the model; DuckDB's are ICU's

`TIMESTAMP WITH TIME ZONE` is an instant (microseconds, UTC); the ICU extension, built into the Python wheel, reads and prints it in the session's `TimeZone` setting, whose default is the host's zone (`Europe/Berlin` on the probing laptop), so a query's text output depends on the host unless the setting is set.

A local time in a DST gap moves forward by the gap (`2024-03-31 02:30` in Berlin is `03:30:00+02`); one in an overlap takes the later, standard-time instant (`2024-10-27 02:30` is `02:30:00+01`). `AT TIME ZONE` turns a `TIMESTAMP` into such an instant and a `TIMESTAMPTZ` into a local `TIMESTAMP`; both instants of the overlap give `02:30:00`.

Calendar arithmetic follows the zone: `+ INTERVAL 1 DAY` across the spring change keeps the wall clock (`12:00:00+02`), `+ INTERVAL 24 HOUR` does not (`13:00:00+02`); `date_trunc('day', …)`, [date_part](../reference/sql.Dialect.md#sverify.sql.Dialect.date_part) and a cast to `DATE` use the local date; `date_diff('hour', …)` over the change counts 23. An unknown zone raises (`Not implemented Error: Unknown TimeZone`).

The docs are silent on DST gaps and overlaps: a docs gap.

The reference: A timestamp with the time zone UTC is an instant (D53, reference-semantics.md, Temporal): compared, ordered, grouped and aggregated without a zone; interval arithmetic, calendar functions and casts to a date or a string are refused, and the conversion with a naive timestamp is by the epoch (`duckdb-instant-conversion`). The written SQL never reads `TimeZone`.

Options: `time_zones`.

Constructs: `TIMESTAMPTZ`, `AT TIME ZONE`, `TimeZone`, [date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc), `date_diff`, `+ INTERVAL`.

Settings: `{"TimeZone": ["UTC", "Europe/Berlin"]}`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe observations (duckdb 2.0.0, Python, macOS arm64; session duckdb-characterization-gaps): `python -m sverify_dev.probe --observations` runs each query on a fresh connection under `TimeZone = 'UTC'` (or its own setup) and records the rows as they come; `tests/test_probe.py::test_observations_are_current` checks they are current.
  - probe `tz-gap-overlap` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `tz-to-local` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `tz-interval` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `tz-utc` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `tz-unknown` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/extension/icu/icu-timezone.cpp>
- 2026-11-04, source-reading, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/icu/icu_extension.cpp#L446-L452> TimeZone defaults to TimeZone::TryCreateDefault() (the host's), UTC if unknown
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/icu/icu_extension.cpp#L340-L357> unknown zone → NotImplementedException 'Unknown TimeZone'
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/icu/icu-timezone.cpp#L90-L147> ICUFromNaiveTimestamp: sets the calendar fields; no wall-time option is set, so ICU's defaults resolve gaps (forward) and overlaps (later instant)
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/timezone/test_icu_timezone_edge_cases.test#L10-L33> New York 2024-03-10 02:30 → 03:30:00-04; 2024-11-03 01:30 → 01:30:00-05
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/timezone/test_icu_timezone_edge_cases.test#L35-L48> Lord Howe half-hour DST: 2024-10-06 02:00 → 02:30:00+11
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/data_types/timestamp#time-zone-support> TimeZone 'defaults to the system time zone'; DST gap and overlap resolution not stated (docs gap)


## duckdb-timestamp-date-diff: date_diff of timestamps counts the unit boundaries crossed


Engine: duckdb 2.0.0; area: temporal; status: no-finding; evidence: probe.


Verdict: no-finding: the reference (D58) counts the same way

`date_diff(part, start, end)` of two timestamps, for microsecond to day, is the difference of the two values' unit indexes (each floored to its unit), not the floor of the exact difference: 1 µs across an hour boundary is 1, an almost-hour inside one hour is 0, and the order of the arguments flips the sign. Values before 1970 floor like [date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc).

The reference: D58: `a.delta(b, unit)` is `idx(a) - idx(b)` with the floor of the microseconds over the unit; the writer swaps DuckDB's argument order. Week, month, quarter, year and nanosecond are refused.

Constructs: `date_diff`.

See: issues [\#60](https://github.com/AlexanderNenninger/substrait-lean/issues/60).

Provenance:

- 2026-11-19, probe, by Claude session for \#60 (duckdb 2.0.0, Python)
  - `SELECT date_diff('hour', TIMESTAMP '2024-01-01 00:59:59.999999', TIMESTAMP '2024-01-01 01:00:00')` gives `1`
  - `SELECT date_diff('hour', TIMESTAMP '2024-01-01 01:00:00.000001', TIMESTAMP '2024-01-01 01:59:59.999999')` gives `0`
  - `SELECT date_diff('hour', TIMESTAMP '2024-01-01 01:59:59.999999', TIMESTAMP '2024-01-01 01:00:00')` gives `0`
  - `SELECT date_diff('hour', TIMESTAMP '2024-01-01 01:00:00', TIMESTAMP '2024-01-01 02:00:00')` gives `1`
  - `SELECT date_diff('hour', TIMESTAMP '1969-12-31 23:59:59.999999', TIMESTAMP '1970-01-01 00:00:00')` gives `1`
  - `SELECT date_diff('hour', TIMESTAMP '1969-12-31 22:30:00', TIMESTAMP '1969-12-31 23:30:00')` gives `1`
  - `SELECT date_diff('day', TIMESTAMP '1969-12-31 23:59:59', TIMESTAMP '1970-01-01 00:00:01')` gives `1`
  - `SELECT date_diff('millisecond', TIMESTAMP '2024-01-01 00:00:00.0009', TIMESTAMP '2024-01-01 00:00:00.001')` gives `1`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 8 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-timestamp-date-diff


## duckdb-timestamptz-session-zone: `TIMESTAMPTZ + INTERVAL` follows the session time zone


Engine: duckdb 2.0.0; area: temporal; status: no-finding; evidence: probe.


Verdict: the same instant plus a day is 10:00 or 11:00 UTC across a DST change, by `TimeZone`

Adding `INTERVAL 1 DAY` to `TIMESTAMPTZ '2024-03-30 12:00:00+01'` gives 2024-03-31 12:00 CEST (10:00 UTC) under `TimeZone = 'Europe/Berlin'` and 2024-03-31 11:00 UTC under `TimeZone = 'UTC'`: calendar arithmetic on an instant depends on a zone the plan does not state.

The reference: `Kind.timeTz` is refused: the reference's calendar arithmetic on instants would need a time zone the plan does not carry.

Constructs: `TIMESTAMPTZ + INTERVAL`.

Settings: `{"TimeZone": "Europe/Berlin, then UTC"}`.

Provenance:

- 2026-11-08, probe, by \#1166 restatement probe (session youthful-margulis), duckdb 2.0.0, macOS arm64
  - `set TimeZone='Europe/Berlin'; select TIMESTAMPTZ '2024-03-30 12:00:00+01' + INTERVAL 1 DAY` gives `2024-03-31 12:00:00+02:00`
  - `set TimeZone='UTC'; select TIMESTAMPTZ '2024-03-30 12:00:00+01' + INTERVAL 1 DAY` gives `2024-03-31 11:00:00+00:00`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 2 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-timestamptz-session-zone


## duckdb-ts-narrow-rounds: Narrowing a timestamp cast rounds to the nearest unit, ties away from the epoch


Engine: duckdb 2.0.1; area: temporal; status: deviation; evidence: probe.


Verdict: rounds half away from the epoch, where the reference floors

A cast of `TIMESTAMP_NS` to `TIMESTAMP` or `TIMESTAMP_MS`, of `TIMESTAMP` to `TIMESTAMP_MS` or `TIMESTAMP_S`, or of `TIMESTAMP_MS` to `TIMESTAMP_S` rounds the count to the nearest unit, ties away from 1970-01-01 (`Timestamp::GetEpochRounded`, commented "Round away from the epoch"). It neither truncates nor floors: 00:00:00.4 becomes 00:00:00, 00:00:00.5 and 00:00:00.6 become 00:00:01, 2024-05-01 12:00:00.5 becomes 12:00:01, and below the epoch 23:59:59.6 becomes 1970-01-01 00:00:00 while 23:59:59.5 and 23:59:59.4 become 23:59:59. The same holds at the millisecond (00:00:00.0005 becomes 00:00:00.001) and from nanoseconds.

[date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc) floors on the timeline: `date_trunc('second', TIMESTAMP '1969-12-31 23:59:59.5')` is 23:59:59. The cast and [date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc) agree only where the dropped fraction is below half a unit at or after the epoch, or at least half a unit before it.

The rounding is DuckDB's intent (its test `test_timestamp_round_to_lower_precision_overflow`), so DD-15 is closed as not a bug. It supersedes `duckdb-ts-narrow-toward-zero`, whose 2026-11-19 probe used only values a microsecond before 1970, where rounding and truncation agree.

The reference: D61: a cast to a coarser precision floors on the timeline ([date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc)); from nanoseconds it is the floor of the count divided by 1000.

Options: `timestamp_precision`.

Constructs: `CAST`, `TIMESTAMP_NS`, `TIMESTAMP_MS`, `TIMESTAMP_S`.

See: upstream ledger [DD-15](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/upstream-bugs.md#DD-15); issues [\#323](https://github.com/AlexanderNenninger/substrait-lean/issues/323); supersedes [duckdb-ts-narrow-toward-zero](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/duckdb-facts.md#duckdb-ts-narrow-toward-zero).

Provenance:

- 2026-11-29, probe, by the upstream-bug sweep (follow-up), DuckDB 2.0.1 (Python), macOS arm64: Supersedes the 2026-11-19 reading (truncation toward zero), which its three rows cannot tell apart from rounding. The cast from `TIMESTAMP_NS` to `TIMESTAMP_S` is refused (`Unimplemented type for cast`).
  - `SELECT CAST(x AS TIMESTAMP_S)::VARCHAR FROM (VALUES (TIMESTAMP '1970-01-01 00:00:00.4'), (TIMESTAMP '1970-01-01 00:00:00.5'), (TIMESTAMP '1969-12-31 23:59:59.6'), (TIMESTAMP '1969-12-31 23:59:59.5'), (TIMESTAMP '1969-12-31 23:59:59.4')) v(x)` gives `1970-01-01 00:00:00, 1970-01-01 00:00:01, 1970-01-01 00:00:00, 1969-12-31 23:59:59, 1969-12-31 23:59:59`
  - `SELECT CAST(x AS TIMESTAMP_MS)::VARCHAR FROM (VALUES (TIMESTAMP '1970-01-01 00:00:00.0004'), (TIMESTAMP '1970-01-01 00:00:00.0005'), (TIMESTAMP '1969-12-31 23:59:59.9996'), (TIMESTAMP '1969-12-31 23:59:59.9995')) v(x)` gives `1970-01-01 00:00:00, 1970-01-01 00:00:00.001, 1970-01-01 00:00:00, 1969-12-31 23:59:59.999`
  - `SELECT CAST(x AS TIMESTAMP)::VARCHAR FROM (VALUES (TIMESTAMP_NS '1970-01-01 00:00:00.0000006'), (TIMESTAMP_NS '1969-12-31 23:59:59.9999994'), (TIMESTAMP_NS '1969-12-31 23:59:59.9999996')) v(x)` gives `1970-01-01 00:00:00.000001, 1969-12-31 23:59:59.999999, 1970-01-01 00:00:00`
  - `SELECT CAST(x AS TIMESTAMP_S)::VARCHAR FROM (VALUES (TIMESTAMP_MS '1970-01-01 00:00:00.6'), (TIMESTAMP_MS '1969-12-31 23:59:59.4')) v(x)` gives `1970-01-01 00:00:01, 1969-12-31 23:59:59`
  - <https://github.com/duckdb/duckdb/blob/v2.0.1/src/common/types/timestamp.cpp#L536-L548> `Timestamp::GetEpochRounded`: "Round away from the epoch"


## duckdb-ts-narrow-toward-zero: Narrowing a timestamp cast truncates toward zero


Engine: duckdb 2.0.0; area: temporal; status: deviation; evidence: probe.


Verdict: toward zero below 1970, where the reference floors

A cast of `TIMESTAMP_NS` to `TIMESTAMP`, or of `TIMESTAMP` to `TIMESTAMP_MS` or `TIMESTAMP_S`, divides the count and truncates toward zero (DD-15). Below 1970-01-01 the result is the later instant: 1969-12-31 23:59:59.999999999 becomes 1970-01-01 00:00:00.

[date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc) floors on the timeline.

The reference: D61: a cast to a coarser precision floors on the timeline ([date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc)); from nanoseconds it is the floor of the count divided by 1000.

Options: `timestamp_precision`.

Constructs: `CAST`, `TIMESTAMP_NS`, `TIMESTAMP_MS`, `TIMESTAMP_S`.

See: issues [\#323](https://github.com/AlexanderNenninger/substrait-lean/issues/323); superseded by [duckdb-ts-narrow-rounds](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/duckdb-facts.md#duckdb-ts-narrow-rounds).

Provenance:

- 2026-11-19, probe, by worker 5, \#323 (D61), 2026-11-19: DuckDB 2.0.0 (Python), macOS arm64.
  - `select ('1969-12-31 23:59:59.999999999'::TIMESTAMP_NS)::TIMESTAMP` gives `1970-01-01 00:00:00`
  - `select ('1969-12-31 23:59:59.999999'::TIMESTAMP)::TIMESTAMP_MS` gives `1970-01-01 00:00:00`
  - `select ('1969-12-31 23:59:59.999999'::TIMESTAMP)::TIMESTAMP_S` gives `1970-01-01 00:00:00`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 3 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-ts-narrow-toward-zero


## duckdb-ts-us-to-ns-range: Widening a timestamp to nanoseconds raises outside 64 bits


Engine: duckdb 2.0.0; area: temporal; status: no-finding; evidence: probe.


Verdict: raises, as the reference

A cast from microseconds to nanoseconds multiplies by 1000 and raises (`ConversionException`) when the count leaves 64 bits: counts -9223372036854775 and 9223372036854775 give -9223372036854775000 and 9223372036854775000, one past either end raises.

The reference: D61: a cast from microseconds to nanoseconds raises `overflow` when the result leaves 64 bits.

Options: `timestamp_precision`.

Constructs: `CAST`, `TIMESTAMP_NS`, `Datetime`.

See: issues [\#323](https://github.com/AlexanderNenninger/substrait-lean/issues/323).

Provenance:

- 2026-11-19, probe, by worker 5, \#323 (D61), 2026-11-19: Probed at both ends and one past each.
  - `us count 9223372036854775 / 9223372036854776, -9223372036854775 / -9223372036854776 cast to nanoseconds` gives `ok, ERR ConversionException, ok, ERR ConversionException`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 1 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-ts-us-to-ns-range


## duckdb-yearweek: yearweek subtracts the ISO week in the years up to 0, and raises in DuckDB's first year


Engine: duckdb 2.0.0; area: temporal; status: decided; evidence: probe.


Verdict: decided: yearweek is a black box, NULL where DuckDB raises

`yearweek(d)` is the ISO year of `d` times 100 plus its ISO week where the ISO year is above 0, and the ISO year times 100 minus the week where it is 0 or below: the day before 0001-01-01 (ISO year 0, week 52) gives -52, and DuckDB's `DATE '-0010-01-05'` gives -1001. A timestamp is read as its date.

`yearweek`, `weekday` and `dayofweek` of an infinite date are NULL. `weekday(d)` is `dayofweek(d)`, Sunday 0.

`yearweek`, `week` and `isoyear` raise a Conversion Error (`Date out of range: -5877641-1-1`) on DuckDB's dates before 5877641-01-04 BC (day -2147483453), whose ISO year starts before DuckDB's first date, 5877642-06-25 BC (DD-20). `year`, `weekday` and `dayofweek` do not.

At 2.0.1 DuckDB no longer raises there: `yearweek`, `week` and `isoyear` of day -2147483454 give -587764153, 53 and -5877641, and of DuckDB's first date (day -2147483646) -587764126, 26 and -5877641, by the same sign rule. sverify's rendering still guards the call (`python/src/sverify/black_box.py`), so the written SQL gives NULL there, as `BlackBox.yearweek` does, and the laws hold.

The docs are silent on the sign rule for ISO years at or below 0 and on the raise near the minimum date: a docs gap. No upstream test pins that raise; it may change between versions.

The reference: `yearweek` is a black box (#328), strict, with no `nonNull` law because of the infinite dates, and bounded by DuckDB's dates: -587764053 to 588158053. Before 5877641-01-04 BC it is NULL (`BlackBox.yearweekMin`), as [date_part](../reference/sql.Dialect.md#sverify.sql.Dialect.date_part) is NULL outside chrono's dates, and its SQL guards DuckDB's call there. Lean's evaluator (`BlackBox.yearweek`) computes DuckDB's value, signs included. `weekday` lifts to `date_part('dow', d)`, exact.

Options: `week_numbering`.

Constructs: `yearweek`, `weekday`.

See: upstream ledger [DD-20](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/upstream-bugs.md#DD-20); issues [\#328](https://github.com/AlexanderNenninger/substrait-lean/issues/328).

Provenance:

- 2026-11-04, probe, by Claude session for \#328 (duckdb 2.0.0, Python)
  - `SELECT year(DATE '0001-01-01' - 1), isoyear(DATE '0001-01-01' - 1), week(DATE '0001-01-01' - 1), yearweek(DATE '0001-01-01' - 1)` gives `0, 0, 52, -52`
  - `SELECT yearweek(DATE '2024-01-01'), yearweek(DATE '2021-01-01'), yearweek(DATE '-0010-01-05'), yearweek(DATE '-0010-12-28'), yearweek(DATE '0001-01-01')` gives `202401, 202053, -1001, -1052, 101`
  - `SELECT yearweek('infinity'::DATE), weekday('infinity'::DATE), weekday('-infinity'::DATE)` gives `NULL, NULL, NULL`
  - `SELECT weekday(DATE '2024-01-07'), dayofweek(DATE '2024-01-07'), isodow(DATE '2024-01-07')` gives `0, 0, 7`
  - `SELECT yearweek(DATE '5881580-07-10')` gives `588158028`
  - `SELECT yearweek(d), week(d), isoyear(d) FROM t -- d: Arrow date32 -2147483454 (5877641-01-03 BC)` gives `Conversion Error: Date out of range: -5877641-1-1`
  - `SELECT year(d), weekday(d) FROM t -- d: Arrow date32 -2147483454 and -2147483646` gives `(-5877640, 0), (-5877641, 4)`
  - `SELECT DATE '5877641-01-04 (BC)' - DATE '1970-01-01', yearweek(DATE '5877641-01-04 (BC)')` gives `-2147483453, -587764001`
  - test `python/tests/test_black_box.py::test_yearweek_keeps_its_laws_on_random_data`
- 2026-11-04, source-reading, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/date/date_part.cpp#L428-L439> YearWeekFromParts: yyyy \* 100 + (yyyy \> 0 ? ww : -ww)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/common/types/date.cpp#L551-L569> GetISOYearWeek: ISO week one of the year, or of the year before; the year before the minimum date raises
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/common/types/date.cpp#L174> ConversionException 'Date out of range: y-m-d'
- 2026-11-04, engine-test, by characterization pipeline reverse pass: The Conversion Error before 5877641-01-04 BC is not pinned upstream.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/date/test_date_part.test#L565-L572> -infinity → NULL; 0044-03-15 (BC) → yearweek -4311
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/date/yearweek_bc_statistics.test#L5-L34> BC yearweeks: -9910 seven times; min -9952, max -9101
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/functions/datepart#yearweekdate> YYYYWW; the sign rule for ISO years ≤ 0 is not stated (docs gap)
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1: 7 of the 8 recorded queries give what is recorded; the eighth no longer raises (see the description), and sverify's guarded rendering gives NULL there.
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) python facts_replay.py duckdb-yearweek; the date32 rows through a registered Arrow table


# casts


## duckdb-R8: A cast to a narrower integer that does not fit


Engine: duckdb 2.0.0; area: casts; status: no-finding; evidence: probe.


Verdict: no finding ([verify](../reference/verify.md#sverify.verify): cast out of range error)

Native. `CAST` raises (`Conversion Error`); `RETURN_NULL` is `TRY_CAST`, also native.

The reference: Substrait and the reference: the plan's cast says `failureBehavior: THROW_EXCEPTION`, so the cast raises.

Lean: no finding. [verify](../reference/verify.md#sverify.verify) reports `cast out of range` as an error, and the checker refuses a constant one (`CAST(200 AS TINYINT)`). `Rel.eval`'s NULL there ([`Expr.lean:133`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/core/Sverify/Core/Expr.lean#L133)) is the value for `RETURN_NULL`. A cast to `BIGINT` is not checked, which matters only for values that are already outside `i64` (duckdb-R6).

Options: `cast_failure`.

Rows of the choice tables: `cast_failure` (any).

Constructs: `CAST`, `TRY_CAST`, `cast`.

See: upstream ledger [ST-6](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/spec-gaps.md#ST-6); about 10 entries of the replay ledger; issues [\#185](https://github.com/AlexanderNenninger/substrait-lean/issues/185).

Provenance:

- 2026-11-01, replay, by sverify_dev.slt on DataFusion 51's plans (commit 7dbf2f7)
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/overflow/test_overflow.test> lines 31,36,54
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/overflow/table_overflow.test> line 154
  - in [`engines/duckdb/replay/overflow.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/overflow.json)
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what the fact states.
  - `SELECT 300::INTEGER::TINYINT` gives `ConversionException: Conversion Error: Type INT32 with value 300 can't be cast because the value is out of range for the destination type INT8` in [`engines/duckdb/probes/facts_2_0_1.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_2_0_1.py)
  - `SELECT TRY_CAST(300 AS TINYINT), TRY_CAST(-129 AS TINYINT), TRY_CAST(127 AS TINYINT)` gives `[(None, None, 127)]` in [`engines/duckdb/probes/facts_2_0_1.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_2_0_1.py)


## duckdb-R9: Casts of doubles and decimals to integers: half to even and half away from zero


Engine: duckdb 2.0.0; area: casts; status: decided; evidence: probe.


Verdict: decided: truncate; DuckDB shim

DuckDB rounds casts of `FLOAT` and `DOUBLE` to integers half to even (`CAST(1.5::DOUBLE AS INTEGER) = 2`, `CAST(0.5::DOUBLE AS INTEGER) = 0`, `CAST(126.5::DOUBLE AS TINYINT) = 126`; `float_integer_cast.test`), and casts of `DECIMAL` half away from zero (`CAST(0.55 AS INTEGER) = 1`, `CAST(-0.55 AS BIGINT) = -1`, `CAST(2.5 AS INTEGER) = 3`). `avg(d)::INTEGER` rounds too, half to even, since `avg` is a `DOUBLE`. (Corrected 2026-11-04: this said half away from zero for doubles as well; the earlier examples were `DECIMAL` literals.)

Shim: sverify's SQL writes `CAST(trunc(x) AS BIGINT)` (`DuckDBDialect.float_to_int`).

The reference: Substrait: the cast's rounding is not specified.

Lean: truncates (`ftoi`), as DataFusion does. Decided on \#209: the reference truncates toward zero, so no Lean change.

Options: [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int).

Rows of the choice tables: [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) (any; evidence engine_test); `cast.num` [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) (any; evidence engine_test).

Constructs: `CAST`, `cast`.

See: upstream ledger [ST-6](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/spec-gaps.md#ST-6); about 28 entries of the replay ledger; issues [\#209](https://github.com/AlexanderNenninger/substrait-lean/issues/209).

Provenance:

- 2026-11-01, replay, by sverify_dev.slt on DataFusion 51's plans (commit 7dbf2f7)
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/cast/decimal_integer_cast.test>
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/cast/float_integer_cast.test>
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/function/numeric/test_floor_ceil.test>
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/aggregate/aggregate_state_export/test_combine_aggr.test> line 18
  - in [`engines/duckdb/replay/cast.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/cast.json)
- 2026-11-02, source-reading, by commit 5b168e0 (#209): Decided: the reference truncates toward zero.
- 2026-11-04, engine-test, by characterization pipeline round 3 (casts): Casts of FLOAT and DOUBLE round half to even; the description's half away from zero holds for DECIMAL only (its examples are DECIMAL literals and not ties). The lift's DuckDB profile has both (`sql_lift/_base.py`: float_to_int TIE_TO_EVEN, decimal_to_int TIE_AWAY_FROM_ZERO). The shim truncates first, so it is unaffected.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/cast/float_integer_cast.test#L5-L43> FLOAT and DOUBLE to TINYINT … HUGEINT: 0.5 → 0, 1.5 → 2, -0.5 → 0, -1.5 → -2, 0.55 → 1, -0.55 → -1: ties to even
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/cast/float_integer_cast.test#L45-L115> the range check applies to the rounded value: 127.5 → out of range for TINYINT (rounds to 128), 126.5 → 126, -128.5 → -128; TRY_CAST gives NULL where CAST raises
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/cast/float_integer_cast.test#L117-L138> DOUBLE to INTEGER: 2147483647.5 → out of range, 2147483647.4 → 2147483647
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/cast/decimal_integer_cast.test#L5-L17> DECIMAL 0.55 → 1 and -0.55 → -1 for TINYINT … HUGEINT (no tie)
- 2026-11-04, source-reading, by characterization pipeline round 3 (casts): No test casts a DECIMAL tie to an integer; the source reading covers it.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/common/operator/cast_operators.cpp#L2974-L2988> TryCastDecimalToNumeric: adds half of 10^scale with the input's sign, then divides: half away from zero
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/common/operator/cast_operators.cpp#L2990-L3000> TryCastHugeDecimalToNumeric: the same for DECIMAL(38)
- 2026-11-04, source-reading, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/include/duckdb/common/operator/numeric_cast.hpp#L74-L88> TryCastWithOverflowCheckFloat: std::nearbyint (ties to even), range check on the rounded value
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/data_types/numeric.html> Rounding: float to integer ties to even; DECIMAL to integer ties away from zero
- 2026-11-04, probe, by characterization pipeline reverse pass
  - `SELECT CAST(2.5::DOUBLE AS INTEGER), CAST(-2.5::DOUBLE AS INTEGER), CAST(3.5::DOUBLE AS INTEGER), CAST(2.5 AS INTEGER)` gives `2, -2, 4, 3`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 1 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-R9


## duckdb-cast-decimal-timestamp-text: Casts of a decimal and a timestamp to VARCHAR


Engine: duckdb 2.0.0; area: casts; status: open; evidence: probe.


Verdict: the scale's digits and trimmed fractions; no leading zero when precision equals scale

A DECIMAL(p, s) prints its integer part, a `.` and exactly s fraction digits, with `-` for a negative (`10.50`, `-0.05`, `0.00`); scale 0 prints no `.` (`12`). When precision equals scale the integer part is omitted: DECIMAL(3,3) prints `.500` and `-.500`, DECIMAL(4,4) `.0001`. A negative zero does not exist (`-0.00` prints `0.00`). The widest decimal prints all 38 digits.

A TIMESTAMP prints `YYYY-MM-DD HH:MM:SS` and the fraction without trailing zeros (`2024-01-05 09:30:00`, `…00.25`, `…00.123456`); the ends of the range print as `0001-01-01 00:00:00` and `9999-12-31 23:59:59.999999`.

The reference: Open (#346): a reference text for decimals and timestamps is not decided; this records what DuckDB gives.

Constructs: `CAST`.

See: issues [\#346](https://github.com/AlexanderNenninger/substrait-lean/issues/346).

Provenance:

- 2026-11-21, probe, by session worker 5 (#346), duckdb 2.0.0 Python package
  - `SELECT CAST(CAST('10.5' AS DECIMAL(10,2)) AS VARCHAR), CAST(CAST('-0.05' AS DECIMAL(10,2)) AS VARCHAR), CAST(CAST('0' AS DECIMAL(10,2)) AS VARCHAR), CAST(CAST('12' AS DECIMAL(10,0)) AS VARCHAR), CAST(CAST('-0.00' AS DECIMAL(10,2)) AS VARCHAR)` gives `10.50, -0.05, 0.00, 12, 0.00`
  - `SELECT CAST(CAST('-0.5' AS DECIMAL(3,3)) AS VARCHAR), CAST(CAST('0.5' AS DECIMAL(3,3)) AS VARCHAR), CAST(CAST('0.0001' AS DECIMAL(4,4)) AS VARCHAR), CAST(CAST('0.05' AS DECIMAL(4,2)) AS VARCHAR)` gives `-.500, .500, .0001, 0.05`
  - `SELECT CAST(TIMESTAMP '2024-01-05 09:30:00' AS VARCHAR), CAST(TIMESTAMP '2024-01-05 09:30:00.25' AS VARCHAR), CAST(TIMESTAMP '2024-01-05 09:30:00.123456' AS VARCHAR), CAST(TIMESTAMP '0001-01-01 00:00:00' AS VARCHAR), CAST(TIMESTAMP '9999-12-31 23:59:59.999999' AS VARCHAR)` gives `2024-01-05 09:30:00, 2024-01-05 09:30:00.25, 2024-01-05 09:30:00.123456, 0001-01-01 00:00:00, 9999-12-31 23:59:59.999999`
  - `SELECT CAST(CAST(CAST('-0.5' AS DECIMAL(3,3)) AS DECIMAL(4,3)) AS VARCHAR), CAST(CAST(CAST('0.5' AS DECIMAL(18,18)) AS DECIMAL(19,18)) AS VARCHAR), CAST(CAST(CAST('-0.5' AS DECIMAL(37,37)) AS DECIMAL(38,37)) AS VARCHAR)` gives `-0.500, 0.500000000000000000, -0.5000000000000000000000000000000000000 (widening by one digit of precision gives the integer part; DECIMAL(38,38) cannot be widened)`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 4 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-cast-decimal-timestamp-text


## duckdb-cast-varchar: Casts of a string to BIGINT, DOUBLE, BOOLEAN, DATE and TIMESTAMP


Engine: duckdb 2.0.0; area: casts; status: decided; evidence: fuzz.


Verdict: modelled as black boxes (#806): DuckDB's rules, which Lean evaluates on a subset

Spaces around the string are dropped; a tab or newline makes it invalid at the start and is accepted at the end of a number. `CAST` raises a Conversion Error on an invalid string, `TRY_CAST` gives NULL.

BIGINT: a sign, digits, a fraction and an exponent; the exact decimal rounds half away from zero (`'1.5'` is 2, `'-1.5'` -2, `'123456789012345678.5'` 123456789012345679) and must fit 64 bits. Also `0x` hexadecimal and `0b` binary, and `_` between digits (`'1_000'`). `'1e'`, `'.e1'`, `'1__0'`, `'_1'` and `'0o17'` are invalid; `'0e999999'` is invalid too.

DOUBLE: the decimal correctly rounded (`'1e400'` is `inf`, `'1e-400'` and `'2.4e-324'` are 0), `inf`, `infinity` and `nan` with a sign and in any case, `nan(…)` with anything in the parentheses, and `_` between digits. No hexadecimal (`'0x10'`, `'0x1p3'` are invalid), no `,`.

BOOLEAN: `true`, `t`, `yes`, `y`, `1` and `false`, `f`, `no`, `n`, `0` in any case, with nothing around them (`' t '`, `'on'`, `'01'` are invalid).

DATE: a year, month and day separated by `-`, `/` or spaces, the month and day of one or two digits, the year of any number (`'24-01-05'` is 0024-01-05, `'12024-01-01'` is valid), `(BC)` or a negative year, [epoch](../reference/io.Contract.md#sverify.io.Contract.epoch), `infinity` and `-infinity`; a time after the date is dropped. A month or day outside the calendar is invalid (`'2023-02-29'`, `'2024-13-01'`); `'20240105'` and `'2024.01.05'` are invalid.

TIMESTAMP: a date, then a space or `T` and hours, minutes and seconds; minutes of one digit (`'1:2'`), `24:00:00` as the next day, a time zone offset or `Z`/`UTC` read and dropped, digits of a second past six truncated (`'.9999995'` is `.999999`). Hours past 24, a minute or second of 60 are invalid.

The reference: Black boxes `varchar_<type>` and `try_varchar_<type>` (`engines/duckdb/Sverify/DuckDB/Boxes.lean`): `CAST` may raise (a domain error in [verify](../reference/verify.md#sverify.verify)) and is not NULL for a string; `TRY_CAST` is NULL where DuckDB rejects the string. An integer narrower than a BIGINT is the BIGINT cast down. Lean evaluates the subset of `engines/duckdb/Sverify/DuckDB/VarcharCasts.lean` and refuses to print rows elsewhere.

Constructs: `CAST`, `TRY_CAST`.

See: issues [\#806](https://github.com/AlexanderNenninger/substrait-lean/issues/806).

Provenance:

- 2026-11-05, probe, by session coverage \#806, duckdb 2.0.0 Python package
  - `SELECT TRY_CAST(' 12 ' AS BIGINT), TRY_CAST('1.5' AS BIGINT), TRY_CAST('-1.5' AS BIGINT), TRY_CAST('0x1F' AS BIGINT), TRY_CAST('1_000' AS BIGINT), TRY_CAST('9223372036854775808' AS BIGINT), TRY_CAST('12.3 p' AS BIGINT)` gives `12, 2, -2, 31, 1000, NULL, NULL`
  - `SELECT TRY_CAST('123456789012345678.5' AS BIGINT), TRY_CAST('-9223372036854775808.5' AS BIGINT), TRY_CAST('0b11' AS BIGINT), TRY_CAST('0o17' AS BIGINT)` gives `123456789012345679, NULL, 3, NULL`
  - `SELECT TRY_CAST('1e400' AS DOUBLE), TRY_CAST('1e-400' AS DOUBLE), TRY_CAST('-Infinity' AS DOUBLE), TRY_CAST('nan(abc)' AS DOUBLE), TRY_CAST('0x10' AS DOUBLE), TRY_CAST('1,5' AS DOUBLE), TRY_CAST('12.3 p' AS DOUBLE)` gives `inf, 0.0, -inf, nan, NULL, NULL, NULL`
  - `SELECT TRY_CAST('yEs' AS BOOLEAN), TRY_CAST(' t ' AS BOOLEAN), TRY_CAST('on' AS BOOLEAN), TRY_CAST('01' AS BOOLEAN)` gives `true, NULL, NULL, NULL`
  - `SELECT TRY_CAST('2024-1-5' AS DATE), TRY_CAST('2024/01/05' AS DATE), TRY_CAST('2024 01 05' AS DATE), TRY_CAST('2023-02-29' AS DATE), TRY_CAST('20240105' AS DATE), TRY_CAST('2024-01-05 10:00' AS DATE), TRY_CAST('epoch' AS DATE)` gives `2024-01-05, 2024-01-05, 2024-01-05, NULL, NULL, 2024-01-05, 1970-01-01`
  - `SELECT TRY_CAST('2024-01-05 24:00:00' AS TIMESTAMP), TRY_CAST('2024-01-05 25:00' AS TIMESTAMP), TRY_CAST('2024-01-05 10:00:00.9999995' AS TIMESTAMP), TRY_CAST('2024-01-05 10:00+01' AS TIMESTAMP)` gives `2024-01-06 00:00:00, NULL, 2024-01-05 10:00:00.999999, 2024-01-05 10:00:00`
- 2026-11-05, fuzz, by session coverage \#806: tests/test_sql_lift_casts.py::test_casts_from_varchar_on_random_strings, 12 seeds of 40 lists of strings
  - test `python/tests/test_sql_lift_casts.py::test_casts_from_varchar_on_random_strings`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 6 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-cast-varchar


## duckdb-coerce-real: A REAL next to an integer or a decimal is compared and computed as a REAL; next to a DOUBLE as a DOUBLE; a DECIMAL casts to REAL correctly rounded


Engine: duckdb 2.0.0; area: casts; status: decided; evidence: probe.


Verdict: `real_col = 0.3` casts the constant to REAL (true for 0.3f); `real_col = 0.3::DOUBLE` widens the column (false); DECIMAL to REAL is the single nearest the exact decimal, halves to even

DuckDB brings a REAL (FLOAT) and an integer (any width) or a DECIMAL to a REAL, and a REAL and a DOUBLE to a DOUBLE: `typeof(0.3::REAL + 0.3)`, `typeof(0.3::REAL + 1)` and `typeof(0.3::REAL + 1::BIGINT)` are FLOAT; `typeof(0.3::REAL + 0.3::DOUBLE)` and `typeof(0.3::REAL + 1e0)` are DOUBLE. A comparison follows the same rule: `0.3::REAL = 0.3` is true (the decimal 0.3 is cast to the REAL 0.3f), `0.3::REAL = 0.3::DOUBLE` is false, `16777216::REAL = 16777217` and `16777216::REAL = 16777217::BIGINT` are true (the integer rounds to the REAL 16777216). A plain decimal literal is a DECIMAL (`typeof(0.3)` is DECIMAL(2,1), `typeof(1.0000000000000000000001)` DECIMAL(23,22)); a literal with an exponent (`1e0`) or past 38 digits is a DOUBLE.

The cast of a DECIMAL to REAL gives the single nearest the exact decimal, halves to even, in every probed case: 59,100 decimals of precision 7 to 38 and scale 0 to 38, among them 33,000 within one unit of the last place of a midpoint between two adjacent singles at scales 10, 12, 15, 20, 31, 35 and 38. Going through a double first (decimal to double to single) would round twice; DuckDB does not.

An integer casts to REAL with one rounding: `CAST(16777217::INTEGER AS REAL)` is 16777216, `CAST(9007199254740993::BIGINT AS REAL)` is 9007199254740992.

The reference: The SQL lift brings a REAL and an integer or decimal to REAL and a REAL and a DOUBLE to DOUBLE (`_Lift.common`, \#1908, ruling 186 P1). Only a constant is brought to REAL: the frontend folds it to an `fp32` literal (`castConst`) and refuses a cast of a column to REAL (P2). The fold rounds once, as DuckDB: an integer only within 2^53 (exactly a double), a decimal or string only where its nearest double is not a midpoint between two singles, so that the double's rounding to a single is the decimal's (P3); outside those it refuses.

Options: `implicit_casts`.

Constructs: `=`, `<`, `+`, `CAST`.

See: issues [\#1908](https://github.com/AlexanderNenninger/substrait-lean/issues/1908).

Provenance:

- 2026-11-20, probe, by types-casts session (duckdb 2.0.0, Python 3.12, macOS arm64), for \#1908 / ruling 186: The decimal probe draws 300 random unscaled values for each (precision, scale) in {7, 9, 12, 15, 18, 20, 25, 30, 38} x {0, 1, 3, 6, 10, 11, 15, 20, 30} with scale \<= precision (seed 1), and for 2,000 random adjacent singles below 1e6 in magnitude the decimals floor(mid \* 10^s) + {-1, 0, 1} at s in {10, 12, 15, 20}.
  - `SELECT typeof(0.3::REAL + 0.3), typeof(0.3::REAL + 1), typeof(0.3::REAL + 1::BIGINT), typeof(0.3::REAL + 0.3::DOUBLE), typeof(0.3::REAL + 1e0)` gives `FLOAT, FLOAT, FLOAT, DOUBLE, DOUBLE`
  - `SELECT 0.3::REAL = 0.3, 0.3::REAL = 0.3::DOUBLE, 16777216::REAL = 16777217, 16777216::REAL = 16777217::BIGINT` gives `true, false, true, true`
  - `SELECT typeof(1e0), typeof(0.3), typeof(1.0000000000000000000001), typeof(123456789012345678901234567890123456789.0)` gives `DOUBLE, DECIMAL(2,1), DECIMAL(23,22), DOUBLE`
  - `SELECT CAST(16777217::INTEGER AS REAL), CAST(9007199254740993::BIGINT AS REAL)` gives `16777216.0, 9007199254740992.0`
  - `SELECT CAST(CAST('<m / 10^s>' AS DECIMAL(p, s)) AS REAL) for 42,600 decimals, compared bit for bit with the single nearest m / 10^s computed exactly (Python Fraction, halves to even)` gives `0 mismatches; precision 7 to 38, scale 0 to 30, 24,000 of them within one unit of a midpoint between adjacent singles`
- 2026-11-20, probe, by types-casts session (duckdb 2.0.0, Python 3.12, macOS arm64), review of \#1977: 500 random unscaled values for each (precision, scale) with s in 31..38 and p in {s, 38} (seed 2), and the decimals within one unit of the last place of a midpoint between adjacent singles at s in {31, 35, 38}.
  - `SELECT CAST(CAST('<m / 10^s>' AS DECIMAL(p, s)) AS REAL) for 16,500 decimals at scale 31 to 38, compared bit for bit with the single nearest m / 10^s computed exactly (Python Fraction, halves to even)` gives `0 mismatches; 9,000 of them within one unit of a midpoint between adjacent singles`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 4 recorded queries (a multi-statement entry checked statement by statement). The two sweeps the fact describes in prose (42,600 and 16,500 decimals to REAL) were not run again.
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-coerce-real


## duckdb-decimal-to-double: A decimal's own `CAST` to a double rounds twice at 2.0.0; through its text it does not


Engine: duckdb 2.0.0; area: casts; status: open; evidence: probe.


Verdict: at 2.0.0 CAST(dec AS DOUBLE) is not always the nearest double; at 2.0.1 it is; CAST through VARCHAR is at both

At 2.0.0, `CAST(x AS DOUBLE)` of a `DECIMAL` of 19 digits or more can differ from the nearest double: `-9827240912520305664` as `DECIMAL(19, 0)` gives -9.827240912520305e18, where the nearest double is -9.827240912520307e18. At 2.0.1 it gave the nearest double in every probed case.

The writer's rendering ([Dialect.decimal_to_float](../reference/sql.Dialect.md#sverify.sql.Dialect.decimal_to_float)) is `CAST(CAST(x AS VARCHAR) AS DOUBLE)`, which gives the nearest double at both versions.

The reference: `UnFn.dtof`: `FloatCode.ofDecimal`, correctly rounded; one zero.

Constructs: `CAST(dec AS DOUBLE)`, `CAST(CAST(dec AS VARCHAR) AS DOUBLE)`.

See: issues [\#2824](https://github.com/AlexanderNenninger/substrait-lean/issues/2824).

Provenance:

- 2026-12-05, probe, by session quantile-2983 (#2824, ruling 314), duckdb 2.0.0 and 2.0.1 Python packages: Every type DECIMAL(p, s), 143,550 values (ends, random ones and values beside midpoints between doubles), macOS arm64. CAST(x AS DOUBLE): 583 differences at 2.0.0, none at 2.0.1. Through VARCHAR at 2.0.0: none.
  - in [`engines/duckdb/tests/test_duckdb_renderings.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/tests/test_duckdb_renderings.py) test_a_decimal_casts_to_the_nearest_double: every precision 1 to 38 at up to five scales, their ends and values beside midpoints, give float's value of the exact decimal.


## duckdb-struct-cast-by-name: A cast between struct types pairs the fields by name; 2.0.0 reported a failing one as an INTERNAL Error


Engine: duckdb 2.0.1; area: casts; status: deviation; evidence: probe.


Verdict: DuckDB casts `STRUCT(a, b)` to a struct of other field order by field name, at 2.0.0 and 2.0.1; a field that does not fit raises `Conversion Error ... out of range` at 2.0.1 and an `INTERNAL Error` (which invalidates the database) at 2.0.0

The values are the same at both versions: `CAST(s AS STRUCT(b SMALLINT, a BIGINT))` of `{'a': 100000, 'b': 1}` is `{'b': 1, 'a': 100000}`, a target field the source lacks is NULL, a source field the target lacks is dropped, and `TRY_CAST` turns a field that does not fit into NULL. What moved is the error side (D70): `CAST(s AS STRUCT(b BIGINT, a SMALLINT))` raises `Conversion Error: Type INT32 with value 100000 can't be cast because the value is out of range for the target type INT16` at 2.0.1, and at 2.0.0 `INTERNAL Error: Scalar function "__cast" threw an execution error, but the function is not marked as can-throw`, after which the connection is invalidated (DD-17). The 2.0.1 test `cast/struct_cast_can_throw.test` names the cause: the cast fallibility analysis paired the fields by position, where execution pairs them by name. The same holds for a struct inside a LIST or a MAP.

The core's struct kind carries field kinds without names, so a cast of a list of structs to a target of the same field kinds (`STRUCT(b SMALLINT, a INTEGER)[]` of `STRUCT(a INTEGER, b SMALLINT)[]`) is read as the identity: the Lean evaluator keeps the source values. A direct struct cast is refused by design (ruling 186, `Parse.lean`). The replay of `cast/struct_cast_can_throw.test` (`engines/duckdb/replay/cast.json`, ledger lines 901 and 902; test lines 79 and 84) gives `[{'b': 100000, 'a': 1}]` from the Lean evaluator, `[{'a': 100000, 'b': 1}]` from the engine run of the written plan, and DuckDB's `[{'b': 1, 'a': 100000}]` (or the conversion error). All three differ, and DuckDB's values are the same at both versions, so this is a gap of the lift and the model, not a 2.0.1 change (#2376); it is recorded here because the replay at 2.0.1 is where it shows.

The reference: A cast of a list of structs between targets of the same field kinds is the identity (the field names are not modelled), where DuckDB pairs the fields by name.

Constructs: `CAST`, `TRY_CAST`.

See: upstream ledger [DD-17](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/upstream-bugs.md#DD-17); issues [\#2045](https://github.com/AlexanderNenninger/substrait-lean/issues/2045), [\#2376](https://github.com/AlexanderNenninger/substrait-lean/issues/2376).

Provenance:

- 2026-11-22, probe, by session for \#2045, duckdb 2.0.0 and 2.0.1 in Python, one connection per statement
  - `CREATE TABLE structs(s STRUCT(a INTEGER, b TINYINT)); INSERT INTO structs VALUES ({'a': 100000, 'b': 1}); SELECT CAST(s AS STRUCT(b BIGINT, a SMALLINT)) FROM structs` gives `2.0.0: INTERNAL Error: Scalar function "__cast" threw an execution error, but the function is not marked as can-throw; 2.0.1: Conversion Error: Type INT32 with value 100000 can't be cast because the value is out of range for the target type INT16`
  - `SELECT CAST(s AS STRUCT(b SMALLINT, a BIGINT)) FROM structs` gives `{'b': 1, 'a': 100000} at 2.0.0 and 2.0.1`
  - `SELECT TRY_CAST(s AS STRUCT(b BIGINT, a SMALLINT)) FROM structs` gives `{'b': 1, 'a': NULL} at 2.0.0 and 2.0.1`
  - `SELECT CAST(l AS STRUCT(b SMALLINT, a BIGINT)[]) FROM struct_lists -- l STRUCT(a INTEGER, b TINYINT)[] holding [{'a': 100000, 'b': 1}]` gives `[{'b': 1, 'a': 100000}] at 2.0.0 and 2.0.1`
- 2026-11-22, replay, by session for \#2045, `sverify_dev.slt --files` at duckdb 2.0.1
  - in [`engines/duckdb/replay/cast.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/cast.json)


## duckdb-to-timestamp-double: `to_timestamp(double)`: the double's microseconds, rounded half to even


Engine: duckdb 2.0.1; area: casts; status: no-finding; evidence: probe.


Verdict: epoch_us(to_timestamp(d)) = CAST(d \* 1e6 AS BIGINT) on every probed double; both raise together

`to_timestamp(d)` reads a double `d` as seconds since 1970-01-01 UTC. Its microseconds are `d * 1e6` computed as a double and rounded half to even, the same as `CAST(d * 1e6 AS BIGINT)`: so a fractional microsecond rounds on the double product, which is a tie (e.g. 2.5e-6 \* 1e6 = 2.5 exactly) where the exact `d * 10^6` is not.

Where the product is not finite (NaN, ±inf, 1e300) or leaves 64 bits, both raise a Conversion Error (`to_timestamp`: "Epoch seconds out of range"). No probed input gave DuckDB's `infinity` timestamp (INT64_MAX µs): the doubles near ±2^63 µs are coarser than a microsecond and either fit or raise.

Ibis 12 writes `x.cast(float64).cast(timestamp)` on DuckDB as `TO_TIMESTAMP(x)`.

The reference: Ruling 266 (F266, \#1922): sverify reads Ibis's cast of a double to a timestamp as `cast(cast(round(multiply(x, 1e6), TIE_TO_EVEN) AS i64) AS timestamp)`, the reference's double multiply, D55's round half to even and i64 cast (ruling 239), and \#1974's reading of an integer cast as seconds. The reading raises where DuckDB raises.

Constructs: `to_timestamp(DOUBLE)`, `CAST(DOUBLE AS BIGINT)`.

Settings: `{"platform": "macOS arm64", "timezone": "UTC"}`.

See: issues [\#1922](https://github.com/AlexanderNenninger/substrait-lean/issues/1922).

Provenance:

- 2026-11-22, probe, by session types-casts (#1922), engines/duckdb/probes/to_timestamp_double.py: DuckDB 2.0.1 Python wheel, macOS arm64, Python 3.12, seed 1922.
  - `SELECT epoch_us(to_timestamp($1::DOUBLE)); SELECT CAST($1::DOUBLE * 1e6 AS BIGINT) -- per double, against Python's round(d * 1e6) raising outside 64 bits` gives `29 286 inputs, 0 differences: 19 245 exact ties of the double product (±0.5 … ±3.5 µs, halves between 2^51 and 2^53 µs, random n + 0.5), 8 of -0.0, 0.0, subnormals and 2^-1022, 10 000 random doubles uniform in exponent 2^-30 … 2^44 s (125 raise), 33 edges near ±2^63 µs, INT64_MAX µs, ±inf, NaN and ±1e300 (19 raise)` in [`engines/duckdb/probes/to_timestamp_double.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/to_timestamp_double.py)


## duckdb-typeof-names: typeof: DuckDB's names of the types


Engine: duckdb 2.0.0; area: casts; status: decided; evidence: probe.


Verdict: decided: fold typeof of a column to DuckDB's name

DuckDB's `typeof` gives the type's SQL name in upper case: TINYINT, SMALLINT, INTEGER, BIGINT, HUGEINT, UTINYINT, USMALLINT, UINTEGER, UBIGINT, FLOAT, DOUBLE, DECIMAL(p,s), VARCHAR, BOOLEAN, DATE, TIME, TIMESTAMP, TIMESTAMP_S, TIMESTAMP_MS, TIMESTAMP_NS, TIMESTAMP WITH TIME ZONE, INTERVAL, BLOB, UUID; a list is its element's name and `[]` (`BIGINT[]`, `VARCHAR[][]`), a struct `STRUCT(a BIGINT, b VARCHAR)` with its field names quoted where they need it (`STRUCT("x y" INTEGER)`), a map `MAP(VARCHAR, BIGINT)`. A DECIMAL without precision is DECIMAL(18,3).

An expression's type is DuckDB's own inference: `typeof(1)` is INTEGER, `typeof(1.5)` is DECIMAL(2,1), and an INTEGER plus an INTEGER is an INTEGER. `typeof(NULL)` is `"NULL"`, quotes included.

The docs are silent on the spelling of nested types and of `"NULL"`: a docs gap.

The reference: The type of a column is fixed when the plan is checked, so the Ibis producer folds `typeof(column)` to DuckDB's name as a string constant (`duckdb_type_name`, `ibis_substrait/casts.py`). Lists of these types are folded; structs and maps are refused, and so is `typeof` of an expression, whose type is the engine's inference. The plan holds DuckDB's name whichever engine runs it, so every engine gives the same string (decided by the coordinating session for \#508).

Options: `type_names`.

Constructs: `typeof`.

See: issues [\#508](https://github.com/AlexanderNenninger/substrait-lean/issues/508).

Provenance:

- 2026-11-04, probe, by Claude session for \#508 (duckdb 2.0.0, Python)
  - `SELECT typeof(NULL::BIGINT), typeof(NULL::DECIMAL(18,3)), typeof(NULL::TIMESTAMPTZ)` gives `BIGINT, DECIMAL(18,3), TIMESTAMP WITH TIME ZONE`
  - `SELECT typeof(NULL::TIMESTAMP_MS), typeof(NULL::BIGINT[]), typeof(NULL::STRUCT("x y" INTEGER))` gives `TIMESTAMP_MS, BIGINT[], STRUCT("x y" INTEGER)`
  - `SELECT typeof(NULL::DECIMAL)` gives `DECIMAL(18,3)`
  - `SELECT typeof(1), typeof(1.5), typeof('a'), typeof(NULL), typeof(1::INTEGER + 1::INTEGER)` gives `INTEGER, DECIMAL(2,1), VARCHAR, "NULL", INTEGER`
  - test `python/tests/test_ibis_semantics.py::test_typeof_names_are_duckdbs`
- 2026-11-04, source-reading, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/generic/type_functions.cpp#L15-L35> typeof: the argument type's ToString(), folded at bind time
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/common/types.cpp#L532-L615> LogicalType::ToString: STRUCT(…), child + '\[\]' for LIST, MAP(k, v)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/catalog/default/default_types.cpp#L47> a bare DECIMAL is DECIMAL(18, 3)
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/types/test_typeof.test#L4-L7> typeof(1) → INTEGER
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/sql_export/constant_values.test#L5-L49> typeof(NULL) → "NULL"; integer, float, DECIMAL(9,3), SMALLINT\[\], STRUCT(n INTEGER, items VARCHAR\[\]) names
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/functions/utility#typeofexpression> only typeof('abc') → VARCHAR; nested and NULL names not stated (docs gap)


## duckdb-ulp-casts: Integer and decimal to DOUBLE and FLOAT: correctly rounded (from HUGEINT too at 2.0.1)


Engine: duckdb 2.0.0; area: casts; status: open; evidence: probe.


Verdict: BIGINT and DECIMAL ≤ 0.5 ulp; HUGEINT and DECIMAL(38, 0) \< 1 ulp (0.625 seen) at 2.0.0, ≤ 0.5 ulp at 2.0.1

Integers up to 64 bits convert with `static_cast<double>` or `<float>`, one hardware rounding to nearest even: ≤ 0.5 ulp, also above 2^53 (observed 0 of 3 000 off, BIGINT to DOUBLE and to FLOAT).

A DECIMAL with a nonzero scale converts with one division when the unscaled value is below 2^53 and 10^scale is exact, otherwise through fast_float's decimal algorithm: correctly rounded, ≤ 0.5 ulp, to DOUBLE and to FLOAT (observed 0 off for DECIMAL(18, 6), (18, 17), (38, 10), (38, 30), (38, 2)).

HUGEINT, and a DECIMAL(38, 0) whose scale 0 takes the integer path, convert as `double(lower) + double(upper) · 2^64`, and for `upper = -1` as `-double(2^64 - 1 - lower) - 1`: two roundings, so not always the nearest double. Bound by the formula: \< 1 ulp; observed max 0.625 ulp, 5 of 3 000 HUGEINT and 4 of 1 687 DECIMAL(38, 0) values off, e.g. CAST(-55927220547740261 AS DOUBLE) is -55927220547740256 where the nearest double is -55927220547740264, and -9223372036854776833 gives -2^63 where the nearest is -2^63 - 2048. HUGEINT to FLOAT goes through that double, a third rounding (0 off in the probe).

All of these are integer and hardware operations: platform-independent.

The docs are silent on how integer and DECIMAL casts to floating point round: a docs gap. No upstream test pins the HUGEINT double rounding; it may change between versions.

The reference: Casts of integers and decimals to doubles round once to nearest, ties to even (Lean's `Float.ofInt`, `Float.ofScientific`). A HUGEINT reaches a plan only from a sum or an explicit cast; sverify's ε for that cast would be 1 ulp.

Options: `fp32`.

Constructs: `CAST(BIGINT AS DOUBLE)`, `CAST(BIGINT AS FLOAT)`, `CAST(HUGEINT AS DOUBLE)`, `CAST(HUGEINT AS FLOAT)`, `CAST(DECIMAL AS DOUBLE)`, `CAST(DECIMAL AS FLOAT)`.

Settings: `{"platform": "macOS arm64"}`.

Provenance:

- 2026-11-04, source-reading, by characterization pipeline round 5 (ulp bounds)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/include/duckdb/common/operator/numeric_cast.hpp#L26-L71> TryCastWithOverflowCheck: static_cast(value)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/common/operator/cast_operators.cpp#L3293-L3298> CanUseDecimalFloatingPointFastPath: \|unscaled\| ≤ 2^53 and 10^scale exact
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/common/operator/cast_operators.cpp#L3347-L3369> TryCastDecimalToFloatingPoint: scale 0 or the fast path divide once; otherwise duckdb_fast_float::compute_float
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/common/types/hugeint.cpp#L449-L475> Hugeint::TryCast to float via double; CastBigintToFloating: two roundings
- 2026-11-04, probe, by characterization pipeline round 5 (ulp bounds): Probe script ulp_probe.py (session scratchpad, not in the repository), run from python/ as `uv run --with mpmath python ulp_probe.py --n 3000 --seed 1 --out ulp.json`: about 3 000 inputs per operation and type, random and hard cases, against mpmath at 256 bits. 'bad' counts results that differ from the correctly rounded value; the max is in ulps of the result type at the exact value's binade. DuckDB runs on a table loaded from Parquet, Polars on a LazyFrame with collect(engine='streaming'), so the column kernels run. DuckDB 2.0.0 and Polars 2.1.0 (Python wheels), macOS 26.6 arm64, Python 3.12.11, mpmath 1.3.0.

DuckDB's casts run on a table materialised first: a CAST right on read_csv is pushed into the scan and parses the text, which an earlier run measured by mistake. - `CREATE TABLE h AS SELECT row_number() OVER () AS i, x FROM read_csv('big.csv', columns={'x': 'HUGEINT'}); SELECT CAST(x AS DOUBLE) FROM h ORDER BY i -- 1 500 values in ±2^126, 750 in ±2^64, 750 in [-2^64, -1]` gives `max 0.625 ulp, 5 of 3 000 off the nearest double; CAST(x AS FLOAT) 0 off` - `SELECT CAST(-55927220547740261::HUGEINT AS DOUBLE), CAST(-9223372036854776833::HUGEINT AS DOUBLE), CAST(-55927220547740261::DECIMAL(38,0) AS DOUBLE)` gives `-5.592722054774026e+16, -9.223372036854776e+18, -5.592722054774026e+16 (Python's float() gives -5.5927220547740264e+16 and -9.223372036854778e+18)` - `SELECT CAST(x AS DOUBLE), CAST(x AS FLOAT) FROM t -- t(x BIGINT): 1 500 random int64, 750 above 2^53, 750 near ties` gives `max 0.5000 / 0.49999 ulp; 0 of 3 000 off` - `SELECT CAST(x AS DOUBLE), CAST(x AS FLOAT) FROM d -- DECIMAL(18,6), (18,17), (38,10), (38,30), (38,2): 1 500 full-width values and 1 500 up to 10^10 unscaled` gives `max ≤ 0.49997 (fp64), ≤ 0.5000 (fp32) ulp; 0 off for each` - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/cast/decimal_float_cast.test#L21-L40> DECIMAL to DOUBLE and FLOAT agree with the correctly rounded string casts (issue \#22837) - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/optimizer/expression/test_float_identity.test#L110-L125> BIGINT 2^53+1 converts to 2^53 (DOUBLE); INTEGER 2^24+1 to 2^24 (FLOAT): ties to even - 2026-11-04, docs, by characterization pipeline reverse pass - <https://duckdb.org/docs/2.0/sql/data_types/typecasting.html> silent on how integer and DECIMAL casts to floating point round - 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): At 2.0.1 HUGEINT and DECIMAL(38, 0) to DOUBLE are correctly rounded: 0 of 4,002 values off, where 2.0.0 missed by up to 0.625 ulp; BIGINT and narrower decimals were already correctly rounded (#2827). - `SELECT s, CAST(x AS DOUBLE), CAST(CAST(x AS DECIMAL(38, 0)) AS DOUBLE) FROM h` gives `4002 values, 0 off the correctly rounded double` in [`engines/duckdb/probes/facts_2_0_1.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_2_0_1.py)


## duckdb-uuid-string-cast: A string compared with a UUID is cast to UUID


Engine: duckdb 2.0.0; area: casts; status: decided; evidence: probe.


Verdict: `uuid = 'text'` casts the text to `UUID`; a malformed text raises

Comparing a `UUID` with a string casts the string to `UUID`, so any spelling `CAST(s AS UUID)` accepts is equal to the same value: upper case, no hyphens, in braces. A text that is no UUID raises a ConversionException. Read as text, `id = upper(id::VARCHAR)` matches every row in DuckDB and none in a text model.

The reference: sverify refuses the column by its declared type (`sverify_duckdb.declared`, \#1253): Arrow exports it as another kind, and the lift would compare it as that kind. The exit is a cast to text in the source query.

See: issues [\#1253](https://github.com/AlexanderNenninger/substrait-lean/issues/1253).

Provenance:

- 2026-11-15, probe, by session \#1253, duckdb 2.0.0 Python package
  - `SELECT '550e8400-e29b-41d4-a716-446655440000'::UUID = '550E8400-E29B-41D4-A716-446655440000', '550e8400e29b41d4a716446655440000'::UUID = '550e8400-e29b-41d4-a716-446655440000'` gives `true, true`
  - `SELECT '550e8400-e29b-41d4-a716-446655440000'::UUID = '{550e8400-e29b-41d4-a716-446655440000}'` gives `true`
  - `SELECT '550e8400-e29b-41d4-a716-446655440000'::UUID = 'nope'` gives `ConversionException: Could not convert string 'nope' to UUID`
  - `SELECT count(*) FROM u WHERE id = upper(id::VARCHAR)` gives `5 (of 5 rows)`


# nulls


## duckdb-kleene: Three-valued `AND`, `OR`, `NOT`, `IN`; `bool_and`, `bool_or` skip NULLs


Engine: duckdb 2.0.0; area: nulls; status: no-finding; evidence: probe.


Verdict: Kleene logic natively

`NULL AND FALSE` is false, `NULL OR TRUE` true, `NULL AND TRUE`, `NULL OR FALSE`, `NOT NULL` and `NULL = NULL` NULL. `1 IN (1, NULL)` is true, `NULL IN (1, NULL)` and `2 NOT IN (1, NULL)` NULL.

`bool_and` and `bool_or` skip NULLs: over (TRUE, NULL) both are true, over (FALSE, NULL) both false; over NULLs only or no rows both are NULL.

The reference: `and`, `or`, `not` and comparisons are Kleene's; aggregates skip NULLs and are NULL over no values (reference-semantics.md, NULL and Aggregates).

Options: `three_valued_logic`.

Constructs: `AND`, `OR`, `NOT`, `IN`, `NOT IN`, `bool_and`, `bool_or`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe observations (duckdb 2.0.0, Python, macOS arm64; session duckdb-characterization-gaps): `python -m sverify_dev.probe --observations` runs each query on a fresh connection under `TimeZone = 'UTC'` (or its own setup) and records the rows as they come; `tests/test_probe.py::test_observations_are_current` checks they are current.
  - probe `null-logic` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `null-bool-agg` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `null-in-subquery` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/types/null/test_boolean_null.test>


## duckdb-nan-is-null: `IS NULL`, `NOT`, `AND` and `OR` of a NaN: value-blind


Engine: duckdb 2.0.1; area: nulls; status: no-finding; evidence: probe.


Verdict: `NaN IS NULL` is false; `NOT`, `AND` and `OR` over it give the reference's booleans

`x IS NULL` of a NaN is false, as of every other double, and `NOT`, `AND` and `OR` over it read only that boolean: none of them compares, orders or shows the NaN (ruling 331, as ruling 305 for the zero's sign). So the scopes of `nan_equality`, `nan_order` and `nan_kind` leave out these value-blind functions (`Ctor.valueBlind`).

The reference: `UnFn.isNull`: true only of NULL; `not`, `and3`, `or3` on booleans (`core/Sverify/Core/Expr.lean`).

Options: `nan_equality`, `nan_order`, `nan_kind`.

Rows of the choice tables: `cmp` `nan_equality` (fp64); `cmp` `nan_order` (fp64).

See: issues [\#2824](https://github.com/AlexanderNenninger/substrait-lean/issues/2824).

Provenance:

- 2026-11-30, probe, by session parity-2539 (ruling 331, V2): DuckDB 2.0.1 (Python), macOS arm64.
  - `SELECT x, x IS NULL, NOT (x IS NULL), (x IS NULL) AND true, (x IS NULL) OR false FROM (VALUES ('NaN'::DOUBLE), ('-NaN'::DOUBLE), (NULL::DOUBLE), (1.0::DOUBLE)) t(x)` gives `[[NaN, false, true, false, false], [NaN, false, true, false, false], [NULL, true, false, true, true], [1.0, false, true, false, false]]`


## duckdb-null-concat: `||` propagates NULL; `concat` and `concat_ws` skip it; [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest), [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least) skip it


Engine: duckdb 2.0.0; area: nulls; status: no-finding; evidence: probe.


Verdict: `null_handling: ACCEPT_NULLS` for `||`; `concat` is `IGNORE_NULLS`

`'a' || NULL` is NULL, and so is `[1] || NULL`. `concat('a', NULL, 'b')` is `'ab'` and `concat(NULL, NULL)` is `''`; `concat_ws(',', 'a', NULL, 'b')` is `'a,b'`, and NULL with a NULL separator; `list_concat([1], NULL)` is `[1]`.

Other scalar functions give NULL for a NULL argument ([upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper), `length`, [substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring), [replace](../reference/sql.Dialect.md#sverify.sql.Dialect.replace)), but `greatest(1, NULL, 3)` is 3 and `least(NULL, 2)` is 2: they leave NULLs out and are NULL only when every argument is.

The reference: `str_concat` with `null_handling: ACCEPT_NULLS`, NULL in, NULL out; `IGNORE_NULLS` refused. sverify writes `str_concat` as DuckDB's `||`, natively.

The SQL lift reads DuckDB's `concat(…)` as `str_concat` of `coalesce(a, '')` for each argument, and [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest), [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least) with their NULLs left out (`sql_lift/strings.py`, `sql_lift/core.py`).

Options: `null_handling`.

Rows of the choice tables: `str.concat` `null_handling` (string).

Constructs: `||`, `concat`, `concat_ws`, `list_concat`, [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest), [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least).

See: upstream ledger [DD-2](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/upstream-bugs.md#DD-2).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe observations (duckdb 2.0.0, Python, macOS arm64; session duckdb-characterization-gaps): `python -m sverify_dev.probe --observations` runs each query on a fresh connection under `TimeZone = 'UTC'` (or its own setup) and records the rows as they come; `tests/test_probe.py::test_observations_are_current` checks they are current.
  - probe `null-concat` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `null-functions` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/src/function/scalar/string/concat.cpp>
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/src/function/scalar/string/concat_ws.cpp>


## duckdb-null-keys: NULL keys group together and do not match in `=` joins; `IS NOT DISTINCT FROM` matches them


Engine: duckdb 2.0.0; area: nulls; status: no-finding; evidence: probe.


Verdict: NULLs group together; `IS NOT DISTINCT FROM` joins them; no `<=>`

An equi-join on `=` does not match NULL keys; one on `IS NOT DISTINCT FROM` does. A full join keeps each NULL row unmatched. `x IN (SELECT NULL)` and `x NOT IN (2, NULL)` are NULL. `GROUP BY` puts the NULLs in one group.

The spelling is `IS NOT DISTINCT FROM`; MySQL's `<=>` is not a DuckDB operator (Binder Error).

The reference: Grouping and `DISTINCT` put NULLs together; an equi-join's `=` does not match NULL, and keys compared with `IS NOT DISTINCT FROM` do (reference-semantics.md, NULL).

Options: `null_join_keys`.

Rows of the choice tables: `null_join_keys` (any).

Constructs: `JOIN`, `FULL JOIN`, `IS NOT DISTINCT FROM`, `IN (subquery)`, `GROUP BY`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe observations (duckdb 2.0.0, Python, macOS arm64; session duckdb-characterization-gaps): `python -m sverify_dev.probe --observations` runs each query on a fresh connection under `TimeZone = 'UTC'` (or its own setup) and records the rows as they come; `tests/test_probe.py::test_observations_are_current` checks they are current.
  - probe `null-join` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `null-full-join` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `null-in-subquery` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `null-group` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `null-spaceship` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/join/inner/test_join_is_distinct.test>


## duckdb-nullif-type: NULLIF has the type of its first argument, whichever common type it compares in


Engine: duckdb 2.0.0; area: nulls; status: open; evidence: probe.


Verdict: `NULLIF(a, b)` is typed as `a`, though it compares in the common type; the lift types it as the common type

`NULLIF(1::INTEGER, 1.5::DOUBLE)` is an INTEGER, `NULLIF(1::BIGINT, 1::INTEGER)` a BIGINT and `NULLIF(1::INTEGER, 1::BIGINT)` an INTEGER. The comparison runs in the common type; the result keeps the first argument's, so `NULLIF(1::INTEGER, 1.5::DOUBLE) + 9223372036854775807::BIGINT` raises `Overflow in addition of INT64`.

The reference: The lift's `_nullif` (`sql_lift/core.py`) casts both arguments to `common` and types the result with it: `NULLIF(i32, f64)` is a float64 in the plan, `NULLIF(i32, i64)` an int64. The value is the same; the type is not, so arithmetic on the result differs (a double sum where DuckDB raises an integer overflow, a 64-bit sum where DuckDB's is 32-bit). The plan should compare in the common type and cast the result back to the first argument's type.

Options: `implicit_casts`.

Constructs: `NULLIF`.

See: issues [\#1484](https://github.com/AlexanderNenninger/substrait-lean/issues/1484).

Provenance:

- 2026-11-19, probe, by sverify_dev.probe observations (duckdb 2.0.0, Python, macOS arm64; session claude/duckdb-coercions, \#1484 census): `python -m sverify_dev.probe --observations` records each query as it comes.
  - probe `coerce-nullif-type` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `coerce-nullif-int-overflow` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `coerce-literal-contexts` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
- 2026-11-19, manual-repro, by session claude/duckdb-coercions (sverify.sql_lift.lift, semantics="duckdb", on origin/main b28e14ff): `lift("SELECT NULLIF(i32, f64) AS x FROM t", semantics="duckdb")`: output float64, one cast to fp64, DuckDB's `typeof` is INTEGER.
- 2026-11-19, source-reading, by session claude/duckdb-coercions (DuckDB v2.0.0 source)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/catalog/default/default_functions.cpp#L127> `nullif` is the macro `CASE WHEN a=b THEN NULL ELSE a END`: the comparison binds in the common type, the result is `a`


# nested


## duckdb-R11: Ordering comparisons of lists


Engine: duckdb 2.0.0; area: nested; status: shimmed; evidence: probe.


Verdict: fixed (#207): lexicographic; DuckDB shim

DuckDB orders lists lexicographically natively, but a NULL element sorts above every value, so `[1, NULL] < [1, 3]` is FALSE.

Shim: it finds the first position whose elements are distinct (`list_position` over `IS DISTINCT FROM`) and gives NULL when one of them is NULL. DataFusion sorts NULL first and Polars has no list order: both refuse.

The reference: Substrait: `lt(x, y)` (and `gt`, `lte`, `gte`) takes `any1`, and "if either/both of `x` and `y` are `null`, `null` is returned"; it does not define an order on lists.

Lean: `[1, 2] < [1, 3]` was NULL on every row, a deviation. Fixed (#207), with the order decided on \#209: lexicographic, element by element (`Value.listLt3`). A proper prefix sorts first, two NULL elements at a position are equal (as in list equality), and a NULL element against a value makes the result NULL: `[1, NULL] < [2]` is TRUE, `[1, NULL] < [1, 3]` is NULL, `[NULL, 1] < [NULL, 2]` is TRUE. Lists of lists are refused. The written plan spells the comparison [list_lt](../reference/sql.Dialect.md#sverify.sql.Dialect.list_lt), so every engine knows it compares lists.

Options: `list_null_order`.

Rows of the choice tables: `list.order` `list_null_order` (list); `agg.order` `list_null_order` (list).

Constructs: `<`, `>`, `<=`, `>=`, `lt`, `gt`, `lte`, `gte`, [list_lt](../reference/sql.Dialect.md#sverify.sql.Dialect.list_lt).

See: about 22 entries of the replay ledger; issues [\#207](https://github.com/AlexanderNenninger/substrait-lean/issues/207), [\#209](https://github.com/AlexanderNenninger/substrait-lean/issues/209).

Provenance:

- 2026-11-01, replay, by sverify_dev.slt on DataFusion 51's plans (commit 7dbf2f7)
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/types/list/list_comparison.test> lines 136-186
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/types/list/list_null_members.test>
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/join/test_nested_inequality.test> lines 57,94
  - in [`engines/duckdb/replay/types__list.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/types__list.json)
- 2026-11-01, source-reading, by commit 691a5c4 (#207): Lists are ordered lexicographically.
- 2026-11-04, docs, by characterization pipeline round 1 (docs; aggregates, windows, relations, temporal, nested, strings): Docs for DuckDB 2.0 confirm GREATEST for a NULL element. They define one LIST ordering for the comparison operators; that `min` and `max` of lists use it is read from that, not stated (agg.order row).
  - <https://duckdb.org/docs/2.0/sql/data_types/list> Comparison and Ordering: lexicographic; at lower nesting levels NULLs are greater than other values; \[1, 2\] \< \[1, NULL, 4\] is true
  - <https://duckdb.org/docs/2.0/sql/functions/aggregates> min, max: the minimum and maximum value
- 2026-11-04, source-reading, by characterization pipeline round 2 (source; aggregates, windows, relations, temporal, nested, strings): Read at tag v2.0.0 (commit d54cbbe3). `min` and `max` of a list compare sort keys: ascending with child NULLs last for `min`, descending with child NULLs first for `max`, so a NULL element is greater than every value in both, and a proper prefix sorts first. This is the list order of the comparison operators, `GREATEST`.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/aggregate/distributive/minmax.cpp#L322-L334> GetMinMaxOperator: LIST, STRUCT, ARRAY take the sort-key path
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/aggregate/distributive/minmax.cpp#L239-L302> VectorMinMaxBase: keep the smaller sort key; MIN ascending, MAX descending, NULLS_LAST
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/include/duckdb/function/aggregate/sort_key_helpers.hpp#L17-L25> UnaryUpdate: CreateSortKey with OrderModifiers(ORDER_TYPE, NULLS_LAST)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/create_sort_key.cpp#L104-L125> nested children: NULLS_LAST under ASC, NULLS_FIRST under DESC
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/create_sort_key.cpp#L700-L731> lists: element validity bytes unflipped, end-of-list delimiter
- 2026-11-04, engine-test, by characterization pipeline round 3 (engine tests; aggregates, windows, relations, temporal, nested, strings, execution): Read at tag v2.0.0 (commit d54cbbe3); the tests were not run. `MIN` and `MAX` of lists use the same order as the sort: NULL elements greatest.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/types/nested/list/list_aggregates.test#L21-L37> min(i), max(i) over \[1\], \[1, 2\], \[1, NULL\], \[NULL, 2\], \[NULL, NULL\], \[NULL\], NULL → \[1\], \[NULL, NULL\]: a NULL element sorts above every value, a proper prefix first
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/parallelism/intraquery/test_parallel_nested_aggregates.test#L27-L37> min/max of lists at threads=4: \[-99998, 1, 99998\] and \[0, 1, 0\], …
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what the fact states.
  - `SELECT [1, NULL] < [1, 3], [1, 2] < [1, 3], [1] < [1, 0], [NULL] > [5]` gives `[(False, True, True, True)]` in [`engines/duckdb/probes/facts_2_0_1.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_2_0_1.py)


## duckdb-list-contains-null: `list_contains` of a NULL needle: NULL at 2.0.0, FALSE for the empty list at 2.0.1


Engine: duckdb 2.0.1; area: nested; status: shimmed; evidence: probe.


Verdict: list_contains(l, x) is NULL for a NULL x at every list at 2.0.0; at 2.0.1 the empty list gives FALSE, the other lists NULL; the lowering guards the needle, so the plan gives the model's NULL at both versions

Grid of `l` in NULL, `[]`, `[1]`, `[NULL]`, `[1, NULL]` against `x` in NULL, 1, 2, as `list_contains(l, x)` and `list_position(l, x)` over INT arrays. At 2.0.0 and 2.0.1 every cell agrees except one: `list_contains([], NULL)` is NULL at 2.0.0 and FALSE at 2.0.1. `list_position` is the same at both versions (`list_position([], NULL)` is NULL, `list_position([NULL], NULL)` is 1), and so is `list_contains` of a NULL list.

`duckdb-list-functions-nulls` stated 'NULL for a NULL `x`' from a probe that had `list_contains([1], NULL)` only; the empty list was not in it, so the rule was wider than its probe. This fact supersedes that rule for `list_contains`; the rest of that fact (`list_prepend`, `list_concat`, `list_position`, `len`, the aggregates) holds at 2.0.1 by the probes of `python/tests/test_sql_lift_nested.py`.

The change is value-side (D70): a native call returns another value than the model. The DuckDB writer guards the needle (`CASE WHEN x IS NULL THEN NULL ELSE list_contains(l, x) END`, [Dialect.list_fn](../reference/sql.Dialect.md#sverify.sql.Dialect.list_fn)), so the native call sees non-NULL needles only and the plan gives the model's NULL at both versions. DuckDB's own `list_contains(l, NULL)` on an empty list read as SQL is a listed exception of D54: the lift reads it as the model does.

Grid at 2.0.0: 2.0.0; list_contains NULL \[None, None, None\]; list_contains \[\] \[None, False, False\]; list_contains \[1\] \[None, True, False\]; list_contains \[NULL\] \[None, False, False\]; list_contains \[1,NULL\] \[None, True, False\]; list_position NULL \[None, None, None\]; list_position \[\] \[None, None, None\]; list_position \[1\] \[None, 1, None\]; list_position \[NULL\] \[1, None, None\]; list_position \[1,NULL\] \[2, 1, None\]. Grid at 2.0.1: 2.0.1; list_contains NULL \[None, None, None\]; list_contains \[\] \[False, False, False\]; list_contains \[1\] \[None, True, False\]; list_contains \[NULL\] \[None, False, False\]; list_contains \[1,NULL\] \[None, True, False\]; list_position NULL \[None, None, None\]; list_position \[\] \[None, None, None\]; list_position \[1\] \[None, 1, None\]; list_position \[NULL\] \[1, None, None\]; list_position \[1,NULL\] \[2, 1, None\].

The writer's rendering of `list_contains` (`DuckDBDialect.list_fn`) is `CASE WHEN x IS NULL THEN NULL ELSE list_contains(l, x) END`, so DuckDB's own sees non-NULL needles only.

The reference: `Value.listContains` (`core/Sverify/Core/Expr.lean`) gives NULL for a NULL list or a NULL needle.

Constructs: `list_contains`, `list_position`.

See: issues [\#2045](https://github.com/AlexanderNenninger/substrait-lean/issues/2045), [\#2824](https://github.com/AlexanderNenninger/substrait-lean/issues/2824); supersedes [duckdb-list-functions-nulls](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/duckdb-facts.md#duckdb-list-functions-nulls).

Provenance:

- 2026-11-20, probe, by session for \#2045, duckdb 2.0.0 and 2.0.1 Python packages
  - `SELECT list_contains([]::INT[], NULL), list_contains([1]::INT[], NULL), list_contains([NULL]::INT[], NULL), list_contains([1, NULL]::INT[], NULL), list_contains(NULL::INT[], NULL)` gives `2.0.0: NULL, NULL, NULL, NULL, NULL; 2.0.1: FALSE, NULL, NULL, NULL, NULL`
  - test `python/tests/test_sql_lift_nested.py::test_list_contains_of_a_null_needle_is_null_at_every_list`
- 2026-11-21, engine-test, by session for \#2045, DuckDB's sqllogictests at v2.0.1: The change is intended upstream: the test file of the release pins it, so it is no regression to report. `map_contains` of an empty map and a NULL needle gives false too; sverify has no row for it.
  - <https://github.com/duckdb/duckdb/blob/v2.0.1/test/sql/function/list/list_contains.test> v2.0.1 adds `list_contains([]::VARCHAR[], NULL)` and `contains([], NULL)` as false, `list_contains([1], NULL)` and `list_contains(NULL::INT[], NULL)` as NULL, with the comment 'an empty list never contains NULL, a list of only NULLs gives NULL'; the same file adds `map_contains` of an empty map with a NULL needle as false
- 2026-12-05, probe, by session quantile-2983 (#2824, ruling 314)
  - in [`engines/duckdb/tests/test_duckdb_renderings.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/tests/test_duckdb_renderings.py) test_list_contains_of_a_null_needle_is_null: the rendering equals the reference over NULL, empty and mixed lists by NULL and integer needles, the empty list with a NULL needle among them.


## duckdb-list-functions-nulls: List functions, `list`, `first` and `last`: how they treat NULLs


Engine: duckdb 2.0.0; area: nested; status: no-finding; evidence: probe.


Verdict: a NULL list is empty to list_prepend and list_concat; list_contains ignores NULL elements; list_position finds NULL; list, first and last keep NULLs

`list_prepend(x, l)` puts `x` before `l`, a NULL `x` too, and treats a NULL `l` as empty. `list_concat(l, m)` treats a NULL list as empty, so two NULL lists give `[]`, an empty list and not NULL.

`list_contains(l, x)` is TRUE when an element equals `x` and FALSE otherwise, NULL elements equal to nothing (`list_contains([1, NULL], 2)` is FALSE); it is NULL for a NULL `l` or a NULL `x`. `list_position(l, x)` is the position from 1 of the first equal element, an `INTEGER`; a NULL `x` finds the first NULL element, and it is NULL when nothing is found or `l` is NULL.

`len(l)` counts NULL elements and is NULL for a NULL list. `[x, y]` keeps NULL elements.

The aggregates `list(x)` (`array_agg`), `first(x)` and `last(x)` keep the rows where `x` is NULL; [string_agg](../reference/sql.Dialect.md#sverify.sql.Dialect.string_agg) skips them. `last_value(x IGNORE NULLS) OVER (…)` takes the frame's last non-NULL value in the window's order.

The writer's rendering of [pair](../reference/sql.Dialect.md#sverify.sql.Dialect.pair) (`DuckDBDialect.pair`) is `CASE WHEN a IS NULL OR b IS NULL THEN NULL ELSE list_value(a, b) END`, since `list_value` keeps a NULL element and the covariance's writer counts the pairs and reads a side's `MIN` and `MAX`.

The reference: `BinFn.listPrepend`, `listConcat`, `listContains`, `listPosition` and `UnFn.flatten` (core/Sverify/Core/Expr.lean) state exactly this, with `#guard`s, and the DuckDB lowering runs them natively (#812). The model's `array_agg`, `first` and `last` skip NULLs (`Measure.inputs`), so the SQL lift aggregates `[x]`, which is never NULL: `flatten(array_agg([x]))` and `first([x])[1]` (#810). The window measures `first` and `last` over a frame are `FIRST_VALUE`/`LAST_VALUE(x IGNORE NULLS)` (#811). The lift refuses `list_contains` and `list_position` on lists of doubles, decimals and nested values, which DuckDB compares otherwise (`-0.0 = 0.0`, NaN equal to NaN).

Options: `agg_nulls`.

Rows of the choice tables: `agg.first` `agg_nulls` (any).

Constructs: `list_prepend`, `list_concat`, `list_contains`, `list_position`, `len`, `flatten`, `list`, `first`, `last`, `last_value IGNORE NULLS`.

See: issues [\#810](https://github.com/AlexanderNenninger/substrait-lean/issues/810), [\#811](https://github.com/AlexanderNenninger/substrait-lean/issues/811), [\#812](https://github.com/AlexanderNenninger/substrait-lean/issues/812), [\#2824](https://github.com/AlexanderNenninger/substrait-lean/issues/2824); superseded by [duckdb-list-contains-null](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/duckdb-facts.md#duckdb-list-contains-null).

Provenance:

- 2026-11-05, probe, by session for \#810-#812 (coverage targets), duckdb 2.0.0 Python package
  - `SELECT list_prepend(1, [2]), list_prepend(NULL, [2]), list_prepend(1, NULL::INT[]), list_concat([1], NULL), list_concat(NULL::INT[], NULL::INT[]) IS NULL` gives `[1, 2], [NULL, 2], [1], [1], false`
  - `SELECT list_contains([1, NULL], 1), list_contains([1, NULL], 2), list_contains([], 1), list_contains(NULL::INT[], 1), list_contains([1], NULL)` gives `true, false, false, NULL, NULL`
  - `SELECT list_position([1, NULL, 1], 1), list_position([1], 2), list_position([1, NULL], NULL), list_position([1], NULL), typeof(list_position([1], 1))` gives `1, NULL, 2, NULL, INTEGER`
  - `SELECT list_contains([0.0], -0.0), list_contains(['nan'::DOUBLE], 'nan'::DOUBLE)` gives `true, true`
  - `SELECT first(name ORDER BY id), last(name ORDER BY id DESC), list(name ORDER BY id), string_agg(name, ',' ORDER BY id) FROM (VALUES (1, NULL), (2, 'b'), (3, 'c')) t(id, name)` gives `NULL, NULL, [NULL, b, c], b,c`
  - test `python/tests/test_sql_lift_nested.py::test_lists_lift_as_duckdb_reads_them`
  - test `python/tests/test_sql_lift_aggregates.py::test_eval_and_round_trip`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 5 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-list-functions-nulls
- 2026-12-05, probe, by session quantile-2983 (#2824, ruling 314)
  - in [`engines/duckdb/tests/test_duckdb_renderings.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/tests/test_duckdb_renderings.py) test_a_pair_with_a_null_part_is_left_out: covar_pop, covar_samp and corr equal the reference where a side differs, or is infinite, only beside a NULL.


## duckdb-list-index: List indexing: 1-based, negative from the end, NULL out of range and at 0


Engine: duckdb 2.0.0; area: nested; status: no-finding; evidence: probe.


Verdict: 1-based; the written SQL adds 1 to Substrait's 0-based offset

`l[i]` (`list_extract`, [list_element](../reference/sql.Dialect.md#sverify.sql.Dialect.list_element)) counts from 1; a negative index counts from the end (`[10, 20, 30][-1]` is 30, `[-3]` is 10). Index 0, an index past either end (`[4]`, `[-4]`, `2⁶³ − 1`), a NULL index and a NULL list give NULL, with no error.

Slices `l[a:b]` are 1-based and inclusive (`[2:3]` is `[20, 30]`, `[-2:]` the last two); `[0:1]` is `[10]` and an empty range is `[]`.

The reference: Substrait's `ListElement` offset is 0-based, negative from the end, NULL out of range in either direction, without wrapping (`Value.listElement`, \#94). DuckDB's SQL writes `l[i + 1]` for an offset `i ≥ 0` and `l[i]` for a negative one, which agree on every offset (docs/nested-values.md). `list_extract(l, i)` read from DuckDB SQL is `l[i]`, modelled exactly with a constant index (#327).

Options: `list_indexing`.

Constructs: `list_extract`, [list_element](../reference/sql.Dialect.md#sverify.sql.Dialect.list_element), `array_extract`, `l[i]`, `l[a:b]`.

See: issues [\#94](https://github.com/AlexanderNenninger/substrait-lean/issues/94), [\#327](https://github.com/AlexanderNenninger/substrait-lean/issues/327).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe observations (duckdb 2.0.0, Python, macOS arm64; session duckdb-characterization-gaps): `python -m sverify_dev.probe --observations` runs each query on a fresh connection under `TimeZone = 'UTC'` (or its own setup) and records the rows as they come; `tests/test_probe.py::test_observations_are_current` checks they are current.
  - probe `list-index` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `list-slice` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/src/function/scalar/list/list_extract.cpp>
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/src/function/scalar/list/list_select.cpp>


## duckdb-list-sum: list_sum of integers is a HUGEINT, NULL without values


Engine: duckdb 2.0.0; area: nested; status: decided; evidence: probe.


Verdict: decided: a BIGINT in the model, which raises past its range

`list_sum(l)` of a list of integers (of any width, or of booleans) is a HUGEINT: the sum of the non-NULL elements, NULL for an empty list, a list of NULLs or a NULL list. It does not overflow at 64 bits: `list_sum([9223372036854775807, 1])` is 9223372036854775808. Of doubles it is a DOUBLE (`list_sum(['inf', '-inf'])` is NaN).

The docs are silent on `list_sum`'s result type, overflow and NULL handling: a docs gap.

The reference: `list_sum` of integers is a black box (#327) Lean evaluates exactly. Its result is a BIGINT, as `SUM`'s is (#437), so a sum outside the BIGINT range raises a domain error, and the SQL casts DuckDB's HUGEINT to a BIGINT. `list_sum` of doubles is refused.

Options: `empty_group_aggregates`.

Constructs: `list_sum`.

See: issues [\#327](https://github.com/AlexanderNenninger/substrait-lean/issues/327).

Provenance:

- 2026-11-04, probe, by Claude session for \#327 (duckdb 2.0.0, Python)
  - `SELECT list_sum([1,2,NULL]), list_sum([]::BIGINT[]), list_sum(NULL::BIGINT[]), list_sum([NULL]::BIGINT[]), typeof(list_sum([1,2]))` gives `3, NULL, NULL, NULL, HUGEINT`
  - `SELECT list_sum([9223372036854775807, 1]), typeof(list_sum([1::INTEGER]))` gives `9223372036854775808, HUGEINT`
  - `SELECT list_sum([1.5, 2.5]::DOUBLE[]), list_sum(['inf'::DOUBLE, '-inf'::DOUBLE]), list_sum([true, true])` gives `4.0, NaN, 2`
  - test `python/tests/test_black_box.py::test_list_sum_keeps_its_laws_on_random_data`
- 2026-11-04, source-reading, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/catalog/default/default_functions.cpp#L191> list_sum(l) AS list_aggr(l, 'sum'): the sum aggregate, HUGEINT for integers
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/functions/list> list_sum applies sum; no result type, overflow or NULL handling
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/list/aggregates/bigints_sum_avg.test#L26-L34> list_sum(\[1, 2, 3, 9223372036854775806\]) → 9223372036854775812
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/list/aggregates/sum.test#L25-L37> list_sum of NULL, \[NULL\], \[\] → NULL
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 3 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-list-sum


## duckdb-list-vectors: Vector functions of lists: NULL elements raise, a zero vector gives NaN


Engine: duckdb 2.0.0; area: nested; status: decided; evidence: probe.


Verdict: decided: black boxes with bounds that allow NaN

`list_cosine_similarity`, `list_cosine_distance`, `list_distance`, `list_inner_product` and `list_negative_inner_product` of two `DOUBLE[]` raise an Invalid Input Error where a list holds a NULL (`left argument can not contain NULL values`) or the two differ in length (`list dimensions must be equal`). A NULL list gives NULL.

For two empty lists the cosine similarity and distance are NULL, the distance and the inner products `0.0`. Where a list is zero, or holds NaN or an infinity, the cosine similarity and distance are NaN. Otherwise the similarity stays in \[-1, 1\] and the distance in \[0, 2\]: `CosineSimilarityOp` clamps a finite similarity to \[-1, 1\] and rescales by the largest magnitude on overflow or underflow, and the distance is `1 −` the similarity. 400000 random pairs, and `a` against `a` and `-a`, gave exactly 1.0, 0.0, -1.0 and 2.0 at the ends. (Corrected 2026-11-04: the range rested on random samples; the source's clamp guarantees it.)

The `array_*` functions (`array_cosine_similarity`, `array_distance`, `array_inner_product`, …) take fixed-size ARRAYs only: on two `DOUBLE[]` they fail to bind. `array_cross_product` takes `DOUBLE[3]`, to which a list converts, and raises a Conversion Error for another length; its result is a `DOUBLE[3]`.

The docs are silent on NULL elements, unequal lengths, empty lists, NaN and the range: a docs gap.

The reference: Each is a black box (#327), strict, that may raise. Laws: the similarity at least `-1.0` (NaN is above every number in the model's codes, so `<= 1` is not a law), the cosine distance at least `+0.0`, the distance not NULL and at least `+0.0`, the inner products and the cross product not NULL. The model has no fixed-size ARRAY, so a list stands for one and the `array_*` names lift to the `list_*` functions; the cross product is written as a `DOUBLE[]`.

Options: `raise_set`.

Constructs: `list_cosine_similarity`, `list_cosine_distance`, `list_distance`, `list_inner_product`, `list_negative_inner_product`, `array_cross_product`, `array_cosine_similarity`.

See: issues [\#327](https://github.com/AlexanderNenninger/substrait-lean/issues/327).

Provenance:

- 2026-11-04, probe, by Claude session for \#327 (duckdb 2.0.0, Python)
  - `SELECT list_cosine_similarity([NULL,1.0]::DOUBLE[], [1.0,1.0]::DOUBLE[])` gives `Invalid Input Error: list_cosine_similarity: left argument can not contain NULL values`
  - `SELECT list_cosine_similarity([1.0,2]::DOUBLE[], [2.0]::DOUBLE[])` gives `Invalid Input Error: list_cosine_similarity: list dimensions must be equal, got left length '2' and right length '1'`
  - `SELECT list_cosine_similarity([0.0,0]::DOUBLE[], [2.0,1]::DOUBLE[]), list_cosine_similarity(['nan'::DOUBLE,1.0], [1.0,1.0]::DOUBLE[]), list_cosine_similarity(['inf'::DOUBLE,1.0], [1.0,1.0]::DOUBLE[])` gives `NaN, NaN, NaN`
  - `SELECT list_cosine_similarity([]::DOUBLE[], []::DOUBLE[]), list_cosine_distance([]::DOUBLE[], []::DOUBLE[]), list_distance([]::DOUBLE[], []::DOUBLE[]), list_inner_product([]::DOUBLE[], []::DOUBLE[])` gives `NULL, NULL, 0.0, 0.0`
  - `SELECT max(list_cosine_similarity(a, a)), min(list_cosine_distance(a, a)), min(list_cosine_similarity(a, [-x for x in a])), max(list_cosine_distance(a, [-x for x in a])) FROM (SELECT [random()*2-1, random()*1e5, random()-0.5, random()*1e-3] a FROM range(200000))` gives `1.0, 0.0, -1.0, 2.0`
  - `SELECT array_cosine_similarity([1.0,2.0]::DOUBLE[], [2.0,4.0]::DOUBLE[])` gives `Binder Error: No function matches the given name and argument types 'array_cosine_similarity(DOUBLE[], DOUBLE[])'`
  - `SELECT array_cosine_similarity([1.0,2]::DOUBLE[2], [2.0,4]::DOUBLE[2]), array_cosine_similarity([0.0,0]::DOUBLE[2], [2.0,4]::DOUBLE[2])` gives `1.0, NaN`
  - `SELECT array_cross_product([1.0,0,0]::DOUBLE[], [0.0,1,0]::DOUBLE[]), typeof(array_cross_product([1.0,0,0]::DOUBLE[], [0.0,1,0]::DOUBLE[]))` gives `[0.0, 0.0, 1.0], DOUBLE[3]`
  - `SELECT array_cross_product([1.0,0]::DOUBLE[], [0.0,1]::DOUBLE[])` gives `Conversion Error: Cannot cast list with length 2 to array with length 3`
  - test `python/tests/test_black_box.py::test_vectors_keep_their_laws_on_random_data`
- 2026-11-04, source-reading, by characterization pipeline reverse pass: Corrected the description: the \[-1, 1\] range of the cosine similarity is the source's clamp, no longer only random samples.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/list/list_distance.cpp#L33-L59> ListGenericFold: NULL child → InvalidInput (checked per child vector), unequal lengths → InvalidInput, empty → NULL unless ALLOW_EMPTY
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/include/core_functions/array_kernels.hpp#L40-L104> CosineSimilarityOp: Clamp to \[-1, 1\]; ScaledSimilarity on overflow/underflow; NaN for zero, NaN or infinite vectors; ALLOW_EMPTY false. CosineDistanceOp = 1 - similarity
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/list/list_cosine_similarity.test#L26-L44> NULL element → error; lengths 3 vs 4 → 'list dimensions must be equal'; (\[\], \[\]) → NULL
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/list/list_inner_product.test#L4-L7> list_inner_product(\[\], \[\]) → 0.0
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/array/array_cosine_similarity_extreme.test#L5-L33> extreme magnitudes → 1.0 / 2.0; NaN, zero and inf vectors → NaN
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/functions/list#list_cosine_similaritylist1-list2> 'same-sized lists' only; NULLs, lengths, empty lists, NaN and range not stated (docs gap)
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 9 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-list-vectors


## duckdb-opaque-carry: A binary or map column is carried unchanged through project, filter, join, sort, UNION ALL and LIMIT


Engine: duckdb 2.0.0; area: nested; status: decided; evidence: probe.


Verdict: values and types arrive as read; IS NULL is exact

A binary column and a map column read from a table arrive unchanged after a projection, a filter on another column, an inner join on another column, a sort on another column, a UNION ALL and a LIMIT: every value equal, NULL included, for the binary values b'ab', NULL, the empty value, one zero byte and a 1 MiB value, and the maps \[(a, 1)\], NULL, the empty map, \[('z', 0)\] and one of 1,000 entries (map\<string, int64\>). IS NULL is true exactly for the NULL rows.

The output types are BINARY (Arrow binary) and MAP(VARCHAR, BIGINT) (Arrow map\<string, int64\>), the input's.

The reference: D67 (ruling 187): a column of a type the model does not read is opaque, carried and never read; the model holds an image of its value, and a well-kinded plan reads nothing from it. This fact is K7's evidence that the engine carries such a column unchanged.

Constructs: `project`, `filter`, `join`, `sort`, `UNION ALL`, `LIMIT`, `IS NULL`.

See: issues [\#1958](https://github.com/AlexanderNenninger/substrait-lean/issues/1958).

Provenance:

- 2026-11-20, probe, by types-casts session (duckdb 2.0.0 in Python 3.12, macOS arm64, tables registered from Arrow), for ruling 187 K7: Probe: id 1..5 with the binary and map values listed in the description, joined with u(id, x) on id.
  - `SQL: SELECT id, b, m FROM t [WHERE id > 0 | JOIN u ON t.id = u.id | ORDER BY id DESC | ... UNION ALL ... | LIMIT 10]` gives `all six operations: every row equal to the input row (by id); IS NULL true only for id 2`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 1 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-opaque-carry


## duckdb-struct-equality: Structs: NULL fields equal in `=` and grouping; in order a NULL field is the greatest, also in `<`


Engine: duckdb 2.0.0; area: nested; status: open; evidence: probe.


Verdict: structural equality, NULL = NULL inside; `<` two-valued with NULL greatest

`{'a': 1, 'b': NULL} = {'a': 1, 'b': NULL}` is true, and so is `[1, NULL] = [1, NULL]`: a NULL inside a struct or list equals NULL. A NULL struct or list compared with anything is NULL. Grouping and joins on struct keys put equal structs, NULL fields included, together.

Order is field by field, a NULL field after every value, in comparisons as in `ORDER BY`: `{a: 1, b: NULL} < {a: 1, b: 2}` is false and `>` true; ascending order puts `{a: NULL, b: 0}` last and descending first.

The docs are silent on a NULL struct compared with anything giving NULL: a docs gap.

The reference: Equality is structural, and NULLs inside lists and structs are equal, as in grouping (reference-semantics.md, NULL and Nested). Lists order element by element, three-valued in `<` (a NULL element that decides gives NULL) and NULL greatest in `ORDER BY` (#207); DuckDB's lists are two-valued in `<` (R11, shimmed with [list_lt](../reference/sql.Dialect.md#sverify.sql.Dialect.list_lt)). Structs are the lists of their fields, so the same split would hold.

DuckDB's SQL refuses struct columns and fields for now (docs/nested-values.md), so no written plan compares structs.

Options: `struct_equality`.

Constructs: `=`, `<>`, `<`, `>`, `ORDER BY`, `GROUP BY`, `JOIN`.

See: issues [\#207](https://github.com/AlexanderNenninger/substrait-lean/issues/207).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe observations (duckdb 2.0.0, Python, macOS arm64; session duckdb-characterization-gaps): `python -m sverify_dev.probe --observations` runs each query on a fresh connection under `TimeZone = 'UTC'` (or its own setup) and records the rows as they come; `tests/test_probe.py::test_observations_are_current` checks they are current.
  - probe `list-equality` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `struct-equality` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `struct-order` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `struct-group-join` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/types/struct/struct_comparison.test>
- 2026-11-04, source-reading, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/common/vector_operations/comparison_operators.cpp#L311-L320> DistinctNullComparator: NULL = NULL, NULL greater than any value
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/common/vector_operations/comparison_operators.cpp#L326-L366> NestedValidity: a NULL struct or list → NULL result
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/common/vector_operations/comparison_operators.cpp#L394-L446> StructComparator: children compared with distinct semantics for every comparison operator, field by field
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/types/struct/struct_null_members.test#L18-L60> {'x': 1, 'y': NULL} = itself → true; \< {'x': 1, 'y': 2} → false; NULL struct → NULL
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/types/struct/struct_comparison.test#L17-L64> a NULL struct compared with any operator → NULL
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/data_types/struct#comparison-and-ordering> NULL entries in the same position are equal; a NULL entry is larger than any non-NULL value


## duckdb-unnest: UNNEST drops a NULL list and an empty one; parallel UNNESTs pad with NULL


Engine: duckdb 2.0.0; area: nested; status: no-finding; evidence: probe.


Verdict: no row for `[]` or NULL; `[NULL]` gives a NULL row

`unnest(l)` in the select list and a lateral `unnest(l)` give one row per element and no row for an empty or NULL list; `[NULL]` gives one row with NULL. A `LEFT JOIN unnest(l) ON TRUE` keeps those rows with NULL. Two `unnest`s in one select list run in parallel, the shorter padded with NULL (`unnest([1, 2]), unnest([7])` gives `(1, 7), (2, NULL)`), and an empty one pads entirely.

The reference: `UNNEST` gives one row per element and none for an empty list or NULL (sverify's own extension, reference-semantics.md, Nested). DuckDB's SQL is a lateral `UNNEST(l) WITH ORDINALITY` (docs/nested-values.md).

Options: `unnest_null_empty`.

Constructs: `UNNEST`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe observations (duckdb 2.0.0, Python, macOS arm64; session duckdb-characterization-gaps): `python -m sverify_dev.probe --observations` runs each query on a fresh connection under `TimeZone = 'UTC'` (or its own setup) and records the rows as they come; `tests/test_probe.py::test_observations_are_current` checks they are current.
  - probe `unnest-select` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `unnest-lateral` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `unnest-left-lateral` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `unnest-zip` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/types/list/unnest_null_empty.test>


# aggregates


## duckdb-R6: Integer `sum`


Engine: duckdb 2.0.0; area: aggregates; status: deviation; evidence: probe.


Verdict: deviation: unbounded, and reported as a warning

Shim. `SUM(BIGINT)` returns `HUGEINT` and never overflows at 64 bits, so DuckDB alone answers where the reference raises. `CAST(SUM(x) AS BIGINT)` raises past `i64`. sverify's written plan already guards this and raises (`test_sum.test:68`).

`avg` of integers returns `DOUBLE` in DuckDB (duckdb-avg-int). sverify's written SQL computes an `i64` average as the exact `HUGEINT` sum `//` the count ([int_avg](../reference/sql.Dialect.md#sverify.sql.Dialect.int_avg) in `engines/duckdb/src/sverify_duckdb/dialect.py`). DataFusion's `avg` is a double, so it refuses an integer one.

Round 4 (probes): `sum` of TINYINT and SMALLINT is a HUGEINT, so 127 + 126 = 253 and 32767 + 32766 = 65533 without an error.

The docs are silent on `sum`'s result type, a HUGEINT for integers, and on overflow: a docs gap.

The reference: Substrait and the reference: `sum` of `i8`…`i64` returns `i64?`; with `overflow` omitted, a sum outside `i64` raises.

Lean: deviation. The sum is unbounded, and [verify](../reference/verify.md#sverify.verify) reports it as a warning (`may wrap around`, `sumWraps`); the parser accepts only `SILENT`. `SUM(b)` of values summing past `2⁶³` answers `4611686018427388403500`, and `SUM(b)::BIGINT` the same, since a cast to `BIGINT` is not checked.

`avg` of integers (decided on \#209, fixed): it follows the plan's declared output type. With `fp64` (DataFusion's plans), it is the mean as a double; with `i64` (Substrait's own impl), it is the exact mean truncated toward zero (`AggFn.iavg`), which always fits.

Options: `overflow`, `avg_int_result`.

Rows of the choice tables: `agg.isum` `overflow` (i8, i16); `agg.isum` `overflow` (i32, i64; evidence engine_test).

Constructs: `sum`, `avg`.

See: about 5 entries of the replay ledger; issues [\#185](https://github.com/AlexanderNenninger/substrait-lean/issues/185), [\#209](https://github.com/AlexanderNenninger/substrait-lean/issues/209).

Provenance:

- 2026-11-01, replay, by sverify_dev.slt on DataFusion 51's plans (commit 7dbf2f7)
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/aggregate/aggregates/test_sum.test> lines 68,74
  - in [`engines/duckdb/replay/aggregate.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/aggregate.json)
- 2026-11-02, source-reading, by commit ceaf0de (#209): `avg` of integers follows the declared output type.
- 2026-11-04, source-reading, by characterization pipeline round 2 (source; aggregates, windows, relations, temporal, nested, strings): Read at tag v2.0.0 (commit d54cbbe3). `sum` of `TINYINT` (through the `BIGINT` overload), `SMALLINT` and `INTEGER` returns `HUGEINT`, like `BIGINT`; each width is its own template instantiation. `SMALLINT` accumulates in an unchecked `int64_t`, out of reach below 2^48 rows; `INTEGER` and `BIGINT` in an exact `HUGEINT`, whose merge raises only past 128 bits. So no sum of `i8` to `i32` overflows or raises at 64 bits, as for `i64`.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/distributive/sum.cpp#L405-L452> GetSumAggregate: SMALLINT, INTEGER, BIGINT, HUGEINT overloads, each returning HUGEINT
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/distributive/sum.cpp#L545-L566> SumFun::GetFunctions: no TINYINT overload
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/distributive/sum.cpp#L181-L196> IntegerSumOperation (SMALLINT): int64 state, finalized to HUGEINT
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/distributive/sum.cpp#L341-L402> SumPropagateStats: swaps in sum_no_overflow (int64 state) when the statistics bound the sum within int64; the result stays HUGEINT
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/include/core_functions/aggregate/sum_helpers.hpp#L155-L200> AddToHugeint (INTEGER, BIGINT): exact 128-bit accumulation
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/include/duckdb/common/types/hugeint.hpp#L106-L112> Hugeint::Add (merging states) raises OutOfRange past 128 bits
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/cast_rules.cpp#L9-L68> TINYINT binds the BIGINT overload: implicit cast cost 101 against 110 for SMALLINT
- 2026-11-04, engine-test, by characterization pipeline round 3 (engine tests; aggregates, windows, relations, temporal, nested, strings, execution): Read at tag v2.0.0 (commit d54cbbe3); the tests were not run. `sum` of `INTEGER` returns `HUGEINT` (three tests), and `sum` of `BIGINT` returns values past 2^63 (test_sum.test, aggregate_results.test), so neither overflows at 64 bits. No test at v2.0.0 sums `TINYINT` or `SMALLINT` and checks the type or a large result; those stay at the source reading. The replay ledgers (written at commit 18e34e66, before this round) show the shim at work: test_sum.test:68 and aggregate_results.test:84 disagree on the engine side because the written SQL raises.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/sql_export/statement_verification.test#L103-L106> typeof(sum(i)) over VALUES (1),(2),(2),(4) (INTEGER) → HUGEINT
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/sql_export/aggregate_literals.test#L24-L28> typeof(sum(7)) (INTEGER) → HUGEINT
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/sql_export/aggregate_results.test#L41-L44> sum(i), typeof(sum(i)) of INTEGER → 3, HUGEINT
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/sql_export/aggregate_results.test#L36-L39> large_sum_values: five BIGINT 4000000000000000000
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/sql_export/aggregate_results.test#L84-L87> sum(i) of large_sum_values → 20000000000000000000, past 2^63
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/test_sum.test#L59-L77> SUM(BIGINT) → 4611686018427388403500; SUM(b)::BIGINT → Conversion Error
  - in [`engines/duckdb/replay/sql_export.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/sql_export.json) aggregate_results.test:84 disagree, side engine: sverify's written SQL raises 'integer overflow in SUM' (the shim) where DuckDB and Lean give 20000000000000000000
- 2026-11-04, probe, by characterization pipeline round 4 (probes; duckdb 2.0.0, Python, macOS arm64): `python -m sverify_dev.probe --observations --write` runs each query on a fresh connection under `TimeZone = 'UTC'` (or its own setup) and records the rows or the error as they come; `tests/test_probe.py::test_observations_are_current` checks they are current.
  - probe `sum-narrow-int` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/functions/aggregates.html> sum: no result type, HUGEINT or overflow stated (docs gap)


## duckdb-R7: `sum`/`avg` of a double constant


Engine: duckdb 2.0.0; area: aggregates; status: fixed; evidence: probe.


Verdict: fixed (#205)

DuckDB's sums of doubles are IEEE (native): `inf`, `-inf`, `nan`.

Order class: a constant argument reaches `sum` and `avg` as a constant vector, and DuckDB adds it as one product per vector (`input * count`, at most 2048 rows), so `sum(0.1)` over 10 rows is 1.0 and `avg(0.1)` 0.1, where adding the ten values in turn gives 0.9999999999999999 and 0.09999999999999999. The product's error is at most u·k\|x\|, inside the sequential bound γ\_{n−1} Σ\|x_i\| (Higham §4.2) and \#85's. Lean's `floatSum` adds the constant n times, so this path refines neither SEQUENTIAL nor, until a lemma puts fl(k·x) among the tree sums of k copies, ANY (duckdb-sum-double).

The reference: Substrait: `sum(fp64)` returns `fp64?`.

Lean: `SUM(CAST('inf' AS DOUBLE))` evaluated to a 500-digit integer, and `avg(42) OVER ()` to `inf`. The aggregate took a constant argument for an integer and added float codes; over a double column it was right. A deviation and a soundness bug. Fixed (#205): a constant argument has its declared type, so `sum(fp64)` adds doubles.

Options: `nonfinite_aggregates`, `sum_order`.

Rows of the choice tables: `agg.fsum` `sum_order` (fp64).

Constructs: `sum`, `avg`.

See: about 3 entries of the replay ledger; issues [\#205](https://github.com/AlexanderNenninger/substrait-lean/issues/205).

Provenance:

- 2026-11-01, replay, by sverify_dev.slt on DataFusion 51's plans (commit 7dbf2f7)
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/types/float/nan_aggregates.test> line 7
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/window/test_scalar_window.test> line 11
  - in [`engines/duckdb/replay/types__float.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/types__float.json)
  - in [`engines/duckdb/replay/window.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/window.json)
- 2026-11-01, source-reading, by commit f861bdd (#205): Aggregate constants have their declared type.
- 2026-11-04, source-reading, by characterization pipeline round 5 (summation order classes): Read at tag v2.0.0 (commit d54cbbe3).
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/include/core_functions/aggregate/sum_helpers.hpp#L23-L65> RepeatedStateValue::Multiply and AddRepeated
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/include/duckdb/common/vector_operations/aggregate_executor.hpp#L782-L792> UnaryUpdate: CONSTANT_VECTOR → ConstantOperation
  - <https://epubs.siam.org/doi/10.1137/1.9780898718027.ch4> Higham, Accuracy and Stability of Numerical Algorithms (2nd ed., SIAM 2002), ch. 4 Summation: §4.2 recursive, pairwise and any-order bounds; §4.3 compensated summation
- 2026-11-04, probe, by characterization pipeline round 5 (summation order classes): DuckDB 2.0.0 (Python, macOS arm64), a scratch script at threads = 1.
  - `SET threads = 1; SELECT sum(0.1::DOUBLE)::VARCHAR, avg(0.1::DOUBLE)::VARCHAR, fsum(0.1::DOUBLE)::VARCHAR FROM range(10); CREATE TABLE t AS SELECT 0.1::DOUBLE v FROM range(10); SELECT sum(v)::VARCHAR, fsum(v)::VARCHAR FROM t; SELECT sum(v ORDER BY i)::VARCHAR FROM (SELECT 0.1::DOUBLE v, i FROM range(10) r(i))` gives `constant argument: sum 1.0, avg 0.1, fsum 1.0; table column: sum 0.9999999999999999, fsum 1.0; sum(v ORDER BY i) 0.9999999999999999. 0.1 * 10 is 1.0 in double, the ten additions in turn 0.9999999999999999`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 1 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-R7


## duckdb-arg-min-nulls: `ARG_MIN`/`ARG_MAX`: rows with a NULL on either side are skipped


Engine: duckdb 2.0.0; area: aggregates; status: no-finding; evidence: probe.


Verdict: FIRST(x ORDER BY y) over the rows where neither is NULL; ties are the engine's

`ARG_MIN(x, y)` gives `x` at the row with the smallest `y`, over the rows where neither `x` nor `y` is NULL (`ARG_MIN_NULL` keeps a NULL `x`). No such rows give NULL. Doubles compare in DuckDB's order, NaN above `+inf`. Of rows that tie on `y` it keeps the one it met first, so ties depend on the order it reads the rows. `ARG_MAX` is the same with the largest `y`.

The reference: The parser reads `arg_min(x, y)` as `FIRST(x ORDER BY y)` with the filter `y IS NOT NULL` (`AggFn.pick`, \#53), and `arg_max` with `ORDER BY y DESC`; `FIRST` skips a NULL `x`. Ties are the engine's: `Rel.windowsTotal` reports the result as determined only when the group's and the order's columns contain a key.

Options: `tie_pick`, `nan_order`.

Rows of the choice tables: `agg.pick` `tie_pick` (any).

Constructs: `arg_min`, `arg_max`, `min_by`, `max_by`.

See: upstream ledger [IB-3](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/upstream-bugs.md#IB-3), [ST-4](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/spec-gaps.md#ST-4); issues [\#53](https://github.com/AlexanderNenninger/substrait-lean/issues/53).

Provenance:

- 2026-11-04, source-reading, by session for \#53 (exact quantiles, mode, arg_min), duckdb 2.0.0 Python package: Read at tag v2.0.0.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/distributive/arg_min_max.cpp>
- 2026-11-04, probe, by session for \#53 (exact quantiles, mode, arg_min), duckdb 2.0.0 Python package
  - `SELECT arg_min(a, b), arg_max(a, b) FROM (VALUES (1, NULL), (NULL, 0), (3, 5), (4, 7)) t(a, b)` gives `3, 4`
  - `SELECT arg_min_null(a, b) FROM (VALUES (NULL, 0), (3, 5)) t(a, b)` gives `NULL`
  - `SELECT arg_min(a, b), arg_max(a, b) FROM (VALUES ('x', 'nan'::DOUBLE), ('y', 1.0)) t(a, b)` gives `y, x`
  - `SELECT arg_min(a, b), arg_max(a, b) FROM (VALUES (1, 5), (2, 5)) t(a, b)` gives `1, 1`
  - test `python/tests/test_aggregate.py::test_arg_min_is_determined_by_a_key_and_mode_by_its_value`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 4 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-arg-min-nulls


## duckdb-avg-double: `AVG` of doubles: plain sum by the count


Engine: duckdb 2.0.0; area: aggregates; status: open; evidence: probe.


Verdict: plain sum / n

`AVG(DOUBLE)` is the plain sequential sum (duckdb-sum-double) divided by the count; `favg` uses the Kahan sum (duckdb-kahan-sum).

Order class: (a) the sum of duckdb-sum-double (sequential per state, partials merged in finishing order, a constant run as one product), then one division by the count (`state.value / state.count`, the count exact as a double). (b) γ\_{h+1} Σ\|x_i\| / n on the mean, h as for the sum (at most n − 1), so at most γ_n Σ\|x_i\| / n (Higham §4.2 for the sum, one more rounding for the quotient); within \#85's `avgTolScaled`, which allows γ\_{n+2}. (c) The source below; `avg(0.1)` over 10 constant rows is 0.1, where the sequential sum gives 0.09999999999999999. (d) `AggFn.avg` is the `sum_order` choice divided by n, so this refines SEQUENTIAL at one thread without constant vectors and ANY otherwise, with the same open point for a constant run's product.

The docs are silent on the algorithm and on the constant run's product: a docs gap. No upstream test pins the constant run's product or the dependence on thread order; it may change between versions.

The reference: `AggFn.avg` is `floatAvgCR` (D25): the exact sum of the doubles divided by the count, rounded once; non-finite values as for `SUM`. NULL without values. An engine's sum divided by n is within the plan's bound (`sum_order`, `StdModel.epsilon_avg_cr`).

Options: `sum_order`, `rounding`.

Rows of the choice tables: `agg.fsum` `sum_order` (fp64); `agg.fsum` `rounding` (fp64).

Constructs: `avg`.

See: issues [\#54](https://github.com/AlexanderNenninger/substrait-lean/issues/54), [\#85](https://github.com/AlexanderNenninger/substrait-lean/issues/85), [\#1608](https://github.com/AlexanderNenninger/substrait-lean/issues/1608).

Provenance:

- 2026-11-03, source-reading, by coordinator subagent of session local_974f7865 (aggregate-algorithms research): Read at tag v2.0.0 (commit d54cbbe3).
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/algebraic/avg.cpp#L184-L198>
- 2026-11-04, source-reading, by characterization pipeline round 5 (summation order classes): Read at tag v2.0.0 (commit d54cbbe3).
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/algebraic/avg.cpp#L72-L81> AverageSetOperation: combine adds the partial states
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/algebraic/avg.cpp#L184-L198> NumericAverageOperation: RegularAdd; Finalize `state.value / state.count`
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/include/core_functions/aggregate/sum_helpers.hpp#L23-L65> a constant run adds input \* count
  - <https://epubs.siam.org/doi/10.1137/1.9780898718027.ch4> Higham, Accuracy and Stability of Numerical Algorithms (2nd ed., SIAM 2002), ch. 4 Summation: §4.2 recursive, pairwise and any-order bounds; §4.3 compensated summation
- 2026-11-04, probe, by characterization pipeline round 5 (summation order classes): DuckDB 2.0.0 (Python, macOS arm64), a scratch script at threads = 1.
  - `SET threads = 1; SELECT sum(0.1::DOUBLE)::VARCHAR, avg(0.1::DOUBLE)::VARCHAR, fsum(0.1::DOUBLE)::VARCHAR FROM range(10); CREATE TABLE t AS SELECT 0.1::DOUBLE v FROM range(10); SELECT sum(v)::VARCHAR, fsum(v)::VARCHAR FROM t; SELECT sum(v ORDER BY i)::VARCHAR FROM (SELECT 0.1::DOUBLE v, i FROM range(10) r(i))` gives `constant argument: sum 1.0, avg 0.1, fsum 1.0; table column: sum 0.9999999999999999, fsum 1.0; sum(v ORDER BY i) 0.9999999999999999. 0.1 * 10 is 1.0 in double, the ten additions in turn 0.9999999999999999`
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/functions/aggregates> avg: affected by ordering; silent on the algorithm and the constant-run product
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/test_kahan_combine.test#L8-L17> avg(9007199254740992.0, 1.0) → 4503599627370496: the plain double sum, then one division
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/test_avg.test#L19-L23> AVG(3::DOUBLE) → 3, AVG(NULL::DOUBLE) → NULL
- 2026-11-19, manual-repro, by track A's Lean worker (#1608 12b-1, D35 amended 2026-11-19), duckdb 2.0.0 Python package, macOS arm64: Exactness on small integers: where every value is an integer-valued double and the magnitudes sum to at most 2^53, the engine's sum is the exact sum and its mean the exact mean rounded once (python/tests/\_int_sums.py's cases). This is the evidence for D35's amendment on this engine's sum_order row.
  - in [`engines/duckdb/tests/test_duckdb_int_sums.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/tests/test_duckdb_int_sums.py) avg(x) of DOUBLE over the same inputs: the exact mean rounded once in every case
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 1 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-avg-double


## duckdb-avg-int: `AVG` of integers: a `DOUBLE` within a bound of the exact mean


Engine: duckdb 2.0.0; area: aggregates; status: open; evidence: probe.


Verdict: `DOUBLE`; for exact sum s and count n: \|s\| \<= 2^53 and n \<= 2^53, one of the two doubles around s/n (s/n itself when it is a double); otherwise within 8 \* 2^-53 of s/n, relatively

For the non-NULL values with exact sum `s` and count `n`, `avg` of `INTEGER` or `BIGINT` returns a double `r` with: `|s| <= 2^53` and `n <= 2^53`, `r` is one of the two doubles around `s / n`, and `s / n` itself when that is a double; otherwise `|r - s / n| <= 8 * 2^-53 * |s / n|`, a bound that covers every path below (the sum rounded to a double, then divided; the 80-bit quotient rounded again; the two-rounding cast of a negative sum; a count past `2^53` rounded). The constant is derived path by path in the last provenance entry (12d-2 of \#1608). Which member of the set comes back depends on the platform's `long double`, on the plan's shape, on sibling aggregates, on statistics and on optimizer settings, so the set is the fact and no shape is. The paragraphs below are the evidence.

`avg` has one overload per integer width it names, `SMALLINT`, `INTEGER`, `BIGINT` and `HUGEINT`, and each returns `DOUBLE`; there is no integer result. `TINYINT` has none: the binder takes the overload with the cheapest implicit cast, and a cast to `BIGINT` costs 101 against 110 for `SMALLINT`, so `avg(TINYINT)` runs the `BIGINT` one.

`SMALLINT`: the sum is an `int64_t` (`RegularAdd`, unchecked, out of reach below 2^48 rows) and the result `double(sum) / double(count)`. `INTEGER` and `BIGINT`: the sum is an exact `HUGEINT` (`AddToHugeint`) and the native finalize is `long double(sum) / long double(count)`, rounded to `DOUBLE`. `long double` is 80-bit on x86-64 Linux and the same as `double` on arm64 macOS and MSVC, so the last bit of a mean can depend on the platform.

No values gives NULL. The width dispatch is one template instantiation per width (`GetAverageAggregate`), which is what lets this reading cover `i8` to `i64`.

Round 4 (probes): `avg` of TINYINT and SMALLINT is a DOUBLE (126.5, 32766.5). `avg` of 2^63 - 1, 2^63 - 2, 2^63 - 3 is 9.223372036854776e+18 and of 2^53 + 1, 2^53 + 2 is 9007199254740994.0 on any platform. The last bit depends on `long double`: `avg` of 2^53 + 1, 0, 0 is 3002399751580330.5 on macOS arm64, where the sum is rounded to a double before the division; an 80-bit `long double` would give the exact mean 3002399751580331, and the x86-64 Linux wheel gave 3002399751580330.5 as macOS arm64 does (round 5).

The docs are silent on `avg`'s DOUBLE result, the `long double` division and the overload `TINYINT` takes: a docs gap. No upstream test pins the platform-dependent last bit; it may change between versions.

Which path runs depends on the plan. DuckDB 2.0.0's optimizer rewrites `AVG(x)` to `CAST(SUM(x) AS DOUBLE) / CAST(COUNT(x) AS DOUBLE)` (`AvgRewriteRule`, `aggregate_function_rewriter.cpp:70-172`) when the aggregate has no groups, and with groups when a `SUM` or `COUNT` of the same child stands beside it. A grouped mean on its own and a window mean keep the native finalize. Rounds 5 and 6 (probes `avg_int.py`, `avg_int_shapes.py`) ran both on x86-64 Linux: the rewritten shapes give one division in doubles of the sum rounded to a double (the model's value) on every input tried, and the native shapes give the 80-bit quotient rounded again to a double. Where the two differ, in 300 of 300 grouped pairs of each kind (a sum below 2^53 over 1,025 to 19,999 rows; a sum from 2^53 to 2^62 over 2 to 1,999 rows), the native shapes return the 80-bit value, one unit in the last place above or below the model's value in about equal numbers. On arm64 macOS every shape gives the model's value, as `long double` is a double there. Random groups of 2 to 4,999 values below 2^40 gave the model's value in all 3,000 groups in every shape: the two readings differ for about one group in 2,000 to 4,000, so a sample that size may not show it.

`HUGEINT` to `DOUBLE` of a negative value rounds twice (`CastBigintToFloating`, `hugeint.cpp:458-469`: `-REAL_T(UINT64_MAX - lower) - 1`), so the sum of a negative total of magnitude 2^53 and above can come out one unit in the last place from the correctly rounded value on every path that casts the sum: the rewritten means and the native ones. Round 6 gave, for 300 negative sums of magnitude 2^53 to 2^63 over 1 to 49 values, 1 group off the model on arm64 macOS in each shape except the ungrouped one, and 65 on x86-64 Linux in the native shapes (`GROUP BY` and windows; 37 above and 28 below the model's value), 1 in `GROUP BY` beside a `SUM` and 0 ungrouped.

The reference: `avg_int_result` follows the plan's declared output type (#209). With `fp64` the reference averages the integers' conversions to doubles (`parseMeasure`), so it rounds each value and then the sum, where DuckDB rounds the exact sum once; both are within \#85's bound.

With `i64` the reference is the exact mean truncated toward zero (`AggFn.iavg`); sverify's DuckDB SQL writes it as `CAST(SUM(v) // COUNT(v) AS BIGINT)` (`sverify_duckdb/dialect.py`, [int_avg](../reference/sql.Dialect.md#sverify.sql.Dialect.int_avg)), on the exact `HUGEINT` sum, so DuckDB's `AVG` is not used there.

Options: `avg_int_result`, `empty_group_aggregates`.

Rows of the choice tables: `agg.isum` `avg_int_result` (i8, i16, i64); `agg.isum` `avg_int_result` (i32; evidence engine_test); `agg.isum` `empty_group_aggregates` (i8, i16, i32, i64; evidence probe).

Constructs: `avg`, `mean`.

See: upstream ledger [DD-10](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/upstream-bugs.md#DD-10), [DD-11](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/upstream-bugs.md#DD-11); issues [\#209](https://github.com/AlexanderNenninger/substrait-lean/issues/209), [\#1608](https://github.com/AlexanderNenninger/substrait-lean/issues/1608).

Provenance:

- 2026-11-04, source-reading, by characterization pipeline round 2 (source; aggregates, windows, relations, temporal, nested, strings): Read at tag v2.0.0 (commit d54cbbe3). The x86-64 versus arm64 `long double` difference is from the C++ ABIs, not probed.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/algebraic/avg.cpp#L93-L125> IntegerAverageOperation (int64 state, double division) and IntegerAverageOperationHugeint (hugeint state, long double division)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/algebraic/avg.cpp#L289-L320> GetAverageAggregate: SMALLINT, INTEGER, BIGINT, HUGEINT overloads, each returning DOUBLE
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/algebraic/avg.cpp#L335-L351> AvgFun::GetFunctions: no TINYINT overload
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/cast_rules.cpp#L9-L68> TargetTypeCost (BIGINT 101, SMALLINT the default 110) and ImplicitCastTinyint
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/function_binder.cpp#L137-L240> the summed implicit-cast cost; Candidates keeps the lowest
- 2026-11-04, engine-test, by characterization pipeline round 3 (engine tests; aggregates, windows, relations, temporal, nested, strings, execution): Read at tag v2.0.0 (commit d54cbbe3); the tests were not run. The tests pin a fractional `DOUBLE` mean for `INTEGER` and `BIGINT`. The `SMALLINT` test averages one value and so cannot tell a `DOUBLE` from an integer result, and no test averages `TINYINT`: `i8` and `i16` stay at the source reading.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/sql_export/aggregate_results.test#L24-L27> aggregate_values(i INTEGER): 1, 2, 2, NULL
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/sql_export/aggregate_results.test#L74-L82> avg(i) and mean(i) → 1.6666666666666667
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/window/test_window_filter.test#L5-L29> avg(x) OVER (PARTITION BY y) of generate_series (BIGINT) → 5.600000
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/window/test_window_wisconsin.test#L306-L314> cast(AVG(ten) OVER w \* 10 AS integer) over int4 frames of three rows → 3, 13, 43, 67, 57: fractional means
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/sql_export/aggregate_literals.test#L31-L39> avg of BIGINT (1, NULL, 1, 4) → 2.0
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/test_avg.test#L5-L16> AVG(3), AVG(3::SMALLINT) → 3; AVG(NULL) → NULL
- 2026-11-04, probe, by characterization pipeline round 4 (probes; duckdb 2.0.0, Python, macOS arm64): `python -m sverify_dev.probe --observations --write` runs each query on a fresh connection under `TimeZone = 'UTC'` (or its own setup) and records the rows or the error as they come; `tests/test_probe.py::test_observations_are_current` checks they are current. The platform-dependent repro is kept out of the observations, which CI reruns on Linux; it waits for the homelab platform run.
  - probe `sum-narrow-int` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `avg-bigint-large` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - `SELECT avg(x)::VARCHAR FROM (VALUES (9007199254740993::BIGINT), (0), (0)) t(x)` gives `'3002399751580330.5' on macOS arm64, where long double is double: double(2^53 + 1) / 3. The exact mean is 3002399751580331, which an 80-bit long double (Linux x86-64) gives; to run on homelab.`
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/functions/aggregates> avg: no result type, no word on long double or the TINYINT overload
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/list/aggregates/bigints_sum_avg.test#L26-L40> list_sum of \[1, 2, 3, 9223372036854775806\] → 9223372036854775812, list_avg → 2305843009213693952: exact hugeint sum, floating mean; no test of the platform-dependent last bit
- 2026-11-15, probe, by session \#746 (DuckDB evidence), sverify_dev.probe observations, duckdb 2.0.0 Python package
  - `SELECT avg(x) FROM (SELECT 1::T x) WHERE false, and sum(x), for T in TINYINT, SMALLINT, INTEGER, BIGINT` gives `NULL for all eight; typeof: avg DOUBLE, sum HUGEINT`
  - in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json) constructs int-empty-aggregates (row agg.isum empty_group_aggregates, i8 to i64)
- 2026-11-16, probe, by session \#1459 follow-up (avg of BIGINT near the int64 limits), sverify_dev.probe observations, duckdb 2.0.0 Python package: The reference's int64 sum measure would leave its type here (`.sumWraps`); DuckDB's avg does not.
  - `avg and sum of BIGINT values at the int64 limits: avg of [MAX, MAX, MAX], of [MAX, MIN, 1], of [MIN, MIN]; sum of [MAX, MAX]; typeof(sum)` gives `9.223372036854776e+18, 0.0, -9.223372036854776e+18, 18446744073709551614, HUGEINT: the sum is exact in 128 bits and nothing overflows`
  - in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json) construct avg-bigint-limits
- 2026-11-18, probe, by worker 8 (#1608 item 12, 12d), engines/duckdb/probes/avg_int.py, duckdb 2.0.0 Python wheel on x86_64 Linux (homelab) and arm64 macOS (ungrouped queries only; see the next entry)
  - `engines/duckdb/probes/avg_int.py: avg of BIGINT tables whose sum and count separate the readings (2^53+1, 0, 0; 200 pairs with sum < 2^53 and count 1025 to 19999; 200 pairs with sum 2^53 to 2^62)` gives `x86_64 Linux: avg of 2^53+1, 0, 0 = 3002399751580330.5; 200 of 200 pairs with sum < 2^53 give the one division in doubles (0 the 80-bit double rounding); 200 of 200 pairs with sum >= 2^53 give the sum rounded to a double, then divided (0 the exact quotient rounded once). The same on arm64 macOS.`
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/algebraic/avg.cpp#L110-L124> IntegerAverageOperationHugeint: Hugeint::Cast(state.value) / a long double count, as a double. Ungrouped queries do not reach it: the optimizer rewrites them to SUM / COUNT (aggregate_function_rewriter.cpp:70-172).
- 2026-11-18, probe, by worker 8 (#1608 item 12, 12d, ruling 74), engines/duckdb/probes/avg_int_shapes.py, duckdb 2.0.0 Python wheel on x86_64 Linux (homelab) and arm64 macOS: Aarch64 Linux and Windows unprobed. Whether DuckDB's CI compares a grouped mean exactly was not checked.
  - `engines/duckdb/probes/avg_int_shapes.py: avg of BIGINT per group in five shapes (ungrouped on one group, GROUP BY, GROUP BY beside SUM, whole-partition window, running window) over four pools: 300 pairs with sum < 2^53 where an 80-bit quotient rounded again differs from one division; 3000 random groups of 2 to 4,999 values below 2^40; 300 pairs with sum 2^53 to 2^62; 300 negative sums of magnitude 2^53 to 2^63` gives `x86_64 Linux: pairs, sum < 2^53 and sum >= 2^53: ungrouped (40 queries) and GROUP BY beside SUM 100% the model's value; GROUP BY, whole-partition and running windows 300 of 300 the 80-bit value (143 above and 157 below the model's value for sum < 2^53; 139 and 161 for sum >= 2^53). Random groups: 3000 of 3000 the model's value in every shape. Negative sums: ungrouped 40 of 40 the model's; GROUP BY and windows 235 of 300, the other 65 one unit in the last place off (37 above, 28 below); GROUP BY beside SUM 299 of 300. arm64 macOS: every shape the model's value except 1 of 300 negative sums in each shape but the ungrouped.`
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/optimizer/aggregate_function_rewriter.cpp#L70-L172> AvgRewriteRule: AVG(x) -\> SUM(x) / COUNT(x); applies without groups, and with groups when a SUM or COUNT of the same child stands beside it (read, not run for other optimizer settings).
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/common/types/hugeint.cpp#L458-L469> CastBigintToFloating: a negative value is computed as -REAL_T(UINT64_MAX - lower) - 1, two roundings.
- 2026-11-18, source-reading, by track A's Lean worker (#1608 12d-2, ruling 79 item 6): the constant of the second range, from the casts and divisions of every path: With u = 2^-53 and each rounding to nearest within a relative u (u' for the long double: 2^-64 on x86-64, 2^-113 on aarch64 Linux, u where it is a double), the cast of the sum is within: u for U = 0; 2u + u^2 for U = -1; 2u + u^2 for U \>= 1, since its two terms' errors add to at most u \* (L + U \* 2^64) = u \* \|s\|; 4u + 3u^2 for U \<= -2, since \|s\| \>= (\|U\| - 1) \* 2^64 makes those errors at most u \* 2^64 \* (1 + \|U\|) \<= 3u \* \|s\|. The count is exact up to 2^53 and within u above. The rewritten shapes divide once in doubles: (1 + 4u + 3u^2)(1 + u)/(1 - u) - 1 \< 7u. The native finalize does the same in long double and rounds the quotient to a double: (1 + 4u' + 3u'^2)(1 + u')/(1 - u') \* (1 + u) - 1 \< 7u. So every path is within 7u of s / n, and the fact states 8u, which leaves the u^2 terms room. Below 2^53 in \|s\| and n, every step is exact but the division and the long double's second rounding, both monotone, so the result is one of the two doubles around s / n (ruling 79). Read at v2.0.0; not run.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/common/types/hugeint.cpp#L458-L469> CastBigintToFloating, for s = U \* 2^64 + L: U = -1 computes -REAL_T(UINT64_MAX - L) - 1 (two roundings); every other U computes REAL_T(L) + REAL_T(U) \* (REAL_T(UINT64_MAX) + 1), whose multiplier is 2^64 as a double (UINT64_MAX rounds up to 2^64, and adding 1 rounds back to it) and 2^64 in an 80-bit or 128-bit long double (2^64 - 1 is exact there, and adding 1 is exact): the product is exact either way, so three roundings.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/algebraic/avg.cpp#L83-L90> GetAverageDivident: the count converted to the division's type, exact up to 2^53 (one rounding above).
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/algebraic/avg.cpp#L116-L124> IntegerAverageOperationHugeint::Finalize: Hugeint::Cast(sum) / long double(count), assigned to a double: the cast, the division and one more rounding.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/optimizer/aggregate_function_rewriter.cpp#L70-L172> AvgRewriteRule: CAST(SUM(x) AS DOUBLE) / CAST(COUNT(x) AS DOUBLE), the same cast in doubles, then one division.


## duckdb-avg-int-rendering: [int_avg](../reference/sql.Dialect.md#sverify.sql.Dialect.int_avg): an integer `AVG` as the HUGEINT sum truncated toward zero by the count


Engine: duckdb 2.0.1; area: aggregates; status: shimmed; evidence: probe.


Verdict: The rendering gives `AggFn.iavg`'s exact mean, truncated toward zero, at every integer width probed, with sums past 2^63, negative sums with a remainder, one row, NULLs among the values and no values (NULL)

What `DuckDBDialect.int_avg` writes for `AggFn.iavg`, an `AVG` of integers declared to give an integer: `CAST(SUM(v) // COUNT(v) AS BIGINT)` with the measure's own argument, `FILTER` and group. DuckDB's own `avg` of integers is a `DOUBLE` (duckdb-avg-int), so the writer composes two aggregates over the same values instead (ruling 329, R3').

`SUM` of an integer of up to 64 bits is a HUGEINT (duckdb-R6), exact for any group a table can hold; `//` of HUGEINTs truncates toward zero; the mean lies between the values, so it fits 64 bits. No values give a NULL `SUM`, and the quotient is NULL, as the reference gives.

The reference: `AggFn.iavg`: the exact sum truncated toward zero by the count (`finish_iavg`, `Shim.avg_trunc`), NULL for no values.

Options: `avg_int_result`.

Rows of the choice tables: `agg.isum` `avg_int_result` (i8, i16, i32, i64).

Constructs: `SUM`, `COUNT`, `HUGEINT`, `//`, `CAST AS BIGINT`.

See: issues [\#2824](https://github.com/AlexanderNenninger/substrait-lean/issues/2824).

Provenance:

- 2026-11-30, probe, by session parity-2539 (#2824 F4, ruling 329): DuckDB 2.0.1 (Python), macOS arm64.
  - in [`engines/duckdb/tests/test_duckdb_int_avg.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/tests/test_duckdb_int_avg.py) At int8, int16, int32 and int64: groups -7, 2, 2 (mean -1), -7, 0 (-7 / 2 truncates to -3), one row, only NULL (NULL), the type's maximum twice plus 1 (a sum past the type's bound, past 2^63 at 64 bits), its minimum and minimum + 1, and NULLs among -3 and -4; and an AVG over no rows (NULL). Every mean equals the reference's (`lean_rows`).


## duckdb-collect-empty: `list` and `array_agg` of no values are NULL; without a filter they keep NULLs


Engine: duckdb 2.0.1; area: aggregates; status: no-finding; evidence: probe.


Verdict: No values (no rows, NULLs filtered out, a FILTER that keeps none, a group of NULLs): NULL, the reference's

`list(x)` and `array_agg(x)` of no values are NULL, not `[]`: over no rows, under a `FILTER` that keeps none (sverify writes `FILTER (WHERE x IS NOT NULL)`, `DuckDBDialect.collect`), and for a group whose values are all NULL. Without the filter, `list` keeps NULLs (duckdb-list-functions-nulls).

Without a filter, `list(x)` keeps NULL values: over two NULLs it is `[NULL, NULL]` (`agg_nulls` KEEP, D78, ruling 330), where the reference's `array_agg` skips them.

The reference: The reference's `array_agg` of no values is NULL (`AggFn.apply`, ruling 316): DuckDB's global `empty_group_aggregates = NULL` holds for `agg.list` too.

Options: `empty_group_aggregates`, `agg_nulls`.

Rows of the choice tables: `agg.list` `empty_group_aggregates` (any); `agg.list` `agg_nulls` (any).

Constructs: `list`, `array_agg`.

Provenance:

- 2026-11-30, probe, by ruling 316 session (python duckdb 2.0.1)
  - `SELECT list(x) FROM (VALUES (1)) t(x) WHERE x > 1` gives `[(None,)]`
  - `SELECT array_agg(x) FROM (VALUES (1)) t(x) WHERE x > 1` gives `[(None,)]`
  - `SELECT list(x) FILTER (WHERE x IS NOT NULL) FROM (VALUES (NULL::INT), (NULL)) t(x)` gives `[(None,)]`
  - `SELECT list(x) FILTER (WHERE x > 9) FROM (VALUES (1), (2)) t(x)` gives `[(None,)]`
  - `SELECT g, list(x) FILTER (WHERE x IS NOT NULL) FROM (VALUES (1, NULL::INT), (2, 5)) t(g, x) GROUP BY g ORDER BY g` gives `[(1, None), (2, [5])]`
  - `SELECT list(x) FROM (VALUES (NULL::INT), (NULL)) t(x)` gives `[([None, None],)]`


## duckdb-corr: `CORR`: three separate states; NaN for one pair or zero variance


Engine: duckdb 2.0.0; area: aggregates; status: decided; evidence: probe.


Verdict: cov / (std_x · std_y); NaN where the reference is NULL; no clamp

`CORR` keeps three independent states, a covariance and two Welford variances, and returns `cov / (std_x * std_y)`, NaN when `std_x * std_y == 0`. One pair or a zero variance gives NaN; no pairs gives NULL. Not clamped to \[-1, 1\]: with the separate states, \|corr\| can exceed 1 by a few ulps, more so than with a shared state. The square roots are taken separately, so the product of the variances does not overflow or underflow.

Probed: of no pairs (rows with a NULL on either side skipped) it is NULL; of one pair, of a side whose values are all equal, or where a variance underflows to 0 or overflows to inf, it is NaN, as is any NaN or ±inf input. Where the reference is NULL with at least one pair, DuckDB's is NaN; elsewhere they differ only in rounding (#85).

The docs are silent on NaN against NULL and on the missing clamp to \[-1, 1\]: a docs gap. No upstream test pins \|corr\| above 1; it may change between versions.

Probed: `CORR(x, 2x)` is 1.0 for {4, 7, 13, 16} shifted by up to 1e12, where a textbook covariance would make it NULL or NaN.

The reference: `AggFn.corr` (`corrOf`): NULL for fewer than two pairs, or for a side whose values are all equal; else the co-deviation sum by the square root of the product of the two squared-deviation sums. It is not clamped to \[-1, 1\]. Engines may differ in the last bits (#54) until \#85 bounds the error.

Where the reference is NULL (one pair, a constant side), DuckDB gives NaN; [Dialect.covar](../reference/sql.Dialect.md#sverify.sql.Dialect.covar) leaves the NULL cases to its caller.

The SQL lift (`semantics="duckdb"`, the lift profile's `corr_degenerate="NAN"`) writes DuckDB's `CORR` as the reference's with a count of pairs, NaN where it is NULL and the count is positive (#433). With `semantics="reference"` it is the reference's.

Options: `stat_algo`, `stat_degenerate`.

Rows of the choice tables: `agg.stat` `stat_algo` (fp64); `agg.stat` `stat_degenerate` (fp64).

Constructs: `corr`.

See: upstream ledger [ST-3](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/spec-gaps.md#ST-3); issues [\#54](https://github.com/AlexanderNenninger/substrait-lean/issues/54), [\#85](https://github.com/AlexanderNenninger/substrait-lean/issues/85), [\#433](https://github.com/AlexanderNenninger/substrait-lean/issues/433); pull requests [\#511](https://github.com/AlexanderNenninger/substrait-lean/pull/511).

Provenance:

- 2026-11-03, source-reading, by coordinator subagent of session local_974f7865 (aggregate-algorithms research): Read at tag v2.0.0 (commit d54cbbe3).
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/include/core_functions/aggregate/algebraic/corr.hpp#L28-L53>
- 2026-11-04, probe, by session for \#433 (PR \#511), duckdb 2.0.0 Python package
  - `SELECT corr(x, y) FROM (VALUES (1.0, NULL::DOUBLE)) t(x, y)` gives `NULL`
  - `SELECT corr(x, y) FROM (VALUES (1.0, 2.0)) t(x, y)` gives `nan`
  - `SELECT corr(x, y) FROM (VALUES (1.0, 2.0), (3.0, NULL)) t(x, y)` gives `nan`
  - `SELECT corr(x, y) FROM (VALUES (1.0, 2.0), (1.0, 3.0), (1.0, 5.0)) t(x, y)` gives `nan`
  - `SELECT corr(x, y) FROM (VALUES (1.0, 2.0), (2.0, 2.0)) t(x, y)` gives `nan`
  - `SELECT corr(x, y) FROM (VALUES (1.0, 2.0), (2.0, 3.0), (4.0, 1.0)) t(x, y)` gives `-0.6546536707079772`
  - `SELECT corr(x, y) FROM (VALUES (0.0, 0.0), (1e-170, 1e-170)) t(x, y)` gives `nan`
  - `SELECT corr(x, y) FROM (VALUES (0.0, 0.0), (1e300, 1e300), (-1e300, 2e300)) t(x, y)` gives `nan`
  - test `python/tests/test_sql_lift_aggregates.py::test_corr_of_one_pair_is_nan_with_duckdbs_semantics_and_null_with_the_reference`
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/functions/aggregates> corr: covar_pop(y, x) / (stddev_pop(x) \* stddev_pop(y)); silent on NaN and clamping
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/test_corr.test#L10-L18> corr(NULL, NULL) → NULL; corr(1, 1) → NAN
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/test_corr.test#L52-L60> corr of (1e301, 0), (-1e301, 0) → nan; no test of \|corr\| \> 1
- 2026-11-07, probe, by sverify_dev.probe_statistics (statistics evidence session for \#918 Part B and D30), duckdb 2.0.0, Python, macOS arm64: shift-0 … shift-1e+12: {4, 7, 13, 16} + s for s in 0, 1e6, 1e8, 1e9, 1e12, with y = 2x: 1.0 at every shift. corr-const: y constant 5; corr-const-both: both sides constant.
  - in [`python/tools/sverify_dev/probe_statistics.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/probe_statistics.py)
  - `SELECT var_samp(x) AS var_samp, var_pop(x) AS var_pop, stddev_samp(x) AS stddev_samp, stddev_pop(x) AS stddev_pop, covar_samp(x, y) AS covar_samp, covar_pop(x, y) AS covar_pop, corr(x, y) AS corr FROM (VALUES (CAST(1000000000004.0 AS DOUBLE), CAST(2000000000008.0 AS DOUBLE)), (CAST(1000000000007.0 AS DOUBLE), CAST(2000000000014.0 AS DOUBLE)), (CAST(1000000000013.0 AS DOUBLE), CAST(2000000000026.0 AS DOUBLE)), (CAST(1000000000016.0 AS DOUBLE), CAST(2000000000032.0 AS DOUBLE))) AS t(x, y)` gives `corr 1.0`
  - `SELECT var_samp(x) AS var_samp, var_pop(x) AS var_pop, stddev_samp(x) AS stddev_samp, stddev_pop(x) AS stddev_pop, covar_samp(x, y) AS covar_samp, covar_pop(x, y) AS covar_pop, corr(x, y) AS corr FROM (VALUES (CAST(1.0 AS DOUBLE), CAST(5.0 AS DOUBLE)), (CAST(2.0 AS DOUBLE), CAST(5.0 AS DOUBLE)), (CAST(3.0 AS DOUBLE), CAST(5.0 AS DOUBLE))) AS t(x, y)` gives `corr NaN`
  - `SELECT var_samp(x) AS var_samp, var_pop(x) AS var_pop, stddev_samp(x) AS stddev_samp, stddev_pop(x) AS stddev_pop, covar_samp(x, y) AS covar_samp, covar_pop(x, y) AS covar_pop, corr(x, y) AS corr FROM (VALUES (CAST(5.0 AS DOUBLE), CAST(5.0 AS DOUBLE)), (CAST(5.0 AS DOUBLE), CAST(5.0 AS DOUBLE))) AS t(x, y)` gives `corr NaN`
  - `SELECT var_samp(x) AS var_samp, var_pop(x) AS var_pop, stddev_samp(x) AS stddev_samp, stddev_pop(x) AS stddev_pop, covar_samp(x, y) AS covar_samp, covar_pop(x, y) AS covar_pop, corr(x, y) AS corr FROM (VALUES (CAST(3.0 AS DOUBLE), CAST(6.0 AS DOUBLE))) AS t(x, y)` gives `corr NaN`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 12 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-corr


## duckdb-covar: `COVAR_*` of doubles: Welford co-moment, Chan merge


Engine: duckdb 2.0.0; area: aggregates; status: open; evidence: probe.


Verdict: Welford co-moment; Chan merge

The co-moment is updated online (Schubert and Gertz 2018, eq. 4.3): `C += dx * (y - meany_new)`, where `dx` uses the old mean of x. Partial states merge with means `(n_s * mean_s + n_t * mean_t) / n` and `C = C_s + C_t + dx * dy * n_s * n_t / n`.

No pairs is NULL; the sample covariance of fewer than two pairs is NULL.

The docs are silent on the algorithm and on NULL below two pairs: a docs gap.

Probed: `COVAR_SAMP(x, 2x)` is 60 and `COVAR_POP` 45 for {4, 7, 13, 16} shifted by up to 1e12, where the textbook formula cancels to 0.

The reference: D30 (#1022): `AggFn.cov` is the exact co-moment rounded once; DuckDB's online co-moment with Chan's merge is within the plan's bound of it (`stat_algo` `WELFORD_CHAN`). No pairs is NULL, and so is a sample of one pair.

Options: `stat_algo`.

Rows of the choice tables: `agg.stat` `stat_algo` (fp64).

Constructs: `covar_samp`, `covar_pop`.

See: issues [\#54](https://github.com/AlexanderNenninger/substrait-lean/issues/54), [\#85](https://github.com/AlexanderNenninger/substrait-lean/issues/85).

Provenance:

- 2026-11-03, source-reading, by coordinator subagent of session local_974f7865 (aggregate-algorithms research): Read at tag v2.0.0 (commit d54cbbe3).
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/include/core_functions/aggregate/algebraic/covar.hpp#L29-L45>
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/include/core_functions/aggregate/algebraic/covar.hpp#L48-L71>
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/functions/aggregates> covar_pop, covar_samp: definitions only; silent on the algorithm and on NULL below two pairs
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregate_state_export/test_covar_export_state.test#L12-L34> state {count, meanx, meany, co_moment} = {3, 22.67, 20.00, 240.0}; covar_samp → 120.0
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/test_covar.test#L31-L47> COVAR_POP(3, 3) → 0, COVAR_SAMP(3, 3) → NULL
- 2026-11-07, probe, by sverify_dev.probe_statistics (statistics evidence session for \#918 Part B and D30), duckdb 2.0.0, Python, macOS arm64: shift-0 … shift-1e+12: {4, 7, 13, 16} + s for s in 0, 1e6, 1e8, 1e9, 1e12, with y = 2x: exact at every shift.
  - in [`python/tools/sverify_dev/probe_statistics.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/probe_statistics.py)
  - `SELECT var_samp(x) AS var_samp, var_pop(x) AS var_pop, stddev_samp(x) AS stddev_samp, stddev_pop(x) AS stddev_pop, covar_samp(x, y) AS covar_samp, covar_pop(x, y) AS covar_pop, corr(x, y) AS corr FROM (VALUES (CAST(1000000004.0 AS DOUBLE), CAST(2000000008.0 AS DOUBLE)), (CAST(1000000007.0 AS DOUBLE), CAST(2000000014.0 AS DOUBLE)), (CAST(1000000013.0 AS DOUBLE), CAST(2000000026.0 AS DOUBLE)), (CAST(1000000016.0 AS DOUBLE), CAST(2000000032.0 AS DOUBLE))) AS t(x, y)` gives `covar_samp 60.0, covar_pop 45.0`
  - `SELECT var_samp(x) AS var_samp, var_pop(x) AS var_pop, stddev_samp(x) AS stddev_samp, stddev_pop(x) AS stddev_pop, covar_samp(x, y) AS covar_samp, covar_pop(x, y) AS covar_pop, corr(x, y) AS corr FROM (VALUES (CAST(1000000000004.0 AS DOUBLE), CAST(2000000000008.0 AS DOUBLE)), (CAST(1000000000007.0 AS DOUBLE), CAST(2000000000014.0 AS DOUBLE)), (CAST(1000000000013.0 AS DOUBLE), CAST(2000000000026.0 AS DOUBLE)), (CAST(1000000000016.0 AS DOUBLE), CAST(2000000000032.0 AS DOUBLE))) AS t(x, y)` gives `covar_samp 60.0, covar_pop 45.0`
  - `SELECT var_samp(x) AS var_samp, var_pop(x) AS var_pop, stddev_samp(x) AS stddev_samp, stddev_pop(x) AS stddev_pop, covar_samp(x, y) AS covar_samp, covar_pop(x, y) AS covar_pop, corr(x, y) AS corr FROM (VALUES (CAST(3.0 AS DOUBLE), CAST(6.0 AS DOUBLE))) AS t(x, y)` gives `covar_samp NULL, covar_pop 0.0`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 3 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-covar


## duckdb-first-last-rendering: [pick](../reference/sql.Dialect.md#sverify.sql.Dialect.pick): `first` and `last` with `FILTER (WHERE v IS NOT NULL)`


Engine: duckdb 2.0.1; area: aggregates; status: shimmed; evidence: probe.


Verdict: The rendering gives the reference's first and last non-NULL value in the measure's order, and NULL for a group of only NULLs and for no rows, on every case probed

What [Dialect.pick](../reference/sql.Dialect.md#sverify.sql.Dialect.pick) and [Dialect.collect](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) write for `AggFn.pick` and `AggFn.collect` on DuckDB, grouped: `first(v ORDER BY …) FILTER (WHERE keep)` (and `last`, and `list`), where `keep` is the measure's filter in the checker's plan, which skips the NULLs (`AggShimKind.nulls`, `AggShimKind.collect`). DuckDB's own `first`, `last` and `list` keep a NULL (duckdb-list-functions-nulls), so the writer writes the filter as the aggregate's `FILTER`, not as a NULL mask (ruling 347). Over a window, where the written plan cannot carry the filter, the writer's `FIRST_VALUE(v IGNORE NULLS)` stands for it (ruling 352, \#2902).

The reference: `AggFn.pick`: the first or last of the measure's values in its sort order, NULLs skipped (`Measure.inputs`, D78); NULL for no values.

Options: `agg_nulls`.

Rows of the choice tables: `agg.first` `agg_nulls` (any).

Constructs: `first`, `last`, `FILTER`, `IS NOT NULL`, `ORDER BY`.

See: issues [\#2824](https://github.com/AlexanderNenninger/substrait-lean/issues/2824), [\#2902](https://github.com/AlexanderNenninger/substrait-lean/issues/2902).

Provenance:

- 2026-11-30, probe, by session parity-2539 (#2824 F3, rulings 329 and 330): DuckDB 2.0.1 (Python), macOS arm64.
  - in [`engines/duckdb/tests/test_duckdb_first_nulls.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/tests/test_duckdb_first_nulls.py) Groups with NULLs before and after the first value in the order, a group of only NULLs (NULL), a group with one value among NULLs, first and last ascending and descending, and an ungrouped first over no rows (NULL), against the reference (`lean_rows`).
- 2026-12-05, probe, by session suspicious-matsumoto (ruling 347, \#2902; homelab-run 1205-132627-b19cb6): DuckDB 2.0.1 (Python, uv.lock), Linux x86_64 (homelab).
  - in [`engines/duckdb/tests/test_duckdb_first_nulls.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/tests/test_duckdb_first_nulls.py) As before, plus a user's filter beside the NULLs on ordered and unordered first and last, list with NULLs and an all-NULL group (NULL), and the written SQL's FILTER reading the plan's filter column, against the reference (`lean_rows`).


## duckdb-first-last-ties: `first`, `last`: a row of the tie, in the order DuckDB reads the rows


Engine: duckdb 2.0.1; area: aggregates; status: no-finding; evidence: probe.


Verdict: Among rows that tie on the measure's sort keys (or without keys), `first` and `last` take a row that depends on the read order; at four threads it varies from run to run

`first(x ORDER BY k)` and `last(x ORDER BY k)` over rows that tie on `k`, and `first(x)` and `last(x)` without a sort, take a row of the tie that depends on the order DuckDB reads and merges the rows. At one thread over three tied rows `first` gave the first row read; `last(x ORDER BY k)` gave the first one too, and `last(x)` the last. Over 3,000,000 tied rows at four threads, five runs gave 368640 or 245760 for `first` and the ordered `last`, and 2703359 or 2580479 for `last` without a sort.

Every one is a row of the tie, which the reference's `tie_pick` (`ANY_ROW`) allows; DuckDB's table states `FIRST_READ` (D78 split `first` and `last` into `agg.first`).

The reference: `AggFn.pick`: the first or last value in the measure's sort order; among ties any row (`tie_pick` = `ANY_ROW`).

Options: `tie_pick`.

Rows of the choice tables: `agg.first` `tie_pick` (any).

See: issues [\#2824](https://github.com/AlexanderNenninger/substrait-lean/issues/2824).

Provenance:

- 2026-11-30, probe, by session parity-2539 (D78's group split): DuckDB 2.0.1 (Python), macOS arm64.
  - `SET threads=1; SELECT first(x ORDER BY k), last(x ORDER BY k), first(x), last(x) FROM (VALUES (1,'a'),(1,'b'),(1,'c')) t(k,x)` gives `('a', 'a', 'a', 'c')`
  - `SET threads=4; CREATE TABLE big AS SELECT 1 AS k, i AS x FROM range(3000000) r(i); SELECT first(x ORDER BY k), last(x ORDER BY k), first(x), last(x) FROM big -- five runs` gives `(368640, 368640, 368640, 2703359), (245760, 245760, 245760, 2703359), (368640, 368640, 368640, 2703359), (368640, 368640, 368640, 2580479), (245760, 245760, 245760, 2703359)`


## duckdb-float-sum-order: `SUM` and `AVG` of floats depend on the order of the rows; IEEE special values


Engine: duckdb 2.0.0; area: aggregates; status: open; evidence: probe.


Verdict: order-dependent plain sum; `fsum`/`favg` Kahan; NaN from `+inf` and `-inf`

"The floating-point versions of" `sum` "are affected by ordering"; so are `avg`, `fsum` and `favg`, the last two with Kahan summation. The order in which rows reach a whole-table or grouped aggregate is not guaranteed unless the aggregate states an `ORDER BY` (Order Preservation). Both `FLOAT` and `DOUBLE` are named: the docs do not say whether a `FLOAT` sum accumulates in `FLOAT` or `DOUBLE`, nor its result type (round 2, source).

`FLOAT` and `DOUBLE` follow IEEE 754 for infinities and NaN "on machines with the required CPU/FPU support", NaN's order and equality aside; so a sum meeting `+inf` and `-inf` is NaN. The docs state this for the types, not for `SUM` itself; duckdb-nonfinite-aggregates probes `fsum` of `[inf, 1]`.

Round 2 (source): `sum` and `avg` have no `FLOAT` overload, and `FLOAT`'s only numeric implicit cast is to `DOUBLE`, so a `FLOAT` sum or average converts each value exactly to `DOUBLE`, accumulates in `DOUBLE` and returns `DOUBLE`. `fsum` and `favg` take `DOUBLE` only. `sum` adds with a plain `state.value += input`, and partial states merge with `target += source`; `avg` divides that sum by the count. `fsum` is Kahan's compensated sum, and its partial states merge by adding the other state's sum and then its negated error, both compensated. All of it is IEEE double arithmetic under the default rounding (to nearest, ties to even), with no check for non-finite values, so `+inf` and `-inf` make NaN.

Round 3 (engine tests): `sum(n ORDER BY abs(n))` and `fsum` give 9007199254740994 for doubles whose sum in insertion order is 9007199254740992, and a `FLOAT` sum is a `DOUBLE` (3.999999872114277e+38 for 2e38 + 2e38). A skipped test records that a double `SUM` past `DBL_MAX` gives `inf` without an error.

Round 4 (probes): a double `sum` of the same 1M values gives one result at 1 thread and a different one in most runs at 2 or 8 threads, all within a few units in the 13th digit; `fsum` gives the same result every time. A FLOAT `sum` behaves the same (it is a DOUBLE sum of the cast values). Sequential rounding is visible: `sum` of 1e16, 1, 1 is 1e16, `fsum` 1.0000000000000002e16. A FLOAT `sum` of 1e8, 1, -1e8 is the DOUBLE 1.0, so it accumulates in DOUBLE. `+inf` and `-inf` sum to NaN for both widths.

Order class: `FLOAT` values convert exactly to `DOUBLE`, so a `FLOAT` `sum` or `avg` has the class of the double one (duckdb-sum-double, duckdb-avg-double): sequential per state, partials merged in finishing order, a constant run as one product; bound γ\_{n−1} Σ\|x_i\| with u = 2⁻⁵³ on the widened values (Higham §4.2), and the result is a `DOUBLE`, rounded once per step. `fsum`/`favg` are Kahan (duckdb-kahan-sum). For the Lean side: SEQUENTIAL at one thread without constant vectors, ANY otherwise, read on the `fp64` codes of the `fp32` inputs; the round-4 thread runs (one result at 1 thread, several at 8) are the evidence of the tree shape.

The reference: `sum_order`: the reference's `SUM` is `floatSumCR`, the exact sum rounded once (D25); DuckDB's order-dependent sum is within the plan's bound (`StdModel.epsilon_sum_cr`).

`nan_creation`: the reference raises on a `SUM` of `+inf` and `-inf` (#257); an error-side option, so DuckDB's NaN is never reached on a plan verified not to raise.

Options: `sum_order`, `nan_creation`, `rounding`.

Rows of the choice tables: `agg.fsum` `sum_order` (fp32, fp64); `agg.fsum` `rounding` (fp32, fp64); `agg.fsum` `nan_creation` (fp32, fp64).

Constructs: `sum`, `avg`, `fsum`, `favg`.

See: issues [\#54](https://github.com/AlexanderNenninger/substrait-lean/issues/54), [\#85](https://github.com/AlexanderNenninger/substrait-lean/issues/85), [\#257](https://github.com/AlexanderNenninger/substrait-lean/issues/257).

Provenance:

- 2026-11-04, docs, by characterization pipeline round 1 (docs; aggregates, windows, relations, temporal, nested, strings): Docs for DuckDB 2.0 (duckdb.org/docs/2.0). For fp64 duckdb-sum-double and duckdb-avg-double read the algorithm at the source.
  - <https://duckdb.org/docs/2.0/sql/functions/aggregates> sum, avg, fsum, favg: affected by ordering (floating-point versions of sum)
  - <https://duckdb.org/docs/2.0/sql/dialect/order_preservation> whole-table aggregation and GROUP BY do not guarantee input order
  - <https://duckdb.org/docs/2.0/sql/data_types/numeric> Floating-Point Types: IEEE 754 special values, with NaN's exception
- 2026-11-04, source-reading, by characterization pipeline round 2 (source; aggregates, windows, relations, temporal, nested, strings): Read at tag v2.0.0 (commit d54cbbe3).
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/distributive/sum.cpp#L545-L566> SumFun::GetFunctions: DECIMAL, BOOLEAN, SMALLINT, INTEGER, BIGINT, HUGEINT, DOUBLE, BIGNUM; no FLOAT
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/cast_rules.cpp#L180-L188> ImplicitCastFloat: DOUBLE (and BIGNUM)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/include/core_functions/aggregate/sum_helpers.hpp#L68-L105> KahanAddInternal; CombineSumStateValue (target += source); KahanSumState::Combine
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/include/core_functions/aggregate/sum_helpers.hpp#L107-L117> RegularAdd: state.value += input
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/distributive/sum.cpp#L17-L45> SumSetOperation and KahanSumSetOperation: Combine
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/distributive/sum.cpp#L580-L586> KahanSumFun (fsum): DOUBLE only
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/algebraic/avg.cpp#L184-L198> NumericAverageOperation: state.value / state.count
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/algebraic/avg.cpp#L381-L386> FAvgFun (favg): DOUBLE only
- 2026-11-04, engine-test, by characterization pipeline round 3 (engine tests; aggregates, windows, relations, temporal, nested, strings, execution): Read at tag v2.0.0 (commit d54cbbe3); the tests were not run. `sum_order`: the result of a double `SUM` depends on the order of its inputs (test_sum.test against test_kahan_sum.test); only `DOUBLE` is tested. `rounding` of `FLOAT`: the sum is accumulated and returned as `DOUBLE`. `nan_creation`: the tests sum `+inf` and `-inf` only together with NaN inputs, so `inf + -inf` alone is not pinned and stays at the source reading. The skipped test at nan_aggregate.test:53-61 records that a double `SUM` past `DBL_MAX` gives `inf` and does not raise, where the reference raises (#575).
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/test_sum.test#L79-L92> doubles 9007199254740992, 1, 1, 0: sum(n ORDER BY ABS(n))::BIGINT → 9007199254740994
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/test_kahan_sum.test#L5-L25> the same four doubles: FSUM, sumKahan, kahan_sum → 9007199254740994; the test notes a simple sum in insertion order would be wrong (…992)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/types/float/nan_aggregate.test#L41-L51> FLOAT 2e38 + 2e38: sum(f) → 3.999999872114277e+38, typeof DOUBLE: FLOAT is accumulated as DOUBLE
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/types/float/nan_aggregate.test#L53-L61> mode skip: sum(d) of 1e308 + 1e308 expecting Out of Range Error; the test is skipped, as 'DOUBLE overflow detection is not implemented'
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/types/float/nan_aggregate.test#L5-L39> FLOAT and DOUBLE: sum of inf, inf, -inf, nan, nan, -inf → nan; of the two inf → inf; of the two -inf → -inf
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/types/float/nan_aggregates.test#L5-L10> FLOAT and DOUBLE: SUM('inf') → inf, SUM('-inf') → -inf, SUM('nan') → nan
- 2026-11-04, probe, by characterization pipeline round 4 (probes; duckdb 2.0.0, Python, macOS arm64): `python -m sverify_dev.probe --observations --write` runs each query on a fresh connection under `TimeZone = 'UTC'` (or its own setup) and records the rows or the error as they come; `tests/test_probe.py::test_observations_are_current` checks they are current. The thread runs are a scratch script outside the harness, since their result varies.
  - probe `sum-float-accumulates-double` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `sum-double-rounding` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `sum-infinities` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - `CREATE TABLE s AS SELECT ((hash(i) % 2000000)::DOUBLE / 7.0) * (CASE WHEN i % 3 = 0 THEN 1e10 ELSE 1 END) v FROM range(1000000) r(i); SELECT sum(v)::VARCHAR, fsum(v)::VARCHAR FROM s -- five runs per SET threads = 1, 2, 8` gives `threads = 1: sum 4.765632474221446e+20 every run; threads = 2: three distinct sums (4.7656324742237205e+20, 4.765632474223721e+20, 4.7656324742237245e+20); threads = 8: four (4.765632474224197e+20 … 4.7656324742242796e+20), and three more over five fresh connections; fsum 4.765632474224275e+20 in every run`
  - `CREATE TABLE s AS SELECT ((hash(i) % 2000000)::DOUBLE / 7.0) * (CASE WHEN i % 3 = 0 THEN 1e10 ELSE 1 END) v FROM range(1000000) r(i); SELECT sum(v::FLOAT)::VARCHAR FROM s -- five runs per SET threads = 1, 8` gives `threads = 1: 4.76563247446436e+20 every run; threads = 8: five distinct sums (4.7656324744670446e+20 … 4.765632474467199e+20)`
- 2026-11-04, source-reading, by characterization pipeline round 5 (summation order classes): Read at tag v2.0.0 (commit d54cbbe3).
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/cast_rules.cpp#L180-L188> FLOAT casts implicitly to DOUBLE only
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/distributive/sum.cpp#L545-L566> no FLOAT `sum`
  - <https://epubs.siam.org/doi/10.1137/1.9780898718027.ch4> Higham, Accuracy and Stability of Numerical Algorithms (2nd ed., SIAM 2002), ch. 4 Summation: §4.2 recursive, pairwise and any-order bounds; §4.3 compensated summation


## duckdb-fsum-infinity: `fsum`, `kahan_sum`, `sumkahan` and `favg` at 2.0.1: Neumaier's summation; an infinity with finite values gives the infinity (NaN at 2.0.0)


Engine: duckdb 2.0.1; area: aggregates; status: no-finding; evidence: probe.


Verdict: At 2.0.1 `fsum` and `favg` (also `kahan_sum`, `sumkahan`) are Neumaier's summation, not classic Kahan; one kind of infinity with finite values gives that infinity, grouped and over a window, where 2.0.0 gave NaN once a finite value followed the infinity; both infinities still give NaN

The observation `sum-avg-infinities` (`engines/duckdb/replay/probes.json`) over a table of 9 rows: `fsum` and `favg` of a group of `+inf` and `1.0` give NaN at 2.0.0 and `inf` at 2.0.1 (DD-19); of `-inf` and `1.0`, NaN and `-inf`; the window frames `w1` to `w7` the same. `sum` and `avg` are unchanged (the infinity at both versions), `+inf` with `-inf` still gives NaN at every function, and finite groups are unchanged.

At 2.0.1 the summation is Neumaier's, not classic Kahan: DuckDB rewrote `KahanAddInternal` as TwoSum (each addition's exact rounding error accumulated in `err`), finishes with `summed - err` (`KahanFinalize`, the sum itself once it is infinite) and merges states by adding their errors. `fsum` of 1e100, 1.0 and -1e100 is 1.0, where classic Kahan gives 0.0. The core's `COMPENSATED` order is classic Kahan (`kahanSum`, ruling 313), which duckdb-kahan-sum backs at 2.0.0; no table allows Neumaier's sum, and none needs to, since sverify reaches these functions only as black boxes.

These are DuckDB's own functions, which sverify reaches only as black boxes (`python/src/sverify/black_box.py`, `engines/duckdb/Sverify/DuckDB/Boxes.lean`): their only law is `nonNull`, which a NaN and an infinity both meet, so no theorem about a plan that calls them changes, and no profile row reads them. The model's `AggFn.fsum` is not this function: it is written as DuckDB's `SUM`, which the probe shows unchanged. It supersedes `duckdb-kahan-sum` for 2.0.1: its infinite-input claim and its algorithm (both true at 2.0.0).

The reference: A black box is the engine's own function; Lean has no evaluator for an aggregate black box (`evalAgg` is `unevaluated`).

Constructs: `fsum`, `kahan_sum`, `sumkahan`, `favg`.

See: upstream ledger [DD-19](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/upstream-bugs.md#DD-19); issues [\#2045](https://github.com/AlexanderNenninger/substrait-lean/issues/2045); supersedes [duckdb-kahan-sum](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/duckdb-facts.md#duckdb-kahan-sum).

Provenance:

- 2026-11-20, probe, by session for \#2045 (found by `sverify_dev.canary drift`, \#2053), duckdb 2.0.0 and 2.0.1 Python packages
  - probe `sum-avg-infinities` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): At 2.0.1 `fsum` is Neumaier's summation, not classic Kahan: 1.0 here, where classic Kahan gives 0.0 and `sum` gives 0.0. DuckDB 2.0.1 rewrote `KahanAddInternal` as TwoSum (`err -= rounding`), finishes with `summed - err` (`KahanFinalize`) and merges states by adding their errors (#2827, ruling 313).
  - `SELECT fsum(x), sum(x) FROM (VALUES (1e100), (1.0), (-1e100)) t(x)` gives `[(1.0, 0.0)]` in [`engines/duckdb/probes/facts_2_0_1.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_2_0_1.py)
- 2026-11-29, source-reading, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): Read at tag v2.0.1 beside v2.0.0: the comment reads "Neumaier summation: the exact rounding error of each addition (TwoSum) is accumulated in err".
  - <https://github.com/duckdb/duckdb/blob/v2.0.1/extension/core_functions/include/core_functions/aggregate/sum_helpers.hpp> KahanAddInternal (Neumaier's TwoSum), KahanFinalize, KahanSumState::Combine


## duckdb-kahan-sum: `kahan_sum`, `fsum`, `sumkahan`, `favg`: classic Kahan at 2.0.0


Engine: duckdb 2.0.0; area: aggregates; status: open; evidence: engine_test.


Verdict: classic Kahan (not Neumaier); NaN with an infinite input at 2.0.0, superseded at 2.0.1 by duckdb-fsum-infinity (the infinity)

`kahan_sum` (also `fsum`, `sumkahan`) is classic Kahan summation, not Neumaier's. Merging a partial state Kahan-adds `other.value`, then `-other.err`. `favg` divides the Kahan sum by the count. This holds of 2.0.0, and backs `COMPENSATED` there; at 2.0.1 the functions are Neumaier's summation (duckdb-fsum-infinity, which supersedes this fact for 2.0.1).

An infinite input makes the compensation `inf - inf`, so `fsum` and `favg` of `[inf, 1]` are NaN, where `sum` is `inf` (duckdb-nonfinite-aggregates).

Order class: (a) Kahan's compensated summation per state, in the order values reach it; a constant run enters as one term fl(k·x) (`KahanAdd::AddConstant`, its product not compensated); partial states merge by two compensated steps (the other's sum, then its negated error), in the order threads finish. `favg` returns value/count − err/count. (b) Kahan: \|ŝ − s\| ≤ (2u + O(nu²)) Σ\|x_i\| (Higham §4.3); the merges are compensated steps over the partials' sums and errors, which keeps that form with n counting every step (not proved here); each constant run adds up to u·k\|x\|, so at most (3u + O(nu²)) Σ\|x_i\| in all, within \#85's bound for n ≥ 3. (c) The source below; duckdb-float-sum-order round 4 (`fsum` gave one result at 1, 2 and 8 threads where `sum` varied), test_kahan_sum.test (9007199254740994). (d) No order the Lean side names: a Kahan result need not be any tree sum. Four doubles −554628673.5322614, −5523426119.001462, 2.685058088631258, 34728.84084343375 give −6078020061.007821 by Kahan, while every tree sum of them is −6078020061.007822 or −6078020061.007823. Refining it needs a behaviour such as COMPENSATED or a bound-only order (any double within \#85's bound). `kahan_sum`, `fsum` and `favg` are DuckDB's own functions, so no `agg.fsum` row rests on this fact.

The docs are silent on the NaN of an infinite input: a docs gap. No upstream test pins it; it may change between versions.

The reference: `AggFn.fsum` is `floatSumCR` (D25): the exact sum of the doubles, rounded once to nearest with ties to even; a NaN, or `+∞` with `-∞`, gives NaN, and one kind of infinity gives it. NULL without values. An engine's own order of additions is within the plan's bound (`sum_order`, `StdModel.epsilon_sum_cr`).

Options: `sum_order`, `nonfinite_aggregates`.

Constructs: `kahan_sum`, `fsum`, `sumkahan`, `favg`.

See: issues [\#54](https://github.com/AlexanderNenninger/substrait-lean/issues/54), [\#85](https://github.com/AlexanderNenninger/substrait-lean/issues/85); superseded by [duckdb-fsum-infinity](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/duckdb-facts.md#duckdb-fsum-infinity).

Provenance:

- 2026-11-03, source-reading, by coordinator subagent of session local_974f7865 (aggregate-algorithms research): Read at tag v2.0.0 (commit d54cbbe3).
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/include/core_functions/aggregate/sum_helpers.hpp#L68-L73>
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/include/core_functions/aggregate/sum_helpers.hpp#L100-L104>
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/algebraic/avg.cpp#L200-L209>
- 2026-11-04, source-reading, by characterization pipeline round 5 (summation order classes): Read at tag v2.0.0 (commit d54cbbe3).

The counterexample is a scratch Python search over IEEE doubles (Kahan's loop against every bracketing of every order of the four values), outside the repository. - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/include/core_functions/aggregate/sum_helpers.hpp#L68-L73> KahanAddInternal - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/include/core_functions/aggregate/sum_helpers.hpp#L95-L104> KahanSumState::Combine - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/include/core_functions/aggregate/sum_helpers.hpp#L143-L153> KahanAdd: AddConstant adds `input * count` as one term - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/algebraic/avg.cpp#L40-L53> KahanAvgState::Combine - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/algebraic/avg.cpp#L200-L209> favg: value/count − err/count - <https://epubs.siam.org/doi/10.1137/1.9780898718027.ch4> Higham, Accuracy and Stability of Numerical Algorithms (2nd ed., SIAM 2002), ch. 4 Summation: §4.2 recursive, pairwise and any-order bounds; §4.3 compensated summation - 2026-11-04, docs, by characterization pipeline reverse pass - <https://duckdb.org/docs/2.0/sql/functions/aggregates> fsum, favg: Kahan Sum, affected by ordering; silent on the NaN of an infinite input - 2026-11-04, engine-test, by characterization pipeline reverse pass - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/test_kahan_sum.test#L5-L25> fsum, sumKahan, kahan_sum of 9007199254740992, 1, 1, 0 → 9007199254740994 - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/test_kahan_avg.test#L5-L15> favg of the same → 2251799813685248.5 - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/test_kahan_combine.test#L1-L50> state combines keep the compensation's sign: fsum(2^53, 1, 1) → 9007199254740994, favg → 3002399751580331.5; grouped and exported states; no test of an infinite input


## duckdb-minmax-zero-sign: `MIN` and `MAX` of floats: `-0.0` and `0.0` tie, and the last one read wins


Engine: duckdb 2.0.0; area: aggregates; status: decided; evidence: probe.


Verdict: the zeros compare equal; the sign of the result depends on the order of the rows

`min` and `max` of `FLOAT` and `DOUBLE` are the `float` and `double` instantiations of one template (`NumericMinMaxBase`). Each update is `Min::Operation(state, input)`, which for floats is `MinFloatingPoint`: a NaN is skipped, otherwise `right > left ? left : right`. When the state and the input compare equal, as `-0.0` and `0.0` do, the input replaces the state. `MaxFloatingPoint` is `left > right ? left : right` (a NaN wins), with the same rule for ties. Merging two partial states applies the same operation, the other state as the input.

So `MIN` over `0.0` and `-0.0` returns the zero read last, which depends on the order rows reach the aggregate and on how the parallel states merge. The sign is kept. A sort also treats the zeros as equal: `Radix::EncodeDouble` and `EncodeFloat` give both zeros the same key.

The group's `quantile_disc` and `median` were not read for this row.

Round 4 (probes): `min` and `max` of the rows 0.0, -0.0 are both `-0.0`, and of -0.0, 0.0 both `+0.0`, for DOUBLE and FLOAT: the zero read last wins. Over 1M rows the result was the last zero in table order at 1 and at 4 threads, in every run (10 to 20 each), so the merge order the source allows to vary did not show.

Round 5 (probes, \#1512): over a frame of both zeros, `min` and `max` also keep the zero read last, at 1 and at 4 threads (`minmax-zero-frames-*-threads`). `quantile_disc` of the rows 0.0, -0.0, 0.0, -0.0 gives `+0.0` at q = 0 and `-0.0` at q = 0.5 and 1: the zero at the picked position, whatever the thread count (`quantile-disc-zero-*-threads`).

The docs are silent on which of two equal zeros `min` and `max` return: a docs gap. No upstream test pins this; it may change between versions.

The reference: `zero_sign`: one zero (`ONE_ZERO`, \#89). D31 and D45 leave the zero of a group's `MIN`, `MAX` or `QUANTILE_DISC` open (`AggFn.Picks`); the reference still pins a window's, until D45's window amendment, and the writer prints a frame's value canonical, and sverify's SQL prints raw values (#1461): the model's `MIN` and `MAX` of `-0.0` are `-0.0`, DuckDB's too.

Options: `zero_sign`.

Rows of the choice tables: `agg.order` `zero_sign` (fp32, fp64).

Constructs: `min`, `max`.

See: issues [\#89](https://github.com/AlexanderNenninger/substrait-lean/issues/89).

Provenance:

- 2026-11-04, source-reading, by characterization pipeline round 2 (source; aggregates, windows, relations, temporal, nested, strings): Read at tag v2.0.0 (commit d54cbbe3).
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/aggregate/distributive/minmax.cpp#L36-L66> GetUnaryAggregate: FLOAT and DOUBLE instantiate the same template
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/aggregate/distributive/minmax.cpp#L94-L152> NumericMinMaxBase: Execute and Combine call REDUCE_OP::Operation(state, input)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/include/duckdb/common/operator/aggregate_operators.hpp#L19-L74> Min, Max; MinFloatingPoint, MaxFloatingPoint
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/include/duckdb/common/radix.hpp#L49-L56> EncodeFloat: both zeros one key
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/include/duckdb/common/radix.hpp#L103-L110> EncodeDouble: both zeros one key
- 2026-11-04, probe, by characterization pipeline round 4 (probes; duckdb 2.0.0, Python, macOS arm64): `python -m sverify_dev.probe --observations --write` runs each query on a fresh connection under `TimeZone = 'UTC'` (or its own setup) and records the rows or the error as they come; `tests/test_probe.py::test_observations_are_current` checks they are current. The 1M-row runs are a scratch script outside the harness, since their result may vary.
  - probe `minmax-zero-last-negative` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `minmax-zero-last-positive` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - `CREATE TABLE z AS SELECT CASE WHEN i % 2 = 0 THEN '0.0' ELSE '-0.0' END::DOUBLE d, CASE WHEN i % 2 = 0 THEN '0.0' ELSE '-0.0' END::FLOAT f FROM range(1000000) r(i); SELECT signbit(min(d)), signbit(max(d)), signbit(min(f)), signbit(max(f)) FROM z` gives `true, true, true, true in 10 runs each at threads = 1 and threads = 4`
  - `CREATE TABLE z AS SELECT CASE WHEN i < 500000 THEN '-0.0' ELSE '0.0' END::DOUBLE d, CASE WHEN i < 500000 THEN '-0.0' ELSE '0.0' END::FLOAT f FROM range(1000000) r(i); SELECT signbit(min(d)), signbit(max(d)), signbit(min(f)), signbit(max(f)) FROM z` gives `false, false, false, false in 20 runs each at threads = 1 and threads = 4, grouped or not`
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/functions/aggregates> min, max: silent on the sign of an equal zero; no upstream test either


## duckdb-mode-ties: `MODE`: ties go to the value seen first, in the order DuckDB reads the rows


Engine: duckdb 2.0.0; area: aggregates; status: decided; evidence: probe.


Verdict: ties are the engine's without ORDER BY; with one, the first in that order

`MODE(x)` counts each non-NULL value and keeps, of the most frequent, the one whose first row came first (`first_row`). Without an `ORDER BY` that is the order in which threads read and merge the rows, so ties depend on parallelism: on 3,000,000 rows alternating 5 and 3, starting with 5, `MODE(x)` gave 3. With `MODE(x ORDER BY …)` the rows arrive sorted, and the first of the tied values in that order wins: `MODE(x ORDER BY x)` is the smallest, `ORDER BY x DESC` the largest. `mode() WITHIN GROUP (ORDER BY x)` is the same. NULLs are skipped; no values give NULL. `-0.0` and `0.0` count as one value.

The docs are silent on the first-occurrence tie rule: a docs gap.

The reference: `AggFn.mode` (`modeOf`, \#53): the most frequent value, and of the values that tie, the first in the measure's sort order (rows that tie on it in list order). The parser refuses `MODE` without an order; Ibis's [mode()](../reference/sql.Dialect.md#sverify.sql.Dialect.mode) becomes `MODE(x ORDER BY x)`. `Rel.windowsTotal` reports a mode as the engine's choice unless the sort includes its argument's column or the group's and the order's columns contain a key.

Options: `tie_pick`, `tie_order`.

Rows of the choice tables: `agg.pick` `tie_pick` (any).

Constructs: [mode](../reference/sql.Dialect.md#sverify.sql.Dialect.mode).

See: issues [\#53](https://github.com/AlexanderNenninger/substrait-lean/issues/53).

Provenance:

- 2026-11-04, source-reading, by session for \#53 (exact quantiles, mode, arg_min), duckdb 2.0.0 Python package: Read at tag v2.0.0.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/holistic/mode.cpp#L340-L355>
- 2026-11-04, probe, by session for \#53 (exact quantiles, mode, arg_min), duckdb 2.0.0 Python package
  - `SELECT mode(x ORDER BY x), mode(x ORDER BY x DESC), mode(x ORDER BY i DESC), mode(x) FROM (SELECT CASE WHEN i % 2 = 0 THEN 5 ELSE 3 END AS x, i FROM range(3000000) t(i))` gives `3, 5, 3, 3`
  - `SELECT mode() WITHIN GROUP (ORDER BY x DESC), mode() WITHIN GROUP (ORDER BY x) FROM (VALUES (1), (3), (3), (1)) t(x)` gives `3, 1`
  - `SELECT mode(x ORDER BY y) FROM (VALUES (1, 2), (3, 1), (3, 3), (1, 0)) t(x, y)` gives `1`
  - `SELECT mode(x) FROM (VALUES (NULL), (NULL), (2)) t(x)` gives `2`
  - `SELECT mode(x) FROM (VALUES (0.0::DOUBLE), (-0.0::DOUBLE), (1.0), (1.0)) t(x)` gives `0.0`
  - test `python/tests/test_aggregate.py::test_quantiles_mode_and_arg_min_agree_with_duckdb`
- 2026-11-04, source-reading, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/holistic/mode.cpp#L377-L405> Execute records first_row as the state's own count; Combine keeps the min of two states' local positions, so parallel ties follow thread order
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/functions/aggregates> mode: affected by ordering; tie rule not stated
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/mode_rewrite.test#L26-L35> threads=4: mode(v ORDER BY ord) of tied 'z' (1), 'y' (2) → z; DESC → y
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/mode_rewrite.test#L48-L54> an unordered tie may return either candidate
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/mode_rewrite.test#L64-L74> ordered ties keep the first value under the full order (NULLS FIRST/LAST) → b, a, b
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 5 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-mode-ties


## duckdb-moments: kurtosis and skewness raise where a moment is out of range


Engine: duckdb 2.0.0; area: aggregates; status: decided; evidence: probe.


Verdict: decided: black-box aggregates that may raise

`kurtosis`, `kurtosis_pop` and `skewness` of DOUBLEs (integers convert) raise an Out of Range Error (`Kurtosis is out of range!`, `SKEW is out of range!`) for a group with an infinity or NaN, or a value whose fourth power (third, for `skewness`) overflows: from about 1e77 for the kurtoses (1e76 passes, 1e77 raises) and later for `skewness` (1e100 passes, 1e300 raises).

`kurtosis` (of a sample) is NULL for fewer than 4 values, `skewness` for fewer than 3, `kurtosis_pop` for fewer than 2, and all three for values that are all equal. `kurtosis_pop` of 2 values can be -2.0 (1.0 and 2.0), of 3 values -1.5. (Corrected 2026-11-04: this said `kurtosis_pop` is NULL for fewer than 3 values.)

`sem` does not raise: it is NaN for an infinity or NaN, `inf` where the variance overflows, and `0.0` for one value or equal values.

The docs are silent on the raises, the NULL thresholds and zero variance: a docs gap. No upstream test pins the raise on a NaN or infinite input; it may change between versions.

The reference: Each is a black box (#326). Aggregates in the table may raise now (`Aggregate.raises`): [verify](../reference/verify.md#sverify.verify) reports a domain error for the three moments, on the groups `rawAggRaises` decides, as it does for a variance of an infinity (`AggFn.makesNan`). `sem` is not NULL over values and at least `+0.0`.

Options: `raise_set`, `nonfinite_aggregates`.

Constructs: `kurtosis`, `kurtosis_pop`, `skewness`, `sem`.

See: issues [\#326](https://github.com/AlexanderNenninger/substrait-lean/issues/326).

Provenance:

- 2026-11-04, probe, by Claude session for \#326 (duckdb 2.0.0, Python)
  - `SELECT kurtosis(x), kurtosis_pop(x), skewness(x), sem(x) FROM (VALUES (1.0::DOUBLE), ('inf'::DOUBLE), (2), (3), (4)) t(x)` gives `Out of Range Error: Kurtosis is out of range!`
  - `SELECT skewness(x) FROM (VALUES (1.0::DOUBLE), ('inf'::DOUBLE), (2), (3), (4)) t(x)` gives `Out of Range Error: SKEW is out of range!`
  - `SELECT kurtosis(x) FROM (VALUES (1e76::DOUBLE), (-1e76), (2.0), (3.0), (4.0)) t(x); SELECT kurtosis(x) FROM (VALUES (1e77::DOUBLE), (-1e77), (2.0), (3.0), (4.0)) t(x)` gives `a double; Out of Range Error`
  - `SELECT skewness(x) FROM (VALUES (1e100::DOUBLE), (-1e100), (2.0), (3.0), (4.0)) t(x); SELECT skewness(x) FROM (VALUES (1e300::DOUBLE), (-1e300), (2), (3), (4)) t(x)` gives `a double; Out of Range Error: SKEW is out of range!`
  - `SELECT kurtosis(x), kurtosis_pop(x), skewness(x), sem(x) FROM (VALUES (1), (2), (3)) t(x)` gives `NULL, -1.5, 0.0, 0.47140452079103173`
  - `SELECT kurtosis(x), kurtosis_pop(x), skewness(x), sem(x) FROM (VALUES (1), (1), (1), (1), (1)) t(x)` gives `NULL, NULL, NULL, 0.0`
  - `SELECT sem(x) FROM (VALUES (1.0::DOUBLE), ('inf'::DOUBLE), (2), (3), (4)) t(x); SELECT sem(x) FROM (VALUES (1e300::DOUBLE), (-1e300), (2)) t(x)` gives `NaN; inf`
  - test `python/tests/test_black_box.py::test_statistics_keep_their_laws_on_random_data`
- 2026-11-04, source-reading, by characterization pipeline reverse pass: Corrected the description: `kurtosis_pop` is NULL for fewer than 2 values (n ≤ 1), not fewer than 3.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/distributive/kurtosis.cpp#L88-L114> NULL for n \<= 1 (kurtosis_pop) or n \<= 3 (kurtosis) or M2 \<= 0; raises 'Kurtosis is out of range!' on a non-finite result
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/distributive/skew.cpp#L73-L90> NULL for n \<= 2 or M2 \<= 0; raises 'SKEW is out of range!' on a non-finite result
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/functions/aggregates> kurtosis, kurtosis_pop, skewness, sem: definitions only; silent on raises and NULL thresholds
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/test_kurtosis.test#L24-L38> constant input → NULL; 2e304 … 2e307 → error
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/test_kurtosis.test#L73-L76> kurtosis_pop of 1.0, 2.0 → -2.0: two values are enough
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/test_skewness.test#L24-L39> constant → NULL; -2e307, 0, 2e307 → error
- 2026-11-04, probe, by characterization pipeline reverse pass
  - `select kurtosis_pop(x), skewness(x), kurtosis(x) from (values (1.0::double),(2.0)) t(x)` gives `(-2.0, None, None) on duckdb 2.0.0 (Python, macOS arm64)`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 8 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-moments


## duckdb-nonfinite-aggregates: ±inf in variance, correlation and Kahan sums


Engine: duckdb 2.0.0; area: aggregates; status: decided; evidence: probe.


Verdict: NaN, no error (since 2.0)

Any ±inf input makes `var_*`, `stddev_*` and `corr` NaN: the update computes `inf - inf`. `fsum` and `favg` of `[inf, 1]` are NaN, while `sum` and `avg` are `inf`.

One value: `var_samp` is NULL, `var_pop` 0, `corr(x, x)` NaN.

The docs are silent on NaN and infinity in every aggregate: a docs gap. No upstream test pins `fsum` and `favg` of `[inf, 1]`; it may change between versions.

`COVAR_*` follow the same rule: a NaN or ±inf on either side, or two equal infinities, make every moment NaN, without an error.

`nan_creation` of `sum` and `avg` of doubles (#341): `+inf` with `-inf` gives NaN, ungrouped, grouped and over a framed window; one kind of infinity with finite values gives that infinity; no error. A framed window sums each frame anew: a frame holding `-inf` and 1 after a frame that held `inf` and `-inf` is `-inf`, so no frame's NaN reaches the next. `fsum` and `favg` give NaN once a finite value follows an infinity, so their result depends on the order (`fsum` of 1, `inf` is `inf`, of `inf`, 1 NaN), and `favg` of one `inf` alone is NaN where `fsum` of it is `inf` (Kahan's error term `inf - inf`).

`quantile_cont` and `median` over values holding both `-inf` and `+inf` give NaN at a fraction between the two infinite neighbours: the NaN is `nan_creation`'s (the reference raises, D37).

The reference: `AggFn.var` and `AggFn.corr` of the same rows; the reference's handling of ±inf in these aggregates is part of \#85. `nan_creation` is [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) in the reference: a variance, covariance or correlation of an infinity, and a double `SUM` or `AVG` (grouped or over a window frame) of `+∞` and `-∞` is a domain error (D37, \#257); `Profile.duckdb` has `NAN`, and \#341 states DuckDB's NaN in the DuckDB lift.

Options: `nonfinite_aggregates`, `nan_creation`.

Rows of the choice tables: `agg.var` `nan_creation` (fp64); `agg.stat` `nan_creation` (fp64); `agg.fsum` `nan_creation` (fp64); `agg.quant` `nan_creation` (fp64; evidence probe).

Constructs: `var_samp`, `stddev_samp`, `corr`, `sum`, `fsum`, `favg`, `avg`, `sum OVER`, `avg OVER`, `fsum OVER`, `favg OVER`.

See: upstream ledger [ST-3](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/spec-gaps.md#ST-3), [ST-5](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/spec-gaps.md#ST-5); issues [\#54](https://github.com/AlexanderNenninger/substrait-lean/issues/54), [\#85](https://github.com/AlexanderNenninger/substrait-lean/issues/85).

Provenance:

- 2026-11-03, source-reading, by coordinator subagent of session local_974f7865 (aggregate-algorithms research): Read at tag v2.0.0 (commit d54cbbe3). Why the result is NaN, read from the update.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/include/core_functions/aggregate/algebraic/stddev.hpp#L31-L41>
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/include/core_functions/aggregate/sum_helpers.hpp#L68-L73>
- 2026-11-03, manual-repro, by the coordinator's subagent, and this session again, in python/'s DuckDB 2.0.0
  - `SELECT var_samp(x), stddev_samp(x), corr(x, x) FROM (VALUES ('inf'::DOUBLE), (1.0), (2.0)) t(x)` gives `nan, nan, nan`
  - `SELECT sum(x), fsum(x), favg(x), avg(x) FROM (VALUES ('inf'::DOUBLE), (1.0)) t(x)` gives `inf, nan, nan, inf`
  - `SELECT var_samp(x), var_pop(x), corr(x, x) FROM (VALUES (1.0::DOUBLE)) t(x)` gives `NULL, 0.0, nan`
- 2026-11-04, engine-test, by characterization pipeline round 3 (engine tests; aggregates, windows, relations, temporal, nested, strings, execution): Read at tag v2.0.0 (commit d54cbbe3); the tests were not run. Confirms the probes: ±inf makes the variance NaN, a variance past `DBL_MAX` is `inf`, and `corr` of one pair or a constant side is NaN.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/test_stddev.test#L147-L182> var_samp, var_pop, stddev of 1e301, -1e301 → inf; of (1.0/0.0, 2.0) or (-1.0/0.0, 2.0) → nan; the test calls both IEEE-754 compliant
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/test_corr.test#L15-L18> corr(1, 1) → NAN
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/test_corr.test#L52-L60> corr(a, b) and corr(b, a) of (1e301, 0), (-1e301, 0) → nan
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/test_covar.test#L40-L47> COVAR_SAMP of one pair → NULL
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/functions/aggregates> no aggregate's entry mentions NaN or infinity; fsum/favg of \[inf, 1\] has no upstream test
- 2026-11-07, probe, by sverify_dev.probe_statistics (statistics evidence session for \#918 Part B and D30), duckdb 2.0.0, Python, macOS arm64: x = 1, NaN, 2 (and 1, inf, 2; 1, -inf, 2; inf, inf) with y = 1, 2, 3.
  - in [`python/tools/sverify_dev/probe_statistics.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/probe_statistics.py)
  - `SELECT var_samp(x) AS var_samp, var_pop(x) AS var_pop, stddev_samp(x) AS stddev_samp, stddev_pop(x) AS stddev_pop, covar_samp(x, y) AS covar_samp, covar_pop(x, y) AS covar_pop, corr(x, y) AS corr FROM (VALUES (CAST(1.0 AS DOUBLE), CAST(1.0 AS DOUBLE)), (CAST('NaN' AS DOUBLE), CAST(2.0 AS DOUBLE)), (CAST(2.0 AS DOUBLE), CAST(3.0 AS DOUBLE))) AS t(x, y)` gives `var_*, stddev_*, covar_*, corr: NaN`
  - `SELECT var_samp(x) AS var_samp, var_pop(x) AS var_pop, stddev_samp(x) AS stddev_samp, stddev_pop(x) AS stddev_pop, covar_samp(x, y) AS covar_samp, covar_pop(x, y) AS covar_pop, corr(x, y) AS corr FROM (VALUES (CAST(1.0 AS DOUBLE), CAST(1.0 AS DOUBLE)), (CAST('-Infinity' AS DOUBLE), CAST(2.0 AS DOUBLE)), (CAST(2.0 AS DOUBLE), CAST(3.0 AS DOUBLE))) AS t(x, y)` gives `var_*, stddev_*, covar_*, corr: NaN`
  - `SELECT var_samp(x) AS var_samp, var_pop(x) AS var_pop, stddev_samp(x) AS stddev_samp, stddev_pop(x) AS stddev_pop, covar_samp(x, y) AS covar_samp, covar_pop(x, y) AS covar_pop, corr(x, y) AS corr FROM (VALUES (CAST('Infinity' AS DOUBLE), CAST(1.0 AS DOUBLE)), (CAST('Infinity' AS DOUBLE), CAST(2.0 AS DOUBLE))) AS t(x, y)` gives `var_*, stddev_*, covar_*, corr: NaN (inf, inf too)`
- 2026-11-08, probe, by sverify_dev.probe -observations (session for \#341's first step), duckdb 2.0.0, Python, macOS arm64: Every query on a fresh connection under `TimeZone = 'UTC'`, at the default threads; the NaN does not depend on the order of the additions. `fsum` of {1, inf} (row 4) is `inf` and of {inf, 1} (row 5) NaN: Kahan's compensation meets `inf - inf` only when a finite value follows the infinity.
  - probe `sum-avg-infinities` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - `SELECT sum(x), avg(x), fsum(x), favg(x) FROM t -- x = inf, -inf, 1, inf, 1, -inf, 1, 1, 2` gives `nan, nan, nan, nan`
  - `SELECT g, sum(x), avg(x), fsum(x), favg(x) FROM t GROUP BY g -- both: inf, -inf, 1; pos: inf, 1; neg: -inf, 1; finite: 1, 2` gives `both: nan, nan, nan, nan; pos: inf, inf, nan, nan; neg: -inf, -inf, nan, nan; finite: 3.0, 1.5, 3.0, 1.5`
  - `SELECT i, sum(x) OVER w, avg(x) OVER w, fsum(x) OVER w, favg(x) OVER w FROM t WINDOW w AS (ORDER BY i ROWS BETWEEN 1 PRECEDING AND CURRENT ROW)` gives `1 {inf}: inf, inf, inf, nan; 2 {inf, -inf}: nan, nan, nan, nan; 3 {-inf, 1}: -inf, -inf, nan, nan; 4 {1, inf}: inf, inf, inf, nan; 5 {inf, 1}: inf, inf, nan, nan; 6 {1, -inf}: -inf, -inf, -inf, nan; 7 {-inf, 1}: -inf, -inf, nan, nan; 8 {1, 1}: 2.0, 1.0, 2.0, 1.0; 9 {1, 2}: 3.0, 1.5, 3.0, 1.5`
- 2026-11-08, engine-test, by session for \#341's first step: Read at tag v2.0.0; the test was not run. It sums `+inf` and `-inf` only together with NaN inputs, so `inf + -inf` alone rests on the probe above.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/types/float/nan_aggregate.test#L21-L34> FLOAT and DOUBLE, ungrouped: sum of the positive infinities → inf, of the negative ones → -inf, of inf, inf, -inf, nan, nan, -inf → nan
- 2026-11-15, manual-repro, by session optimistic-hopper-2d1785 (±∞ aggregate cleanup, PR 2), probe scripts pq.py, pq2.py (Polars), spq3.py (Spark on homelab-run)
  - DuckDB 2.0.0 (duckdb Python 2.0.0): `quantile_cont(x, p)` of \[-inf, +inf\] at p = 0.25, 0.5, 0.75 is NaN (-inf at 0.0, +inf at 1.0); of \[-inf, 1\] it is -inf at 0.25, 0.5, 0.75 and 1 at 1.0; of \[-inf, 1, +inf\]: -inf, 1, +inf at 0.25, 0.5, 0.75; of \[1, +inf\]: +inf. The interpolation `lo·(1 − w) + hi·w` makes a NaN only where both neighbours are infinite and opposite.
- 2026-11-20, probe, by session for \#2045, duckdb 2.0.0 and 2.0.1 Python packages: The claims the `nan_creation` row reads (`Tables.lean`): the moments, `corr`, `covar_*`, the quantiles and `median` give NaN or the infinity without an error, and `sum` and `avg` give the infinity of one kind and NaN for both. They hold at 2.0.0 and 2.0.1; `fsum` and `favg`, which the fact also described, changed and are `duckdb-fsum-infinity`.
  - `SELECT sum(x), avg(x), var_pop(x), var_samp(x), stddev_pop(x), stddev_samp(x), covar_pop(x,y), covar_samp(x,y), corr(x,y), regr_slope(y,x), quantile_cont(x,0.5), median(x), quantile_disc(x,0.5), min(x), max(x) FROM (VALUES …)` 8 groups ({inf,1}, {-inf,1}, {inf,-inf}, {inf,inf}, {nan,1}, {inf}, {1,2}, {inf,-inf,1}), 25 functions: every result is the same at 2.0.0 and 2.0.1 except `fsum` and `favg` (`duckdb-fsum-infinity`)
  - test `python/tests/test_characterization_findings.py::test_nonfinite_aggregates_give_nan_or_the_infinity_without_error`


## duckdb-quantile-cont-interpolation: `QUANTILE_CONT`: `lo·(1−d) + hi·d` in doubles, NaN between -inf and +inf


Engine: duckdb 2.0.0; area: aggregates; status: shimmed; evidence: probe.


Verdict: between the neighbours up to rounding; NaN between -inf and +inf; the written SQL clamps

`QUANTILE_CONT(x, q)` of `n` values computes `RN = (n − 1)·q` in doubles, takes the values `lo` and `hi` at positions `⌊RN⌋` and `⌈RN⌉` in order, and gives `lo` where they are one position, else, for a DOUBLE, `lo·(1 − d) + hi·d` with `d = RN − ⌊RN⌋`. Integers are cast to DOUBLE first and the result is a DOUBLE; DATE gives a TIMESTAMP. FLOAT and DECIMAL take DuckDB's generic interpolation, `lo + (hi − lo)·d` in doubles, cast back to the argument's type with a `static_cast`: FLOAT stays FLOAT, with another formula than DOUBLE's (and `hi − lo` can overflow), and a DECIMAL result truncates toward zero, where DuckDB's DECIMAL casts round half away from zero: `median` of 1.5 and 1.6 as DECIMAL(2,1) is 1.5, `quantile_cont` of -0.05 and 0.00 as DECIMAL(4,2) at 0.5 is -0.02, and DuckDB's own test gives 24.7 for 24.75. (Corrected 2026-11-04: this said each type is interpolated in its own type by DOUBLE's formula.) `MEDIAN` of a number is `QUANTILE_CONT(x, 0.5)`.

The interpolation rounds: of neighbours that are equal it can give a double an ulp away from them, so the result can lie just outside \[lo, hi\]. Between -inf and +inf it is NaN (`-inf·(1 − d) + inf·d`); next to a NaN it is NaN. Large neighbours do not overflow (`-1.5e308` and `1.5e308` give `0.0`), since each is scaled before the sum. Since `RN` is a double, a fraction `q` whose exact position `(n − 1)·q` is whole can give a double position just off it (`n = 26`, `q = 0.28`: 7.000000000000001). DuckDB then interpolates toward the next neighbour with a weight near 1e-15, so with the neighbours 1.0 and 1e300 it gives 8.9e284 where the exact position holds 1.0: of the `n < 2000`, `q = 0.01` to `0.99` with a whole exact position (8301), the double lands above it in 290 and below it in 98. `quantile_disc` gives the value at the position in each.

The docs are silent on the formula per type and on the DECIMAL truncation: a docs gap. No upstream test pins the overshoot between equal neighbours, ±inf neighbours or large neighbours; it may change between versions.

Probed: the DOUBLE interpolation is computed in doubles as `fma(lo, 1 − d, hi·d)`, the source's formula with its last multiply-add fused by the compiler, in the macOS arm64 and Linux x86_64 wheels alike: of 0.4 and 1.697 at 0.3 it is 0.7891, where the unfused formula gives 0.7890999999999999. It is not the exact interpolation rounded once: of 188 random pairs, 30 differ from it by an ulp. `quantile_interp`'s `LINEAR` is therefore linear between the neighbours in doubles, within a few ulps of the interval where the position is exact (see above for where it is not); sverify's choice leaves the rounding open (`BETWEEN` in the reference).

`lo·(1 − w) + hi·w` has a NaN only where both neighbours are infinite and opposite, which is `nan_creation`'s (D37); DuckDB's behaviour stays `LINEAR` (duckdb-nonfinite-aggregates).

Where the lower neighbour is the group's first value (`RN < 1`), the weight `1 − d` rounds and the result can leave the neighbours by an ulp: of 30000 groups `[c, c + k ulps, 4c]` (`k` = 0, 1; `q` from 0.05 to 0.49), the raw result is below `lo` in 178 and above `hi` in 171. The written plan's clamp to `[MIN(x), MAX(x)]` does not act when `hi` is below the maximum: the clamped result is outside `[lo, hi]` in 171. A group of two equal values `[c, c]`, whose neighbours are the minimum and the maximum, is the part the clamp repairs (0.43021727930404396 at 0.3 gives 0.4302172793040439 raw: 506 of 120000 in a wider sweep). With the lower neighbour at position 1 or later `1 − d` is exact, and no escape was found in sampled groups; this is sampling, not a proof. The fix is in \#900: `quantile_disc` at a whole exact position, `LEAST(clamp, min(x, 2)[2])` where the lower neighbour is first.

The written plan guards both escapes in exact integer arithmetic on `COUNT(x)` and the decimal `q` (`num/den` reduced; a dyadic `q` needs no guard, its double position is exact). With `n = COUNT(x)`, `P = (n − 1)·q`, `r = ((n − 1)·num) mod den` and `d = min(r, den − r)`: where `d·2⁵¹ ≤ (n − 1)·den` (the band, whole positions included) the engine's double position is within `(n − 1)·2⁻⁵¹` of `P`, its pair of positions holds the nearest whole position `m`, and the plan takes `quantile_disc(x, q ± 10⁻¹⁵)` (plus below `1/2`, minus above), whose index `max(1, ⌈n·q'⌉) − 1` is `m` for `n ≤ 10¹⁴`; the index is read from `QuantileInterpolator<true>::Index` at tag v2.0.0 (`quantile_sort_tree.hpp`): for a decimal `q` it is `max(1, n − ⌊(n·scaling − n·integral)/scaling⌋) − 1` in HUGEINT, exactly `⌈n·q⌉ − 1` (5,681 probed cases at scales 1 to 30, grouped and windowed with `OVER ()`, none differ). Outside the band the floor and ceiling of the double position are the exact ones (`⌊P⌋`, `⌊P⌋ + 1`) and the clamp keeps the result between the neighbours; where `(n − 1)·num < den` (the lower neighbour is the first value) it also takes `LEAST(clamp, min(x, 2)[2])`. In the band, neighbours `−inf` and `+inf` at a fractional position (`r ≠ 0`, `COUNT(x = -inf) = ⌊P⌋ + 1 = COUNT(x < inf)`, some `+inf`) raise `domain`, where the engine's `quantile_disc` returns `+inf`. The writer refuses at write time a fraction of more than 21 decimals (keeping every product within HUGEINT), and raises where `n − 1 ≥ 10¹⁴` (`quantile count beyond 10^14`), also with the guards off: an engine limit with no possible witness. A dyadic `q` is exempt (#900).

DuckDB's double for a decimal `q` is the nearest double (`float(q)`) at scales 2 to 38: of 36,000 random fractions none differs, 7,967 of them with a numerator of 2^53 or more; `quantile_interp`'s `LINEAR` reads `q` through `ofDecimal` on that evidence. Raw `quantile_cont` against the neighbours of the double position, over 190,880 groups (`n` from 2 to 51, 159 fractions, neighbours 0, 1, 2 and 5 ulps apart, seven magnitudes): where the lower neighbour is the first value (60,640 groups), 261 results lie an ulp above `hi` and 200 an ulp below `lo`, none further; where it is later (130,240 groups), none lies outside. `contLinearExtra` admits an ulp past either neighbour at every position, the over-approximation of sampling that found none later.

Probed (2026-11-20): `QUANTILE_CONT` of a DECIMAL(18,0) column holding 900719925474099301 and 900719925474099303 returns 900719925474099328 at q = 0.5 and at q = 0.3, a value outside both inputs: the interpolation runs in doubles, which hold integers exactly only up to 2^53, so an int64-backed DECIMAL above that leaves its neighbours (DD-13). The result type is the argument's (DECIMAL(21,2) stays DECIMAL(21,2)). A DECIMAL(21,2) pair at 9007199254740993.01 and .03 stays inside the neighbours at the two fractions tried.

The reference: `AggFn.quantile true num scale` (`contValue`, \#53): for the exact `q = num / 10^scale`, the doubles at positions `⌊(n−1)·q⌋` and `⌈(n−1)·q⌉` in order; the one value where they coincide, else DuckDB's `lo·(1 − d) + hi·d` kept between `lo` and `hi` (`interpolate`). The reference allows any double between the two neighbours (`contAllowed`, `AggFn.Allowed`), so contracts know the result lies within the argument's range. Integers are converted to doubles first; DECIMAL, DATE and TIMESTAMP arguments are refused.

DuckDB differs from the reference where its rounding leaves \[lo, hi\], at a whole exact position that the double `RN` misses, and between -inf and +inf: there DuckDB gives NaN and the reference raises (a NaN created from numbers, `AggFn.makesNan`, D21; before, the reference kept +inf, \#561). The DuckDB writer clamps its `QUANTILE_CONT` to `[MIN(x), MAX(x)]`, which does not act at a missed whole position or where the upper neighbour is below the maximum (#900), and raises where the interpolation is NaN and no value is.

Options: `quantile_interp`.

Rows of the choice tables: `agg.quant` `quantile_interp` (i64, fp64, decimal).

Constructs: `quantile_cont`, `median`.

See: upstream ledger [DD-13](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/upstream-bugs.md#DD-13); issues [\#53](https://github.com/AlexanderNenninger/substrait-lean/issues/53), [\#85](https://github.com/AlexanderNenninger/substrait-lean/issues/85).

Provenance:

- 2026-11-04, source-reading, by session for \#53 (exact quantiles, mode, arg_min), duckdb 2.0.0 Python package: Read at tag v2.0.0.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/include/core_functions/aggregate/quantile_sort_tree.hpp#L168-L220>
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/arithmetic.cpp#L1475-L1478>
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/include/duckdb/common/operator/interpolate.hpp#L18-L24>
- 2026-11-04, probe, by session for \#53 (exact quantiles, mode, arg_min), duckdb 2.0.0 Python package
  - `SELECT median(x), typeof(median(x)) FROM (VALUES (1), (2), (3), (4)) t(x)` gives `2.5, DOUBLE`
  - `SELECT quantile_cont(x, 0.25), quantile_cont(x, 0.1) FROM (VALUES (1.0::DOUBLE), (2.0), (4.0), (8.0)) t(x)` gives `1.75, 1.3`
  - `SELECT quantile_cont(x, 0.5) FROM (VALUES ('-inf'::DOUBLE), ('inf'::DOUBLE)) t(x)` gives `nan`
  - `SELECT quantile_cont(x, 0.5), quantile_cont(x, 0.25) FROM (VALUES (-1.5e308::DOUBLE), (1.5e308::DOUBLE)) t(x)` gives `0.0, -7.5e+307`
  - `SELECT quantile_cont(x, 0.5) FROM (VALUES (1.0::DOUBLE), ('nan'::DOUBLE)) t(x)` gives `nan`
  - `SELECT quantile_cont(x, 0.5) FROM (VALUES (1::BIGINT), (9223372036854775807)) t(x)` gives `4.611686018427388e+18`
  - `SELECT typeof(quantile_cont(x, 0.5)) FROM (VALUES (1.5::DECIMAL(10, 2))) t(x)` gives `DECIMAL(10,2)`
  - `SELECT quantile_cont(x, 0.5), typeof(quantile_cont(x, 0.5)) FROM (VALUES (DATE '2020-01-01'), (DATE '2020-01-04')) t(x)` gives `2020-01-02 12:00:00, TIMESTAMP`
  - test `python/tests/test_aggregate.py::test_quantile_cont_between_infinities_stays_between_them`
- 2026-11-04, source-reading, by characterization pipeline reverse pass: Corrected the description: only DOUBLE interpolates as `lo·(1 − d) + hi·d`; FLOAT and DECIMAL use `lo + (hi − lo)·d` and a cast back, so a DECIMAL result truncates toward zero.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/include/duckdb/common/operator/interpolate.hpp#L18-L39> generic interpolation lo + (hi - lo) \* d in double, LossyNumericCast back; only double, time, timestamp, hugeint, uhugeint and interval are specialised, so FLOAT and DECIMAL take the generic one
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/include/duckdb/common/numeric_utils.hpp#L142-L144> LossyNumericCast is static_cast: a DECIMAL's interpolated unscaled value truncates toward zero
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/functions/aggregates> quantile_cont: Hyndman & Fan type 7; median: even counts averaged; silent on rounding and DECIMAL truncation
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/test_quantile_cont.test#L68-L76> DECIMAL(p,1) quantiles of 0..99 at 0.25, 0.5, 0.75 → 24.7, 49.5, 74.2: truncation of 24.75 and 74.25
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/test_median.test#L22-L40> median of 0..9999 (BIGINT, FLOAT, DOUBLE) → 4999.5
- 2026-11-04, probe, by characterization pipeline reverse pass
  - `select quantile_cont(x, 0.5) from (values (-0.05::decimal(4,2)),(0.0::decimal(4,2))) t(x); select median(x) from (values (1.5::decimal(2,1)),(1.6::decimal(2,1))) t(x)` gives `-0.02; 1.5 (duckdb 2.0.0, macOS arm64)`
- 2026-11-07, probe, by sverify_dev.probe_statistics (statistics evidence session for \#918 Part B and D30), duckdb 2.0.0, Python, macOS arm64 and Linux x86_64 (homelab): The source's `lo * (1.0 - d) + hi * d` (arithmetic.cpp#L1475-L1478) is contracted by the compiler into one fused multiply-add in both wheels.
  - in [`python/tools/sverify_dev/probe_statistics.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/probe_statistics.py)
  - `SELECT percentile_cont(0.3) WITHIN GROUP (ORDER BY x) AS q FROM (VALUES (CAST(0.4 AS DOUBLE)), (CAST(1.697 AS DOUBLE))) AS t(x)` gives `0.7891 on both platforms; lo·(1 − d) + hi·d in plain doubles is 0.7890999999999999, lo + (hi − lo)·d 0.7891000000000001`
  - 188 random pairs (3 decimals in \[0, 10\], p in 0.1, 0.3, 0.7, 0.9): every result equals fma(lo, 1 − d, hi·d), on both platforms; 30 of them differ from lo·(1 − d) + hi·d in plain doubles, 30 from the exact interpolation rounded once
- 2026-11-15, manual-repro, by session optimistic-hopper-2d1785 (±∞ aggregate cleanup, PR 2), probe scripts pq.py, pq2.py (Polars), spq3.py (Spark on homelab-run)
  - DuckDB 2.0.0 (duckdb Python 2.0.0): `quantile_cont(x, p)` of \[-inf, +inf\] at p = 0.25, 0.5, 0.75 is NaN (-inf at 0.0, +inf at 1.0); of \[-inf, 1\] it is -inf at 0.25, 0.5, 0.75 and 1 at 1.0; of \[-inf, 1, +inf\]: -inf, 1, +inf at 0.25, 0.5, 0.75; of \[1, +inf\]: +inf. The interpolation `lo·(1 − w) + hi·w` makes a NaN only where both neighbours are infinite and opposite.
- 2026-11-16, manual-repro, by session optimistic-hopper-2d1785 (probes from the orchestrator's backlog), scripts ov.py, dq.py, dq2.py, dq3.py, dq4.py, spo.py
  - DuckDB 2.0.0: `quantile_cont(x, p)` against `[lo, hi]` of its neighbours, and against `greatest(least(quantile_cont(x, p), max(x)), min(x))`: two equal values, p in {0.1, 0.3, 0.5, 0.7, 0.9, 0.37}: raw outside in 82 of 3000, clamped 0; interior neighbours (n = 4, 5, 7, 11; k = 0, 1, 2, 5 ulps): 0 outside of 6000, raw and clamped. The `n = 3` runs with a neighbour at an extreme were a weaker sample than the first-position probe below, which found escapes.
- 2026-11-16, manual-repro, by session optimistic-hopper-2d1785 (#1476 review: rulings 4.3 and 5.5), the probe scripts of the review rerun against DuckDB 2.0.0 and Polars 2.1.0
  - DuckDB 2.0.0, `SET threads=1`: (A) `n` in 2..1999, `q` = 0.01..0.99: 8301 whole exact positions, the double `(n − 1)·q` above it in 290 and below it in 98; n = 26, q = 0.28, group 1.0 up to the position then 1e300: model 1.0, raw and clamped 8.881784197001253e+284, `quantile_disc` 1.0; n = 51, q = 0.58, same shape: raw −3.552713678800501e+285; x = i: raw 7.000000000000001 (n = 26, q = 0.28) and 28.999999999999996 (n = 51, q = 0.58). (B) 30000 groups `[c, c + k ulps, 4c]` (k = 0, 1; 1500 groups per q for q in 0.05, 0.1, 0.15, 0.2, 0.3, 0.33, 0.37, 0.4, 0.45, 0.49; c uniform in 0.1 to 10 times 1e-300, 1e-5, 1, 1e7 or 1e300; seed 20261116): raw below `lo` 178, above `hi` 171, clamped outside `[lo, hi]` 171. The guarded form (`quantile_disc` at a whole exact position, else the clamp, `LEAST(clamp, min(x, 2)[2])` where the lower neighbour is first): 0 of 8301 differ from the value at the position, 0 of 30000 outside `[lo, hi]`.
- 2026-11-16, manual-repro, by session optimistic-hopper-2d1785 (probe dq.py)
  - DuckDB 2.0.0: `quantile_cont(x, p)` of two values `[lo, hi]` with `hi` 0 to 10 ulps above `lo` (20000 random `lo` of magnitudes 1e-300 to 1e300, `p` in {0.1, 0.3, 0.5, 0.7, 0.9, 0.37}, 120000 queries): the raw result is outside `[lo, hi]` in 506; with `lo = hi` and p = 0.3: 0.43021727930404396 gives 0.4302172793040439. A group of two equal values is the case the clamp repairs.
- 2026-11-16, source-reading, by session optimistic-hopper-2d1785 (#900 fix)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/include/core_functions/aggregate/quantile_sort_tree.hpp#L227-L249>
- 2026-11-16, manual-repro, by session optimistic-hopper-2d1785 (#900 fix), python/tests/test_duckdb_quantile_900.py
  - DuckDB 2.0.0, the written SQL of `DuckDBDialect.quantile` against the model's neighbours: the 388 (n, q) of n \< 2000, q = 0.01..0.99 whose exact position is whole and whose double is not: the written value is the model's (1.0 on the 1.0-then-1e300 step, the position's value on a ramp) in all 388; groups `[c, c + k ulps, 4c]` (k = 0, 1; q from 0.05 to 0.49, 6000 groups): inside \[lo, hi\] in all; Hypothesis groups of 2 to 40 values at q = 0.01..0.99: inside the neighbours.
- 2026-11-17, probe, by session optimistic-hopper-2d1785 (#1530), from Fable's probes (ruling-1530-linear-restated.md), rerun
  - in [`engines/duckdb/probes/quantile_double_q.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/quantile_double_q.py) DuckDB 2.0.0, laptop, sampling: the nearest-double reading of a decimal q (scales 2 to 38, 0 differ), and raw quantile_cont against the double position's neighbours (190,880 groups: first-lower 261 an ulp above hi and 200 an ulp below lo, later-lower 0 outside).
  - in [`engines/duckdb/probes/quantile_double_q_wide.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/quantile_double_q_wide.py) Rerun.
  - in [`engines/duckdb/probes/quantile_linear_neighbours.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/quantile_linear_neighbours.py) Rerun.
- 2026-11-17, probe, by worker 3 for \#900, from Fable's probe (duckdb 2.0.0 Python package): the index of quantile_disc with a decimal fraction is max(1, ceil(n\*q)) - 1 in grouped and windowed use; in-band small groups: the shifted call gives s\[m\]; {-inf, +inf} at q = 0.9999999999999999: quantile_cont NaN, quantile_disc +inf. The band's arithmetic is checked in exact integers against doubles in test_the_band_arithmetic (30,000 cases; Fable's simulation: 633,409 fractions and counts, 167,285 in the band).
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/include/core_functions/aggregate/quantile_sort_tree.hpp#L168-L220>
  - in [`engines/duckdb/probes/quantile_disc_index.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/quantile_disc_index.py)
  - in [`python/tests/test_duckdb_quantile_900.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tests/test_duckdb_quantile_900.py) test `test_the_band_arithmetic`
- 2026-11-20, probe, by aggs-windows session for \#1921, from Fable's ruling 191 (duckdb 2.0.0 Python package): outside the inputs' range; a DuckDB bug candidate for the user to file (nothing is filed upstream from here)
  - `SELECT quantile_cont(x, 0.5), quantile_cont(x, 0.3) FROM (SELECT unnest([900719925474099301, 900719925474099303])::DECIMAL(18,0) AS x)` gives `900719925474099328, 900719925474099328`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 11 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-quantile-cont-interpolation


## duckdb-quantile-disc: `QUANTILE_DISC`: the value at position ⌈n·q⌉, exact for a decimal fraction


Engine: duckdb 2.0.0; area: aggregates; status: no-finding; evidence: probe.


Verdict: the reference's rule; a DOUBLE fraction rounds; negative fractions count from the top

`QUANTILE_DISC(x, q)` takes the value at 0-based position `max(1, n − ⌊n − n·q⌋) − 1` of the `n` non-NULL values in order, which is `⌈n·q⌉ − 1` and the first value for `n·q ≤ 1`. For a DECIMAL fraction (a literal such as `0.25`) it computes this in integers, exactly; for a DOUBLE fraction in doubles. Doubles are in DuckDB's order, NaN above `+inf`. The result has the argument's type. No values give NULL.

`QUANTILE` is `QUANTILE_DISC`. `MEDIAN` of a value that is not a number is `QUANTILE_DISC(x, 0.5)` (of two strings, the first). A fraction outside \[-1, 1\] is a binder error; a negative one counts from the largest value (the sort is descending). A list of fractions gives a list.

The reference: `AggFn.quantile false num scale` (`core/Sverify/Core/Aggregate.lean`, \#53): for the exact decimal `q = num / 10^scale` in \[0, 1\], the value at position `⌈n·q⌉` (at least the first) of the non-NULL values in `ORDER BY` order (`sortVals`, `discIndex`); NULL without values. The frontends write the fraction as a DECIMAL literal, so DuckDB's is the reference's.

Negative fractions, DOUBLE fractions and lists of fractions are refused by the parser and the frontends.

Options: `quantile_interp`, `nan_order`.

Rows of the choice tables: `agg.order` `nan_order` (fp64); `agg.order` `nan_order` (fp32; evidence engine_test).

Constructs: `quantile_disc`, [quantile](../reference/sql.Dialect.md#sverify.sql.Dialect.quantile), `median`.

See: upstream ledger [ST-4](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/spec-gaps.md#ST-4); issues [\#53](https://github.com/AlexanderNenninger/substrait-lean/issues/53).

Provenance:

- 2026-11-04, source-reading, by session for \#53 (exact quantiles, mode, arg_min), duckdb 2.0.0 Python package: Read at tag v2.0.0.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/include/core_functions/aggregate/quantile_sort_tree.hpp#L225-L255>
- 2026-11-04, probe, by session for \#53 (exact quantiles, mode, arg_min), duckdb 2.0.0 Python package
  - `SELECT quantile_disc(x, 0.25), quantile_disc(x, 0.5), quantile_disc(x, 0), quantile_disc(x, 1), quantile_disc(x, 0.3) FROM (VALUES (10), (20), (30), (40)) t(x)` gives `10, 20, 10, 40, 20`
  - `SELECT quantile_disc(x, 0.1), quantile_disc(x, 0.1::DOUBLE), quantile_disc(x, 0.7), quantile_disc(x, 0.7::DOUBLE) FROM range(10) t(x)` gives `0, 0, 6, 6`
  - `SELECT median(x) FROM (VALUES ('a'), ('b')) t(x)` gives `a`
  - `SELECT percentile_disc(0.25) WITHIN GROUP (ORDER BY x DESC), quantile(x, 0.25) FROM range(10) t(x)` gives `7, 2`
  - `SELECT quantile_cont(x, 1.5) FROM (VALUES (1)) t(x)` gives `Binder Error: QUANTILE can only take parameters in the range [-1, 1]`
  - `SELECT median(x), quantile_disc(x, 0.5) FROM (SELECT 1 x WHERE false)` gives `NULL, NULL`
  - test `python/tests/test_aggregate.py::test_quantiles_mode_and_arg_min_agree_with_duckdb`
- 2026-11-04, engine-test, by characterization pipeline round 3 (engine tests; aggregates, windows, relations, temporal, nested, strings, execution): Read at tag v2.0.0 (commit d54cbbe3); the tests were not run. For n = 101 values and q = 0.9 the position is ⌈90.9⌉ = 91, which is 91.0 only when the two NaNs sort last. This settles `nan_order` for `FLOAT` as well.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/test_quantile_disc.test#L278-L298> FLOAT and DOUBLE, ten times each: NaN, 1 … 99, NaN; quantile_disc(num, 0.9) → 91.0, so both NaNs sort above 99
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 6 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-quantile-disc


## duckdb-stat-arg-types: Statistical aggregates of integers and decimals: cast to `DOUBLE` first


Engine: duckdb 2.0.0; area: aggregates; status: open; evidence: probe.


Verdict: one `DOUBLE` overload each; `BIGINT` and `DECIMAL` arguments are cast, then the doubles' algorithm

`var_samp`, `var_pop`, `stddev_samp`, `stddev_pop` (and the aliases `variance`, `stddev`) each have a single overload, `DOUBLE` to `DOUBLE`; `covar_samp`, `covar_pop` and `corr` a single `(DOUBLE, DOUBLE)` one. A `BIGINT` or `DECIMAL` argument binds through the implicit cast to `DOUBLE`. `BIGINT` to `DOUBLE` is the C++ conversion, round to nearest, exact up to 2^53. `DECIMAL` to `DOUBLE` is correctly rounded: one division by an exact power of ten when the operands are exact, otherwise fast_float's decimal-to-binary conversion.

`stat_algo`: from the cast on, the algorithm is the doubles' one: Welford with Chan's merge (duckdb-var-stddev), the online co-moment (duckdb-covar), three states for `corr` (duckdb-corr).

`rounding`: every step is native IEEE double arithmetic, `+ - * /`, one `fma` in the merge and `sqrt`, under the default floating-point environment (round to nearest, ties to even). No setting selects another mode.

`stat_degenerate`: a cast `BIGINT` or `DECIMAL(38)` is finite and below 1e38 in magnitude, so the squared deviations stay far below `DBL_MAX` and no ±inf reaches the update. NaN comes only from `corr`'s `std_x * std_y == 0` (one pair, a constant side), as for doubles. `var_samp` and `stddev_samp` of one value are NULL, `var_pop` and `stddev_pop` of one value 0, no values NULL.

Round 4 (probes): `var_samp` of BIGINT and of DECIMAL is a DOUBLE (7/3 and 1.5833… for 1, 2, 4 and 1.5, 2.5, 4.0). BIGINTs above 2^53 lose digits in the cast: `var_samp` of 2^53 + 1, 2^53 + 2, 2^53 + 3 is 6.0 and `var_pop` 4.0, where the exact values are 1 and 2/3. Degenerate inputs are the same for BIGINT and DECIMAL: one value gives `var_samp`, `stddev_samp` and `covar_samp` NULL, `var_pop` and `covar_pop` 0 and `corr(x, x)` NaN; a constant side gives `corr` NaN and the (co)variances 0; no values give NULL throughout.

The docs are silent on the argument and result types and on the cast to DOUBLE: a docs gap.

The reference: `rounding`: the reference's doubles are native `Float` (`TIE_TO_EVEN`).

`stat_algo`: the generic properties (#85). `variance` and `std_dev` of integers reach `AggFn.var` through `.un .itof` (`parseMeasure`), the conversion DuckDB's cast makes; `parseMeasure` takes them of doubles and integers only, so a decimal argument is refused.

`stat_degenerate`: NULL for `corr`'s degenerate cases and raise for ±inf (docs/core-semantics.md). DuckDB's NaN for `corr` is handled as for doubles (duckdb-corr); ±inf cannot arise from these types.

Options: `rounding`, `stat_algo`, `stat_degenerate`.

Rows of the choice tables: `agg.stat` `stat_degenerate` (i64, decimal); `agg.var` `stat_degenerate` (i64, decimal); `agg.var` `rounding` (i64); `agg.var` `stat_algo` (i64); `agg.stat` `stat_algo` (i64, decimal; evidence engine_test); `agg.var` `rounding` (fp64, decimal; evidence probe); `agg.var` `stat_algo` (decimal; evidence probe).

Constructs: `var_samp`, `var_pop`, `stddev_samp`, `stddev_pop`, `variance`, `stddev`, `covar_samp`, `covar_pop`, `corr`.

See: issues [\#54](https://github.com/AlexanderNenninger/substrait-lean/issues/54), [\#85](https://github.com/AlexanderNenninger/substrait-lean/issues/85).

Provenance:

- 2026-11-04, source-reading, by characterization pipeline round 2 (source; aggregates, windows, relations, temporal, nested, strings): Read at tag v2.0.0 (commit d54cbbe3).
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/algebraic/stddev.cpp#L7-L33> var_samp, var_pop, stddev_samp, stddev_pop: DOUBLE -\> DOUBLE only
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/algebraic/functions.json#L55-L78> aliases stddev (stddev_samp) and variance (var_samp)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/algebraic/covar.cpp#L6-L18> covar_pop, covar_samp: (DOUBLE, DOUBLE)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/algebraic/corr.cpp#L9-L13> corr: (DOUBLE, DOUBLE)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/cast_rules.cpp#L99-L110> ImplicitCastBigint: DOUBLE among the implicit targets
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/cast_rules.cpp#L199-L207> ImplicitCastDecimal: FLOAT, DOUBLE
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/common/operator/cast_operators.cpp#L3347-L3368> TryCastDecimalToFloatingPoint: exact fast path or fast_float
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/include/core_functions/aggregate/algebraic/stddev.hpp#L82-L124> finalize: sample of one NULL, population of one 0
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/include/core_functions/aggregate/algebraic/corr.hpp#L44-L53> corr: NaN when std_x \* std_y == 0
- 2026-11-04, engine-test, by characterization pipeline round 3 (engine tests; aggregates, windows, relations, temporal, nested, strings, execution): Read at tag v2.0.0 (commit d54cbbe3); the tests were not run. `agg.stat`: the tests run `corr` of `DECIMAL(10,2)` and `covar_pop` with a `BIGINT` argument through the `DOUBLE` overload, with results that match the doubles' algorithm; `covar_pop` of one `BIGINT` pair is 0. No test runs `corr` of one `DECIMAL` pair or a constant `DECIMAL` side. `agg.var`: no test passes a `BIGINT` or `DECIMAL` to `var_*` or `stddev_*` (test_stddev.test uses `INTEGER`), and no test pins the rounding mode; those rows stay at the source reading.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/test_corr.test#L24-L50> v, v2 DECIMAL(10,2): corr(v, v2) → 0.9988445981 grouped and whole-table, 0.998845 as a window; a group without a non-NULL pair → NULL
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/window/test_basic_window.test#L16-L16> empsalary(depname varchar, empno bigint, salary int, …)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/window/test_basic_window.test#L162-L174> COVAR_POP(salary, empno) OVER (PARTITION BY depname ORDER BY salary, empno): a BIGINT argument; 0, 240, 150, 477.777778, 606.25, …
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/test_covar.test#L49-L64> COVAR_POP(nextval('seqx'), nextval('seqy')) (BIGINT, one pair) → 0.000000
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/test_covar.test#L31-L47> COVAR_POP(3, 3) → 0, COVAR_SAMP(3, 3) → NULL (INTEGER, one pair)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/test_corr.test#L15-L18> corr(1, 1) (INTEGER, one pair) → NAN
- 2026-11-04, probe, by characterization pipeline round 4 (probes; duckdb 2.0.0, Python, macOS arm64): `python -m sverify_dev.probe --observations --write` runs each query on a fresh connection under `TimeZone = 'UTC'` (or its own setup) and records the rows or the error as they come; `tests/test_probe.py::test_observations_are_current` checks they are current. The large-BIGINT repro is a scratch query outside the harness: its last bits may depend on the platform (fma contraction), so CI does not rerun it.
  - probe `var-bigint-decimal` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `stat-decimal-degenerate` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `stat-bigint-degenerate` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - `SELECT var_samp(x)::VARCHAR, var_pop(x)::VARCHAR FROM (VALUES (9007199254740993::BIGINT), (9007199254740994::BIGINT), (9007199254740995::BIGINT)) t(x)` gives `'6.0', '4.0' on macOS arm64; the exact values are 1 and 2/3. The cast to DOUBLE rounds the values to 2^53, 2^53 + 2, 2^53 + 4, and Welford's update in doubles loses more.`
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/functions/aggregates> statistical aggregates listed without types; the cast to DOUBLE is not stated
- 2026-11-15, probe, by session \#746 (DuckDB evidence), sverify_dev.probe observations, duckdb 2.0.0 Python package
  - `SELECT typeof(var_samp(d)), var_samp(d) = var_samp(d::DOUBLE), var_pop(d) = var_pop(d::DOUBLE), stddev_samp(d) = stddev_samp(d::DOUBLE), typeof(var_samp(b)), var_samp(b) = var_samp(b::DOUBLE) FROM (SELECT x::DECIMAL(18,3) d, x::BIGINT b FROM (VALUES (1.1), (2.2), (3.3), (4.7), (9.9)) t(x))` gives `DOUBLE, true, true, true, DOUBLE, true: a DECIMAL or BIGINT argument gives the doubles' result bit for bit`
  - `SELECT var_samp(x), var_pop(x), stddev_samp(x) FROM (VALUES (0.1::DOUBLE), (0.2), (0.3), (0.4), (1e-3)) t(x)` gives `0.024900199999999997, 0.01992016, 0.157797972103573; the same bits as Welford's update (m += d/n, M2 += d*(x-m)) in IEEE doubles, run in Python`
  - in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json) constructs stat-decimal-cast, stat-double-bits (rows agg.var rounding fp64 and decimal, stat_algo decimal)


## duckdb-statistical-aggregates: product, mad, histogram, weighted_avg and bit_count: types and edge cases


Engine: duckdb 2.0.0; area: aggregates; status: decided; evidence: probe.


Verdict: decided: product and mad are black boxes; histogram and weighted_avg are refused; bit_count of a BIGINT only

`product`, `kahan_sum`, `favg`, `sem`, `kurtosis`, `kurtosis_pop` and `skewness` take DOUBLE only, so an integer converts. `product` is NULL without values and does not raise: `inf` past the range, NaN with a NaN.

`mad` takes DOUBLE, FLOAT and DECIMAL (a DECIMAL result), and dates, times and timestamps (an INTERVAL result); a BIGINT converts to DOUBLE. Of NaN it is NaN; an infinity does not change it when the median is finite.

`histogram(x)` is a `MAP(x's type, UBIGINT)` of the counts, NULLs skipped. `weighted_avg(x, w)` (`wavg`) is a DOUBLE, skipping rows where `x` or `w` is NULL; It is the macro `SUM(x * w) / SUM(w)` over the rows with a non-NULL `x`, so where the weights sum to 0 it divides by 0: NaN where `SUM(x * w)` is 0 too (every weight 0), otherwise ±inf with the sign of `SUM(x * w)` (`-inf` for (1.0, 1.0), (2.0, -1.0), `inf` for (2.0, 1.0), (1.0, -1.0)). (Corrected 2026-11-04: this said `inf` for weights summing to 0 from both signs.)

`bit_count(x)` counts the 1 bits of `x` at its own width, as a TINYINT: `bit_count(-1::INTEGER)` is 32, `bit_count(-1::BIGINT)` 64.

The docs are silent on `product`'s overflow, zero weights in `weighted_avg`, `histogram`'s count type and `bit_count`'s width and result type: a docs gap. No upstream test pins `product` past the double range or with NaN, or `mad` with NaN or infinities; it may change between versions.

The reference: `product` and `mad` of doubles (integers converted) are black boxes (#326), not NULL over values; `mad` is at least `+0.0`. `mad` of a DECIMAL or a temporal type is refused. `histogram` (the model has no MAP) and `weighted_avg` (black-box aggregates take one argument) are refused, naming \#326. `bit_count` is a black box of a BIGINT, in \[0, 64\], that Lean evaluates; narrower integers are refused, as their count depends on the width.

Options: `empty_group_aggregates`.

Constructs: `product`, `mad`, `histogram`, `weighted_avg`, `bit_count`.

See: issues [\#326](https://github.com/AlexanderNenninger/substrait-lean/issues/326).

Provenance:

- 2026-11-04, probe, by Claude session for \#326 (duckdb 2.0.0, Python)
  - `SELECT function_name, parameter_types, return_type FROM duckdb_functions() WHERE function_name IN ('mad', 'sem', 'kurtosis', 'kurtosis_pop', 'product', 'kahan_sum', 'fsum', 'favg', 'sumkahan', 'skewness')` gives `all ([DOUBLE] -> DOUBLE) but mad: DECIMAL, FLOAT, DOUBLE, DATE/TIME/TIMESTAMP (-> INTERVAL)`
  - `SELECT product(x), typeof(product(x)) FROM (VALUES (2), (3), (NULL)) t(x)` gives `6.0, DOUBLE`
  - `SELECT product(x) FROM (VALUES (1e200::DOUBLE), (1e200)) t(x); SELECT product(x) FROM (VALUES ('nan'::DOUBLE), (0.0)) t(x)` gives `inf; NaN`
  - `SELECT mad(x) FROM (VALUES ('nan'::DOUBLE), (1.0)) t(x); SELECT mad(x) FROM (VALUES ('inf'::DOUBLE), (1.0), (2.0)) t(x)` gives `NaN; 1.0`
  - `SELECT mad(x), typeof(mad(x)) FROM (VALUES (DATE '2024-01-01'), (DATE '2024-01-05')) t(x)` gives `2 days, INTERVAL`
  - `SELECT histogram(x), typeof(histogram(x)) FROM (VALUES (1), (1), (2), (NULL)) t(x)` gives `{1: 2, 2: 1}, MAP(INTEGER, UBIGINT)`
  - `SELECT weighted_avg(x, w) FROM (VALUES (1, 1), (3, 3), (NULL, 2), (5, NULL)) t(x, w)` gives `2.5`
  - `SELECT weighted_avg(x, w) FROM (VALUES (1, 0), (3, 0)) t(x, w); SELECT weighted_avg(x, w) FROM (VALUES (1, -1), (3, 1)) t(x, w)` gives `NaN; inf`
  - `SELECT bit_count(7), bit_count(-1), typeof(bit_count(-1::INTEGER)), bit_count(-1::BIGINT)` gives `3, 32, TINYINT, 64`
  - test `python/tests/test_black_box.py::test_bit_count_keeps_its_laws_on_random_data`
- 2026-11-04, source-reading, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/distributive/product.cpp#L14-L46> product: DOUBLE only, plain multiplication from 1, no overflow check, NULL when unset
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/holistic/mad.cpp#L291-L362> mad overloads: FLOAT, DOUBLE, DECIMAL, DATE, TIMESTAMP(\_TZ), TIME(\_TZ)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/nested/histogram.cpp#L169> histogram: MAP(type, UBIGINT)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/catalog/default/default_functions.cpp#L157-L159> weighted_avg macro: SUM(value \* weight) / SUM(CASE WHEN value IS NOT NULL THEN weight ELSE 0 END); zero weights divide by 0
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/math/numeric.cpp#L293-L345> bit_count: one overload per integer width, TINYINT result
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/functions/aggregates> product, weighted_avg, histogram, mad: entries silent on overflow, zero weights, the count type
  - <https://duckdb.org/docs/2.0/sql/functions/numeric> bit_count: 'Returns the number of bits that are set'; silent on width and result type
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/test_weighted_avg.test#L14-L21> weighted_avg(3, 0) and (3, 0.0) → nan; (0, 3) → 0.0
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/numeric/test_bit_count.test#L5-L16> bit_count of negatives at TINYINT, SMALLINT, INTEGER, BIGINT → 4, 14, 24, 49
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/test_product.test#L10-L18> product(NULL) → NULL, product(1) → 1; no overflow or NaN test
- 2026-11-04, probe, by characterization pipeline reverse pass (duckdb 2.0.0, Python, macOS arm64): Corrected the description: weights summing to 0 give ±inf with the sign of SUM(x \* w), NaN when that is 0 too; it said `inf`.
  - `SELECT weighted_avg(x, w), wavg(x, w) FROM (VALUES (1.0, 1.0), (2.0, -1.0)) t(x, w)` gives `-inf, -inf`
  - `SELECT weighted_avg(x, w) FROM (VALUES (2.0, 1.0), (1.0, -1.0)) t(x, w)` gives `inf`
  - `SELECT weighted_avg(x, w) FROM (VALUES (3.0, 0.0)) t(x, w)` gives `nan`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 12 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-statistical-aggregates


## duckdb-sum-double: `SUM` of doubles: plain sequential


Engine: duckdb 2.0.0; area: aggregates; status: open; evidence: probe.


Verdict: plain recursive summation

`SUM(DOUBLE)` adds each value to the state in turn (`state.value += input`), and partial states merge by plain addition. The order of the values depends on the parallel plan.

Order class: (a) each state adds its values in turn, in the order they reach it; partial states combine by one addition each, in the order threads finish (ungrouped: each thread's state into the global one under a lock; grouped: per-thread hash tables, and abandoned or spilled partitions, merged partition by partition). With more than one thread, or a spilled hash table, the sum is a tree of unknown shape whose leaves are sequential runs. A constant vector (a constant argument, or a constant-compressed segment of a stored table) adds fl(k·x) for its k ≤ 2048 rows in one multiplication (`RepeatedStateValue::Multiply`). (b) With u = 2⁻⁵³ and γ_k = ku/(1 − ku): sequential \|ŝ − s\| ≤ γ\_{n−1} Σ\|x_i\|, to first order (n − 1)u Σ\|x_i\| (Higham §4.2); any tree γ_h Σ\|x_i\|, h the most additions on one value's path to the root, at most n − 1 (§4.2); with P partials merged in a chain h ≤ m − 1 + P, m the largest partial's count. A constant run's product adds at most u·k\|x\| for its k values, so every path stays within γ\_{n−1} Σ\|x_i\| and within \#85's `sumTolScaled`. (c) The source below; duckdb-float-sum-order's round-4 thread runs (one result at 1 thread, several at 2 and 8); the constant-argument probe below (`sum(0.1)` over 10 rows is 1.0, the same values from a table 0.9999999999999999). (d) At one thread, with no constant vector and no spilled partial, SEQUENTIAL. Otherwise the tree shape of ANY (`FloatSums.split` over `seq` leaves), so `sum_order`'s `extra` entry (SEQUENTIAL, citing this fact) holds at threads = 1 only. A constant run's fl(k·x) is no sequential sum (1.0 against 0.9999999999999999 for ten 0.1); a search found it among the tree sums of k copies for each k ≤ 40 over 300 random x, and its membership in `FloatSums` is unproved. `SCALED_CONSTANT` allows the product step: `FloatSumsK` adds it to `FloatSums`' shapes as one node, and `FloatBridge.FloatSumsK.sumOrder` proves every such sum of doubles meets `SumOrder` (#1196).

`SUM` and `AVG` of no rows, or of NULLs only, are NULL for DOUBLE, FLOAT and integer arguments (`sum-empty`): the clustered sum's state starts unset and finalizes to NULL.

The docs are silent on the algorithm and on the constant run's product: a docs gap. No upstream test pins the constant run's product or the dependence on thread order; it may change between versions.

A sum with a NaN or an infinity among its values is not finite, in every order this fact records, the constant run's fl(k·x) (`SCALED_CONSTANT`) included: NaN gives NaN, one kind of infinity gives it, and both give NaN (`sum-constant-run-nonfinite`: grouped, from constant-compressed segments of a checkpointed table and from a constant argument, at 1 and 4 threads on the laptop). The writer's two-stage double `SUM` and `AVG` reads this where the Lean lemma `SumOrder.isFinCode` has no shape to prove it from (ruling 212, A2).

The reference: `AggFn.fsum` is `floatSumCR` (D25): the exact sum of the doubles, rounded once to nearest with ties to even; a NaN, or `+∞` with `-∞`, gives NaN, and one kind of infinity gives it. NULL without values. An engine's own order of additions is within the plan's bound (`sum_order`, `StdModel.epsilon_sum_cr`).

Options: `sum_order`, `rounding`, `empty_group_aggregates`.

Rows of the choice tables: `agg.fsum` `sum_order` (fp64); `agg.fsum` `rounding` (fp64); `agg.fsum` `empty_group_aggregates` (fp32, fp64); `agg.isum` `empty_group_aggregates` (i8); `agg.isum` `empty_group_aggregates` (i16, i32, i64; evidence probe).

Constructs: `sum`.

See: issues [\#54](https://github.com/AlexanderNenninger/substrait-lean/issues/54), [\#85](https://github.com/AlexanderNenninger/substrait-lean/issues/85), [\#1608](https://github.com/AlexanderNenninger/substrait-lean/issues/1608).

Provenance:

- 2026-11-03, source-reading, by coordinator subagent of session local_974f7865 (aggregate-algorithms research): Read at tag v2.0.0 (commit d54cbbe3).
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/distributive/sum.cpp#L557>
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/include/core_functions/aggregate/sum_helpers.hpp#L76-L82>
- 2026-11-04, source-reading, by characterization pipeline round 5 (summation order classes): Read at tag v2.0.0 (commit d54cbbe3). Higham's chapter is the docs reference for the bounds; only the formulas are used.

 the exact mean rounded once (python/tests/\_int_sums.py's cases). This is the evidence for D35's amendment on this engine's sum_order row. - in [`engines/duckdb/tests/test_duckdb_int_sums.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/tests/test_duckdb_int_sums.py) sum(x) of DOUBLE, one thread and four, lengths 1 to 100,000 around the vector size, and a constant run sum(7.0::DOUBLE) over range(n) (SCALED_CONSTANT): the exact sum in every case - 2026-11-20, probe, by optimizer session (#1608 item 7, ruling 212 A2), duckdb 2.0.0 Python package, macOS arm64: Runs of 130,000 rows of +inf, -inf and NaN, alone, with 5,000 finite rows, and both infinities in one group; the table's three runs that fill a row group are constant-compressed segments (`pragma_storage_info`). Every sum and mean is NaN or the run's infinity. - probe `sum-constant-run-nonfinite` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)


## duckdb-sum-negative-zero: SUM and AVG of only `-0.0` give `+0.0`


Engine: duckdb 2.0.1; area: aggregates; status: no-finding; evidence: probe.


Verdict: +0.0 in every case

`SUM` and `AVG` of `{-0.0}` and `{-0.0, -0.0}`, ungrouped, grouped, over a partition and as a running window, all give `+0.0`, the reference's value.

The reference: The reference's SUM is D25's exact sum rounded once (`floatSumCR`), so a sum of only -0.0 is the exact zero, +0.0; AVG divides it, +0.0 (ruling 285, F285). `agg.fsum` reads no `zero_sign`.

Constructs: `SUM`, `AVG`, `SUM OVER`, `AVG OVER`.

Settings: `{"platform": "macOS arm64"}`.

See: issues [\#2587](https://github.com/AlexanderNenninger/substrait-lean/issues/2587).

Provenance:

- 2026-11-24, probe, by session types-casts (#2587, ruling 285 F2), engines/polars/probes/negzero_sum.py: duckdb 2.0.1 Python package, macOS arm64, Python 3.12.
  - `SUM and AVG of a double column holding {-0.0} and {-0.0, -0.0}: ungrouped, GROUP BY, a PARTITION window and a running window` gives `+0.0 in all 14 cases` in [`engines/polars/probes/negzero_sum.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/polars/probes/negzero_sum.py)


## duckdb-var-distribution: `variance` and `stddev` are the sample's


Engine: duckdb 2.0.0; area: aggregates; status: no-finding; evidence: probe.


Verdict: `variance` is `var_samp`, `stddev` is `stddev_samp`

DuckDB names both distributions: `var_samp` and `stddev_samp` divide by `count(x) - 1` (Bessel's correction), `var_pop` and `stddev_pop` by `count(x)`. `variance` is an alias of `var_samp` and `stddev` of `stddev_samp`.

The docs give these per function, without listing the argument types; the types here rest on the functions taking any numeric argument. The docs' formulas (`(sum(x^2) - sum(x)^2 / count(x)) / (count(x) - 1)`) define the result; the algorithm is Welford's (duckdb-var-stddev).

Round 2 (source): `variance` is an alias of `var_samp` and `stddev` of `stddev_samp` in the function list. Each of the four has one `DOUBLE` overload, so `BIGINT` and `DECIMAL` arguments are cast to `DOUBLE` first (duckdb-stat-arg-types); the distribution is the same for every argument type. `var_samp` divides by `count - 1` and is NULL for one value; `var_pop` divides by `count` and is 0 for one value.

Round 4 (probes): for BIGINT 1, 2, 4 `var_samp` is 7/3 and `var_pop` 14/9; for DECIMAL 1.5, 2.5, 4.0 `var_samp` is 1.5833… and `stddev_samp` its root. One value gives `var_samp` NULL and `var_pop` 0 for both types.

The reference: Substrait's `variance` and `std_dev` take `distribution` (`SAMPLE`, `POPULATION`); sverify reads an omitted one as `SAMPLE` (`core/Sverify/Core/Options.lean`, `Parse.lean`), and the lift writes `VAR_SAMP`/`VAR_POP` (`sql_lift/_base.py`, `_distribution`). DuckDB's defaults agree.

Rows of the choice tables: `agg.var` `distribution` (i64, decimal); `agg.var` `distribution` (fp64; evidence engine_test).

Constructs: `variance`, `stddev`, `var_samp`, `var_pop`, `stddev_samp`, `stddev_pop`.

Provenance:

- 2026-11-04, docs, by characterization pipeline round 1 (docs; aggregates, windows, relations, temporal, nested, strings): Docs for DuckDB 2.0 (duckdb.org/docs/2.0). Per-type overloads are for round 2 (source).
  - <https://duckdb.org/docs/2.0/sql/functions/aggregates> Statistical Aggregates: var_samp (alias variance), var_pop, stddev_samp (alias stddev), stddev_pop, with their formulas
- 2026-11-04, source-reading, by characterization pipeline round 2 (source; aggregates, windows, relations, temporal, nested, strings): Read at tag v2.0.0 (commit d54cbbe3).
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/algebraic/functions.json#L55-L78> aliases: stddev of stddev_samp, variance of var_samp
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/algebraic/stddev.cpp#L7-L33> DOUBLE -\> DOUBLE overloads only
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/include/core_functions/aggregate/algebraic/stddev.hpp#L82-L124> VarSamp, VarPop, STDDevSamp, STDDevPop finalize
- 2026-11-04, engine-test, by characterization pipeline round 3 (engine tests; aggregates, windows, relations, temporal, nested, strings, execution): Read at tag v2.0.0 (commit d54cbbe3); the tests were not run. The tests pin the sample (n - 1) and population (n) divisors, `variance` = `var_samp` and `stddev` = `stddev_samp`. Their inputs are `INTEGER`, which binds the single `DOUBLE` overload through an exact cast, so they run the `DOUBLE` aggregate on exact doubles: they settle `fp64`. No test runs a `BIGINT` or `DECIMAL` argument; those stay at the source reading (one overload, so the same distribution).
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/test_stddev.test#L5-L121> val INTEGER 42, 43, 42, 1000: stddev_samp 478.8, stddev_pop 414.7, var_samp and variance 229281.6, var_pop 171961.2; per group var_samp 0.5 and 458882, var_pop 0.25 and 229441
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/test_stddev.test#L11-L19> stddev_samp(1), var_samp(1) → NULL
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/test_stddev.test#L128-L145> stddev(val) → 478.8 (= stddev_samp); stddev(0) over ten rows → 0; stddev_pop(42) OVER () → 0.0
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/list/aggregates/var_stddev.test#L5-L80> list_var_samp, list_var_pop, list_stddev\_\*, list_aggr(…, 'variance'): the same values over INTEGER\[\]
- 2026-11-04, probe, by characterization pipeline round 4 (probes; duckdb 2.0.0, Python, macOS arm64): `python -m sverify_dev.probe --observations --write` runs each query on a fresh connection under `TimeZone = 'UTC'` (or its own setup) and records the rows or the error as they come; `tests/test_probe.py::test_observations_are_current` checks they are current.
  - probe `var-bigint-decimal` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `stat-decimal-degenerate` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `stat-bigint-degenerate` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)


## duckdb-var-pop-one-value: `VAR_POP` and `STDDEV_POP` of one value are 0, even for NaN or ±inf


Engine: duckdb 2.0.0; area: aggregates; status: shimmed; evidence: probe.


Verdict: 0 for any single value; the reference gives NaN for a non-finite one

The finalize of `VarPopOperation` and `STDDevPopOperation` is `count > 1 ? dsquared / count : 0` (and its square root): a group or frame with exactly one non-NULL value gives 0 whatever the value is. So `VAR_POP` and `STDDEV_POP` of `[NaN]`, of `[NULL, NaN]` and of `[inf]` are 0.0, as an aggregate, as a window over a frame, and as `list_var_pop`. Reported upstream as DD-3 (duckdb#28329, fix duckdb#28344 open).

Two values or more go through Welford's update and give NaN for a NaN or ±inf among them (duckdb-nonfinite-aggregates): `[NaN, NaN]` and `[NaN, 1]` are NaN. `VAR_SAMP` and `STDDEV_SAMP` of one value are NULL. `COVAR_POP` of one pair with a NaN is NaN: the covariance has no such special case.

sverify's grouped `VAR_*`/`STDDEV_*` return NaN when a value is NaN (`COUNT(isnan(x)) > 0`, the handling of DD-3), so the grouped plan gives the reference's NaN. The window form (`window_var`) wrote `VAR_POP(x) OVER (...)` without that guard, so a frame whose only value is NaN gave 0.0 through the written plan; \#758 adds the guard. A ±inf does not reach either: the plan raises its domain error first (`MAX(ABS(x)) = inf`).

The docs are silent on one value: a docs gap (duckdb-var-stddev).

The reference: `varOf` (`core/Sverify/Core/Aggregate.lean`, D30): NaN for a NaN or an infinity among the values, 0 for one finite value. The DuckDB profile's `stat_algo` row `WELFORD_CHAN` claims `StatProps` (`core/Sverify/Core/StatProps.lean`, `varStat`), which outside finite values asks for the reference's own value, NaN; the writer's NaN guard is what keeps DuckDB inside it: the shim [nan_through](../reference/sql.Dialect.md#sverify.sql.Dialect.nan_through) of Profile.duckdb's `agg.var` `stat_algo` row, proved by `Stat.nanGuard_varStat` (`core/Sverify/Core/StatProps.lean`). Found again by \#758 (`test_engines_agree[rolling variance (rows)]`): Polars, before its refusal of windowed variances, gave NaN for a frame of `[NULL, NaN]`, and DuckDB 0.0 through both the written plan and Ibis's own SQL.

Options: `stat_degenerate`.

Rows of the choice tables: `agg.var` `stat_degenerate` (fp64).

Constructs: `var_pop`, `stddev_pop`.

See: issues [\#758](https://github.com/AlexanderNenninger/substrait-lean/issues/758), [\#54](https://github.com/AlexanderNenninger/substrait-lean/issues/54), [\#85](https://github.com/AlexanderNenninger/substrait-lean/issues/85).

Provenance:

- 2026-11-08, source-reading, by flaky-tests session (#758), started by session local_974f7865: Read at tag v2.0.0 through the GitHub API.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/include/core_functions/aggregate/algebraic/stddev.hpp#L93-L125> VarPopOperation: `target = state.count > 1 ? (state.dsquared / state.count) : 0;` STDDevPopOperation: `state.count > 1 ? sqrt(state.dsquared / state.count) : 0`
- 2026-11-08, probe, by flaky-tests session (#758), duckdb 2.0.0 and polars 2.1.0, Python 3.12, macOS arm64: Polars 2.1.0 (streaming engine) gives NaN for `var(ddof=0)` and `std(ddof=0)` of `[NULL, NaN]` and of `[NaN]`, as the reference does.
  - `SELECT var_pop(x), stddev_pop(x), var_samp(x), stddev_samp(x) FROM (VALUES ('nan'::DOUBLE)) t(x)` gives `0.0, 0.0, NULL, NULL`
  - `SELECT var_pop(x), stddev_pop(x), var_samp(x) FROM (VALUES ('nan'::DOUBLE), (NULL)) t(x)` gives `0.0, 0.0, NULL`
  - `SELECT var_pop(x), stddev_pop(x) FROM (VALUES ('inf'::DOUBLE)) t(x)` gives `0.0, 0.0`
  - `SELECT var_pop(x), stddev_pop(x), var_samp(x) FROM (VALUES ('nan'::DOUBLE), ('nan'::DOUBLE)) t(x)` gives `NaN, NaN, NaN`
  - `SELECT var_pop(x), var_samp(x) FROM (VALUES ('nan'::DOUBLE), (1.0::DOUBLE)) t(x)` gives `NaN, NaN`
  - `SELECT covar_pop(x, y), covar_samp(x, y), corr(x, y) FROM (VALUES ('nan'::DOUBLE, 1.0::DOUBLE)) t(x, y)` gives `NaN, NULL, NaN`
  - `SELECT var_pop(x) OVER (ORDER BY i ROWS BETWEEN 2 PRECEDING AND CURRENT ROW) FROM (VALUES (1, NULL::DOUBLE), (2, 'nan'::DOUBLE), (3, 1.0::DOUBLE)) t(i, x)` gives `NULL, 0.0, NaN`
  - `SELECT list_var_pop(['nan'::DOUBLE]), list_stddev_pop(['nan'::DOUBLE])` gives `0.0, 0.0`
  - in [`python/tests/test_backends.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tests/test_backends.py) test_var_pop_of_one_nan: the case `rolling variance (rows)` on t.amount = \[NULL, NaN\], through the written plan on DuckDB and Ibis's own SQL; both give 0.0 at the second row
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 8 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-var-pop-one-value


## duckdb-var-stddev: `VAR_*` and `STDDEV_*` of doubles: Welford, Chan merge


Engine: duckdb 2.0.0; area: aggregates; status: open; evidence: probe.


Verdict: Welford; Chan merge with fma; no clamp

Welford's online update: `mean_differential = (x - mean) / count`, `new_mean = mean + mean_differential`, `dsquared += (x - new_mean) * (x - mean)`. Partial states merge by Chan et al.: `delta = s.mean - t.mean`, `mean = fma(n_s / n, delta, t.mean)`, `M2 = M2_s + M2_t + delta * delta * n_s * n_t / n`.

No values is NULL; the sample variance of one value is NULL; the population variance of one value is 0. No clamp and no finiteness check: 1.5.6 raised `OutOfRange` ("VARSAMP is out of range!") on non-finite values, 2.0 gives NaN (duckdb-nonfinite-aggregates).

The docs are silent on the algorithm and on one value: a docs gap.

Probed (`sverify_dev.probe_statistics`): of {4, 7, 13, 16} shifted by 0, 1e6, 1e8, 1e9 and 1e12, `VAR_SAMP` is 30 and `VAR_POP` 22.5 at every shift, as Welford's update keeps them; the textbook formula gives 29.33 at 1e8 and 0 at 1e9. Values whose textbook variance in doubles is negative give 0.0: Welford's terms `(x - new_mean) * (x - mean)` are products of two numbers of one sign, so the sum is never negative and no clamp is needed.

Of \[1e308, 1e308\] `var_samp`, `var_pop`, `stddev_*`, `covar_*` are 0.0 (the exact value); `corr` is NaN.

Outside the range where the bound is claimed (`Stat.fits`), the value is not the exact one rounded once: `var_pop` of \[1e150, 3e150\] is 9.999999999999999e+299 where the exact value rounds to 1.0000000000000002e+300, and of \[1e130, 2e130, 4e130\] 1.5555555555555556e+260 where it rounds to 1.555555555555556e+260.

The reference: D30 (#1022): `AggFn.var` is the exact moments rounded once, never below 0. DuckDB's Welford with Chan's merge is within the plan's bound of it (`stat_algo` `WELFORD_CHAN`, `Epsilon.statEps`, `FloatBounds.StdModel.core_var_chan`). A sample of one value is NULL in both.

Options: `stat_algo`.

Rows of the choice tables: `agg.var` `stat_algo` (fp64).

Constructs: `var_samp`, `var_pop`, `stddev_samp`, `stddev_pop`, `variance`, `stddev`.

See: upstream ledger [ST-3](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/spec-gaps.md#ST-3); issues [\#54](https://github.com/AlexanderNenninger/substrait-lean/issues/54), [\#85](https://github.com/AlexanderNenninger/substrait-lean/issues/85).

Provenance:

- 2026-11-03, source-reading, by coordinator subagent of session local_974f7865 (aggregate-algorithms research): Read at tag v2.0.0 (commit d54cbbe3). The 1.5.6 behaviour is from the report, not rechecked here.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/include/core_functions/aggregate/algebraic/stddev.hpp#L31-L41>
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/include/core_functions/aggregate/algebraic/stddev.hpp#L57-L75>
- 2026-11-04, engine-test, by characterization pipeline round 3 (engine tests; aggregates, windows, relations, temporal, nested, strings, execution): Read at tag v2.0.0 (commit d54cbbe3); the tests were not run. The exported state is Welford's (count, mean, M2), the algorithm round 2 read. The inputs are `INTEGER` cast exactly to `DOUBLE`, and the overflow and infinity cases are `DOUBLE`.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregate_state_export/test_stddev_export_state.test#L5-L44> STDDEV_POP, VAR_SAMP, STDDEV_SAMP, VAR_POP, SEM of 42, 43, 42, 1000 export the state {count: 4, mean: 281.75, dsquared: 687844.75}: Welford's running mean and sum of squared deviations
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/test_stddev.test#L147-L182> DOUBLE 1e301, -1e301: stddev, var_samp, var_pop → inf; with an infinity (1.0/0.0, 2.0) → nan
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/functions/aggregates> var\_*, stddev\_*: definitions only; silent on Welford/Chan and on one value
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/list/aggregates/var_stddev.test#L10-L18> list_stddev_samp(\[1\]), list_var_samp(\[1\]) → NULL
- 2026-11-07, probe, by sverify_dev.probe_statistics (statistics evidence session for \#918 Part B and D30), duckdb 2.0.0, Python, macOS arm64: shift-0 … shift-1e+12: {4, 7, 13, 16} + s for s in 0, 1e6, 1e8, 1e9, 1e12: exact at every shift. Repeats of 0.1 (3), 0.3 (5) and 1e8 + 0.1 (5), whose textbook population variance in doubles is negative (-1.2e-18, -1.1e-17, -1.6), give 0.0.
  - in [`python/tools/sverify_dev/probe_statistics.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/probe_statistics.py)
  - `SELECT var_samp(x) AS var_samp, var_pop(x) AS var_pop, stddev_samp(x) AS stddev_samp, stddev_pop(x) AS stddev_pop, covar_samp(x, y) AS covar_samp, covar_pop(x, y) AS covar_pop, corr(x, y) AS corr FROM (VALUES (CAST(1000000004.0 AS DOUBLE), CAST(2000000008.0 AS DOUBLE)), (CAST(1000000007.0 AS DOUBLE), CAST(2000000014.0 AS DOUBLE)), (CAST(1000000013.0 AS DOUBLE), CAST(2000000026.0 AS DOUBLE)), (CAST(1000000016.0 AS DOUBLE), CAST(2000000032.0 AS DOUBLE))) AS t(x, y)` gives `var_samp 30.0, var_pop 22.5, stddev_samp 5.477225575051661, stddev_pop 4.743416490252569`
  - `SELECT var_samp(x) AS var_samp, var_pop(x) AS var_pop, stddev_samp(x) AS stddev_samp, stddev_pop(x) AS stddev_pop, covar_samp(x, y) AS covar_samp, covar_pop(x, y) AS covar_pop, corr(x, y) AS corr FROM (VALUES (CAST(1000000000004.0 AS DOUBLE), CAST(2000000000008.0 AS DOUBLE)), (CAST(1000000000007.0 AS DOUBLE), CAST(2000000000014.0 AS DOUBLE)), (CAST(1000000000013.0 AS DOUBLE), CAST(2000000000026.0 AS DOUBLE)), (CAST(1000000000016.0 AS DOUBLE), CAST(2000000000032.0 AS DOUBLE))) AS t(x, y)` gives `var_samp 30.0, var_pop 22.5`
  - `SELECT var_samp(x) AS var_samp, var_pop(x) AS var_pop, stddev_samp(x) AS stddev_samp, stddev_pop(x) AS stddev_pop, covar_samp(x, y) AS covar_samp, covar_pop(x, y) AS covar_pop, corr(x, y) AS corr FROM (VALUES (CAST(100000000.1 AS DOUBLE), CAST(100000000.1 AS DOUBLE)), (CAST(100000000.1 AS DOUBLE), CAST(100000000.1 AS DOUBLE)), (CAST(100000000.1 AS DOUBLE), CAST(100000000.1 AS DOUBLE)), (CAST(100000000.1 AS DOUBLE), CAST(100000000.1 AS DOUBLE)), (CAST(100000000.1 AS DOUBLE), CAST(100000000.1 AS DOUBLE))) AS t(x, y)` gives `var_samp 0.0, var_pop 0.0`
  - `SELECT var_samp(x) AS var_samp, var_pop(x) AS var_pop, stddev_samp(x) AS stddev_samp, stddev_pop(x) AS stddev_pop, covar_samp(x, y) AS covar_samp, covar_pop(x, y) AS covar_pop, corr(x, y) AS corr FROM (VALUES (CAST(NULL AS DOUBLE), CAST(NULL AS DOUBLE))) AS t(x, y)` gives `every aggregate NULL`
  - `SELECT var_samp(x) AS var_samp, var_pop(x) AS var_pop, stddev_samp(x) AS stddev_samp, stddev_pop(x) AS stddev_pop, covar_samp(x, y) AS covar_samp, covar_pop(x, y) AS covar_pop, corr(x, y) AS corr FROM (VALUES (CAST(3.0 AS DOUBLE), CAST(6.0 AS DOUBLE))) AS t(x, y)` gives `var_samp NULL, var_pop 0.0, stddev_samp NULL, stddev_pop 0.0`
- 2026-11-16, manual-repro, by session optimistic-hopper-2d1785 (probes from the orchestrator's backlog), scripts ov.py, dq.py, dq2.py, dq3.py, dq4.py, spo.py
  - DuckDB 2.0.0: `var_samp`, `var_pop`, `stddev_samp`, `stddev_pop`, `covar_samp`, `covar_pop` of x = y = \[1e308, 1e308\]: 0.0; `corr(x, y)`: NaN.
- 2026-11-16, manual-repro, by session optimistic-hopper-2d1785 (#1476 review: rulings 4.3 and 5.5), the probe scripts of the review rerun against DuckDB 2.0.0 and Polars 2.1.0
  - DuckDB 2.0.0: `var_pop` of \[1e150, 3e150\]: 9.999999999999999e+299 (the exact variance, rounded once, is 1.0000000000000002e+300); of \[1e130, 2e130, 4e130\]: 1.5555555555555556e+260 (exact 1.555555555555556e+260).
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 5 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-var-stddev


# windows


## duckdb-ntile: NTILE: the SQL standard's buckets, the larger first


Engine: duckdb 2.0.0; area: windows; status: no-finding; evidence: probe.


Verdict: `ntile_spread`: the SQL standard's

Of `n` rows in `k` buckets, the first `n % k` buckets hold `⌊n / k⌋ + 1` rows: 10 rows in 3 are 4, 3, 3; in 4 are 3, 3, 2, 2; in 6 are 2, 2, 2, 2, 1, 1. With more buckets than rows each row gets its own (`ntile(12)` of 10 rows is 1 … 10). Ties and NULLs in the order take buckets by their position.

`ntile(NULL)` is NULL; `ntile(0)` and a negative count raise (`Invalid Input Error: Argument for ntile must be greater than zero`).

The reference: The SQL standard's buckets (`ntileOf`, reference-semantics.md, Windows): native on DuckDB. DataFusion spreads the larger buckets out (DF-11).

Options: `ntile_spread`, `raise_set`.

Rows of the choice tables: `win.ntile` `ntile_spread` (any).

Constructs: `ntile`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe observations (duckdb 2.0.0, Python, macOS arm64; session duckdb-characterization-gaps): `python -m sverify_dev.probe --observations` runs each query on a fresh connection under `TimeZone = 'UTC'` (or its own setup) and records the rows as they come; `tests/test_probe.py::test_observations_are_current` checks they are current.
  - probe `ntile-spread` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `ntile-args` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `ntile-zero` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/window/test_ntile.test>


## duckdb-window-arg-order: Ranking functions with an `ORDER BY` of their own rank within the frame


Engine: duckdb 2.0.0; area: windows; status: open; evidence: probe.


Verdict: lead: the SQL lift drops the argument ordering and the frame of `rank`, `percent_rank`, `cume_dist`

DuckDB accepts an `ORDER BY` inside a ranking function's call, `rank(ORDER BY x) OVER w`. The function then orders the rows of its frame by `x`, independently of `w`'s own `ORDER BY`, and the frame applies: `rank(ORDER BY id) OVER (ORDER BY ch ROWS BETWEEN 1 PRECEDING AND 2 PRECEDING)`, an empty frame, gives 1 on every row, `percent_rank` and `cume_dist` 0.0, `ntile(2 ORDER BY id)` NULL. Peers of the argument ordering share a value even when `w` orders them by a further key.

Without the argument `ORDER BY`, the ranking functions ignore the frame and rank by the window's order (duckdb-window-frame).

The reference: Substrait's `rank`, `percent_rank`, `cume_dist` and `ntile` rank by the window's sort and take no ordering of their own, and the reference evaluates them over the partition, whatever the frame (`SubstraitLean`, docs/reference-semantics.md, windows). DuckDB's argument-ordered, framed form has no Substrait counterpart, so the frontend should refuse it. At v2.0.0's tests the SQL lift reads `rank(ORDER BY id) OVER (ORDER BY ch ROWS …)` as `rank() OVER (ORDER BY ch)`: the replay ledger records Lean and the written plan both giving 1, 2, 2 where DuckDB gives 1, 1, 1. The lift's `window` (`python/src/sverify/sql_lift/_base.py`, the `_RANKING` branch) reads no argument of a ranking function other than `ntile`'s count, and `ntile(2 ORDER BY id)` is refused only because the count is not a plain constant.

Constructs: `rank`, `percent_rank`, `cume_dist`, `ntile`, `row_number`.

Provenance:

- 2026-11-04, engine-test, by characterization pipeline round 3 (engine tests; aggregates, windows, relations, temporal, nested, strings, execution): Read at tag v2.0.0 (commit d54cbbe3); the tests were not run.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/window/test_rank_orderby.test#L5-L26> rank and percent_rank (ORDER BY (i // 2) DESC) OVER (ORDER BY (i \* 29) % 11): ranks by the argument ordering within the default frame
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/window/test_rank_orderby.test#L51-L74> rank(ORDER BY i // 2) OVER (ORDER BY i // 2 ROWS BETWEEN 3 PRECEDING AND 3 FOLLOWING): 1, 1, 3, 3, 4, 3, 4, 3, 4, 3: the rank is within the moving frame
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/window/test_rank_orderby.test#L76-L102> an argument ordering that is a prefix of the window's does not split peers
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/window/test_cume_dist_orderby.test#L5-L50> cume_dist(ORDER BY …) over the default frame and a moving ROWS frame
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/window/test_empty_frames.test#L84-L150> reversed and empty ROWS frames: cume_dist and percent_rank → 0.0, rank → 1, ntile(2 ORDER BY id) → NULL on every row
- 2026-11-04, replay, by sverify_dev.slt ledger at commit 18e34e66, read in characterization pipeline round 3 (engine tests; aggregates, windows, relations, temporal, nested, strings, execution): The ledger was written before this round, 427 commits before it; the lift's `_RANKING` branch still reads no argument ordering at this commit, so the lead stands.
  - in [`engines/duckdb/replay/window.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/window.json) test_empty_frames.test:88 (cume_dist, percent_rank), :108 (rank), :120 (cume_dist, percent_rank), :140 (rank): disagree, side both; Lean and the written plan give 1, 2, 2 for rank and 1/3, 1, 1 for cume_dist
  - in [`engines/duckdb/replay/window.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/window.json) test_empty_frames.test:131 (ntile(2 ORDER BY id)) refused; test_cume_dist_orderby.test and test_rank_orderby.test refused (WINDOW clause)
- 2026-11-04, source-reading, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/window/window_rank_function.cpp#L16-L36> an argument ORDER BY turns on framing and builds a token tree over the argument orders
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/window/window_rank_function.cpp#L216-L231> rank within \[frame_begin, frame_end) by the token tree, or the peer start clamped to the frame
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/functions/window_functions> argument ORDER BY allowed for all but dense_rank; computed within the frame using the provided ordering
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what the fact states.
  - `SELECT id, rank(ORDER BY id) OVER (ORDER BY ch ROWS BETWEEN 1 PRECEDING AND 2 PRECEDING), percent_rank(ORDER BY id) OVER (ORDER BY ch ROWS BETWEEN 1 PRECEDING AND 2 PRECEDING), ntile(2 ORDER BY id) OVER (ORDER BY ch ROWS BETWEEN 1 PRECEDING AND 2 PRECEDING) FROM (VALUES (1, 'b'), (2, 'a'), (3, 'c')) t(id, ch) ORDER BY id` gives `[(1, 1, 0.0, None), (2, 1, 0.0, None), (3, 1, 0.0, None)]` in [`engines/duckdb/probes/facts_2_0_1.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_2_0_1.py)


## duckdb-window-frame: Default frame: `RANGE` up to the current row's peers with an order, the whole partition without; NULLs last in ranks


Engine: duckdb 2.0.0; area: windows; status: no-finding; evidence: probe.


Verdict: SQL's default frame; ranks put NULLs last both ways

With an `ORDER BY` and no frame, the frame is `RANGE BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW`: a running aggregate includes the current row's peers (`sum` is 60 on both rows with `i = 2`), and `last_value` is the last peer's value. `ROWS` counts rows instead. Without an `ORDER BY` the frame is the whole partition.

`rank`, `dense_rank`, `percent_rank` and `cume_dist` give peers the same value; NULL order keys rank after the others, ascending and descending (`default_null_order` is `NULLS LAST`, F2). Without an order every row is a peer: `rank` 1, `percent_rank` 0, `cume_dist` 1. `lag`, `lead` and `nth_value` give NULL (or the default) outside the partition, `nth_value` within the default frame.

`LAG` and `ROW_NUMBER` over `ORDER BY k` and `ORDER BY k DESC` put the NULL key last in both directions too (`sverify_dev.probe_statistics`, window-null-order).

The reference: The reference's windows follow SQL's default frame, with NULLs placed by the key's direction and `NULLS_LAST` for `UNSPECIFIED` (D8); ties in a window's order are open (`tie_order`).

Options: `default_window_frame`, `null_order`.

Rows of the choice tables: `null_order` (any).

Constructs: `OVER`, `sum`, `count`, `first_value`, `last_value`, `rank`, `dense_rank`, `percent_rank`, `cume_dist`, `lag`, `lead`, `nth_value`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe observations (duckdb 2.0.0, Python, macOS arm64; session duckdb-characterization-gaps): `python -m sverify_dev.probe --observations` runs each query on a fresh connection under `TimeZone = 'UTC'` (or its own setup) and records the rows as they come; `tests/test_probe.py::test_observations_are_current` checks they are current.
  - probe `window-default-frame` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `window-ranks` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `window-no-order` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `window-offsets` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/src/function/window/window_rank_function.cpp>
- 2026-11-07, probe, by sverify_dev.probe_statistics (statistics evidence session for \#918 Part B and D30), duckdb 2.0.0, Python, macOS arm64: k = 1, NULL, 2 in rows i = 0, 1, 2.
  - in [`python/tools/sverify_dev/probe_statistics.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/probe_statistics.py)
  - `SELECT i, k, lag(k) OVER (ORDER BY k, i) AS lag_asc, row_number() OVER (ORDER BY k, i) AS rn_asc, lag(k) OVER (ORDER BY k DESC, i) AS lag_desc, row_number() OVER (ORDER BY k DESC, i) AS rn_desc FROM (VALUES (CAST(1.0 AS DOUBLE), CAST(0.0 AS DOUBLE)), (CAST(NULL AS DOUBLE), CAST(1.0 AS DOUBLE)), (CAST(2.0 AS DOUBLE), CAST(2.0 AS DOUBLE))) AS t(k, i) ORDER BY i` gives `ascending: row_number of k = NULL 3, lag over it 2.0; descending: row_number of k = NULL 3, lag over it 1.0`


## duckdb-window-sum-order: Windowed `SUM`/`AVG` of doubles: a segment tree of fanout 16, or per-thread partials


Engine: duckdb 2.0.0; area: windows; status: open; evidence: probe.


Verdict: a tree of sequential nodes (fanout 16) for framed windows; per-thread sequential partials for a whole-partition frame

A windowed `sum` or `avg` of doubles picks its aggregator in order: DISTINCT a merge sort tree; a frame that is the whole partition (`OVER ()`, or unbounded on both sides, or `CURRENT ROW` in RANGE mode without ORDER BY) `WindowConstantAggregator`; otherwise `WindowSegmentTree` (`sum` has no custom window callback). The constant aggregator adds each thread's rows of a partition in turn to a local state and combines the local states into the partition's state. The segment tree sums each run of 16 rows in turn into a leaf state, and each level combines 16 states of the level below in turn; a frame's state takes the ragged leaf values on its left, then whole nodes level by level, then the ragged right parts, each added in turn. All of it is the aggregate's `+=` and combine (duckdb-sum-double), in `DOUBLE`.

Without PARTITION BY and ORDER BY, a `ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW` frame runs in `PhysicalStreamingWindow`: one running state, updated once per row and never reduced. With the optimizer off, `WindowNaiveAggregator` sums each frame anew. `sum` and `avg` of doubles have no custom window callback (`UnaryAggregate` sets none), so no aggregator subtracts a leaving row's value. `window_sum_algo`: TREE (segment tree, per-thread partials), RUNNING_ADD (streaming), RECOMPUTE (naive).

Order class: (a) a tree whose nodes add their children in turn: fanout 16 for framed windows, with the frame's own node adding up to 15 leaf values and 30 nodes per level; per-thread sequential partials combined in finishing order for whole-partition frames. (b) Any tree: \|ŝ − s\| ≤ γ_h Σ\|x_i\| with h the most additions on one value's path (Higham §4.2); h ≤ n − 1 always, and for a framed window of n rows h grows with 45·⌈log₁₆ n⌉ (15 in each node on the way up, up to 30 in the frame's node per level), an estimate from the code's shape. `avg` divides once more. Within \#85's bounds. (c) The source below; a probe at one thread gives 0.9999999999999999 for a running sum and an `OVER ()` sum of ten 0.1, the same as adding them in turn. (d) ANY (`FloatSums`): a framed window's sum is a tree sum of the frame's values, which SEQUENTIAL does not cover for frames over 16 rows. A whole-partition frame at one thread is SEQUENTIAL.

The docs are silent on the summation order of windowed aggregates: a docs gap. No upstream test pins the double rounding; it may change between versions.

The reference: `sum_order` over the frame: `SUM` and `AVG` of the frame's doubles are `floatSumCR` and `floatAvgCR` (D25), as for `SUM` of doubles; DuckDB's tree is within the plan's bound (`StdModel.epsilon_sum_cr`).

Options: `sum_order`, `rounding`, `window_sum_algo`.

Rows of the choice tables: `agg.fsum` `sum_order` (fp64); `agg.fsum` `rounding` (fp64); `win.agg` `window_sum_algo` (any).

Constructs: `sum OVER`, `avg OVER`.

See: issues [\#54](https://github.com/AlexanderNenninger/substrait-lean/issues/54), [\#85](https://github.com/AlexanderNenninger/substrait-lean/issues/85), [\#1032](https://github.com/AlexanderNenninger/substrait-lean/issues/1032).

Provenance:

- 2026-11-04, source-reading, by characterization pipeline round 5 (summation order classes): Read at tag v2.0.0 (commit d54cbbe3).
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/window/window_aggregate_function.cpp#L54-L85> aggregator choice: distinct, constant, custom, segment tree, naive
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/window/window_constant_aggregator.cpp#L97-L162> WindowConstantAggregator::CanAggregate: whole-partition frames
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/window/window_constant_aggregator.cpp#L285-L297> Finalize: local state combined into the global one
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/window/window_segment_tree.cpp#L14-L31> WindowSegmentTree::CanAggregate
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/window/window_segment_tree.cpp#L66-L67> TREE_FANOUT = 16
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/window/window_segment_tree.cpp#L208-L229> FlushStates: update or combine callbacks
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/window/window_segment_tree.cpp#L543-L640> EvaluateUpperLevels: left parts, whole nodes, right parts in order
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/window/window_segment_tree.cpp#L642-L700> EvaluateLeaves: ragged leaf values
  - <https://epubs.siam.org/doi/10.1137/1.9780898718027.ch4> Higham, Accuracy and Stability of Numerical Algorithms (2nd ed., SIAM 2002), ch. 4 Summation: §4.2 recursive, pairwise and any-order bounds; §4.3 compensated summation
- 2026-11-04, probe, by characterization pipeline round 5 (summation order classes): DuckDB 2.0.0 (Python, macOS arm64), a scratch script. Ten rows fit one leaf, so this shows the sequential leaf; a frame over more than 16 rows that tells the tree from the sequential sum is still to probe.
  - `SET threads = 1; SELECT sum(v) OVER (ORDER BY i ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)::VARCHAR FROM (SELECT 0.1::DOUBLE v, i FROM range(10) r(i)) QUALIFY i = 9; SELECT sum(v) OVER ()::VARCHAR FROM (SELECT 0.1::DOUBLE v, i FROM range(10) r(i)) LIMIT 1` gives `0.9999999999999999 and 0.9999999999999999`
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/functions/window_functions> silent on summation order and segment trees
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/window/segment_tree_leaf_batches.test#L11-L28> segment-tree frames across fan-in boundaries, integer sums at threads 1 and 8; no upstream test pins the double rounding
- 2026-11-07, source-reading, by session local_974f7865 side session (#1032 window-sum research subagent): Read at tag v2.0.0 (commit d54cbbe3).
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/execution/operator/aggregate/physical_streaming_window.cpp#L179-L197> streaming eligibility: running totals
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/execution/operator/aggregate/physical_streaming_window.cpp#L292-L305> one update per row
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/include/duckdb/function/aggregate_function.hpp#L689-L703> UnaryAggregate: no window callback
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/window/window_custom_aggregator.cpp#L10-L30> the custom aggregator needs a window callback
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/window/window_naive_aggregator.cpp#L223-L238> naive: each frame anew
- 2026-11-07, probe, by session local_974f7865 side session (#1032): DuckDB 2.0.0 (Python, macOS arm64), default settings. A sliding accumulator (add the entering row, subtract the leaving one) would carry 1e16 and give 0.0 for the frames \[1, 1\]; summing the frame's own values gives 2.0.
  - in [`python/tools/sverify_dev/probe_window_sums.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/probe_window_sums.py) python -m sverify_dev.probe_window_sums -spark
  - `SELECT i, sum(v) OVER (ORDER BY i ROWS BETWEEN 1 PRECEDING AND CURRENT ROW) AS s FROM (VALUES (0, 1e16), (1, 1.0), (2, 1.0), (3, 1.0), (4, 1.0)) AS t(i, v) ORDER BY i` gives `1e16, 1e16, 2.0, 2.0, 2.0`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 2 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-window-sum-order


# relations


## duckdb-F2: NULLs in `ORDER BY`


Engine: duckdb 2.0.0; area: relations; status: no-finding; evidence: probe.


Verdict: frontend

DuckDB puts NULLs last in both directions; DataFusion puts them first for `DESC`.

The reference: The replay writes the order out and follows `SET default_null_order`.

Options: `null_order`.

Rows of the choice tables: `null_order` (any).

Constructs: `ORDER BY`.

Settings: `{"default_null_order": "nulls_last"}`.

See: upstream ledger [ST-7](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/spec-gaps.md#ST-7).

Provenance:

- 2026-11-01, replay, by commit 20b02e9: Recorded from the replay's translation of DuckDB's SQL to DataFusion's (`sverify_dev.slt.translate`).
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what the fact states.
  - `SELECT list(x ORDER BY x ASC), list(x ORDER BY x DESC) FROM (VALUES (2), (NULL), (1)) t(x)` gives `[([1, 2, None], [2, 1, None])]` in [`engines/duckdb/probes/facts_2_0_1.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_2_0_1.py)


## duckdb-asof-join: `ASOF [LEFT] JOIN ... ON eqs AND l.t >= r.t` matches the shape of sverify.asof_join


Engine: duckdb 2.0.0; area: relations; status: no-finding; evidence: probe.


Verdict: no-finding: the join returns a result the as-of shape allows

Per left row, the right row of its equality group with the greatest `r.t` at or before `l.t` (`l.t >= r.t`, equal values match). A NULL key or a NULL `t` on either side never matches. LEFT keeps the unmatched left rows with NULLs, INNER drops them. Equal left rows each keep their match: the join returns one row per matched left row. At a tie on `r.t` the result is one of the tied rows, whole (every right column comes from the same row). With no equality there is one group. An empty right side matches nothing; an empty left side gives no rows.

Probed on DATE, TIMESTAMP, INTEGER, BIGINT and VARCHAR `t` and on INTEGER and VARCHAR keys. Doubles are not covered (NaN and the zeros): the writer keeps the range join for them (ruling 162 A3). The strict and mirrored comparisons (`>`, `<=`, `<`) are not covered either: the writer emits `>=` only.

The reference: [sverify.asof_join](../reference/asof_join.md#sverify.asof_join) and the lift of DuckDB's `ASOF JOIN` (`sverify.sql_lift`, \#805) write the shape: the left rows numbered, the inner (left) join on the equalities and `NOT(l.t < r.t)`, ranked per left row by `r.t` descending, the first kept. The DuckDB writer emits `ASOF JOIN` for that shape (#1447 item 6); at a tie on `r.t` the pick may differ from the range join's, and the report says [deterministic](../reference/types.Route.md#sverify.types.Route.deterministic) is false there.

Constructs: `ASOF JOIN`, `ASOF LEFT JOIN`.

Provenance:

- 2026-11-20, probe, by Claude session for \#1447 (duckdb 2.0.0, Python)
  - `SELECT l.id, r.v FROM (VALUES (1,5,1),(1,10,2),(1,10,3),(1,4,4),(2,7,5),(NULL,7,6),(3,NULL,7),(4,9,8),(1,NULL,9)) AS l(k,t,id) ASOF LEFT JOIN (VALUES (1,5,100),(1,8,101),(1,8,102),(2,7,103),(2,9,104),(NULL,7,105),(3,NULL,106),(3,1,107),(1,NULL,108)) AS r(k,t,v) ON l.k = r.k AND l.t >= r.t ORDER BY l.id` gives `[(1, 100), (2, 101), (3, 101), (4, None), (5, 103), (6, None), (7, None), (8, None), (9, None)]`
  - `SELECT l.id, r.v FROM (VALUES (1,5,1),(1,10,2),(1,10,3),(1,4,4),(2,7,5),(NULL,7,6),(3,NULL,7),(4,9,8),(1,NULL,9)) AS l(k,t,id) ASOF JOIN (VALUES (1,5,100),(1,8,101),(1,8,102),(2,7,103),(2,9,104),(NULL,7,105),(3,NULL,106),(3,1,107),(1,NULL,108)) AS r(k,t,v) ON l.k = r.k AND l.t >= r.t ORDER BY l.id` gives `[(1, 100), (2, 101), (3, 101), (5, 103)]`
  - `SELECT l.id, r.v, r.t FROM (VALUES (1,5,1),(1,10,2),(1,10,3),(1,4,4),(2,7,5),(NULL,7,6),(3,NULL,7),(4,9,8),(1,NULL,9)) AS l(k,t,id) ASOF LEFT JOIN (VALUES (1,5,100),(1,8,101),(1,8,102),(2,7,103),(2,9,104),(NULL,7,105),(3,NULL,106),(3,1,107),(1,NULL,108)) AS r(k,t,v) ON l.k = r.k AND l.t >= r.t WHERE l.id IN (1, 2, 3) ORDER BY l.id` gives `[(1, 100, 5), (2, 101, 8), (3, 101, 8)]`
  - `SELECT l.id, r.v FROM (VALUES (1,5,1),(1,10,2),(1,10,3),(1,4,4),(2,7,5),(NULL,7,6),(3,NULL,7),(4,9,8),(1,NULL,9)) AS l(k,t,id) ASOF LEFT JOIN (VALUES (1,5,100),(1,8,101),(1,8,102),(2,7,103),(2,9,104),(NULL,7,105),(3,NULL,106),(3,1,107),(1,NULL,108)) AS r(k,t,v) ON l.k = r.k AND l.id = r.v - 99 AND l.t >= r.t ORDER BY l.id` gives `[(1, 100), (2, 101), (3, 102), (4, None), (5, None), (6, None), (7, None), (8, None), (9, None)]`
  - `SELECT l.id, r.v FROM (VALUES (1,5,1),(1,10,2),(1,10,3),(1,4,4),(2,7,5),(NULL,7,6),(3,NULL,7),(4,9,8),(1,NULL,9)) AS l(k,t,id) ASOF LEFT JOIN (VALUES (1,5,100),(1,8,101),(1,8,102),(2,7,103),(2,9,104),(NULL,7,105),(3,NULL,106),(3,1,107),(1,NULL,108)) AS r(k,t,v) ON l.t >= r.t ORDER BY l.id` gives `[(1, 100), (2, 104), (3, 104), (4, 107), (5, 103), (6, 103), (7, None), (8, 104), (9, None)]`
  - `SELECT l.id, r.v FROM (VALUES (1,5,1),(1,10,2),(1,10,3),(1,4,4),(2,7,5),(NULL,7,6),(3,NULL,7),(4,9,8),(1,NULL,9)) AS l(k,t,id) ASOF LEFT JOIN (SELECT * FROM (VALUES (1,5,100),(1,8,101),(1,8,102),(2,7,103),(2,9,104),(NULL,7,105),(3,NULL,106),(3,1,107),(1,NULL,108)) AS r(k,t,v) WHERE false) r ON l.k = r.k AND l.t >= r.t ORDER BY l.id` gives `[(1, None), (2, None), (3, None), (4, None), (5, None), (6, None), (7, None), (8, None), (9, None)]`
  - `SELECT count(*) FROM (SELECT * FROM (VALUES (1,5,1),(1,10,2),(1,10,3),(1,4,4),(2,7,5),(NULL,7,6),(3,NULL,7),(4,9,8),(1,NULL,9)) AS l(k,t,id) WHERE false) l ASOF JOIN (VALUES (1,5,100),(1,8,101),(1,8,102),(2,7,103),(2,9,104),(NULL,7,105),(3,NULL,106),(3,1,107),(1,NULL,108)) AS r(k,t,v) ON l.k = r.k AND l.t >= r.t` gives `[(0,)]`
  - `SELECT count(*) FROM (VALUES (1,5,1),(1,10,2),(1,10,3),(1,4,4),(2,7,5),(NULL,7,6),(3,NULL,7),(4,9,8),(1,NULL,9)) AS l(k,t,id) ASOF LEFT JOIN (VALUES (1,5,100),(1,8,101),(1,8,102),(2,7,103),(2,9,104),(NULL,7,105),(3,NULL,106),(3,1,107),(1,NULL,108)) AS r(k,t,v) ON l.k = r.k AND l.t >= r.t` gives `[(9,)]`
  - `SELECT a.t, b.t FROM (SELECT DATE '2024-01-02'::DATE AS t) a ASOF LEFT JOIN (SELECT DATE '2024-01-01'::DATE AS t) b ON a.t >= b.t` gives `[(datetime.date(2024, 1, 2), datetime.date(2024, 1, 1))]`
  - `SELECT a.t, b.t FROM (SELECT TIMESTAMP '2024-01-02 00:00:00'::TIMESTAMP AS t) a ASOF LEFT JOIN (SELECT TIMESTAMP '2024-01-01 00:00:00'::TIMESTAMP AS t) b ON a.t >= b.t` gives `[(datetime.datetime(2024, 1, 2, 0, 0), datetime.datetime(2024, 1, 1, 0, 0))]`
  - `SELECT a.t, b.t FROM (SELECT 5::BIGINT AS t) a ASOF LEFT JOIN (SELECT 3::BIGINT AS t) b ON a.t >= b.t` gives `[(5, 3)]`
  - `SELECT a.t, b.t FROM (SELECT 5::INTEGER AS t) a ASOF LEFT JOIN (SELECT 3::INTEGER AS t) b ON a.t >= b.t` gives `[(5, 3)]`
  - `SELECT a.t, b.t FROM (SELECT 'b'::VARCHAR AS t) a ASOF LEFT JOIN (SELECT 'a'::VARCHAR AS t) b ON a.t >= b.t` gives `[('b', 'a')]`
  - `SELECT a.k, b.v FROM (SELECT 'x' AS k, 5 AS t) a ASOF LEFT JOIN (SELECT 'x' AS k, 4 AS t, 7 AS v) b ON a.k = b.k AND a.t >= b.t` gives `[('x', 7)]`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 14 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-asof-join


## duckdb-clustered: No clustering-only sort: an `ORDER BY` on the keys


Engine: duckdb 2.0.0; area: relations; status: no-finding; evidence: probe.


Verdict: `clustered`: an `ORDER BY` on the keys

DuckDB's SQL has no direction that only brings equal keys together (`ORDER BY 1 CLUSTERED` is a syntax error). A sort on the keys clusters them, at the cost of a sort.

The reference: `SORT_DIRECTION_CLUSTERED` allows any order with equal keys adjacent (docs/core-semantics.md, `clustered`); a sorted order is one of them, so an `ORDER BY` on the keys refines it.

Options: `clustered`.

Rows of the choice tables: `clustered` (any).

Constructs: `ORDER BY`.

Provenance:

- 2026-11-04, probe, by sverify_dev.probe observations (duckdb 2.0.0, Python, macOS arm64; session duckdb-characterization-gaps): `python -m sverify_dev.probe --observations` runs each query on a fresh connection under `TimeZone = 'UTC'` (or its own setup) and records the rows as they come; `tests/test_probe.py::test_observations_are_current` checks they are current.
  - probe `clustered-syntax` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)


## duckdb-set-operations: Set operations: bag `UNION ALL`; `INTERSECT`, `EXCEPT` with NULLs and NaNs equal; `ALL` keeps `min(m, n)` and `m − n`


Engine: duckdb 2.0.0; area: relations; status: no-finding; evidence: probe.


Verdict: native, as the reference's

`UNION ALL` keeps every row; `UNION`, `INTERSECT` and `EXCEPT` remove duplicates, with NULL equal to NULL and NaN equal to NaN of either sign. `INTERSECT ALL` keeps `min(m, n)` copies of a row (three 1s and two give two), `EXCEPT ALL` `max(m − n, 0)` (three and two give one; one NULL of two is left).

No set operation promises an order. The column types unify as in other expressions (`1 UNION 1.5` is `DECIMAL(11,1)`).

The reference: `UNION ALL` is bag union and `UNION DISTINCT` its `distinct`; `INTERSECT` and `EXCEPT` are semi and anti joins with NULLs equal, then `DISTINCT`, and the `ALL` forms number equal rows, so `m` and `n` copies leave `min(m, n)` and `max(m − n, 0)` (#344). Grouping keys use `NAN_IS_NAN`.

Options: `set_operations`, `null_join_keys`.

Constructs: `UNION`, `UNION ALL`, `INTERSECT`, `INTERSECT ALL`, `EXCEPT`, `EXCEPT ALL`.

See: issues [\#344](https://github.com/AlexanderNenninger/substrait-lean/issues/344).

Provenance:

- 2026-11-04, probe, by sverify_dev.probe observations (duckdb 2.0.0, Python, macOS arm64; session duckdb-characterization-gaps): `python -m sverify_dev.probe --observations` runs each query on a fresh connection under `TimeZone = 'UTC'` (or its own setup) and records the rows as they come; `tests/test_probe.py::test_observations_are_current` checks they are current.
  - probe `set-operations` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `set-operation-types` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - <https://github.com/duckdb/duckdb/blob/d54cbbe3df17e8e5ce68312f483b4155836112aa/test/sql/setops/test_setops.test>


## duckdb-sort-ties: Ties of a sort and the input order of aggregates are not guaranteed


Engine: duckdb 2.0.0; area: relations; status: no-finding; evidence: probe.


Verdict: `tie_order`: any order (`ORDER BY` may not be stable)

"ORDER BY may not use a stable algorithm": rows that tie on every key come out in any order. `JOIN`, `UNION`, `GROUP BY` and whole-table aggregation do not preserve the order of rows either; `FROM` a single table, `WHERE`, `SELECT`, `LIMIT`, `OFFSET`, `UNION ALL` and a window with an empty `OVER` do (Order Preservation).

`list` (`array_agg`) and [string_agg](../reference/sql.Dialect.md#sverify.sql.Dialect.string_agg) are order-sensitive and "can have non-deterministic results without ordering"; an `ORDER BY` in the call sorts the values first, and the docs give that sort no stability either, so ties on its keys take any order.

For windows (`row_number`, `ntile`, `lag`, …) the docs only say that without an `ORDER BY` the results "are not well-defined"; the order of peers is for round 2.

Round 2 (source): every sort, `ORDER BY`, a window's partition and order, and an aggregate's `ORDER BY`, goes through the same `Sort`. Each thread sorts its rows' keys with vergesort, which falls back to ska_sort, an in-place radix sort; neither is stable, and the key holds only the sort columns. The threads' sorted runs are then merged (K-way Merge Path). Rows that tie on every key come out in an order that depends on the sort and on how rows were split between threads.

Windows: `row_number` is the row's position in its sorted partition, and `ntile` is computed from that position, so both depend on the order of peers. `rank`, `dense_rank`, `percent_rank` and `cume_dist` step at the start of each peer group and give every peer the same value, so they do not. `lag`, `lead`, `first_value`, `last_value` and `nth_value` read rows by their position in the frame, so a peer's value depends on the order of the peers.

Round 4 (probes): over 1M rows with 10 distinct keys, `ORDER BY k`, `row_number`, `ntile` and `lag` over `ORDER BY k`, and `list(i ORDER BY k)` return the peers in a different order in each of five runs at 4 threads. At 1 thread the result repeats, and still is not the input order. A top-N (`ORDER BY k LIMIT 5`) gave the same rows every time.

The reference: `tie_order`: any order of the ties (docs/core-semantics.md); the reference fixes nothing, and a plan that needs one order is refused or made `tie_free`. DuckDB's is one of them.

Options: `tie_order`.

Rows of the choice tables: `tie_order` (any); `agg.seq` `tie_order` (any); `agg.list` `tie_order` (any); `win.rank` `tie_order` (any); `win.ntile` `tie_order` (any); `win.value` `tie_order` (any).

Constructs: `ORDER BY`, `list`, `array_agg`, [string_agg](../reference/sql.Dialect.md#sverify.sql.Dialect.string_agg), `row_number`, `rank`, `ntile`, `lag`, `lead`, `first_value`, `last_value`, `nth_value`.

Provenance:

- 2026-11-04, docs, by characterization pipeline round 1 (docs; aggregates, windows, relations, temporal, nested, strings): Docs for DuckDB 2.0 (duckdb.org/docs/2.0).
  - <https://duckdb.org/docs/2.0/sql/dialect/order_preservation> ORDER BY (specifically, ORDER BY may not use a stable algorithm); aggregation input order not guaranteed
  - <https://duckdb.org/docs/2.0/sql/functions/aggregates> ORDER BY Clause in Aggregate Functions: list, string_agg are order-sensitive
  - <https://duckdb.org/docs/2.0/sql/functions/window_functions> Partition and Ordering: without ORDER BY not well-defined
- 2026-11-04, source-reading, by characterization pipeline round 2 (source; aggregates, windows, relations, temporal, nested, strings): Read at tag v2.0.0 (commit d54cbbe3). The third-party sorts (vergesort, ska_sort) are known unstable algorithms; their sources were not read line by line.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/common/sort/sorted_run.cpp#L233-L262> TemplatedSort: vergesort with a ska_sort fallback
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/common/sort/sorted_run_merger.cpp#L104-L104> K-way Merge Path over the sorted runs
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/common/sort/hashed_sort.cpp#L686-L686> a window's partitions sorted by Sort
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/execution/operator/aggregate/physical_window.cpp#L370-L383> PhysicalWindow: SortStrategy over partitions and orders
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/aggregate/sorted_aggregate_function.cpp#L131-L147> an aggregate's ORDER BY: the same Sort
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/window/window_rownumber_function.cpp#L203-L207> row_number: row_idx - partition_begin + 1
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/window/window_rownumber_function.cpp#L255-L316> ntile: from the row's position
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/window/window_rank_function.cpp#L94-L105> rank, dense_rank: step at peer_begin
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/window/window_value_function.cpp#L661-L700> lead and lag: by row position in the frame
- 2026-11-04, engine-test, by characterization pipeline round 3 (engine tests; aggregates, windows, relations, temporal, nested, strings, execution): Read at tag v2.0.0 (commit d54cbbe3); the tests were not run. The tests pin no order of ties; they avoid them (distinct keys, `rowsort`, `threads=1`) and say so. `agg.seq`: `list`, [string_agg](../reference/sql.Dialect.md#sverify.sql.Dialect.string_agg) and `first` without an ordering of their own change with the thread count, which the tests document and work around. `win.rank`: `rank` and `percent_rank` do not depend on the order of peers (test_rank_orderby.test); no test pins `row_number` on ties, so the row stays at the source reading. No test pins ties of a sort, of `ntile` or of `lag`/`lead`/`first_value`.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregate_state_export/list_export_state.test#L5-L8> 'list order is only deterministic single-threaded': the test sets threads=1
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregate_state_export/first_last_export_state.test#L5-L8> first/last only deterministic single-threaded: threads=1
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregate_state_export/ordered_aggregate_export_state.test#L5-L11> list(x ORDER BY y) is deterministic at any thread count because every case orders on distinct keys, 'so there are no ties'
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/window/test_window_constant_allocator.test#L5-L26> STRING_AGG(…) OVER (): 'the output is unstable under multi-threading', so the test is statement ok
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/parallelism/intraquery/test_parallel_nested_aggregates.test#L23-L25> first(\[a\]) … GROUP BY at threads=4: 'non-deterministic so we can't check the result'
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/window/test_rank_orderby.test#L76-L102> rank and percent_rank give peers of their own ORDER BY the same value even when the window orders them by a further key: ids 1 and 2 of k = 1 → 1, 0.0
- 2026-11-04, probe, by characterization pipeline round 4 (probes; duckdb 2.0.0, Python, macOS arm64): A scratch script outside the harness, since the results vary run to run.
  - `CREATE TABLE w AS SELECT i, i % 10 k FROM range(1000000) r(i); SELECT i FROM w ORDER BY k; SELECT row_number() / ntile(7) / lag(i) OVER (ORDER BY k) FROM w; SELECT list(i ORDER BY k) FROM w -- five runs each per SET threads = 1, 4` gives `threads = 1: the same result in all five runs for each, but not the input order (row_number 1 … 5 go to i = 20, 40, 30, 0, 10); threads = 4: five distinct results in five runs for each; ORDER BY k LIMIT 5 gives 0, 10, 20, 30, 40 every time at both (at 2.0.1 it varied at 4 threads: 2 of 5 runs gave 122880, 122890, 122900, 122910, 122920)`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1: ties come in a different order run to run at 4 threads and repeat at 1 thread, as recorded; the top-N's LIMIT 5 is no longer stable at 4 threads (2 of 5 runs differed), which the `tie_order` row's rerun (`tiesPermuted`) already allows.
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) python facts_replay.py duckdb-sort-ties, five runs at threads = 1 and threads = 4


# execution


## duckdb-exec-cte-shared: A CTE read twice in one statement is evaluated once


Engine: duckdb 2.0.0; area: execution; status: open; evidence: probe.


Verdict: materialized once by default; NOT MATERIALIZED evaluates it per reference

A CTE that a statement reads twice is evaluated once by default: a CTE with random() joined with itself on its key has no row whose two reads differ, in three runs; a scalar CTE read by two subqueries gives equal values. WITH … AS MATERIALIZED does the same; WITH … AS NOT MATERIALIZED evaluates the CTE per reference, and every row's two reads differ.

So a check root and a sink root written as one statement over one CTE read the same evaluation of a double SUM in it on DuckDB, unless the CTE is NOT MATERIALIZED. The statement runs in one transaction's snapshot (MVCC), so both reads see one version of the tables.

The reference: The reference evaluates a plan once per catalog: Rel.eval of a shared subplan is one value. Which evaluation an engine reads is outside the model (#929's margin check).

Options: `parallel_nondeterminism`.

Constructs: `WITH`, `CTE`.

Settings: `{"threads": "the host's core count"}`.

See: issues [\#929](https://github.com/AlexanderNenninger/substrait-lean/issues/929).

Provenance:

- 2026-11-08, probe, by \#929 margin check design (session tolerance-step-a)
  - `CREATE TABLE t AS SELECT range AS i FROM range(1000); WITH c AS (SELECT i, random() AS r FROM t) SELECT count(*) FROM c a JOIN c b USING (i) WHERE a.r <> b.r` gives `0 (three runs); with WITH c AS NOT MATERIALIZED: 1000; WITH c AS MATERIALIZED: 0; (SELECT r FROM c) = (SELECT r FROM c) for a scalar CTE: true`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 1 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-exec-cte-shared


## duckdb-exec-filter-pushdown: Filter pushdown: a raising filter crosses a join, and runs on one input even when the other is empty


Engine: duckdb 2.0.0; area: execution; status: open; evidence: probe.


Verdict: raising filters kept above projections; pushed into join inputs, outside the reference's loose model only when the other input is empty (probed: it raises)

Undocumented. In the optimizer at v2.0.0, a filter that can raise (`CanThrow`) is not pushed through a projection: it stays on top (`pushdown_projection.cpp`), and filter pullup keeps fallible predicates below a projection. Only internal barrier expressions (`__internal_barrier`, for secure views) are held above every operator that can remove rows (`FilterPushdown::Rewrite`).

An inner join is turned into a cross product whose conditions and the filters above it are pushed to the side they reference, with no `CanThrow` test (`pushdown_inner_join.cpp`, `pushdown_cross_product.cpp`); a left join pushes its left-side filters the same way (`pushdown_left_join.cpp`), and the join order optimizer moves filters to the lowest join that binds them. A filter over a filter merges both conjunct lists, the upper one first.

The reference's issue analysis already allows most of this: filter and join conditions are evaluated on `Rel.loose`, the input with filters removed and inner joins widened to cross joins (`analysis/Sverify/Analysis/Safety.lean`), so a `WHERE` over an inner or left join covers every row of each input, and a merged filter covers the rows the lower filter would remove. The gap left is an empty other input: the loose cross product is then empty and the reference reports no issue, while DuckDB evaluates the pushed filter on every row of the side it was pushed into. So `SELECT … FROM a JOIN b ON a.k = b.k WHERE 10 // a.x > 1` with `b` empty appears to raise on `a.x = 0`. This is from reading the code: a probe must confirm it (the hash join may skip the probe side when the build side is empty).

The other way round, DuckDB can raise less than the reference: a `LIMIT` stops the scan, so `WHERE s::INT = 10 LIMIT 1` does not raise on the unconvertible rows after the first match (DuckDB's test). That keeps the no-error guarantee.

Round 3 (engine tests): test_barrier.test pins it: with `join_filter_pushdown` off, `SELECT … FROM secrets JOIN allowed ON … WHERE s::INT = 42` raises on the secret row the join removes, and `__internal_barrier` keeps the filter above the join. A `LIMIT` above a raising scan filter stops the scan before the bad rows (test_throwing_filter_pushdown.test).

Round 4 (probes): with `b` empty, `SELECT * FROM a JOIN b ON a.k = b.k WHERE 10 // a.x > 1` raises `Division by zero` on `a`'s row with `x = 0`; so do the cast `a.s::INTEGER > 1` and `b LEFT JOIN a` with the filter on `a` (the filter makes the join inner). `EXPLAIN` shows the filter in `a`'s scan. With `b = {2}`, the row `k = 1, x = 0` is removed by the dynamic join filter in the scan before the division runs, and nothing raises; with `join_filter_pushdown` disabled it raises, on a row the reference's loose model also evaluates. So the empty other input is the case outside the reference (DD-24).

No upstream test pins a raising filter pushed below a join whose other input is empty; it may change between versions.

The reference: The reference evaluates an expression only on the rows its operator sees: a `CASE` branch on the rows that reach it, a filter's condition on the rows below it, a join condition on the pairs it forms. Its issue analysis (`Rel.HasIssue`, `analysis/Sverify/Analysis/Safety.lean`; docs/how-it-works.md) trusts the engine's evaluation order: `CASE` is lazy, `AND`/`OR` are not, and filter and join conditions may run before the filters below them. A plan [verify](../reference/verify.md#sverify.verify) reports error-free must run without error, so an engine that evaluates a raising expression on rows outside that model breaks the guarantee. sverify's DuckDB SQL writes a filter over a join as a `WHERE` over the join, which the optimizer is then free to push.

Options: `evaluation_order`.

Constructs: `WHERE`, `JOIN`, `LIMIT`.

See: upstream ledger [DD-24](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/upstream-bugs.md#DD-24), [ST-12](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/spec-gaps.md#ST-12).

Provenance:

- 2026-11-04, source-reading, by characterization pipeline round 1 (execution)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/optimizer/pushdown/pushdown_projection.cpp#L149-L162> a filter that can throw stays on top of the projection
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/optimizer/filter_pushdown.cpp#L82-L120> barrier filters are held above operators that remove rows
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/include/duckdb/planner/expression/expression_barrier.hpp#L15-L28> barriers mark expressions whose evaluation is observable
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/optimizer/pushdown/pushdown_inner_join.cpp#L11-L52> inner join: conditions and filters pushed to the sides, no CanThrow test
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/optimizer/pushdown/pushdown_left_join.cpp#L111-L165> left join: filters on the left side pushed, no CanThrow test
- 2026-11-04, engine-test, by characterization pipeline round 1 (execution): Read, not replayed. Leads on main (paths at v2.0.0 to check): test/optimizer/pullup_join_expression_semantics.test, test/sql/optimizer/secure_view_fallible_functions.test, test/sql/window/window_scalarized_canthrow.test.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/filter/test_throwing_filter_pushdown.test#L55-L58> LIMIT stops before the unconvertible rows
- 2026-11-04, source-reading, by characterization pipeline round 2 (execution): Confirms round 1's reading: inner joins (via the cross product) and the left side of left joins push filters into their inputs whatever CanThrow says; only projections, filter pullup through projections, full-outer coalesce pushdown and derived bounds test it. Filter over filter merges both conjunct lists, upper first, so a raising upper conjunct can run before the lower filter's guard. Checked against the reference's loose model (Rel.loose, analysis/Sverify/Analysis/Safety.lean L1031-L1075): filter conditions are evaluated on the input with filters removed and inner joins widened to cross joins, so a WHERE over an inner or left join already covers every row of each input, except when the other input is empty (the cross product is then empty while DuckDB still scans the pushed side). The description's 'which the reference never evaluates' overstates the gap; see the round 2 report.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/optimizer/pushdown/pushdown_cross_product.cpp#L80-L105> filters go to the side they reference, no CanThrow test
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/optimizer/pushdown/pushdown_left_join.cpp#L134-L149> left join: left-side filters pushed into the left input, no CanThrow test
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/optimizer/pushdown/pushdown_outer_join.cpp#L122-L127> full outer join: the coalesce-key pushdown skips filters that CanThrow
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/optimizer/pushdown/pushdown_filter.cpp#L9-L24> filter over filter: the upper filter's conjuncts are added first, then the lower's, into one filter set
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/optimizer/pullup/pullup_projection.cpp#L82-L88> filter pullup keeps fallible predicates and their guards below a projection
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/optimizer/filter_combiner.cpp#L1309-L1312> derived bounds never duplicate a throwing comparison
  - <https://github.com/duckdb/duckdb/tree/v2.0.0/src/optimizer/join_order> the join order optimizer has no CanThrow or IsVolatile test: it moves filters and join conditions to the lowest join that binds them
- 2026-11-04, source-reading, by characterization pipeline round 2 (execution): Narrowed title, verdict and description to the empty-input case: round 1 said the pushed filter runs on rows the reference never evaluates, but Rel.loose covers every row of each input unless the other input is empty. Status stays open.
  - in [`analysis/Sverify/Analysis/Safety.lean`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/analysis/Sverify/Analysis/Safety.lean) Rel.loose: filters removed, inner joins as cross joins; HasIssue evaluates filter and join conditions on it
- 2026-11-04, engine-test, by characterization pipeline round 3 (engine tests; aggregates, windows, relations, temporal, nested, strings, execution): Read at tag v2.0.0 (commit d54cbbe3); the tests were not run. test_barrier.test pins the gap round 2 read: a raising `WHERE` over an inner join is pushed to one side and raises on a row the join removes (the test disables `join_filter_pushdown`, the dynamic join filter, to show it). constant_mark_join.test shows a join skipping its probe-side expressions when the build side is empty; that is a join condition, and no test covers a pushed filter with an empty other side, so that case still wants a probe.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/generic/test_barrier.test#L33-L51> secrets (1,'top_secret'), (2,'42') JOIN allowed (2), with join_filter_pushdown disabled: WHERE sec.s::INT = 42 → Conversion Error on 'top_secret', the row the join removes: the filter is pushed below the join
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/generic/test_barrier.test#L53-L61> WHERE \_\_internal_barrier(sec.s::INT = 42) → 42; the plan keeps the FILTER above the HASH_JOIN
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/generic/test_barrier.test#L83-L99> a barrier stays above a LIMIT: nextval runs 3 times, not 10
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/filter/test_throwing_filter_pushdown.test#L55-L69> WHERE s::INT = 10 LIMIT 1 over parquet → 10, no error; without the LIMIT, or on the table, the scan raises Conversion Error on 'not_a_number'
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/join/mark/constant_mark_join.test#L100-L127> a mark join with an empty build side does not evaluate the probe operand: nextval stays unset, and CASE WHEN nextval(…) \> 0 THEN error(…) … does not raise
- 2026-11-04, probe, by characterization pipeline round 4 (probes; duckdb 2.0.0, Python, macOS arm64): `python -m sverify_dev.probe --observations --write` runs each query on a fresh connection under `TimeZone = 'UTC'` (or its own setup) and records the rows or the error as they come; `tests/test_probe.py::test_observations_are_current` checks they are current. Confirms the gap round 2 read: the pushed filter runs although the other input is empty.
  - probe `exec-pushdown-empty-join` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `exec-pushdown-empty-join-cast` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `exec-pushdown-empty-left-join` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `exec-pushdown-join` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `exec-pushdown-join-no-join-filter` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
- 2026-11-04, docs, by characterization pipeline reverse pass: No upstream test covers a raising filter pushed below a join with an empty other side (the probe of round 4 is the only evidence).
  - <https://duckdb.org/docs/2.0/sql/dialect/order_preservation> silent on which rows a pushed-down, raising filter is evaluated on
- 2026-11-21, replay, by session for \#2045, `sverify_dev.slt optimizer` at duckdb 2.0.1: At 2.0.1 `SELECT sec.s FROM secrets sec JOIN allowed a ON (sec.id = a.id) WHERE sec.s::INT = 42` raises in DuckDB itself, as its test says, and the written plan runs it to `[[42]]`: the engine evaluates the cast of the written SQL after the join. An error-side change (D70): [verify](../reference/verify.md#sverify.verify) reports a domain error for the cast of a string at both versions, so no guarantee rests on the raise.
  - in [`engines/duckdb/replay/optimizer.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/optimizer.json) optimizer/secure_view_pushdown.test:154
- 2026-11-29, probe, by the upstream-bug sweep (follow-up), DuckDB 2.0.1 (Python), macOS arm64: Round 4's result holds on 2.0.1: the pushed filter raises when the other input is empty, and nothing raises once it has a matching row.
  - `SELECT * FROM a JOIN b ON a.k = b.k WHERE 10 // a.x > 1 -- a = {(1, 0, 'x'), (2, 5, '7')}, b empty` gives `Invalid Input Error: Division by zero in expression (10 // x)`
  - `SELECT * FROM a JOIN b ON a.k = b.k WHERE a.s::INTEGER > 1 -- b empty` gives `Conversion Error: Could not convert string 'x' to INT32`
  - `SELECT * FROM b LEFT JOIN a ON a.k = b.k WHERE 10 // a.x > 1 -- b empty` gives `Invalid Input Error: Division by zero`
  - `SELECT * FROM a JOIN b ON a.k = b.k WHERE 10 // a.x > 1 -- b = {2}` gives `[(2, 5, '7', 2)]`


## duckdb-exec-platform: Platform dependence: IEEE where the hardware supports it


Engine: duckdb 2.0.0; area: execution; status: open; evidence: probe.


Verdict: elementary functions call the C++ standard library, so the platform's libm; no bundled math library

The numeric types page says FLOAT and DOUBLE follow IEEE 754 to the extent the processor, operating system and compiler support it, that values out of the double range may cause errors on some platforms but usually become zero or infinity, and that the special-value semantics hold on machines with the required CPU and FPU support.

Source at v2.0.0: the scalar math functions in extension/core_functions/scalar/math/numeric.cpp call the C++ standard library: `std::exp`, `std::pow`, `std::log`, `std::log10`, `std::log2`, `std::sin`, `std::cos`, `std::tan`, `std::asin`, `std::atan2`, `std::cbrt`, the hyperbolic functions, and `std::pow(10, d)` inside `round(x, d)`. DuckDB bundles no portable math library (none under third_party/), so the last bits of these functions are the platform's libm: macOS arm64 for the probes, glibc on Linux x86_64 in CI. `sqrt`, `+`, `-`, `*`, `/` and `fmod` are correctly rounded by IEEE 754 and do not depend on it.

Next rounds: run the double probes (engines/duckdb/replay/probes.json) on homelab (Linux x86_64) and diff them with the macOS arm64 ledger.

Round 4 (probes): a second platform dependence beside libm: the integer `avg` divides in `long double` (duckdb-avg-int), so `avg` of 2^53 + 1, 0, 0 is 3002399751580330.5 on macOS arm64 and should be 3002399751580331 on x86-64 Linux. The homelab run should also compare the 1M-row `var_samp` repro of duckdb-stat-arg-types, since a compiler may contract Welford's update into `fma` on one platform only.

Platform: on Linux x86_64 a NaN that an operation creates is negative, on macOS arm64 positive. DuckDB 2.0.0 gives `signbit(sin('inf'::DOUBLE))` and `signbit('inf'::DOUBLE - 'inf'::DOUBLE)` true and prints `-nan` on Linux, false and `nan` on macOS; Polars 2.1.0's `sin(inf)` has the bits fff8000000000000 on Linux and 7ff8000000000000 on macOS, on both engines. The sign comes from the CPU's default NaN (x86's is negative) and libm. The reference has one NaN, so only `nan_kind` and anything that shows a NaN's sign (signbit, text) depend on the platform.

No upstream test pins this, and none can, since DuckDB's sqllogictests compare floating results within 1 %; it may change between versions.

The reference: The reference treats `sin`, `exp`, `pow` and the other elementary functions as black boxes with stated laws (`docs/reference-semantics.md`), so a last-bit difference is allowed; NaN payloads and signs are not observable values for it (duckdb-R14 for -0.0).

Options: `platform`.

Constructs: `FLOAT`, `DOUBLE`, `sin`, `pow`, `exp`, `ln`.

Settings: `{"platform": ["macOS arm64", "Linux x86_64"]}`.

Provenance:

- 2026-11-04, docs, by characterization pipeline round 1 (execution)
  - <https://duckdb.org/docs/2.0/sql/data_types/numeric.html>
- 2026-11-04, source-reading, by characterization pipeline round 2 (execution): third_party/ at v2.0.0 holds no math library (no fdlibm, openlibm, sleef or crlibm).
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/math/numeric.cpp#L1309> exp: std::exp
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/math/numeric.cpp#L1333-L1340> pow: std::pow
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/math/numeric.cpp#L1477-L1484> ln: std::log
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/math/numeric.cpp#L1844-L1959> sin, cos, tan, asin, atan, atan2: std::
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/math/numeric.cpp#L1007-L1018> round(x, d) scales by std::pow(10, d)
- 2026-11-04, probe, by characterization pipeline round 4 (probes; duckdb 2.0.0, Python, macOS arm64): A scratch query outside the harness: its result differs between platforms, so it cannot be an observation that CI reruns on Linux.
  - `SELECT avg(x)::VARCHAR FROM (VALUES (9007199254740993::BIGINT), (0), (0)) t(x)` gives `'3002399751580330.5' on macOS arm64, where long double is double: double(2^53 + 1) / 3. The exact mean is 3002399751580331, which an 80-bit long double (Linux x86-64) gives; to run on homelab.`
- 2026-11-04, probe, by characterization pipeline platform run (homelab, Linux x86_64, glibc 2.39-0ubuntu8.9; scratchpad ulp_probe.py -n 3000 -seed 1, the same inputs as the macOS run): scratchpad platform_repros.py, run on both machines. Also: integer AVG of (2^53+1, 0, 0) is 3002399751580330.5 and BIGINT var_samp/var_pop of 2^53+1..3 are 6.0/4.0 on both platforms (no long double difference seen); tan(1.0391439199447632) is 1.7002787929535204 on macOS and the correctly rounded 1.7002787929535208 on Linux.
  - `SELECT signbit(sin('inf'::DOUBLE)), sin('inf'::DOUBLE)::VARCHAR, signbit(('inf'::DOUBLE) - ('inf'::DOUBLE))` gives `Linux x86_64: true, -nan, true; macOS arm64: false, nan, false`
  - Polars: pl.DataFrame({'x': \[inf, -inf, 1.039…\] \* 2000}).lazy().select(pl.col('x').sin()).collect(engine=e) for in-memory and streaming: bits fff8000000000000 on Linux, 7ff8000000000000 on macOS
- 2026-11-04, engine-test, by characterization pipeline reverse pass
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sqlite/result_helper.cpp#L543-L594> approximate float comparison; no test pins platform-dependent bits or a NaN's sign


## duckdb-exec-row-order: Row order and order-sensitive aggregates under parallel execution


Engine: duckdb 2.0.0; area: execution; status: open; evidence: probe.


Verdict: insertion order kept for scans, WHERE, LIMIT, UNION ALL; not for joins, GROUP BY, aggregates

The order preservation page guarantees the input order for a single-table `FROM`, `SELECT`, `WHERE`, `LIMIT`, `OFFSET`, `UNION ALL`, `COPY` and an empty `OVER ()`, and for the CSV, JSON and Parquet readers, while `preserve_insertion_order` is true. Joins, `UNION`, `GROUP BY`, whole-table aggregates, `USING SAMPLE` and scalar subqueries guarantee no order. With the setting off, any query without `ORDER BY` may reorder rows.

The aggregates page marks the double versions of `sum`, `fsum` and `favg`, and `first`, `last`, `any_value`, `list` and [string_agg](../reference/sql.Dialect.md#sverify.sql.Dialect.string_agg), as affected by ordering, with non-deterministic results without an `ORDER BY` in the aggregate. Neither page names threads; the dependence on the thread count is implied by the parallel hash aggregate and goes to a probe (sum of doubles at threads 1 and N; existing facts duckdb-sum-double and duckdb-mode-ties).

Round 2 (source): `sum` of doubles is a plain running sum (`NumericSumOperation` with `RegularAdd`, `state.value += input`), and combining two states adds their sums. A grouped aggregate builds one hash table per thread, appends each thread's partitions to the global data in the order the threads finish (under a lock), and combines each partition's chunks in that order; an ungrouped aggregate combines each thread's state into the global one as the thread finishes. So with more than one thread the order of the double additions follows scheduling, and the last bits of a double `SUM` may change between runs. `fsum`/`kahan_sum` use Kahan summation, which narrows the difference. A probe at threads 1 and N goes to the next round.

Round 4 (probes): at 2 and 8 threads a double `sum` over 1M rows changes its last digits between runs and connections, and a sort with ties (`ORDER BY k` with 10 distinct keys over 1M rows) returns the peers in a different order in every run at 4 threads; at 1 thread both repeat (duckdb-float-sum-order, duckdb-sort-ties).

The reference: The reference compares results as bags (`List.Perm`), so row order outside `ORDER BY` is free. `sum_order` is an open option every route allows within the plan's bound; `first`/`any_value` without ordering and `tie_order` allow every order.

Options: `parallel_nondeterminism`.

Constructs: `ORDER BY`, `GROUP BY`, `JOIN`, `SUM`, `first`, `list`, [string_agg](../reference/sql.Dialect.md#sverify.sql.Dialect.string_agg), `any_value`.

Settings: `{"preserve_insertion_order": true, "threads": "the host's core count"}`.

Provenance:

- 2026-11-04, docs, by characterization pipeline round 1 (execution)
  - <https://duckdb.org/docs/2.0/sql/dialect/order_preservation.html>
  - <https://duckdb.org/docs/2.0/sql/functions/aggregates.html>
  - <https://duckdb.org/docs/2.0/configuration/overview.html> preserve_insertion_order, threads
- 2026-11-04, source-reading, by characterization pipeline round 2 (execution)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/distributive/sum.cpp#L206-L207> NumericSumOperation: RegularAdd
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/distributive/sum.cpp#L557-L558> sum(DOUBLE) uses NumericSumOperation
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/include/core_functions/aggregate/sum_helpers.hpp#L107-L117> RegularAdd: value += input
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/include/core_functions/aggregate/sum_helpers.hpp#L212-L218> Combine adds the source sum
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/execution/radix_partitioned_hashtable.cpp#L709-L765> thread-local partitions appended to the global data as threads finish
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/execution/radix_partitioned_hashtable.cpp#L1103> each partition combined in chunk order
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/execution/operator/aggregate/physical_ungrouped_aggregate.cpp#L134-L150> ungrouped: each thread's state combined under a lock
- 2026-11-04, engine-test, by characterization pipeline round 3 (engine tests; aggregates, windows, relations, temporal, nested, strings, execution): Read at tag v2.0.0 (commit d54cbbe3); the tests were not run. The tests document that `first`, `list`, [string_agg](../reference/sql.Dialect.md#sverify.sql.Dialect.string_agg) and `approx_top_k` without an ordering, and the order of grouped output, change with the thread count; they pin single-threaded runs or sort the output. No test pins the last bits of a double `SUM` across thread counts.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/parallelism/intraquery/test_parallel_nested_aggregates.test#L5-L25> threads=4, verify_parallelism: first(\[a\]) … GROUP BY b % 2 is 'non-deterministic so we can't check the result'
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregate_state_export/list_export_state.test#L5-L8> list order deterministic only single-threaded: threads=1
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregate_state_export/first_last_export_state.test#L5-L8> first/last deterministic only single-threaded
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregate_state_export/approx_top_k_export_state.test#L5-L9> approx_top_k forced single-threaded so results are deterministic
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/window/test_window_constant_allocator.test#L5-L26> STRING_AGG OVER (): output unstable under multi-threading
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/window/test_streaming_window.test#L653-L667> the ROLLUP output order is not deterministic, so the test orders it
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/test_kahan_sum.test#L5-L25> a plain double sum depends on the order of the inputs
- 2026-11-04, probe, by characterization pipeline round 4 (probes; duckdb 2.0.0, Python, macOS arm64): Scratch scripts outside the harness, since their results vary run to run.
  - `CREATE TABLE s AS SELECT ((hash(i) % 2000000)::DOUBLE / 7.0) * (CASE WHEN i % 3 = 0 THEN 1e10 ELSE 1 END) v FROM range(1000000) r(i); SELECT sum(v)::VARCHAR, fsum(v)::VARCHAR FROM s -- five runs per SET threads = 1, 2, 8` gives `threads = 1: sum 4.765632474221446e+20 every run; threads = 2: three distinct sums (4.7656324742237205e+20, 4.765632474223721e+20, 4.7656324742237245e+20); threads = 8: four (4.765632474224197e+20 … 4.7656324742242796e+20), and three more over five fresh connections; fsum 4.765632474224275e+20 in every run`
  - `CREATE TABLE s AS SELECT ((hash(i) % 2000000)::DOUBLE / 7.0) * (CASE WHEN i % 3 = 0 THEN 1e10 ELSE 1 END) v FROM range(1000000) r(i); SELECT sum(v::FLOAT)::VARCHAR FROM s -- five runs per SET threads = 1, 8` gives `threads = 1: 4.76563247446436e+20 every run; threads = 8: five distinct sums (4.7656324744670446e+20 … 4.765632474467199e+20)`
  - `CREATE TABLE w AS SELECT i, i % 10 k FROM range(1000000) r(i); SELECT i FROM w ORDER BY k -- and row_number, ntile(7), lag OVER (ORDER BY k), list(i ORDER BY k); five runs per SET threads = 1, 4` gives `threads = 1: one result in five runs for each; threads = 4: five distinct results in five runs for each`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 3 recorded queries (a multi-statement entry checked statement by statement). At 4 threads `ORDER BY k` over ties varied in 2 of 5 runs of the first 2,000 rows (5 of 5 recorded): the order still varies, as stated.
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-exec-row-order


## duckdb-exec-settings: Settings that change results


Engine: duckdb 2.0.0; area: execution; status: open; evidence: probe.


Verdict: eleven documented settings change values or order; five are checked

The configuration reference lists these settings, with their defaults, as changing what a query computes:

- `default_null_order` (`NULLS_LAST`) and `default_order` (`ASCENDING`): sort keys without a placement or direction (duckdb-F2).
- `integer_division` (false): whether `/` of integers divides as integers (duckdb-F1).
- `error_on_division_by_zero` (true) and `ieee_floating_point_ops` (true): division by zero raises or gives NULL; double edge cases give NaN and ±inf or errors and NULL (duckdb-R2, R4, R5, R15-\*).
- `default_collation` (empty): the collation of every string comparison and sort without a `COLLATE`. sverify's SQL writes no collation and assumes byte order (duckdb-F4).
- `scalar_subquery_error_on_multiple_rows` (true, deprecated): off, a scalar subquery with several rows returns an arbitrary one.
- `preserve_insertion_order` (true): off, rows without `ORDER BY` may come in any order (duckdb-exec-row-order).
- `regex_match_operator_semantics` (`partial`): whether the regex match operators match the whole string.
- `dialect_compatibility_mode` (`NONE`): emulates another engine's dialect, for example `spark`; the page does not say what it changes.
- `old_implicit_casting` (false, deprecated) and `legacy_disable_null_type` (false): implicit casts and the NULL type at bind time.
- `TimeZone` and `Calendar` (the host's): ICU's time-zone-aware functions (duckdb-time-zones).

Frontend-only, for SQL that sverify does not write: `order_by_non_integer_literal`, `preserve_identifier_case`, `lambda_syntax`, `table_function_identifier_conversion`, `search_path`.

Round 2 (source): `regex_match_operator_semantics` changes only which function the parser writes for the operators `~`, `!~`, `~*` and `!~*`: `regexp_matches` (partial, the default) or `regexp_full_match` (full). The functions themselves do not read it, so sverify's SQL, which writes `regexp_matches(…)` as a function, is unaffected; setting it logs a deprecation warning. `dialect_compatibility_mode` has two values, `NONE` and `SPARK`; in v2.0.0 the binder reads it only to treat `GROUP BY all` and `ORDER BY all` as `GROUP BY ALL` and `ORDER BY ALL` when no column is named `all`. Neither changes a value sverify's SQL computes.

What `dialect_compatibility_mode` and `regex_match_operator_semantics` change, and whether sverify's SQL reaches it (it writes `regexp_matches`, a function, for the match operator), goes to source in a later round.

Round 3 (engine tests): `default_null_order` also decides where `list_sort`, `list_reverse_sort` and an aggregate's `ORDER BY` (`FIRST`, `LAST`) put NULL (default_null_order_extended.test). `error_on_division_by_zero` is deprecated at v2.0.0 and warns when set.

Round 4 (probes): `default_collation = 'nocase'` makes `=`, `ORDER BY` and `DISTINCT` ignore case and leaves `LIKE`, `contains`, `starts_with`, `strpos`, `ends_with`, `prefix` and [replace](../reference/sql.Dialect.md#sverify.sql.Dialect.replace) case-sensitive (duckdb-string-match-case). The optimizer setting `disabled_optimizers = 'join_filter_pushdown'` changes whether a raising filter under a join raises (duckdb-exec-filter-pushdown).

The reference: The reference has no settings: each choice is an option of the plan (null_order, division_type, on_division_by_zero, nan_creation), and a profile's facts hold under the settings they record (`sverify._engine_settings`, \#444).

Options: [settings](../reference/types.Route.md#sverify.types.Route.settings).

Constructs: `SET`.

Settings: `{"Calendar": "the host's", "TimeZone": "the host's", "default_collation": "", "default_null_order": "nulls_last", "default_order": "ascending", "dialect_compatibility_mode": "none", "error_on_division_by_zero": true, "ieee_floating_point_ops": true, "integer_division": false, "old_implicit_casting": false, "order_by_non_integer_literal": false, "preserve_insertion_order": true, "regex_match_operator_semantics": "partial", "scalar_subquery_error_on_multiple_rows": true}`.

Provenance:

- 2026-11-04, docs, by characterization pipeline round 1 (execution)
  - <https://duckdb.org/docs/2.0/configuration/overview.html> global and local options, with defaults
  - <https://duckdb.org/docs/2.0/sql/dialect/order_preservation.html>
- 2026-11-04, source-reading, by characterization pipeline round 2 (execution)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/parser/peg/transformer/transform_expression.cpp#L948-L953> the operators map to regexp_full_match under FULL, else regexp_matches
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/parser/peg/transformer/transform_expression.cpp#L985-L1008> ~, !~, ~*, !~* read the setting
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/main/settings/custom_settings.cpp#L2072-L2078> setting it warns that it is deprecated
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/include/duckdb/common/enums/dialect_compatibility_mode.hpp#L15> NONE, SPARK
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/planner/binder/query_node/bind_select_node.cpp#L188-L200> SPARK: ORDER BY all as ORDER BY ALL
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/planner/binder/query_node/bind_select_node.cpp#L592-L606> SPARK: GROUP BY all as GROUP BY ALL
- 2026-11-04, engine-test, by characterization pipeline round 3 (engine tests; aggregates, windows, relations, temporal, nested, strings, execution): Read at tag v2.0.0 (commit d54cbbe3); the tests were not run. The tests pin `integer_division`, `default_null_order` (which also reaches `FIRST`/`LAST` with `ORDER BY` and `list_sort`), `ieee_floating_point_ops` with `error_on_division_by_zero` (deprecated), and `default_collation` for comparisons and sorts. No test runs `LIKE`, `contains` or `strpos` under `default_collation` (duckdb-string-match-case).
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/settings/integer_division_setting.test#L5-L47> 1/2 → 0.5 and 1//2 → 0 by default; SET integer_division=true: 1/2 → 0
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/settings/setting_null_order.test#L5-L38> null_order / default_null_order nulls_last and nulls_first move NULL in ORDER BY
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/settings/default_null_order_extended.test#L5-L120> default_null_order nulls_first, sqlite and postgres also move NULL in FIRST(i ORDER BY i), LAST(…) and list_sort/list_reverse_sort
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/issues/rigger/division_by_zero_null.test#L5-L36> ieee_floating_point_ops=false and error_on_division_by_zero=false: 1/0.0 → NULL
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/issues/rigger/test_518.test#L5-L33> ieee_floating_point_ops=true: LN(-1) → nan, LN(0) → -inf
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/optimizer/arithmetic_simplification.test#L40-L55> X//0 raises by default; error_on_division_by_zero=false makes it NULL
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/settings/deprecated_settings.test#L5-L30> SET error_on_division_by_zero=false warns that the setting is deprecated
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/collate/test_default_collations.test#L5-L39> default_collation NOCASE and NOCASE.NOACCENT change = and ORDER BY
- 2026-11-04, probe, by characterization pipeline round 4 (probes; duckdb 2.0.0, Python, macOS arm64): `python -m sverify_dev.probe --observations --write` runs each query on a fresh connection under `TimeZone = 'UTC'` (or its own setup) and records the rows or the error as they come; `tests/test_probe.py::test_observations_are_current` checks they are current.
  - probe `default-collation-nocase` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `default-collation-nocase-literals` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `default-collation-nocase-sort` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `exec-pushdown-join-no-join-filter` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)


## duckdb-exec-short-circuit: Short-circuit: `CASE` and `COALESCE` lazy, `AND`/`OR` lazy only in a filter


Engine: duckdb 2.0.0; area: execution; status: open; evidence: fuzz.


Verdict: `CASE`, `COALESCE` lazy at run time, but a raising constant `WHEN` raises while planning (DD-7); `AND`/`OR` eager in a projection, sequential in a filter with the order kept when a child can raise

The documentation is silent: the `CASE` page says the matching branch is evaluated and returned, and the logical operators page says `AND` and `OR` are commutative. Neither says whether other operands run.

The executor at v2.0.0: `CASE` evaluates each `WHEN` on the rows still undecided and each `THEN` only on the rows its `WHEN` selects, `ELSE` on the rest (`execute_case.cpp`). `COALESCE` evaluates each argument only on the rows still NULL (`execute_operator.cpp`). So a raising branch or argument runs only on the rows that reach it.

`AND` and `OR` run two ways. As a value (in a `SELECT` list, or inside a `CASE` result), `Execute` evaluates every child on every row and combines them, so `SELECT x <> 0 AND 10 // x > 1` raises on `x = 0`. As a condition (`WHERE`, a `CASE` `WHEN`, a join filter), `Select` evaluates the children one after the other, each on the rows the earlier ones left undecided. The adaptive filter permutes the children at run time by observed cost, but not when one of them can raise (`Expression::CanThrow`) or holds a barrier, and the optimizer's cost ordering (`ExpressionHeuristics`) also leaves such a conjunction in its written order. DuckDB's own test checks that `WHERE id <> 0 AND s::INT = 10` does not raise on the rows `id <> 0` removes, also when the filter is pushed into a dictionary-compressed segment or a Parquet dictionary.

Constant folding does not raise: an expression whose folding fails is left in place (`constant_folding.cpp`), so `CASE WHEN false THEN 1 // 0 END` is evaluated at run time, lazily.

To settle at the next rounds: probes of `SELECT a AND b` with a raising `b`, of a `WHERE` that writes the raising conjunct first, and of which functions `CanThrow` misses (a function marked as not raising that does raise would be permuted).

Round 2 (source): common subexpression elimination respects the lazy forms: inside a `CASE` or a conjunction it counts only the first child as a new candidate, so a subexpression of a `THEN` is hoisted only when it also occurs where it is evaluated unconditionally (`cse_optimizer.cpp`). One eager path remains: the `CASE` simplification rule evaluates every foldable `WHEN` at plan time with `EvaluateScalar`, which throws, where constant folding uses `TryEvaluateScalar` and leaves a failing expression alone. So `CASE WHEN x > 0 THEN 1 WHEN 1 // 0 = 1 THEN 2 END` appears to raise while planning, even on an empty table or when every row takes the first branch. From reading only: a probe must confirm it (ST-12 covers the operand order of `AND`/`OR`, \#604).

Round 3 (engine tests): DuckDB's tests pin lazy `CASE` (also an `AND` in a `WHEN`) and `COALESCE`, a failing constant left unfolded, and `NOT (false AND error('…'))` raising: an `AND` evaluated as a value runs every operand. No test covers a `WHEN` that raises at plan time.

Round 4 (probes): the `CASE` simplification raises while planning, as round 2 read. `CASE WHEN x > 0 THEN 1 WHEN 1 // 0 = 1 THEN 2 END` raises `Division by zero` over a table whose one row takes the first branch, over an empty table and under `EXPLAIN`; a constant `WHEN 'a'::INTEGER = 1` raises its conversion error the same way. A raising `ELSE` that no row reaches does not raise. This is DD-7, and it breaks the reference's lazy `CASE`. `AND` and `OR` as values raise on `x = 0` (`(x <> 0) AND (10 // x > 1)` over 0 and 5), except when statistics decide the guard: over a one-row table holding 0 the projection is folded to `false` and nothing raises. As a `WHERE` they do not raise, in either written order when the guard is a column compared with a constant (`x <> 0` is pushed into the scan and runs first), and in the written order otherwise: `WHERE (10 // x > 1) AND (x * x <> 0)` raises. An `AND` in a `CASE` `WHEN` is lazy. An aggregate's `FILTER (WHERE (x <> 0) AND (10 // x > 1))` raises: the filter clause evaluates its conjunction as a value.

The reference: The reference evaluates an expression only on the rows its operator sees: a `CASE` branch on the rows that reach it, a filter's condition on the rows below it, a join condition on the pairs it forms. Its issue analysis (`Rel.HasIssue`, `analysis/Sverify/Analysis/Safety.lean`; docs/how-it-works.md) trusts the engine's evaluation order: `CASE` is lazy, `AND`/`OR` are not, and filter and join conditions may run before the filters below them. A plan [verify](../reference/verify.md#sverify.verify) reports error-free must run without error, so an engine that evaluates a raising expression on rows outside that model breaks the guarantee. Lean evaluates `CASE` lazily and `and`/`or` on both operands (Kleene), the same model.

Since D21 (docs/core-semantics.md, \#609) the reference itself raises on a constant subexpression that raises, in any CASE branch and on an empty table too (`Rel.constIssues`), so DuckDB's plan-time fold (DD-7) no longer breaks a verified plan's no-error guarantee: such a plan is not verified error-free.

Options: `evaluation_order`.

Constructs: `CASE`, `COALESCE`, `AND`, `OR`, `WHERE`.

Settings: `{"error_on_division_by_zero": true}`.

See: upstream ledger [DD-7](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/upstream-bugs.md#DD-7), [ST-12](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/spec-gaps.md#ST-12); issues [\#604](https://github.com/AlexanderNenninger/substrait-lean/issues/604).

Provenance:

- 2026-11-04, docs, by characterization pipeline round 1 (execution): Both pages are silent on evaluation order and on errors in operands that do not decide the result.
  - <https://duckdb.org/docs/2.0/sql/expressions/case.html>
  - <https://duckdb.org/docs/2.0/sql/expressions/logical_operators.html>
- 2026-11-04, source-reading, by characterization pipeline round 1 (execution)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/execution/expression_executor/execute_case.cpp#L35-L95> CASE: THEN on the WHEN's true rows only, ELSE on the rest
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/execution/expression_executor/execute_operator.cpp#L126-L172> COALESCE: each argument on the rows still NULL
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/execution/expression_executor/execute_conjunction.cpp#L33-L59> AND/OR as a value: every child on every row
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/execution/expression_executor/execute_conjunction.cpp#L61-L146> AND/OR as a condition: children in sequence on the undecided rows, in the adaptive filter's permutation
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/execution/adaptive_filter.cpp#L17-L47> no permutation when a child CanThrow or holds a barrier
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/optimizer/expression_heuristics.cpp#L50-L55> no cost reordering when an expression can throw
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/planner/expression/bound_function_expression.cpp#L75-L79> CanThrow: the function's error mode, lambdas, children
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/planner/expression/bound_cast_expression.cpp#L337-L380> CastCanThrow
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/optimizer/rule/constant_folding.cpp#L34-L41> failed folding leaves the expression
- 2026-11-04, engine-test, by characterization pipeline round 1 (execution): Read, not replayed.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/filter/test_throwing_filter_pushdown.test#L39-L69> `WHERE id <> 0 AND s::INT = 10` and `grp <> 0 AND val::TINYINT = 5` do not raise; the cast alone does
- 2026-11-04, source-reading, by characterization pipeline round 2 (execution)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/optimizer/cse_optimizer.cpp#L49-L95> CSE: in CASE and conjunctions only the first child adds candidates
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/optimizer/rule/case_simplification.cpp#L15-L46> foldable WHEN evaluated with EvaluateScalar, which throws
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/optimizer/rule/constant_folding.cpp#L28-L42> constant folding uses TryEvaluateScalar and keeps a failing expression
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/planner/expression/bound_function_expression.cpp#L66-L73> IsFoldable ignores CanThrow
- 2026-11-04, engine-test, by characterization pipeline round 3 (engine tests; aggregates, windows, relations, temporal, nested, strings, execution): Read at tag v2.0.0 (commit d54cbbe3); the tests were not run. The tests pin the lazy forms: a `CASE` branch and its `WHEN` conjuncts, `COALESCE`'s later arguments, a dead constant branch whose folding fails. They also pin the eager one: `NOT (a AND error(…))` raises with `a` false, and the simplifier keeps the error of `error(…) OR NULL` and `(…) IS TRUE`. No test at v2.0.0 has a `CASE` whose constant `WHEN` raises (`CASE WHEN x > 0 THEN 1 WHEN 1 // 0 = 1 THEN 2 END`): test/optimizer/case_simplification.test folds only non-raising constants, so round 2's reading that the rule raises while planning still wants a probe.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/generic/case_short_circuit.test#L5-L20> CASE WHEN n \<\> '' AND cast(substr(n, 1, 1) AS int) \<= 0 … over '1', '0', '' → 1, 0, 2: the cast does not run on the empty string the first conjunct rejects (an AND in a WHEN)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/projection/coalesce_error.test#L5-L31> COALESCE(1, 'hello'::INT) → 1; COALESCE(a, b::INT) over (1,'hello'), (NULL,'2'), (3,NULL) → 1, 2, 3; COALESCE(NULL, b::INT) → Conversion Error
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/parser/parser_rewrites_method_chain.test#L123-L127> (1).coalesce(error('must not be evaluated')) → 1
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/generic/fold_constant_arguments.test#L26-L35> abs(('1' \|\| 'x')::INT) raises at execution, not while binding; CASE WHEN 1 = 0 THEN abs(('1' \|\| 'x')::INT) ELSE 42 END → 42
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/optimizer/not_conjunction_simplification.test#L99-L109> a = false: WHERE NOT (a AND error('expected')) → error 'expected': the AND under NOT is evaluated as a value, every operand on every row, and the optimizer must not change that
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/optimizer/or_null_simplification.test#L108-L112> WHERE error('expected')::BOOLEAN OR NULL → error
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/optimizer/boolean_wrapper_pushdown.test#L90-L94> WHERE (error('expected')::INTEGER \> 0) IS TRUE → error
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/error/test_try_nested_conditional.test#L27-L45> TRY(CASE WHEN x % 2 = 0 THEN 1 // (x - 2) ELSE -1 END) → NULL only on x = 2: the THEN runs only on the rows its WHEN selects
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/filter/test_throwing_filter_pushdown.test#L39-L47> WHERE id \<\> 0 AND s::INT = 10 over a dictionary segment → 20000, no error
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/optimizer/case_simplification.test#L1-L34> the CASE simplification tests use constant WHENs that do not raise (1=1, 1=0, NULL\>3); none has a raising WHEN
- 2026-11-04, probe, by characterization pipeline round 4 (probes; duckdb 2.0.0, Python, macOS arm64): `python -m sverify_dev.probe --observations --write` runs each query on a fresh connection under `TimeZone = 'UTC'` (or its own setup) and records the rows or the error as they come; `tests/test_probe.py::test_observations_are_current` checks they are current. Confirms round 2's reading of the CASE simplification: it raises while planning (DD-7).
  - probe `exec-case-when-folded` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `exec-case-when-folded-empty` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `exec-case-when-folded-cast` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `exec-case-else-lazy` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `exec-and-value` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `exec-and-value-one-row` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `exec-or-value` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `exec-and-where` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `exec-and-where-raising-first` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `exec-and-where-raising-first-expr` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `exec-or-where` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `exec-and-case-when` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
  - probe `exec-and-aggregate-filter` in [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/probes.json)
- 2026-11-04, fuzz, by characterization pipeline round 5 (sverify_dev.duckdb_fuzz on homelab, Linux x86_64, budget 900 s per target): eval_order: 16183 random DuckDB queries with integer + - \* // % over 0, ±1, 2, 7 and the i64 bounds inside CASE, COALESCE, NULLIF, AND, OR and NOT; five disagreements, all an integer overflow or division by zero that DuckDB raises and Rel.eval evaluates (four flagged by verify; `k - 1` at the minimum and `x // x` at 0 are not, leads for the lift's DuckDB profile). None turns on evaluation order: no CASE, COALESCE, AND or OR evaluated an operand the reference skips, in these queries (the plan-time CASE fold of DD-7 needs a constant raising WHEN, which the generator does not draw).
  - in [`engines/duckdb/replay/fuzz__eval_order.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/fuzz__eval_order.json)
- 2026-11-04, fuzz, by characterization pipeline round 5 (re-score, \#638): Re-scored: the five eval_order and the one float_special disagreements are inputs a verified plan's preconditions exclude (verify without inference reports the overflow or the division by zero for each: `k - 1` at the i64 minimum, `x // x` at 0), so none remains; the earlier 'leads for the lift's DuckDB profile' were not model bugs (#638).
  - in [`engines/duckdb/replay/fuzz__eval_order.json`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/replay/fuzz__eval_order.json)
- 2026-11-04, source-reading, by characterization pipeline reverse pass (after \#609): Since D21 (docs/core-semantics.md, \#609) the reference itself raises on a constant subexpression that raises, in any CASE branch and on an empty table too (`Rel.constIssues`), so DuckDB's plan-time fold (DD-7) no longer breaks a verified plan's no-error guarantee: such a plan is not verified error-free.
  - in [`docs/reference-semantics.md`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/docs/reference-semantics.md) Constants that raise (D21)
- 2026-11-20, probe, by session for \#2045, duckdb 2.0.1 Python package: DD-7 is fixed upstream in 2.0.1 (the `CASE` simplification no longer evaluates a failing constant `WHEN` at plan time). Error-side: the reference still raises on such a constant (D21), so nothing relies on DuckDB raising. The rest of the fact holds at 2.0.1 as far as the replay probes cover.
  - `SELECT CASE WHEN x > 0 THEN 1 WHEN 1 // 0 = 1 THEN 2 END FROM t` gives `2.0.0: Division by zero while planning, on an empty table and on rows that take the first branch; 2.0.1: no error, the CASE is lazy`
  - test `python/tests/test_characterization_findings.py::test_dd7_constant_case_when_raises_while_planning_before_2_0_1`


## duckdb-exec-size-limits: Size limits: decimal width 38; strings and blobs 4 GiB - 1; vectors 128 GB


Engine: duckdb 2.0.0; area: execution; status: open; evidence: probe.


Verdict: decimal width over 38, a string or blob over 2^32 - 1 bytes and a vector over 128 GB raise OutOfRange

Decimals: a width must be 1 to 38; addition, subtraction and multiplication raise when the result needs a width over 38, and a declared value out of bounds is rejected by the binder (numeric types page).

Strings: the text page says a declared length `VARCHAR(n)` has no effect, and names no maximum. Lists, arrays, structs and maps: the list page names no maximum length or depth. The parser's `max_expression_depth` (default 1000) limits nesting of expressions; raising it risks a stack overflow (configuration page).

Source at v2.0.0: a string or blob (`string_t`) has a 32-bit length, `MAX_STRING_SIZE` = 2^32 - 1 bytes. Every string built in a vector's heap (`StringVector::EmptyString`, `AddBlob`) goes through `StringHeap::CreateEmptyStringInHeap`, which raises an `OutOfRangeException` past it ("Cannot create a string of size …"), so [repeat](../reference/sql.Dialect.md#sverify.sql.Dialect.repeat), `concat` and the like raise rather than wrap. Lists and maps (`list_entry_t`) have 64-bit offsets and lengths; their child vector grows through the standard vector buffer, which raises an `OutOfRangeException` past 128 GB (`MAX_VECTOR_SIZE` = 2^37 bytes) for one vector. An out-of-range error is an execution error, so `TRY` turns it into NULL (duckdb-exec-try).

The reference: The reference caps decimals at 38 digits and raises past them (`docs/reference-semantics.md`, decimal arithmetic). It has no limit on string, blob or list lengths.

Options: `size_limits`.

Constructs: `DECIMAL`, `VARCHAR`, `BLOB`, `LIST`, `max_expression_depth`.

Settings: `{"max_expression_depth": 1000}`.

Provenance:

- 2026-11-04, docs, by characterization pipeline round 1 (execution)
  - <https://duckdb.org/docs/2.0/sql/data_types/numeric.html>
  - <https://duckdb.org/docs/2.0/sql/data_types/text.html>
  - <https://duckdb.org/docs/2.0/sql/data_types/list.html>
  - <https://duckdb.org/docs/2.0/configuration/overview.html> max_expression_depth
- 2026-11-04, source-reading, by characterization pipeline round 2 (execution)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/include/duckdb/common/types/string_type.hpp#L31> MAX_STRING_SIZE = uint32 max
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/include/duckdb/common/types/string_heap.hpp#L59-L75> heap strings past MAX_STRING_SIZE raise OutOfRangeException
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/common/vector/string_vector.cpp#L227-L231> StringVector::EmptyString goes through the heap
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/include/duckdb/common/types.hpp#L52-L64> list_entry_t: uint64 offset and length
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/include/duckdb/common/constants.hpp#L120-L121> MAX_VECTOR_SIZE = 128 GB
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/common/vector/flat_vector.cpp#L127-L137> resizing a vector past MAX_VECTOR_SIZE raises OutOfRangeException
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/common/vector/list_vector.cpp#L46-L48> a list's child reserves through the child vector
- 2026-11-04, engine-test, by characterization pipeline round 3 (engine tests; aggregates, windows, relations, temporal, nested, strings, execution): Read at tag v2.0.0 (commit d54cbbe3); the tests were not run. The tests pin the string limit (results past 2^32 - 1 bytes raise, a 3·10^9-byte string is fine), the vector limit for lists, substring's 32-bit offsets and the 38-digit decimal width.
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/string/test_pad.test#L110-L134> LPAD/RPAD to 1100000000 four-byte characters, or 2147483647 characters → Out of Range Error: maximum supported string size
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/string/test_translate_large.test_slow#L5-L8> TRANSLATE(repeat('a', 1100000000), 'a', '😀') → Out of Range Error: maximum supported string size
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/test_string_agg_overflow.test_slow#L5-L14> length(string_agg) of 30 strings of 10^8 bytes → 3000000000, below 2^32
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/list/repeat_list.test#L70-L79> repeat(\[1\], 99999999999999999) → maximum allowed vector size; a length product that wraps uint64 → Out of Range Error
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/list/list_resize.test#L297-L305> LIST_RESIZE to 9999999999999999999 or 4000999999999999999 → maximum allowed vector size
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/function/string/test_substring.test#L249-L292> substring offsets outside \[-2^32, 2^32) and lengths of 2^32 or more → Out of Range Error
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/types/decimal/test_decimal.test#L152-L156> '0.1'::DECIMAL(40) → Binder Error: width must be between 1 and 38
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/aggregate/aggregates/test_sum_decimal_overflow.test#L1-L54> the sum of a DECIMAL is a DECIMAL(38) and raises Overflow in SUM of DECIMAL past it
- 2026-11-04, docs, by characterization pipeline reverse pass
  - <https://duckdb.org/docs/2.0/sql/data_types/text#specifying-a-length-limit> VARCHAR(n): 'has no effect'; no maximum string size stated (docs gap; MAX_STRING_SIZE = 2^32 - 1 from source)
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what the fact states.
  - `SELECT CAST(1 AS DECIMAL(39, 0))` gives `BinderException: Binder Error: DECIMAL type width must be between 1 and 38` in [`engines/duckdb/probes/facts_2_0_1.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_2_0_1.py)
  - `SELECT CAST('99999999999999999999999999999999999999' AS DECIMAL(38, 0)) * 10` gives `OutOfRangeException: Out of Range Error: Overflow in multiplication of DECIMAL(38) (99999999999999999999999999999999999999 * 10). You might want to add an explicit cast to a decimal with a smaller scale.` in [`engines/duckdb/probes/facts_2_0_1.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_2_0_1.py)


## duckdb-exec-streaming-fallback: DuckDB has no second engine: a streamed result equals the materialised one


Engine: duckdb 2.0.0; area: execution; status: no-finding; evidence: probe.


Verdict: no fallback; nothing to record beyond the equality of the two result modes

DuckDB runs every operator in its one vectorised, push-based pipeline executor; there is no in-memory engine that a streaming one hands operators to (as Polars's streaming engine does, polars-exec-streaming-fallback). Reading a result as a stream of record batches (`to_arrow_reader(1000)`) gives the same rows as `fetchall()` for a grouped aggregate, a window, a join and a sort with a limit, over 300,000 rows.

The reference: The reference has no engines; sverify runs DuckDB through its own materialised and streamed readers alike.

Options: `streaming_fallback`.

Constructs: `to_arrow_reader`, `fetchall`.

See: issues [\#746](https://github.com/AlexanderNenninger/substrait-lean/issues/746).

Provenance:

- 2026-11-15, probe, by session optimistic-hopper-2d1785 (#746), duckdb Python 2.0.0: Source reading of the executor was not done: the claim of no fallback rests on the engine's documented single pipeline executor and the equality above.
  - `CREATE TABLE t AS SELECT i, (i*7919)%1000 AS k, (i%13)::DOUBLE/7 AS x FROM range(300000) r(i); each of GROUP BY k with sum(x), row_number() OVER (PARTITION BY k ORDER BY x, i), a self-join on k, ORDER BY x DESC, i LIMIT 50000, read with con.execute(q).fetchall() and con.execute(q).to_arrow_reader(1000).read_all()` gives `rows equal in all four queries (1000, 300000, 10 and 50000 rows)`
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 1 recorded queries (a multi-statement entry checked statement by statement).
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-exec-streaming-fallback


## duckdb-exec-try: `TRY_CAST` and `TRY(…)`: which errors become NULL


Engine: duckdb 2.0.0; area: execution; status: open; evidence: probe.


Verdict: `TRY` nulls invalid-input, out-of-range and conversion errors row by row; `TRY_CAST` nulls conversion failures, except casts of extension types

`TRY_CAST` returns NULL where the cast fails, and the cast page says it never raises (DD-21). The planner's `CastCanThrow` qualifies this at v2.0.0: a cast to or from an aliased type (one an extension implements, such as `JSON`) can raise even as `TRY_CAST`, for example JSON to a MAP whose key fails to cast.

`TRY(expr)` turns errors caused by a row into NULL for that row (docs: `TRY('abc'::INTEGER)`, `TRY(1 // 0)`). It cannot wrap a volatile function, an aggregate or a scalar subquery; that is refused at bind time. In the executor it runs the child on the whole vector; on an error of type `INVALID_INPUT`, `OUT_OF_RANGE` or `CONVERSION` it runs it again row by row and gives NULL for each row that raises; other error types propagate (`Exception::IsExecutionError`). So `TRY(error('x'))`, an invalid-input error, also gives NULL, and an internal or out-of-memory error still raises.

Round 2 (source): `TRY_CAST` is not exception handling. The cast function passes an error-message slot to the cast kernels only for a try-cast (`cast.cpp`); a kernel that fails a row reports it through `HandleCastError::AssignError`, which throws a `ConversionException` when there is no slot and otherwise records the message and leaves the row NULL. So `TRY_CAST` nulls exactly the failures a kernel reports, and any other exception still raises: an out-of-memory or string-size `OutOfRange` error, and the kernels of extension types (the `CastCanThrow` case above). The direct throws left in src/function/cast/ are bind-time (struct and union shape errors) or guarded by `parameters.strict`. `TRY` nulls division by zero (an `InvalidInputException`, `arithmetic.cpp`) and overflow (`OutOfRangeException`); DuckDB's test of nested `CASE` and `COALESCE` under `TRY` (test/sql/error/test_try_nested_conditional.test) checks the row-by-row retry.

No upstream test pins a raising `TRY_CAST` of an extension type; it may change between versions.

The reference: Substrait's cast has `failure_behavior: RETURN_NULL`; the reference honours it on DuckDB for a double to an integer and an integer to a narrower integer, and refuses `TRY_CAST` to a decimal, of a decimal to an integer and of strings (`docs/reference-semantics.md`, \#58). Substrait has no `TRY` of a general expression.

Options: `try_variants`.

Constructs: `TRY_CAST`, `TRY`.

See: upstream ledger [DD-21](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/upstream-bugs.md#DD-21).

Provenance:

- 2026-11-04, docs, by characterization pipeline round 1 (execution)
  - <https://duckdb.org/docs/2.0/sql/expressions/try.html>
  - <https://duckdb.org/docs/2.0/sql/expressions/cast.html>
  - <https://duckdb.org/docs/2.0/sql/data_types/typecasting.html>
- 2026-11-04, source-reading, by characterization pipeline round 1 (execution)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/execution/expression_executor/execute_operator.cpp#L173-L221> TRY: whole vector, then row by row on an execution error
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/common/exception.cpp#L202-L211> IsExecutionError: INVALID_INPUT, OUT_OF_RANGE, CONVERSION
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/generic/error.cpp#L15> error() throws InvalidInputException
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/planner/expression/bound_cast_expression.cpp#L337-L350> a try_cast of an aliased type can throw
- 2026-11-04, source-reading, by characterization pipeline round 2 (execution)
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/cast.cpp#L86-L94> error slot only for try_cast
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/cast/default_casts.cpp#L65-L81> AssignError: throw without a slot, else record and NULL
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/cast/string_cast.cpp#L383-L394> a direct throw only under parameters.strict
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/arithmetic.cpp#L1176-L1177> division by zero throws InvalidInputException
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/error/test_try_nested_conditional.test#L1-L60> TRY over CASE and COALESCE, row by row
- 2026-11-04, engine-test, by characterization pipeline round 3 (engine tests; aggregates, windows, relations, temporal, nested, strings, execution): Read at tag v2.0.0 (commit d54cbbe3); the tests were not run. The tests pin `TRY_CAST` to NULL for string, integer, double and decimal targets, `TRY` to NULL for conversion, division by zero, `ln(0)` and decimal overflow, row by row, and the bind-time refusals. No test pins an error `TRY` or `TRY_CAST` lets through (out of memory, string size, an extension type's cast).
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/cast/test_try_cast.test#L5-L14> TRY_CAST('hello' AS INTEGER) → NULL; CAST raises
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/types/decimal/decimal_try_cast.test#L46-L70> TRY_CAST(1000 AS DECIMAL(3,0)), of '100', of 100::DOUBLE, of 100::DECIMAL(3,0) to DECIMAL(2,0) → NULL; the CASTs raise
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/optimizer/test_try_cast_decimal.test#L11-L34> TRY_CAST(890608529 AS DECIMAL(10,2)) \> 0 → NULL, true AND … → NULL, true OR … → true; CAST → Conversion Error
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/cast/float_integer_cast.test#L107-L113> try_cast(127.6 AS TINYINT), of -128.6 → NULL; of -128.5 → -128
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/error/test_try_expression.test_slow#L7-L67> TRY('abc'::INTEGER), TRY(~CAST('abc' AS INTEGER)), TRY(… IS NULL), TRY(ln(0)) → NULL
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/error/test_try_expression.test_slow#L106-L146> TRY of a volatile function, a scalar subquery, an aggregate or a window function is a bind error
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/error/test_try_expression.test_slow#L187-L196> list_transform(\[4, 0, 2\], x -\> TRY(10 // x)) → \[2, NULL, 5\]; TRY of a DECIMAL comparison that overflows → NULL per element
  - <https://github.com/duckdb/duckdb/blob/v2.0.0/test/sql/error/test_try_nested_conditional.test#L5-L101> TRY(COALESCE(1 // x, 999)), TRY(CASE …), TRY nested in CASE: NULL exactly on the rows that raise
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what the fact states.
  - `SELECT TRY_CAST('abc' AS INTEGER), TRY('abc'::INTEGER), TRY(1 // 0), TRY(CAST(300 AS TINYINT))` gives `[(None, None, None, None)]` in [`engines/duckdb/probes/facts_2_0_1.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_2_0_1.py)


## duckdb-guarded-chain-no-inlining: Stacked guarded levels are not inlined into a 2^k tree


Engine: duckdb 2.0.0; area: execution; status: no-finding; evidence: probe.


Verdict: plan and run stay small at 40 levels

Forty stacked projections, each appending a reach and a guarded column that read the previous reach twice (so an optimizer that merges projections by substitution would build a tree of 2^40 copies), plan and run in well under a second of engine time and under 100 MB of extra memory. Optimized plan text by levels (5, 10, 20, 40): 1,626, 3,784, 10,856 and 40,496 characters (`EXPLAIN`); planning 5 ms to 34 ms; running 3 ms to 27 ms; process peak 75 MB to 81 MB. The text grows about quadratically, not exponentially: every level keeps the columns of the levels below it, and the plan lists them at each level (up to 80 columns). The result matches the reference at every level.

The reference: No reference counterpart: the reference has no plan size. D50-d needs the plan of a chain of k guarded levels to cost time and memory linear in k.

Constructs: `CASE WHEN`, `project`.

Settings: `{"optimizer": "default on"}`.

See: issues [\#1719](https://github.com/AlexanderNenninger/substrait-lean/issues/1719).

Provenance:

- 2026-11-19, probe, by sverify_dev.guarded_columns (worker 4), on homelab, branch claude/d50d-probes: Issue \#1719 (D50-d). Probe rows: 3000, every third one the text `bad`, which a strict cast rejects.
  - in [`python/tools/sverify_dev/guarded_columns.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/guarded_columns.py) `python -m sverify_dev.guarded_columns p2 --engine duckdb`: DuckDB 2.0.0 (Python), Linux x86_64 (homelab); the P1 cases also ran on macOS arm64 for DuckDB and Polars with the same result.
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what the fact states.
  - `40 stacked levels over range(1000), each reading the previous reach twice` gives `[(1000, 499500)], 0.004 s, optimized plan 5,310 characters` in [`engines/duckdb/probes/facts_2_0_1.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_2_0_1.py)


## duckdb-guarded-column-lazy: A guarded column is lazy over stacked projections


Engine: duckdb 2.0.0; area: execution; status: no-finding; evidence: probe.


Verdict: raises on no row its reach excludes

`c_i := CASE WHEN r_i THEN p_i END` with `r_i := r_(i-1) AND (c_(i-1) IS NULL OR c_(i-1))`, stacked as one projection per level, with the optimizer on: `p_i` (a strict cast of the text `bad`) raises on no row where `r_i` is FALSE. Probed: a stacked chain of 4 levels read plainly, under a selective filter on `id`, under a filter on the chain's value, under an aggregate, a reach folded from a constant (`1 = 0`), a reach false on every row only by data (`s IS NULL AND s IS NOT NULL`), a constant raising operand `CAST('bad' AS INT)` under a column reach and under a false reach, and one inside a column-reading operand (`id > CAST('bad' AS INT)`). All ten cases give the expected rows and none raises. An unguarded `CAST('bad' AS INT)` raises, so the probe sees a raise.

The reference: `CASE WHEN r THEN p END` evaluates `p` only where `r` holds, also over stacked projections (`Expr.issues`: an `ifThen` raises what its taken branch raises). A guarded column of the D50-d chain therefore raises on no row whose reach is FALSE.

Constructs: `CASE WHEN`, `project`.

Settings: `{"optimizer": "default on"}`.

See: issues [\#1719](https://github.com/AlexanderNenninger/substrait-lean/issues/1719).

Provenance:

- 2026-11-19, probe, by sverify_dev.guarded_columns (worker 4), on homelab, branch claude/d50d-probes: Issue \#1719 (D50-d). Probe rows: 3000, every third one the text `bad`, which a strict cast rejects.
  - in [`python/tools/sverify_dev/guarded_columns.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/python/tools/sverify_dev/guarded_columns.py) `python -m sverify_dev.guarded_columns p1 --engine duckdb`: DuckDB 2.0.0 (Python), Linux x86_64 (homelab); the P1 cases also ran on macOS arm64 for DuckDB and Polars with the same result.
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what the fact states.
  - `WITH l0 AS (SELECT id, id < 2 AS r0 FROM range(4) t(id)), l1 AS (SELECT id, r0, CASE WHEN r0 THEN CAST(CASE WHEN id < 2 THEN '1' ELSE 'bad' END AS INTEGER) END AS c1 FROM l0), l2 AS (SELECT id, r0 AND (c1 IS NULL OR c1 = 1) AS r1, c1 FROM l1), l3 AS (SELECT id, CASE WHEN r1 THEN CAST(CASE WHEN id < 2 THEN '2' ELSE 'bad' END AS INTEGER) END AS c2 FROM l2) SELECT id, c2 FROM l3 ORDER BY id` gives `[(0, 2), (1, 2), (2, None), (3, None)]` in [`engines/duckdb/probes/facts_2_0_1.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_2_0_1.py)


## duckdb-unread-raise-skipped: An expression the result does not need is not evaluated, and its error does not raise


Engine: duckdb 2.0.0; area: execution; status: workaround; evidence: probe.


Verdict: deviation: an error in an expression the result does not need does not raise; checked by a plan of its own

A projection `g = CASE WHEN b = 0 THEN`error()`ELSE b END` over a table with one row where `b = 0` raises only where the query needs `g` on that row. It returns rows without raising where the column is not read, where a filter above it drops the row (pushed below the projection), where it is joined to an empty input, and under `count(*)`; it raises where the output reads `g` on every row. Under a `LIMIT` it raises only where the rows the limit keeps include that row.

So a guard inside a plan is a side effect the engine may never take: it evaluates lazily, where the reference evaluates every expression of a projection on every row of its input (`Rel.HasIssue`, `Rel.Raises`).

The reference: The reference raises wherever the plan as written evaluates an operation that raises, whatever sits above it: a project raises when any expression raises on any row of its input. A report's assumed issues (an integer `SUM` that leaves 64 bits, an operation on finite doubles that gives `±∞`) are preconditions the run checks on the data.

Workaround (#2018, ruling 195): `Report._check_assumed` runs a check plan of its own (`assumedCheck`, `analysis/Sverify/Analysis/AssumedCheck.lean`), one row whose values are the verdicts, aggregates without groups at the root, which every engine computes. The in-plan guards stay as a defence.

See: issues [\#2018](https://github.com/AlexanderNenninger/substrait-lean/issues/2018).

Provenance:

- 2026-11-20, probe, by optimizer session, \#2018 (the five shapes of ruling 195, default settings)
  - `SELECT a FROM (SELECT a, CASE WHEN b = 0 THEN error('boom') ELSE b END AS g FROM t) AS q` gives `2 row(s), no error` unused-column
  - `SELECT a, g FROM (SELECT a, CASE WHEN b = 0 THEN error('boom') ELSE b END AS g FROM t) AS q WHERE a > 0` gives `1 row(s), no error` filter-above
  - `SELECT a, g FROM (SELECT * FROM (SELECT a, CASE WHEN b = 0 THEN error('boom') ELSE b END AS g FROM t) AS q ORDER BY a DESC) AS r LIMIT 1` gives `raises: Invalid Input Error: boom` limit-above
  - `SELECT x.a, x.g FROM (SELECT a, CASE WHEN b = 0 THEN error('boom') ELSE b END AS g FROM t) AS x JOIN (SELECT a FROM t WHERE a > 100) AS e ON x.a = e.a` gives `0 row(s), no error` empty-join
  - `SELECT count(*) AS n FROM (SELECT a, CASE WHEN b = 0 THEN error('boom') ELSE b END AS g FROM t) AS q` gives `1 row(s), no error` count-above
  - `SELECT a, g FROM (SELECT a, CASE WHEN b = 0 THEN error('boom') ELSE b END AS g FROM t) AS q` gives `raises: Invalid Input Error: boom` all-read
- 2026-11-29, probe, by \#2824's DuckDB 2.0.1 sweep (duckdb 2.0.1, Python 3.12, macOS arm64): DuckDB 2.0.1 gives what is recorded at 2.0.0 for each of the 6 recorded queries (a multi-statement entry checked statement by statement). The table `t` was built as (0, 0), (1, 1), which fits the recorded row counts.
  - in [`engines/duckdb/probes/facts_replay.py`](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/probes/facts_replay.py) each recorded SQL query of this fact, run again: python facts_replay.py duckdb-unread-raise-skipped


# io


## duckdb-IO1: unity_catalog: ATTACH ignores a named secret unless it names it


Engine: duckdb 2.0.0; area: io; status: workaround; evidence: probe.


Verdict: use an unnamed secret, or ATTACH … (SECRET name)

`ATTACH '<catalog>' AS x (TYPE unity_catalog)` uses only the default (unnamed) `unity_catalog` secret (DD-22). With a named secret (`CREATE SECRET uc (TYPE unity_catalog, ...)`) and no `SECRET` option, it does not fail on the missing secret: it requests the API with an empty endpoint, `/api/2.1/unity-catalog/...` with no host, and fails with `Could not resolve hostname`.

Workaround: create the secret without a name, or name it in the ATTACH: `(TYPE unity_catalog, SECRET uc)`. The endpoint is the server's root (`http://host:port`, with or without a trailing slash): one with the API path gets the path twice (404), and one without a scheme is refused (`Unsupported URL scheme`).

Options: `catalogs`, `object_stores`.

Constructs: `CREATE SECRET (TYPE unity_catalog)`, `ATTACH ... (TYPE unity_catalog)`.

See: upstream ledger [DD-22](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/upstream-bugs.md#DD-22).

Provenance:

- 2026-11-03, manual-repro, by homelab catalog session (AlexanderNenninger/homelab#9): DuckDB 2.0.0 in Python, extensions unity_catalog cc59382f52, delta 9dcfb65b99, httpfs 77392a7207, against Unity Catalog OSS 0.7.0 with unitycatalog/unitycatalog#1959 on MinIO: A first reading blamed the missing trailing slash; the same session's check of each combination showed the secret's name was the cause.
  - `CREATE SECRET uc (TYPE unity_catalog, TOKEN 'none', ENDPOINT 'http://unitycatalog:8080/', AWS_REGION 'us-east-1'); ATTACH 'homelab' AS lake (TYPE unity_catalog)` gives `IO Error: Could not resolve hostname error for HTTP GET to '/api/2.1/unity-catalog/schemas?catalog_name=homelab'`
  - `the same named secret; ATTACH 'homelab' AS lake (TYPE unity_catalog, SECRET uc)` gives `attached; schemas ci, cycling, metrics`
  - `CREATE SECRET (TYPE unity_catalog, ..., ENDPOINT 'http://unitycatalog:8080'); ATTACH 'homelab' AS lake (TYPE unity_catalog)` gives `attached; the same with ENDPOINT 'http://unitycatalog:8080/'`
  - `... ENDPOINT 'http://unitycatalog:8080/api/2.1/unity-catalog' ...` gives `Request to 'http://unitycatalog:8080/api/2.1/unity-catalog/api/2.1/unity-catalog/schemas?catalog_name=homelab' failed (HTTP 404)`
  - `... ENDPOINT 'unitycatalog:8080' ...` gives `Failed to initialize curl URL: Unsupported URL scheme`


## duckdb-IO2: unity_catalog: the vended endpoint_url is ignored


Engine: duckdb 2.0.0; area: io; status: workaround; evidence: probe.


Verdict: set s3_endpoint, s3_url_style, s3_use_ssl

For each table it reads, the `unity_catalog` extension asks the catalog for temporary credentials and creates an internal S3 secret with them (`__internal_uc_<table id>`, scoped to the table's location) (DD-23). It does not take the `endpoint_url` the catalog vends with them (an S3-compatible store such as MinIO), so the reads go to AWS and fail with `InvalidAccessKeyId`.

Workaround: DuckDB's global S3 settings, which the internal secret falls back to: `SET s3_endpoint='host:port'`, `SET s3_url_style='path'`, `SET s3_use_ssl=false` for plain HTTP, `SET s3_region=...`.

Options: `catalogs`, `object_stores`.

Constructs: `ATTACH ... (TYPE unity_catalog)`, `temporary-table-credentials`.

Settings: `{"s3_endpoint": "minio:9000", "s3_region": "us-east-1", "s3_url_style": "path", "s3_use_ssl": false}`.

See: upstream ledger [DD-23](https://github.com/AlexanderNenninger/substrait-lean/blob/main/engines/duckdb/facts/upstream-bugs.md#DD-23).

Provenance:

- 2026-11-03, manual-repro, by homelab catalog session (AlexanderNenninger/homelab#9): DuckDB 2.0.0 in Python, extensions unity_catalog cc59382f52, delta 9dcfb65b99, httpfs 77392a7207, against Unity Catalog OSS 0.7.0 with unitycatalog/unitycatalog#1959 on MinIO
  - `ATTACH 'homelab' AS lake (TYPE unity_catalog); SELECT count(*) FROM lake.ci.job_commits` gives `HTTP 403 listing 's3://metrics/ci/job_commits/_delta_log/': InvalidAccessKeyId: The AWS Access Key Id you provided does not exist in our records (an AWS response; the catalog vended MinIO keys with endpoint_url http://minio:9000)`
  - `SELECT name, type, scope FROM duckdb_secrets()` gives `('__internal_uc_c94a42d7-…', 's3', ['s3://metrics/ci/job_commits'])`
  - `SET s3_endpoint='minio:9000'; SET s3_url_style='path'; SET s3_use_ssl=false; SET s3_region='us-east-1'; then the same SELECT` gives `the reads reach MinIO (and stop at duckdb-IO3)`


## duckdb-IO3: delta: access denied with table-scoped vended keys on MinIO


Engine: duckdb 2.0.0; area: io; status: open; evidence: probe.


Verdict: open

With the workarounds of duckdb-IO1 and duckdb-IO2, a Delta table of the catalog fails in the `delta` extension (Delta Kernel) with `ObjectStoreError (8): ... lacked the necessary privileges`, on tables with and without `_delta_log/_last_checkpoint`. The keys are MinIO STS keys whose session policy the catalog scopes to the table's prefix (GetObject on the prefix, ListBucket with an `s3:prefix` condition).

delta-rs 1.6.6 reads the same tables with keys vended the same way (both through `uc://` and with the keys passed in `storage_options`), so the keys allow reading the table; which request Delta Kernel makes outside them is not isolated.

Unexplained: the failing call is in the `delta` extension (Delta Kernel's object store), which DuckDB ships out of tree, so DuckDB's v2.0.0 source does not explain it, and which request falls outside the session policy is not isolated.

Options: `object_stores`, `io_formats`.

Constructs: `ATTACH ... (TYPE unity_catalog)`, `delta_scan`.

Settings: `{"s3_endpoint": "minio:9000", "s3_url_style": "path", "s3_use_ssl": false}`.

Provenance:

- 2026-11-03, manual-repro, by homelab catalog session (AlexanderNenninger/homelab#9): DuckDB 2.0.0 in Python, extensions unity_catalog cc59382f52, delta 9dcfb65b99, httpfs 77392a7207, against Unity Catalog OSS 0.7.0 with unitycatalog/unitycatalog#1959 on MinIO: delta-rs 1.6.6 (`DeltaTable('uc://homelab.ci.job_commits', ...)` and with the resolver's vended keys) read version 8 of the same table in the same container.
  - `SELECT count(*) FROM lake.metrics.host_minute` gives `DeltaKernel ObjectStoreError (8): Error interacting with object store: The operation lacked the necessary privileges to complete for path host_minute/ (the table has a _last_checkpoint)`
  - `SELECT count(*) FROM lake.ci.job_commits` gives `the same error for path ci/job_commits/_delta_log/_last_checkpoint (the table has no _last_checkpoint)`
- 2026-11-04, source-reading, by characterization pipeline reverse pass: Unexplained: the failing request is not in DuckDB's tree, and which S3 request falls outside the session policy is not isolated. Docs not assessed; no upstream test.
  - <https://github.com/duckdb/duckdb/tree/v2.0.0/extension> no delta directory: the delta extension is out of tree (duckdb/duckdb-delta)
