## types.References


A foreign key: every row whose `cols` are all non-NULL has a row of


Usage

``` python
types.References(
    cols,
    table,
    others,
)
```


[table](Node.table.md#sverify.Node.table) whose `others` equal them, part by part (see [references](references.md#sverify.references)).


## Attributes


`cols: tuple[str, …]`  
The referencing columns, in the table the condition is on.

`table: str`  
The name of the referenced table.

`others: tuple[str, …]`  
The referenced columns of [table](Node.table.md#sverify.Node.table); part i of `cols` refers to part i of `others`.


## Methods

| Name | Description |
|----|----|
| [check_types()](#check_types) | Refuse a pair of columns that do not compare, on which the data |

------------------------------------------------------------------------


#### check_types()


Refuse a pair of columns that do not compare, on which the data


Usage

``` python
check_types(t, schemas)
```


check's join would fail ([ConditionTypeError](errors.ConditionTypeError.md#sverify.errors.ConditionTypeError), a `TypeError`).
