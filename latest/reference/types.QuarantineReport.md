## types.QuarantineReport


What one refresh did to the rows of one source set aside (#184).


Usage

``` python
types.QuarantineReport(
    source,
    quarantined,
    by_condition,
    released,
    deleted,
    total,
    examples=None,
    table=None,
    retracted=0,
    retracted_final=0,
    released_final=0
)
```


`str()` gives one line.


## Attributes


`source: str`  
The source's name in the node.

`quarantined: int`  
Rows this refresh quarantined: new rows that break a condition, or kept rows a new duplicate key took out.

`by_condition: dict[str, int]`  
Of those, how many break each condition, by its label as [requires](ContractedTransform.md#sverify.ContractedTransform.requires) states it.

`retracted: int`  
Of the rows quarantined, how many the node had published: a new row repeated their key with other values, so the copies left the node (the sink deletes them).

`retracted_final: int`  
Of `retracted`, how many were in a final time bucket ([arrives_within](arrives_within.md#sverify.arrives_within)). The sink keeps that bucket as it was.

`released: int`  
Rows set aside before that went to the node: the key they repeated is now on one row.

`released_final: int`  
Of `released`, how many belong to a final time bucket. The sink keeps that bucket as it was, with or without them.

`deleted: int`  
Rows set aside before that the source deleted.

`total: int`  
Rows quarantined after the refresh, in all.

`examples: pa.Table | None`  
Up to 10 of the rows set aside, with `_conditions`, `_reason` and `_source_version` columns.

`table: str | None`  
Where the rows set aside are stored: the quarantine table's location, or None if only this process holds them ([Node.quarantined](Node.quarantined.md#sverify.Node.quarantined)).


## Methods

| Name | Description |
|----|----|
| [to_dict()](#to_dict) | The report as JSON values, for [Refresh.to_json](types.Refresh.md#sverify.types.Refresh.to_json). |

------------------------------------------------------------------------


#### to_dict()


The report as JSON values, for [Refresh.to_json](types.Refresh.md#sverify.types.Refresh.to_json).


Usage

``` python
to_dict(*, examples=False)
```


##### Parameters


`examples: bool = ``False`  
Whether `examples` carries the rows of `self.examples` (rows of the user's data). Default False: an empty list, so the document can go to CI or an issue (#887).
