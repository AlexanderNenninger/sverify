# sverify-polars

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


# `sverify_polars`

sverify's Polars engine (#1189): plans translated to lazy frames (`sverify_polars.engine`), with shims where Polars differs from the portable semantics (`sverify_polars.shims`), registered as the [ProfilePlugin](../reference/profiles.ProfilePlugin.md#sverify.profiles.ProfilePlugin) `PLUGIN` under the entry-point group `sverify.profiles`.

Polars's settings: sverify runs the streaming engine (`collect(engine= "streaming")`, \#605); the in-memory engine is legacy. The check refuses an engine affinity that forces another engine (`pl.Config.set_engine_affinity( "in-memory")`, which writes `POLARS_ENGINE_AFFINITY`). With the engine pinned, it is defence in depth.


## `PLUGIN`

``` python
PLUGIN
```

Polars's plugin, registered under the entry-point group `sverify.profiles`.


## `SETTINGS`

``` python
SETTINGS: tuple[Setting, ...]
```

The settings Polars's profile assumes.


# `sverify_polars.engine`

Polars as a Substrait consumer, for the plans Lean writes.

Internal except `RuntimeIssue`, the error a run raises where a check fires: the rest is not part of sverify's public API (`docs/stability.md`) and may change in any release.

`to_lazy` translates a Substrait JSON plan into a Polars `LazyFrame`. It reads the form `substrait-check` writes (`Write.writePlan`: `--write` and the delta plans of `--delta`), which holds only constructs the Lean `Rel` model has, so the plan Polars runs is the `Rel` Lean checked ([engine.written_plan](../reference/engines.plan.written_plan.md#sverify.engines.plan.written_plan) turns any plan the checker accepts into that form). Anything outside it raises [Unsupported](../reference/sql.Unsupported.md#sverify.sql.Unsupported); nothing falls back to a Polars default.

Semantics are pinned to `Rel.eval` rather than left to Polars:

- Filters and join conditions keep a row only when the condition is TRUE (`Value.isTrue`); `and`/`or` are Polars's `&` and `|`, which are Kleene's (`and3`/`or3`).
- Rows come out in `Rel.eval`'s list order: joins are left-major (each left row with its matches in right order, a left join's unmatched row in its place), unions concatenate and windows emit rows in their sort order. `FetchRel` then takes the same rows as Lean.
- Doubles have one zero and one NaN as identity, as the float codes of `core/Sverify/Core/Float.lean` do: `-inf < … < 0.0 < … < inf < NaN`, `-0.0` is `0.0` and NaN equals itself. Comparisons, join keys, window partitions and sort keys use a key with that order (`_float_key`: the one zero and the one positive NaN, which Polars orders and compares that way). Values stay raw (D31, \#1461): a read and a scalar result keep `-0.0`, so `cot(-0.0)` is `-inf`. A double `SUM` or `AVG` of zeros, and a `+`, `-` or power of zeros, gives Polars's zero, a member of the class (D47 rule 1, as amended): its order of additions, literal kernels and morsels pick it (polars-zero-add, polars-sum-negative-zero, polars-zero-sign-streaming). The exact level names such a `SUM` or `AVG` open until a tie-down fixes it (ruling 411).
- Integers are unbounded in Lean. Columns are widened to `Int64` on read. `+`, `-` and `*` of `Int64` run natively, and a guard on 128 bits raises `IntegerOverflow` where Polars would wrap. Division and remainder truncate toward zero (`Int.tdiv`, `Int.tmod`; Polars floors).
- Where Polars's native value differs from the portable profile's on inputs the portable semantics does not raise on, a shim of `sverify_polars.shims` gives the portable profile's (#444): truncating division, `ROUND`'s halves, an empty `SUM`, the integer `AVG`, one zero, each sort key's NULL placement and stable ties. `SUM` and `AVG` of a group run as Polars's own aggregations, with those shims; Polars adds doubles in its own order (`sum_order`: `SEQUENTIAL` or `ANY`, polars-sum-float-streaming), within the plan's bound of the portable profile's correctly rounded sum (D25).
- Runtime errors are the [Issue](../reference/types.Issue.md#sverify.types.Issue)s of `analysis/Sverify/Analysis/Safety.lean`, which a checked plan is proved free of. Each expression carries a per-row flag for each issue, masked by `CASE` as `Expr.issues` masks it (both sides of `AND`/`OR` count), and the operator raises the matching `RuntimeIssue` if it hits on a row it evaluates: a filter on its input, a project on every expression and row, a join's residual condition on the key matches.
- Sorts (`SortRel`, and the sort of a window) are stable and place NULLs as each key says; window partitions group NULLs together, as `samePart` does, and `DISTINCT` keeps the first of equal rows (`dedup`), NULLs equal.
- Strings are sequences of Unicode scalar values (`core/Sverify/Core/Text.lean`): positions and lengths count characters, not bytes. `UPPER`, `LOWER` and regular expressions are black boxes in Lean; Polars computes them with Rust's `str::to_uppercase` and the `regex` crate.
- [date_part](../reference/sql.Dialect.md#sverify.sql.Dialect.date_part) and [date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc) follow `core/Sverify/Core/Time.lean`: sub-day parts and truncations are integer arithmetic on the microseconds, calendar ones go through Polars' calendar, and the calendar functions raise outside the portable profile's timestamps, 0001-01-01 to 9999-12-31 (D32).


## `RuntimeIssue`

``` python
class RuntimeIssue(ArithmeticError)
```

A runtime error happened on a row the operator evaluates: one of the [Issue](../reference/types.Issue.md#sverify.types.Issue)s of `analysis/Sverify/Analysis/Safety.lean`, which a checked plan is proved free of. [issue](../reference/types.Needed.md#sverify.types.Needed.issue) is its `Issue.name`, which [guards](../reference/sql.Dialect.md#sverify.sql.Dialect.guards) selects by.
