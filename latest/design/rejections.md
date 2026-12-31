# The raise set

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

The portable semantics raises on a short list of edge cases, its raise set: the cases where engines disagree on the answer. Each has a precondition that rules it out, and sverify works most of them out for you.


# Where the portable semantics raises

| Kind, as a report names it | When | What rules it out |
|----|----|----|
| `division by zero` | an integer or double `/`, `//` or `%` by zero | a precondition that the divisor is not zero (`_.n != 0`), a filter below the division, or a `CASE` that guards it; an integer `//` also raises overflow at `MIN // -1`, below |
| `overflow` | an integer `+ - *` or negation whose result leaves its declared width; a timestamp plus or minus an interval or a count of microseconds whose result is more than 2⁶³ − 2 microseconds from 1970, or that subtracts −2⁶³ microseconds, where engines differ | bounds on the inputs (`_.amount < 2**62`), which sverify infers |
| `overflow` | a result outside its type: `MIN / -1` or an integer `POWER` past 64 bits, a [repeat](../reference/sql.Dialect.md#sverify.sql.Dialect.repeat) past its byte limit, a decimal with more digits than its precision, a date or timestamp outside its range | bounds on the inputs |
| `SUM overflow` | a group's integer `SUM` leaving 64 bits, or a decimal `SUM` leaving its precision | a row cap (`sv.max_rows(n)`) or a bound on the rows per key (`sv.rows_per(...)`) with bounded values; otherwise assumed and checked on the data |
| `overflow to infinity` | an operation on finite doubles, or their `SUM` or `AVG`, giving `±∞` | bounds on the inputs where they prove it finite; otherwise assumed and checked on the data |
| `domain error` | an operation outside its domain: `log` of zero or a negative, `sqrt` of a negative, a NaN an operation would create (`inf - inf`) | a precondition on the argument (`_.x > 0`) |
| `invalid regular expression` | a pattern outside the simple regular expressions the model reads, which may not compile on every engine | a simpler pattern |
| `cast out of range` | a cast to an integer of a double that is NaN, `±∞` or out of the type's range, or of an integer to a narrower one (`i8`…`i32`) that does not fit | a bound in [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) that keeps the value in the type's range, or a wider type that the bound fits |
| `negative exponent` | an integer power with a negative exponent | a precondition that the exponent is not negative |
| `non-ASCII text` | [ilike](../reference/sql.Dialect.md#sverify.sql.Dialect.ilike), `reverse`, `ascii`, `levenshtein`, or a regular expression class (`\d`, `\w`, `\s`, `\b`) on text that is not ASCII (a class also on text with a vertical tab), where each engine maps the text its own way | a precondition that the column is ASCII, with no vertical tab for a class, which sverify infers and checks on the data |
| `text the engines' case mapping treats differently` | [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper) or [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower) of a character DuckDB, Polars and Spark map differently | a precondition that the column holds none of those characters, which sverify infers and checks on the data; ASCII text has none |
| `raised by a guard` | a guard sverify writes into a lowered plan, where an engine would answer and the portable semantics raises | nothing to state: a plan [verify](../reference/verify.md#sverify.verify) proves has none |

A constant that raises, such as `1 // 0` in a later `WHEN`, makes the whole plan raise on any data. Polars does the same: it evaluates a constant `when` branch once for the query, so it raises even where no row takes the branch ([polars-raising-constant](https://github.com/AlexanderNenninger/sverify/blob/v0.13.2/engines/polars/facts/polars-raising-constant.json)). DuckDB 2.0.0 raised too ([DD-7](https://github.com/AlexanderNenninger/sverify/blob/v0.13.2/docs/upstream/bugs/DD-7.json), fixed in 2.0.1). No precondition rules the raise out, and the report says to fix the constant.

[The portable semantics](../semantics/portable-semantics.md#errors) states each case precisely. [Options](../semantics/portable-semantics.md#options) gives the value each option takes.


# Inferred preconditions

You can state every precondition in [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires), but most you don't have to. Sverify infers, from the operations the plan runs, preconditions that rule out each overflow and each division by zero it can. It rounds each bound inward to a round number, so a bound is a little stronger than the weakest one: for `-amount` it proposes `amount >= -9 * 10**18`, which also rejects values between that and the smallest BIGINT ([test_infer_bounds.py](https://github.com/AlexanderNenninger/sverify/blob/v0.13.2/python/tests/test_infer_bounds.py)). State the exact bound in [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) where those values occur. [on_inferred](../reference/ContractedTransform.md#sverify.ContractedTransform.on_inferred) says what happens to inferred preconditions:

- `on_inferred="error"`, the default: an inferred precondition makes the report not proved until you state it. `report.needs` lists each one, with the condition ready for `requires=`. A precondition you state is checked on each batch before the run, or proved from Delta and Iceberg metadata.
- `"warn"` or `"ignore"`: sverify assumes them, checks them on the data before each run, and warns (or doesn't).
- `"off"`: nothing is inferred or assumed; each case is an error that makes the report unproved.

A `SUM` that may leave its type, and a double operation that may overflow to `±∞`, don't block a proof: the report lists them in `report.assumed`, and the run checks them on the data.

A guard counts only where it holds on every engine: a `CASE` branch, `NULLIF`, a filter below the division, or the operand before it in the same `AND` or `OR`, so `(n != 0) & (x // n > 1)` needs no precondition for the zero divisor (a bound on `x` rules out the overflow at `MIN // -1`; [errors under `AND` and `OR`](../semantics/portable-semantics.md#null)). A guard in an earlier filter doesn't count, since an optimizer may merge the two filters.

A left join's condition doesn't guard an expression above the join. An engine may evaluate a filter above the join on pairs that the condition rejects, so `LEFT JOIN b ON a.k = b.k AND b.d != 0` under `WHERE 10 // b.d > 1` lists the division. Guard the expression itself (`CASE WHEN b.d != 0 THEN 10 // b.d END > 1`), or state `b.d != 0` as a precondition on `b`.


# Under an engine's profile

Under `semantics="duckdb"`, `"polars"` or `"spark"`, sverify checks the plan against that engine's own profile ([Verifying: the two paths](verifying.md)). An engine may give a value where the portable semantics raises, or raise where the portable semantics gives a value. Where the engine's recorded facts show this, its profile says so, and the matching precondition still rules the raise out. DuckDB's profile records its probed double and integer behaviour. Polars's profile floors integer `//` and `%`. An engine's raise set differs from the portable profile's only where its facts record a difference ([the ledgers](../ledgers/)).


# Reading a refusal

A report that is not proved names what is missing, and how to add it:

``` text
1 precondition needed (e.report has the details)
  needs: _.amount.isnull() | (_.amount < 2**62) on orders, inferred from `amount * 2` (overflow otherwise): declare it in requires ...
```

``` text
1 possible runtime error (e.report has the details)
  may fail: division by zero: amount // (amount - 30)
    hint: state `_.amount.isnull() | (_.amount != 30)` in the requires of 'orders'
```

State the precondition, or rewrite the plan so no row needs it. Sverify refuses a batch that breaks a stated precondition before anything runs. The error is a [PreconditionError](../reference/errors.PreconditionError.md#sverify.errors.PreconditionError), with the rows that break the precondition.
