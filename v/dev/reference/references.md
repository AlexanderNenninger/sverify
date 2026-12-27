## references()


A foreign key: every row whose `cols` are all non-NULL has a row of the


Usage

``` python
references(
    *cols,
    to=None,
)
```


referenced table whose columns `to` equal them, part by part (SQL's MATCH SIMPLE: a row with a NULL part is exempt).

In [requires](ContractedTransform.md#sverify.ContractedTransform.requires) it is checked on the data like [unique](unique.md#sverify.unique) (the referenced table must be bound to the same backend). With a key on the referenced column it lets `Rel.optimize` turn a left join on it into an inner join (one column only; the report keeps it internally). Incremental views do not check it on batches there yet, and refuse it. In `ensures` with `on_unproved="check"` they check it on each batch once every table has its change: the rows it inserts, and those that refer to a row it deletes.


## Parameters


`*cols: str`  
The referencing columns of the input the condition is on.

`to: ir.Column | Sequence[ir.Column] | tuple[str, str | Sequence[str]] | None = None`  
The referenced columns, keyword-only, in the order of `cols`: an Ibis column of a named table (`customers.id`) or a list of them from one table, or a `(table, column)` pair of names as [verify](verify.md#sverify.verify) and the backend know them, with a list of columns for several.


## Returns


`References`  
A [References](types.References.md#sverify.types.References) condition, for [requires](ContractedTransform.md#sverify.ContractedTransform.requires) and `ensures`.


## Raises


`TypeError`  
`to` is missing, or is not columns of one named table.

`ValueError`  
no columns, a column repeated, or `to` naming another number of columns.


## Examples

``` python
sv.references("customer_id", to=customers.id)
sv.references("customer_id", to=("customers", "id"))
sv.references("street", "zip", to=[addresses.street, addresses.zip])
sv.references("street", "zip", to=("addresses", ["street", "zip"]))
```
