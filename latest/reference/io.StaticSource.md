## io.StaticSource


An in-memory Arrow table as a source, such as a small lookup table or


Usage

``` python
io.StaticSource(
    table,
    *,
    name,
    version=0,
    on_violation=None,
)
```


the rows a test feeds in.

Its [version](types.Reading.md#sverify.types.Reading.version) is the caller's (a release number, a batch id), and its [digest](io.Source.md#sverify.io.Source.digest) is recorded next to it, so a sink can write a node reading it exactly once. [apply](engines.Store.md#sverify.engines.Store.apply) changes some rows (the next refresh gets exactly that change); [replace](sql.Dialect.md#sverify.sql.Dialect.replace) swaps the whole table (the next refresh diffs the two). [name](io.Secret.md#sverify.io.Secret.name) is the table's name in the plans that read it.


## Parameters


`table: pa.Table`  
The table's contents.

`name: str`  
The table's name in the plans that read it. Required: two sources of one name in a pipeline would collide.

`version: int = ``0`  
The version of these contents. Default: 0.

`on_violation: Policy | None = None`  
What a refresh does with a batch that breaks a precondition on this source, for transforms that set no [on_violation](ContractedTransform.md#sverify.ContractedTransform.on_violation) of their own: `"error"`, `"quarantine"` or `"hold"` (see [sverify.transform](transform.md#sverify.transform)). Default: None, `"error"`.


## Attributes


`table`  
The current contents.

`version`  
Their version.

`digest`  
sha256 of their schema and bag of rows.

`name`  
The table's name in the plans that read it.

`on_violation`  
What a refresh does with a batch that breaks a precondition, for transforms that set none: `"error"`, `"quarantine"`, `"hold"`, or None (`"error"`).


## Methods

| Name | Description |
|----|----|
| [__getstate__()](#__getstate__) | The state to copy: a copy gets a lock of its own. |
| [apply()](#apply) | Insert and delete rows (an Arrow table, or tuples in schema |
| [changes()](#changes) | The change from version `since` to the current one, as a refresh |
| [consumed()](#consumed) | `reader` has committed [version](types.Reading.md#sverify.types.Reading.version) (`ChangeLog.consumed`). |
| [latest()](#latest) | The current version. |
| [replace()](#replace) | Swap in a new table at [version](types.Reading.md#sverify.types.Reading.version), above the current one. The |
| [schema()](#schema) | The current table's schema. |
| [snapshot()](#snapshot) | The current table, as a refresh reads it. |

------------------------------------------------------------------------


#### \_\_getstate\_\_()


The state to copy: a copy gets a lock of its own.


Usage

``` python
__getstate__()
```


------------------------------------------------------------------------


#### apply()


Insert and delete rows (an Arrow table, or tuples in schema


Usage

``` python
apply(changes, version=None)
```


order), as [version](types.Reading.md#sverify.types.Reading.version) (default: one above the current one).

The next [refresh](Node.refresh.md#sverify.Node.refresh) of a node reading the source gets exactly this change (several [apply](engines.Store.md#sverify.engines.Store.apply) calls in between add up), so the node is updated from it rather than recomputed.


##### Parameters


`changes: Changes`  
The rows to insert and delete.

`version: int | None = None`  
The new version, above the current one. Default: one above the current one.


##### Raises


`ValueError`  
[version](types.Reading.md#sverify.types.Reading.version) is not above the current version, or a deleted row is not in the table (nothing is changed).


##### Examples

``` python
import pyarrow as pa
import sverify as sv
from sverify.io import Changes, StaticSource

orders = StaticSource(pa.table({"id": [1, 2], "amount": [30, 5]}), name="orders")


@sv.transform()
def big_orders(orders):
    return orders.filter(orders.amount > 10)


big = big_orders(orders)
big.refresh()
orders.apply(Changes(inserts=[(3, 50)], deletes=[(1, 30)]))  # version 1
print(big.refresh())
# big_orders:
#   orders@v0→v1: 1 insert(s), 1 delete(s); Δ as applied to orders v0→v1;
#     reads orders in place at v1, its deletes checked by orders.apply
#   view big_orders: orders@v1
assert big.to_arrow().to_pylist() == [{"id": 3, "amount": 50}]
```

------------------------------------------------------------------------


#### changes()


The change from version `since` to the current one, as a refresh


Usage

``` python
changes(since, until=None)
```


reads it.


##### Parameters


`since: int`  
The version the node's state was computed from.

`until: int | None = None`  
The current version, or None for it.


##### Returns


`SourceBatch`  
The rows [apply](engines.Store.md#sverify.engines.Store.apply) inserted and deleted since `since`; or, if

[replace](sql.Dialect.md#sverify.sql.Dialect.replace) swapped the table since, the current table, to diff.


##### Raises


`ValueError`  
`until` is not the current version.


------------------------------------------------------------------------


#### consumed()


`reader` has committed [version](types.Reading.md#sverify.types.Reading.version) (`ChangeLog.consumed`).


Usage

``` python
consumed(reader, version)
```


------------------------------------------------------------------------


#### latest()


The current version.


Usage

``` python
latest()
```


------------------------------------------------------------------------


#### replace()


Swap in a new table at [version](types.Reading.md#sverify.types.Reading.version), above the current one. The


Usage

``` python
replace(table, version)
```


next [refresh](Node.refresh.md#sverify.Node.refresh) diffs it against the old one, and recomputes the nodes that read the table.

Use [apply](engines.Store.md#sverify.engines.Store.apply) when you know which rows changed: the refresh then gets exactly that change.


##### Parameters


`table: pa.Table`  
The new contents.

`version: int`  
Their version, above the current one.


##### Raises


`ValueError`  
[version](types.Reading.md#sverify.types.Reading.version) is not above the current version.


------------------------------------------------------------------------


#### schema()


The current table's schema.


Usage

``` python
schema()
```


------------------------------------------------------------------------


#### snapshot()


The current table, as a refresh reads it.


Usage

``` python
snapshot(version=None)
```


##### Parameters


`version: int | None = None`  
The current version, or None for it.


##### Returns


`Snapshot`  
The version and the rows, with no facts from metadata.


##### Raises


`ValueError`  
[version](types.Reading.md#sverify.types.Reading.version) is not the current one; a static table keeps only its current contents.
