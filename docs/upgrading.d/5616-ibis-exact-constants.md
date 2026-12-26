An Ibis expression that computes `+`, `-`, `*` or `%` on integers with a constant written
like `0.1` is computed exactly, as Ibis on DuckDB computes it
([#5616](https://github.com/AlexanderNenninger/sverify/issues/5616)). It was computed in
double before, so rows can change: `t.filter(t.n * 0.1 == 0.3)` keeps the row with 3 now.

- To keep the old reading, cast the column: `t.n.cast("float64") * 0.1`. Ibis drops the cast
  of the product, `(t.n * 0.1).cast("float64")`, since it types that a float64 already.
- A stored node with such an expression counts as changed: its next refresh computes it
  again, or stops if it keeps final time buckets. With the column cast, its plan is the one
  0.12 wrote, and it resumes.
- An Ibis node that sums a column with such a constant, as in
  `t.mutate(z=ibis.literal(0.25))` and `z.sum()`, counts as changed too. 0.12.0 and 0.12.1
  could store that sum rounded to an integer
  ([#6056](https://github.com/AlexanderNenninger/sverify/issues/6056)). The refresh corrects
  it, and gives "the plan changed" as its reason, where a SQL node names #6056. Over a
  `from_query` source it stops with `SinkKept` if the stored sum isn't the right one.
- `median` and `quantile` of such a number, and a list of them, stop with an
  `UnsupportedError`. The same cast helps.
- The sum of such a number, `(t.n * 0.1).sum()`, can be `proved_with_checks` where it was
  `proved`: a check that the decimal sum fits its type runs with it.
- Two forms are no longer proved, and refused until they are: a constant modulo a column,
  `0.1 % (t.n + 200)`, and the product of two such numbers, `t.n * 0.1 * t.n`, which asks for
  a bound on `n`. The same cast helps, in the modulo of the whole divisor:
  `(t.n + 200).cast("float64")`.
- A float32 constant, `ibis.literal(0.1, "float32")`, stands for 0.1 beside a double and no
  longer for 0.10000000149011612. Refused now are its `min` and `max`, its column after a
  join, in a `union` with another such constant or compared with a float32 column, and
  `ibis.greatest(t.f, ibis.literal(1e-05, "float32"))` used in a later step. Write
  `ibis.literal(0.1).cast("float32")` for a constant that is a float32 on every engine.
- Polars and Spark compute such a number after a shim, where they needed none: `t.x / (t.n + 0.5)`
  is `shim` for both in the report, and was `observed` on Polars and `exact` on Spark.
- A stored view that counts distinct values, or groups by such a number, is kept by touched
  groups, and `distinct()` of one is recomputed and diffed. Its refreshes can read more rows.
- Exact numbers take longer. For 5 million rows, `t.mutate(x=t.n * 0.1)` took 0.15 s on
  DuckDB and 0.07 s on Polars, where the doubles took 0.03 s and 0.01 s; the sum took 0.05 s
  and 0.57 s in place of 0.02 s and 0.01 s. The cast of the column gives the old speed.
