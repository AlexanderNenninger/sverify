# Runtime errors and guards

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
from sverify.errors import VerificationError
```


# Runtime errors

The report lists every runtime error that may happen on some input that meets the preconditions. `@sv.transform` refuses the transformation while the report lists one:

``` python
@sv.transform(requires={"orders": [_.amount >= 0]}, on_inferred="off")
def share(orders):
    return orders.select(orders.id, per_unit=orders.amount // (orders.amount - 30))

try:
    share(orders)
except VerificationError as e:
    print(e)
# 1 possible runtime error (e.report has the details)
#   may fail: division by zero: amount // (amount - 30)
#     hint: state `_.amount.isnull() | (_.amount != 30)` in the requires of 'orders'
```

Without `on_inferred="off"`, the report names the precondition the plan needs, `_.amount.isnull() | (_.amount != 30)`. Declare it in [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires), and `share` is proved ([Inferred bounds](how-to-bounds.md#inferred-bounds)).

Runtime errors are what an engine fails on:

- integer division or remainder by zero
- `MIN / -1`
- bad `POWER`s
- out-of-range casts
- regular expressions that may not compile
- `+`, `-`, `*` leaving their declared width, where the portable semantics raises and Polars's own arithmetic wraps around ([Polars's integer-arithmetic fact](https://github.com/AlexanderNenninger/sverify/blob/v0.12.0/engines/polars/facts/polars-int-arith.json))

An integer `SUM` leaving 64 bits, or a decimal `SUM` leaving its precision, is ruled out under two conditions. The plan bounds a group's rows, and [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) bounds the column. A `VALUES` list, a `FETCH` count, or a row cap `sv.max_rows(n)` on an input bounds the rows ([Row caps](how-to-bounds.md#row-caps)). Elsewhere sverify assumes the sum fits, and the job checks it at run time, on the data before the run (`Report.assumed`). With `on_inferred="off"`, such a sum is an error. The same holds for an operation on finite doubles that may overflow to `±∞`, which the portable semantics raises on.


## Summing a wide decimal in a pipeline

If a pipeline sums a decimal column of 28 digits or more, such as a warehouse `NUMERIC` read as `DECIMAL(38, 9)`, each refresh checks that sum on every input row. Cast the column to the precision its values need, keeping its scale, 27 digits or fewer, before the `SUM`, and bound it in [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires). Each refresh then checks the sum on the new rows only:

``` python
from decimal import Decimal

payments = StaticSource(
    pa.table({"customer": ["ada", "ada"],
              "amount": pa.array([Decimal("1.50"), Decimal("2.25")], pa.decimal128(38, 9))}),
    name="payments",
)

@sv.transform(requires={"payments": [_.amount.notnull(), _.amount.between(-10**15, 10**15)]})
def paid(payments):
    return payments.group_by("customer").aggregate(
        total=payments.amount.cast("decimal(25, 9)").sum()
    )

node = paid(payments)
node.refresh()
payments.apply(Changes(inserts=[("bob", Decimal("4.00"))]))
print("every input row checked" in str(node.refresh()))
# False
```

The bound keeps each value inside `DECIMAL(25, 9)`, 16 digits before the point and the column's 9 after it, so the cast changes no value; without the bound the cast may overflow, and `@sv.transform` refuses the plan. A view keeps each group's sum in its state ([View state](../design/how-it-works.md#view-state)), at `p + 10` digits for a decimal of precision `p`, and at most 38. Below 38 digits the state has room to check the sum on a batch ([\#4756](https://github.com/AlexanderNenninger/sverify/issues/4756)); at 38 it has none, and the refresh summary says `every input row checked` ([\#4745](https://github.com/AlexanderNenninger/sverify/issues/4745)).


# Guards

Sverify counts a guard where the engine respects it: in a `CASE` branch or `NULLIF(n, 0)`, in a filter below a projection, and before the operation in the same `AND` or `OR`. Filter first, then compute, and the division is proved safe with no precondition:

``` python
gcon = sv.connect()
gcon.put("lines", pa.table({"id": [1, 2, 3], "n": [4, 0, 2], "total": [100, 250, 30]}))
lines = gcon.table("lines")
kept = lines.filter(lines.n != 0)
per_line = sv.verify(kept.select(kept.id, per=kept.total // kept.n), requires={"lines": [_.total >= 0]})
print(per_line.run(gcon).to_pylist())
# [{'id': 1, 'per': 25}, {'id': 3, 'per': 15}]
```

In `(n != 0) & (total // n > 1)`, the guard protects the division after it: sverify's SQL and Ibis frontends read `p AND q` so that `q` runs only where `p` is not FALSE, and `p OR q` so that `q` runs only where `p` is not TRUE, for the top three levels of a nest and, deeper, in a filter condition with no subquery ([errors under `AND` and `OR`](../semantics/portable-semantics.md#null)). `semantics="duckdb"` keeps DuckDB's reading, which evaluates both operands. A guard in one column of a `SELECT` doesn't protect a division in another. The report then needs the precondition `n != 0`, and says where the error sits:

``` python
mixed = sv.verify(lines.select(lines.id, ok=lines.n != 0, per=lines.total // lines.n))
print(mixed)
# Not proved:
#   _.total.isnull() | (_.total >= -9 * 10**18) and _.n.isnull() | (_.n != 0) on lines, inferred from `total // n` ...
```

If you declare `n != 0` in [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires), sverify checks it on each batch before the run. [run](../reference/Report.run.md#sverify.Report.run) then refuses this batch, whose second row has `n = 0`, with a [PreconditionError](../reference/errors.PreconditionError.md#sverify.errors.PreconditionError). If you guard the operation itself, `ibis.cases((_.n > 0, _.total // _.n))`, no precondition is needed. The guard `n != 0` alone leaves one overflow open, the smallest integer divided by −1, so it still needs a bound on `total` ([test_numeric.py](https://github.com/AlexanderNenninger/sverify/blob/v0.12.0/python/tests/test_numeric.py)).

A constant subexpression that raises, such as `1 // 0 = 1` in a later `WHEN`, makes the whole plan raise on any data. Polars behaves the same way. It evaluates a constant `when` branch once for the query, so it raises even where no row takes the branch ([polars-raising-constant](https://github.com/AlexanderNenninger/sverify/blob/v0.12.0/engines/polars/facts/polars-raising-constant.json)). DuckDB 2.0.0 raised too ([DD-7](https://github.com/AlexanderNenninger/sverify/blob/v0.12.0/docs/upstream/bugs/DD-7.json), fixed in 2.0.1).
