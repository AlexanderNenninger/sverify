### `to_substrait` exports widened integer arithmetic at 64 bits

`Report.to_substrait()` wrote arithmetic that a cast widens, such as `a::BIGINT + b` over
`INTEGER` columns, as 32-bit arithmetic: `add:i32_i32`, with `overflow: ERROR`. Ibis's
`t.a + t.b`, which widens by itself, and a precondition on such a sum were written the same
way. A consumer that follows the plan stopped where the proved query has a value, and so did
the plan read back with `Report.from_substrait`
([#5557](https://github.com/AlexanderNenninger/sverify/issues/5557)). `+`, `-`, `*`, a
negation and a left shift are now exported over operands cast to `i64`, unless the query
computes at the columns' own width. Export stored plans again to correct them.

Integers of two widths in one `CASE`, `coalesce`, `greatest`, `least` or set relation are cast
to the wider one, where the export used to refuse them or write branches of two types.
