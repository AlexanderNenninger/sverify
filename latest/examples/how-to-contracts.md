# Contracts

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

The examples on this page run in order (`python/tests/test_readme.py`), from this setup:

``` python
import ibis
import pyarrow as pa
import sverify as sv
from ibis import _
from sverify.io import Changes, StaticSource

orders = StaticSource(
    pa.table({"id": [1, 2], "customer": ["ada", "bob"], "amount": [30, 5]}), name="orders"
)
orders.apply(Changes(inserts=[(3, "cy", 50)], deletes=[(1, "ada", 30)]))  # now orders holds bob and cy
```

`@sv.transform` decorates a function from Ibis tables to an Ibis table. Called on a source or another node, the decorated function builds a node. Called on Ibis tables, it builds an Ibis expression. Each call proves the postconditions before it returns:

``` python
@sv.transform(
    requires={"orders": [_.amount >= 0, _.amount < 1_000_000_000, _.id.notnull()]},
    ensures=[_.doubled >= 0, _.doubled.notnull(), "id IS NOT NULL"],
)
def doubled(orders):
    return orders.filter(orders.amount > 10).select(orders.id, doubled=orders.amount * 2)

expr = doubled(orders)
print(doubled.report)
# proved
# The output guarantees:
#   doubled ≥ 0
#   doubled is never NULL
#   id IS NOT NULL
# Each run checks on the data:
#   orders: amount ≥ 0
#   orders: amount < 1000000000
#   orders: id is never NULL
# Known about the output:
#   id: any integer
#   doubled: an integer in [22, 1999999998]
```

The checker works out that `doubled` is at least 22: the filter keeps only `amount > 10`, and doubling preserves that. The bound on `amount` keeps `amount * 2` within 64 bits, and caps `doubled`. Without a bound, the report names the bound the plan needs ([Inferred bounds](how-to-bounds.md#inferred-bounds)). If a postcondition doesn't follow, sverify refuses it and reports what is known:

``` python
@sv.transform(requires={"orders": [_.amount >= 0]}, ensures=[_.total > 5])
def plus_one(orders):
    return orders.select(orders.id, total=orders.amount + 1)

from sverify.errors import CompositionError, NotIncrementalError, VerificationError

try:
    plus_one(orders)
except VerificationError as e:
    print(e)
# 1 of 1 postcondition not proved, 1 precondition needed (e.report has the details)
#   ...
#   not proved: (_.total > 5): it may be FALSE on some rows ...
#     would hold with `_.amount.isnull() | (_.amount >= 5)` in the requires of 'orders'
```

The `would hold with` line is a suggested precondition (`CheckedCondition.needs`). Sverify finds it by running the range analysis backwards, from the postcondition's comparison to the input columns. The analysis passes through filters, `+`, `-`, `*`, `MIN`, `MAX`, `SUM` and `COUNT`. A suggestion is never assumed, and it leaves the verdict as it was. Before the report shows a suggestion, sverify adds it to [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) and proves again. If the postcondition is still unproved, sverify drops the suggestion.

Where several ranges would do, the report shows one of them. For `_.qty * _.price >= 0`, it shows `qty >= 0` and `price >= 0` ([tests](https://github.com/AlexanderNenninger/sverify/blob/v0.12.1/python/tests/test_suggestions.py), [\#663](https://github.com/AlexanderNenninger/sverify/issues/663)).


# Writing conditions and reading the report

- Write conditions as Ibis expressions (`_.amount >= 0`) or SQL snippets (`"amount >= 0"`), in whichever language the transformation is in. To check a SQL transformation, call `sv.verify(sql, tables=..., requires=..., ensures=...)`, which returns the report. There, an Ibis condition reads the query's output, or in [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) its input table.

- `report.run(con)` runs the plan the report checked over the tables of an `sv.connect()` connection. The plan runs on the connection's engine, or on the one you name (`report.run(con, "polars")`). The result is the one the report is about, `params` and [semantics](../reference/io.Stored.md#sverify.io.Stored.semantics) included. Before anything runs, `report.run` checks the report's preconditions on the tables, the inferred ones included. It refuses a batch that breaks one with a [PreconditionError](../reference/errors.PreconditionError.md#sverify.errors.PreconditionError) that names the precondition. If your code has made the check already, pass `check_requires=False` to skip it. The report's guarantee then holds only on data that meets the preconditions:

  ``` python
  # skip: a fragment: query and con are the reader's
  report = sv.verify(query, tables={"t": con.table("t")}, ensures=[sv.unique("host")])
  if report.verdict == sv.Verdict.PROVED:
      result = report.run(con)
  ```

- [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) maps each input to its conditions. A transformation with one input also takes a plain list, `requires=[_.amount >= 0]`. A key that names no input raises a `ValueError` that lists the inputs.

- An `ibis.param` the plan leaves unbound is an input too: key its conditions by the parameter, `requires={"orders": [...], threshold: [_ > 0]}`, where `_` is the parameter. Such a condition reads parameters only (`lo <= hi`), and each run checks it on the binding ([parameters](../semantics/portable-semantics.md#parameters)).

- Preconditions describe data that comes from outside. On a source, sverify checks them on the data when the node is first refreshed and then on each batch ([PreconditionError](../reference/errors.PreconditionError.md#sverify.errors.PreconditionError)), or proves them from the table's metadata. On Ibis tables bound to data (`sv.connect()`), sverify checks them at call time. The error carries the table (`e.source`) and the condition as stated or inferred (`e.condition`). It also carries up to ten of the rows that break the condition, as an Arrow table (`e.rows`; None for [max_rows](../reference/max_rows.md#sverify.max_rows) and [rows_per](../reference/rows_per.md#sverify.rows_per)):

  ``` python
  # skip: a fragment: node, log and quarantine are the reader's
  try:
      node.refresh()
  except PreconditionError as e:
      log.error("%s breaks %s", e.source, e.condition)
      quarantine.write(e.rows)
  ```

- Put a check that lets some rows fail into `ensures` as `sv.threshold(cond, passes=["< 10"])`. Such checks include Great Expectations' `mostly`, Soda's `invalid_count < 10` and dbt's `error_if: "> 10"`. `cond` is the condition every row meets when none fails, and proving `cond` proves the check. [threshold](../reference/threshold.md#sverify.threshold) refuses a check that fails even with no failing row: a share that divides by the row count fails on an empty table. [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) refuses a threshold, since rows may break it. [sverify.odcs.read](../reference/odcs.read.md#sverify.odcs.read) and sverify-dbt read such rules this way.

- A check on a dataset as a whole has no condition on each row. Such checks are an aggregate statistic, a row-count lower bound, freshness against the clock, or a metric of another dataset. `sv.DATASET_KINDS` lists these kinds by code. [sverify.odcs.read](../reference/odcs.read.md#sverify.odcs.read) lists such a rule in `unread`, with its code as [kind](../reference/types.Issue.md#sverify.types.Issue.kind). sverify-dbt leaves such a test not checked, with its code as [reason](../reference/types.Postcondition.md#sverify.types.Postcondition.reason). A tool can then leave the check to the data tool that runs it.

- A postcondition is proved when it is TRUE on every output row and evaluating it raises on no row the preconditions allow. Where the preconditions allow `x` to be the largest BIGINT, `x + 1 > 0` is not proved: `x + 1` overflows there, and the postcondition's [reason](../reference/types.Postcondition.md#sverify.types.Postcondition.reason) is `"may_raise"`. Bound the column in [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires), or state the same thing without the operation (`x >= 0`). Under `semantics="duckdb"`, a double's overflow to ±inf is a value, as DuckDB gives it, and raises nothing.

- Unproved postconditions raise [VerificationError](../reference/errors.VerificationError.md#sverify.errors.VerificationError). With `on_unproved="check"`, sverify checks them on the output data ([PostconditionError](../reference/errors.PostconditionError.md#sverify.errors.PostconditionError)). It checks them on bound tables at call time, and on a node at every refresh ([Nodes](how-to-nodes.md#nodes-composing-storing-refreshing)). With `on_unproved="warn"`, you get a warning.

- Sverify's own refusals and failures derive from [sverify.errors.SverifyError](../reference/errors.SverifyError.md#sverify.errors.SverifyError), and keep their built-in base (`ValueError`, `RuntimeError`); import them from `sverify.errors`. An invalid argument raises a plain `ValueError`.


# Using what the checker tracks

- *Per column:* whether it can be NULL, integer, double and timestamp ranges, which booleans it can be, and whether it can be a string. Filters (`amount > 10`, `x IN (1, 2, 3)`, `x IS NOT NULL`) refine those facts. Arithmetic, `CASE`, `COALESCE`, joins and `UNION ALL` carry them through. Schemas count: a non-nullable column is never NULL. `x IN (0, 1)` (or `isin([0, 1])`) of integers that fill a range is read as `x BETWEEN 0 AND 1`. So a column known to lie in `[0, 1]` meets it. `report.output` types the output columns the checker shows are never NULL as not nullable (`count(*)` is `!int64`).

- *Relations between columns:* join and filter conditions such as `w1.ts = w0.ts + 60`, `a.ts = b.ts`, `t0 < t1` or `value != -9999` become facts about each row, so postconditions like `t1 - t0 == 60` or `first_txn != duplicate_txn` follow.

- *Conditions kept whole:* each precondition and filter condition, of any shape, is also a fact about each row, as stated. A postcondition that restates such a condition is proved where the plan keeps the condition. The plan keeps it through projections that keep its columns (renamed or not), filters, sorts, limits, joins, and `UNION ALL`s whose inputs all have it. The right side of a left join loses the condition, since its padded rows are NULL. Under a filter or in a `CASE` branch, a disjunct that cannot be TRUE drops out, and the rest narrows the columns. For example, with `(_.a <= 0) | (_.b < 0)` in [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires), `t.filter(_.a > 0)` gives `b <= -1`, and so does the branch `ifelse(_.a > 0, ..., ...)`. A NULL disjunct is not TRUE either, so the columns need not be NOT NULL. Implications written `ifelse(_.a > 0, _.b < 0, True)` work the same way. Comparisons between columns other than `x - y` against a constant (`a < 2 * b`), products and facts through aggregates are not facts yet ([issue \#597](https://github.com/AlexanderNenninger/sverify/issues/597), [the tests](https://github.com/AlexanderNenninger/sverify/blob/v0.12.1/python/tests/test_relational_preconditions.py)).

- *Keys:* `sv.unique("user_id", "ts")` says there is at most one row per key. In [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) it is checked on the data. In `ensures` it is proved: keys survive filters, projections, aggregates, and joins whose condition pins down the other side's key. An Arrow column is nullable unless its schema says otherwise ([`pyarrow.field`](https://arrow.apache.org/docs/python/generated/pyarrow.field.html)). `sv.unique("id")` leaves a nullable `id` able to be NULL. `sv.key("id")` is a primary key: `sv.unique("id")` and `'"id" IS NOT NULL'`, which the report lists in its place.

- *Foreign keys:* `sv.references("cust", to=customers.id)` in [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) says every non-NULL `cust` occurs in `customers.id` (checked on the data, like [unique](../reference/unique.md#sverify.unique)). `to` also takes a pair of names, `("customers", "id")`. Nothing proves a foreign key in `ensures`, so it stays an assumption. With it, and with `cust` known to be non-NULL (a non-nullable column, or `'"cust" IS NOT NULL'` in [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires)), a `LEFT JOIN` from `cust` to a per-key aggregate of `customers` gives every left row a match. A row whose `cust` is NULL passes the foreign key and gets NULLs from the join, so without that the step isn't taken. The aggregate's columns then stay as non-NULL as they are on their own, as for a `SUM` of a non-NULL column over a group. The report says "left join on a foreign key", and the step is conditional on the portable semantics. Without the foreign key, the column stays unproved, and the report proposes the `sv.references` that would prove it.

- *Windows:* `LAG`, `LEAD` and `ROW_NUMBER` over `PARTITION BY … ORDER BY`. If rows can tie in the order, the engine decides which comes first. Then [verify](../reference/verify.md#sverify.verify) proves the postconditions that hold for every order of the ties, and `report.deterministic` is `False`. `str(report)` names the window, and `report.ties` names the key that would close it ([tie order](../semantics/portable-semantics.md#tie-order-and-determinism)). A key on the partition and order columns makes the order total. Facts such as `prev_ts < ts` need a total order, and so does a rerun that must give the same rows.

- *ASOF joins:* `sv.asof_join(left, right, on="ts", by="device", tolerance=...)` matches each row with the latest row of the other table at or before it, so a row at the same time matches ([`asof.py`](https://github.com/AlexanderNenninger/sverify/blob/v0.12.1/python/src/sverify/asof.py)). It is built from a range join and `ROW_NUMBER`, and the checker checks it like any plan. Each engine runs it in one sorted pass: DuckDB as its `ASOF JOIN` ([duckdb-asof-join](https://github.com/AlexanderNenninger/sverify/blob/v0.12.1/engines/duckdb/facts/duckdb-asof-join.json)), Polars as `join_asof` ([polars-join-asof](https://github.com/AlexanderNenninger/sverify/blob/v0.12.1/engines/polars/facts/polars-join-asof.json)), and Spark as a union and a window ([spark-asof-union-window](https://github.com/AlexanderNenninger/sverify/blob/v0.12.1/engines/spark/facts/spark-asof-union-window.json)). On Spark, sverify refuses an as-of join below a value the report assumes, such as a `SUM` it can't bound, unless the right side declares `(by, on)` unique: the check of that value and the run may otherwise match other rows ([\#4629](https://github.com/AlexanderNenninger/sverify/issues/4629)). With the right key, each left row matches one right row, and the report is deterministic ([\#4675](https://github.com/AlexanderNenninger/sverify/issues/4675)). Declare `sv.unique(*by, on)` on the right side, or run on DuckDB or Polars.

- *Doubles and time:* comparisons with constants are exact, including sentinels like `-9999.0`, `isnan()` and intervals; doubles compare as SQL engines compare them, with one zero and one NaN above every number ([Overrides](../semantics/portable-semantics.md#overrides)).

- *Rounding:* sums and means of doubles round once. Their signs are exact, and a mean of values in `[0, 100]` is in `[0, 100]`. With a row cap in [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires), such as `sv.max_rows(10_000_000)` (checked on the data), a sum of values in `[0, 100]` is in `[0, 10⁹]` ([float bounds](../design/float-bounds.md)). `sv.approx(_.total <= 1e9)` states a postcondition up to rounding. The report suggests `sv.approx` when an exact claim misses only by rounding.

- *Strings:* a column's strings while they are few (up to 64), from constants, `IN` lists, `=` and `<>` filters, `CASE`, `COALESCE` and `UNION ALL`. Tracking them proves dbt's `accepted_values`, and keys over `UNION ALL` branches tagged by a constant.

- *Not tracked yet:* what is inside a string (`LIKE`, lengths) and counts across rows (so `COUNT(*) >= 1` in a group is not known).
