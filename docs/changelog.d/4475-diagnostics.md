### Suggestions and hints match what the proof needs

- A suggested `not null` requirement for a postcondition that fails only on NULL
  is now a condition you can pass back to `verify` and read as JSON, where it was a
  bare Ibis expression.
  `Needed.sql` of such a suggestion is now the SQL (`"c" IS NOT NULL`), as its
  docstring says; it held the Ibis text.
- `Report.suggested_requires` no longer lists the clock's context table, which
  `verify` refuses by name.
- The hint for contradictory requirements says that the input is empty, and that
  an aggregate or an outer join still outputs rows.
- An inferred timestamp bound with microseconds shows them in its Ibis label.
  ([#4475](https://github.com/AlexanderNenninger/sverify/issues/4475))
