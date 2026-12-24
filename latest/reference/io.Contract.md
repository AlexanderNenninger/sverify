## io.Contract


What a sink records with each commit: which plan produced the data,


Usage

``` python
io.Contract(
    *,
    node,
    plan,
    sources,
    epoch,
    not_null,
    checks,
    unique,
    digests=dict(),
    cursors=dict(),
    table_ids=dict(),
    fingerprints=dict(),
    conditions=None,
    engine=None,
    engine_version=None,
    sverify=None,
    semantics=None,
    package=None,
    retention=None,
    writes=None,
    format=CONTRACT_FORMAT
)
```


from which source versions, and what it proved about every row.

[DeltaSource.contract()](io.DeltaSource.md#sverify.io.DeltaSource.contract) and [IcebergSource.contract()](io.IcebergSource.md#sverify.io.IcebergSource.contract) read it back. sverify builds it, and a sink of your own stores [to_json()](Report.to_json.md#sverify.Report.to_json) and reads it back with [from_json](Report.from_json.md#sverify.Report.from_json): user code does not construct one. Its fields are keyword-only.


## Attributes


`node: str`  
The stored node's name.

`sources: dict[str, int]`  
The version of every source table the state was computed from.

`not_null: list[str]`  
Columns the node proves NOT NULL: stated in `ensures` (`_.col.notnull()`), or shown never NULL by its proved report (not nullable in `Report.output`).

`unique: list[list[str]]`  
Column sets the node proves unique.

`cursors: dict[str, Any]`  
The cursor of every source that can restore its table from one ([Source.restore](io.Source.md#sverify.io.Source.restore)), at its version in [sources](io.Stored.md#sverify.io.Stored.sources).

`table_ids: dict[str, str]`  
The id of every source table that has one (a Delta table's `metaData.id`), at its version in [sources](io.Stored.md#sverify.io.Stored.sources).

`fingerprints: dict[str, str]`  
What identifies every source that names its place where it has no table id (a Flight server and table), by name.


## Methods

| Name | Description |
|----|----|
| [from_json()](#from_json) | A contract from what [to_json](Report.to_json.md#sverify.Report.to_json) wrote, by this version of sverify |
| [to_json()](#to_json) | The contract as JSON, as sinks store it. |

------------------------------------------------------------------------


#### from_json()


A contract from what [to_json](Report.to_json.md#sverify.Report.to_json) wrote, by this version of sverify


Usage

``` python
from_json(text)
```


or an earlier one. Keys this version does not know, which a later 1.x version may add, are left out.


##### Parameters


`text: str`  
The JSON [to_json](Report.to_json.md#sverify.Report.to_json) wrote.


##### Returns


`Contract`  
The contract.


##### Raises


`ValueError`  
The record's [format](io.Contract.md#sverify.io.Contract.format) is not a whole number of 1 or more (#4354, T35), or is newer than this version reads. A record of an earlier format reads as this one.


------------------------------------------------------------------------


#### to_json()


The contract as JSON, as sinks store it.


Usage

``` python
to_json()
```


##### Returns


`str`  
A JSON object with the contract's fields, keys sorted, in the

format of `sverify/schemas/sink-contract.schema.json`.
