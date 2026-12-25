An Ibis expression that computes `+`, `-`, `*` or `%` on integers with a constant written
like `0.1` is computed exactly, as Ibis on DuckDB computes it
([#5616](https://github.com/AlexanderNenninger/sverify/issues/5616)). It was computed in
double before, so rows can change: `t.filter(t.n * 0.1 == 0.3)` keeps the row with 3 now.

- To keep the old reading, cast the column: `t.n.cast("float64") * 0.1`. Ibis drops the cast
  of the product, `(t.n * 0.1).cast("float64")`, since it types that a float64 already.
- A stored node with such an expression counts as changed: its next refresh computes it
  again, or stops if it keeps final time buckets. With the column cast, its plan is the one
  0.12 wrote, and it resumes.
- `median` and `quantile` of such a number, and a list of them, stop with an
  `UnsupportedError`. The same cast helps.
