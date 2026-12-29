## testing.assert_engines_agree()


Assert that every engine gives the same rows for a node on `data`.


Usage

``` python
testing.assert_engines_agree(
    node,
    data,
    *,
    engines=None,
)
```


The outputs must have the same columns. Their rows are compared under the observation the contract states, where it states one: doubles the plan's are within the sum of the two engines' bounds of each other, since each run is within its engine's bound of the portable value (F281), and a stated tolerance is itself. Without such a bound, doubles are compared exactly. Where the contract states no observation, the fallback compares the rows as bags, doubles to 12 significant digits. The data must meet the node's preconditions: outside them the engines may rightly disagree. Each output is also checked against the node's postconditions that are proved or checked at run time.


## Parameters


`node: Node | ir.Table`  
A node, or an Ibis table a contracted transform returned (see [assert_contract](testing.assert_contract.md#sverify.testing.assert_contract)).

`data: Mapping[str, Rows]`  
The rows of each table the node reads, by name (see [assert_contract](testing.assert_contract.md#sverify.testing.assert_contract)).

`engines: Sequence[str] | None = None`  
The engines to compare. Default: [installed_engines()](testing.installed_engines.md#sverify.testing.installed_engines).


## Returns


`pa.Table`  
The first engine's output.


## Raises


`AssertionError`  
The data violates a precondition, an engine fails or violates a postcondition, two engines give different rows (the message says where they differ from the first engine's), or the contract observes the rows as a sequence and the plan does not fix their order.

`ValueError`  
Fewer than two engines, a repeated engine, or `data` does not match the tables the node reads.


## Examples

With `doubled` and `orders` from [assert_contract](testing.assert_contract.md#sverify.testing.assert_contract)'s example:

``` python
from sverify.testing import assert_engines_agree

assert_engines_agree(orders.pipe(doubled), {"orders": [(1, 30), (2, 7)]})
```
