# Proved rewrites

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

You see which rewrites the checker applied to a verified plan, why a run took the plan as written, and turn the rewrite on or off per run. You need a report from `sv.verify` and an engine; DuckDB runs the examples.

The checker rewrites a plan with the facts its preconditions state. For example, it drops a `DISTINCT` over a key. Each rule is proved to give the plan's rows on data that meets the preconditions ([Optimizations](../design/optimizations.md#3-constraint-based-semantic-rewrites) has each rule, its proof and its measured gain), so a run takes the rewrite only after it has checked them on its data.

The examples run in order (`python/tests/test_readme.py`), from this setup:

``` python
import pyarrow as pa
import sverify as sv

con = sv.connect()
con.put(
    "orders",
    pa.table({"id": [1, 2, 3], "customer": ["ada", "bob", "ada"], "amount": [30, 5, 50]}),
)
orders = con.table("orders")
```


# Reading which rules applied

`report.rewrites` says what the checker rewrote. Here the columns hold the key `id`, so their rows are distinct and the checker drops the `DISTINCT`:

``` python
report = sv.verify(
    orders.select("id", "customer").distinct(),
    requires={"orders": [sv.unique("id")]},
)
print(report.rewrites)
# Rewrites(rules=('distinct_key',), gate=None, runs={})
```

[rules](../reference/types.Rewrites.md#sverify.types.Rewrites.rules) lists the rules of the rewrite a run takes, by id, and is empty where [gate](../reference/types.Rewrites.md#sverify.types.Rewrites.gate) keeps the plan as written. [gate](../reference/types.Rewrites.md#sverify.types.Rewrites.gate) is None where the checker gave a rewrite to run. [runs](../reference/types.Rewrites.md#sverify.types.Rewrites.runs) is empty until a run takes the plan as written. The rules on by default, by id:

| Id                        | Rule                                  |
|---------------------------|---------------------------------------|
| `filter_implied`          | filter implied by the contract        |
| `filter_ruled_out`        | filter the contract rules out         |
| `distinct_key`            | DISTINCT on a key                     |
| `group_by_key`            | GROUP BY a key                        |
| `distinct_agg_key`        | DISTINCT aggregate of a key           |
| `join_foreign_key_unused` | join on a foreign key, no column used |
| `left_key_unused`         | left join on a key, no column used    |

The [table of measured gains](../design/optimizations.md#when-an-engine-runs-a-rewrite) says why each rule is on or off. A run takes the rewrite by default exactly where it checks the preconditions on the data.

A plan with nothing to rewrite has no rules, and its gate says so:

``` python
ids = sv.verify(orders.select("id"), requires={"orders": [sv.unique("id")]})
print(ids.rewrites)
# Rewrites(rules=(), gate='no_rewrite', runs={})
```


# Running the rewrite

`report.run` takes the rewrite where it checks the preconditions on the tables of `con`. The check is on by default (`check_requires=True`). The rows are the plan's:

``` python
print(report.run(con, "duckdb").to_pylist())
# [{'id': 1, 'customer': 'ada'}, {'id': 2, 'customer': 'bob'}, {'id': 3, 'customer': 'ada'}]
print(report.routes["duckdb"].taken, report.rewrites.runs)
# translated {}
```

An engine missing from [runs](../reference/types.Rewrites.md#sverify.types.Rewrites.runs) took the rewrite. If the tables break a precondition, the run raises [PreconditionError](../reference/errors.PreconditionError.md#sverify.errors.PreconditionError) before anything runs.


# Running the plan as written

Pass `optimize=False` to run the plan as you wrote it. [runs](../reference/types.Rewrites.md#sverify.types.Rewrites.runs) then names the reason:

``` python
report.run(con, "duckdb", optimize=False)
print(report.rewrites.runs)
# {'duckdb': 'optimize'}
```

A run that skips the check of the preconditions also takes the plan as written, since every rewrite rests on them:

``` python
report.run(con, "duckdb", check_requires=False)
print(report.rewrites.runs)
# {'duckdb': 'unchecked'}
```

[runs](../reference/types.Rewrites.md#sverify.types.Rewrites.runs) keeps each engine's last run. The next run that takes the rewrite removes the engine's entry.


# Writing the rewritten SQL

Nothing checks the data that SQL from `report.to_sql` later runs on, so by default it writes the plan unrewritten. If you know the data meets the preconditions, pass `optimize=True`. The SQL then starts with a comment naming each precondition the rewrite reads:

``` python
print(report.to_sql("duckdb", optimize=True))
# -- sverify rewrote this query; it gives the plan's rows on data that meets:
# --   orders: unique(id)
# SELECT s1."c0" AS "id", s1."c1" AS "customer" FROM ...
```


# Checking the default on each route

The route a run takes ([Routes](how-to-engines-and-sql.md#routes-classes-and-profiles)) decides whether the rewrite can run at all:

| Run | Plan by default |
|----|----|
| [run](../reference/Report.run.md#sverify.Report.run) on the translated or transfer route | the rewrite, where the run checks the preconditions |
| [run](../reference/Report.run.md#sverify.Report.run) on the native route | as written |
| `run(unverified=True)` | as written |
| [to_sql](../reference/sql.to_sql.md#sverify.sql.to_sql) | as written; the rewrite with `optimize=True` |
| a node's [refresh](../reference/Node.refresh.md#sverify.Node.refresh) and [to_sql](../reference/sql.to_sql.md#sverify.sql.to_sql), and the command line | as written; they have no `optimize` option |

A native route runs a plan verified under an engine's own semantics, and runs it as written, so its SQL stays close to yours. For such a report the checker keeps the plan as written, and [gate](../reference/types.Rewrites.md#sverify.types.Rewrites.gate) says why:

``` python
native = sv.verify(
    orders.select("id", "customer").distinct(),
    requires={"orders": [sv.unique("id")]},
    semantics="duckdb",
)
native.run(con, "duckdb")
print(native.routes["duckdb"].taken, native.rewrites)
# native Rewrites(rules=(), gate='profile', runs={})
```


# Reading why a run took the plan as written

[rewrites](../reference/Report.rewrites.md#sverify.Report.rewrites) holds two reasons. [gate](../reference/types.Rewrites.md#sverify.types.Rewrites.gate) is the checker's, the same for every engine. It names the first check that failed ([`RunPlan.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/SubstraitLean/RunPlan.lean)):

| [gate](../reference/types.Rewrites.md#sverify.types.Rewrites.gate) | The checker kept the plan as written because |
|----|----|
| `"profile"` | the report is verified under an engine's semantics; rewrites run only under the portable semantics |
| `"no_rewrite"` | no rule that is on fired |
| `"rows"` | the rewrite does not give the rows the observation reads, in their order where it reads one |
| `"issues"` | the plan or the rewrite has a possible runtime error |
| `"guard_free"` | the plan runs without its per-row checks and the rewrite would not |
| `"near"` | the verdict rests on doubles within a bound |
| `"closed"` | the rewrite decomposes an aggregate the plan keeps whole |
| `"reads"`, `"functions"` | the rewrite reads an option or calls a function the plan does not |
| `"written"` | the rewrite would not read back as itself from the JSON an engine runs |

Where [gate](../reference/types.Rewrites.md#sverify.types.Rewrites.gate) is None, [runs](../reference/types.Rewrites.md#sverify.types.Rewrites.runs) holds each engine's own reason, from its last run, and `"to_sql"` for the SQL:

| `runs[engine]` | The run took the plan as written because |
|----|----|
| `"route"` | its route does not run the rewrite (the table of defaults) |
| `"unchecked"` | it did not check the preconditions on its data (`check_requires=False`, or [to_sql](../reference/sql.to_sql.md#sverify.sql.to_sql) without `optimize=True`) |
| `"near"` | the verdict rests on doubles within a bound and the engine's own table leaves the portable profile where the rewrite reads, or sverify has no profile for the engine |
| `"optimize"` | you passed `optimize=False` |
| `"writer"` | the engine's SQL writer cannot write the rewrite |


# Fixing common errors

- If [run](../reference/Report.run.md#sverify.Report.run) raises [PreconditionError](../reference/errors.PreconditionError.md#sverify.errors.PreconditionError), a precondition fails on the tables of `con` and nothing ran. Fix the data, or state in [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) a precondition the data meets ([Contracts](how-to-contracts.md)).
- If [runs](../reference/types.Rewrites.md#sverify.types.Rewrites.runs) names `"unchecked"` where you expected the rewrite, the run skipped the check of the preconditions. Run it with `check_requires=True`.
- If [gate](../reference/types.Rewrites.md#sverify.types.Rewrites.gate) is `"issues"`, the plan has a possible runtime error. Rule it out ([Runtime errors and guards](how-to-guards.md)) and verify again.


# Next steps

[Runtime errors and guards](how-to-guards.md) covers the per-row checks a run on checked data drops, and [Sharding](how-to-production.md#sharding-and-optimizing-plans) splits a plan across shards of its data.
