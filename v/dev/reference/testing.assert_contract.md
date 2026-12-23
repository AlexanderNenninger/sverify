## testing.assert_contract()


Assert that a node's contract is proved, and that it holds on `data`.


Usage

``` python
testing.assert_contract(node: Node | ir.Table, data: None = None, expected: None = None, engine: str | None = None) -> None
 
testing.assert_contract(node: Node | ir.Table, data: Mapping[str, Rows], expected: Rows | None = None, engine: str | None = None) -> pa.Table
```


Every contracted transform the node is built from must have its postconditions proved and every precondition on another node's result proved from that node's guarantees. A transform with `on_unproved="error"` (the default) already raises when the node is built; this catches `"warn"` and `"check"`, which let an unproved contract through.

With `data`, the node runs on those rows: they must meet the preconditions (a violation is a mistake in the test data, and is reported with the offending rows), and the output must meet the postconditions on [engine](io.Stored.md#sverify.io.Stored.engine). With [expected](profiles.Setting.md#sverify.profiles.Setting.expected), the output must also be those rows. Where the contract states an observation (`sv.equivalent(...)` in `ensures`), they are compared under it, with doubles within the plan's bound where the observation's doubles are the plan's (`Report.lenses`), and in order where it observes a sequence. The bound is the contract's own plan's: an error its inputs carry from earlier transforms is not in it. Where the report has none, as for a double `SUM` of any number of rows, doubles are compared exactly. An expected value the output's type does not hold is a difference, and an Arrow table is compared with its types. Where it states none, the fallback compares them as bags, doubles to 12 significant digits, and lists the missing and unexpected rows.


## Parameters


`node: Node | ir.Table`  
A node: a source or node piped into contracted transforms (`source(...).pipe(paid)`); or the Ibis table a contracted transform returned on Ibis tables (`paid(orders)`), whose `data` is the rows of the tables it reads.

`data: Mapping[str, Rows] | None = None`  
The rows of each table the node reads, by name: its sources, and the stored nodes it reads ([Node.write](Node.write.md#sverify.Node.write)). Each is an Arrow table, dicts by column name or tuples in column order. Default: none, which only checks the proof.

`expected: Rows | None = None`  
The rows the node should give on `data`: dicts by column name, tuples in column order, or an Arrow table.

`engine: str | None = None`  
Where to run the node: `"duckdb"`, `"polars"` or `"spark"`. Default: the default engine (`sv.connect()`'s).


## Returns


`pa.Table | None`  
The node's output on `data`, or None without `data`.


## Raises


`AssertionError`  
The contract is not proved, the data violates a precondition, or the output violates a postcondition or differs from [expected](profiles.Setting.md#sverify.profiles.Setting.expected); or the contract observes the rows as a sequence and the plan does not fix their order.

`ValueError`  
`data` misses a table the node reads, or has one it does not read.

`TypeError`  
[node](types.NodeStatus.md#sverify.types.NodeStatus.node) is neither a node nor an Ibis table a contracted transform returned, or [expected](profiles.Setting.md#sverify.profiles.Setting.expected) is given without `data`.


## Examples

``` python
import sverify as sv
from ibis import _
from sverify.testing import assert_contract, source

@sv.transform(
    requires={"orders": [_.amount >= 0]},
    ensures=[_.doubled >= 0],
)
def doubled(orders):
    return orders.select(orders.id, doubled=orders.amount * 2)

orders = source([], {"id": "int64", "amount": "int64"}, name="orders")
assert_contract(orders.pipe(doubled))
assert_contract(
    orders.pipe(doubled),
    data={"orders": [(1, 30), (2, 0)]},
    expected=[(1, 60), (2, 0)],
)
```
