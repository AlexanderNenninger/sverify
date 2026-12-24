## types.Key


A key whose columns are never NULL (see [key](key.md#sverify.key)): `unique(*cols)` and


Usage

``` python
types.Key(cols)
```


`"col" IS NOT NULL` for each column, which it stands for in [requires](ContractedTransform.md#sverify.ContractedTransform.requires) and `ensures`.


## Attributes


`cols: tuple[str, …]`  
The key's column names, in the order given to [key](key.md#sverify.key).


## Attributes

| Name | Description |
|----|----|
| [conditions](#conditions) | The conditions it stands for: the [unique](unique.md#sverify.unique) key, then each |

------------------------------------------------------------------------


#### conditions


The conditions it stands for: the [unique](unique.md#sverify.unique) key, then each


`conditions: list[Condition]`


column's NOT NULL, as SQL.
