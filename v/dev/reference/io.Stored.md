## io.Stored


A node's state as a sink stored it, which a restarted job's first


Usage

``` python
io.Stored(
    location,
    location_key,
    plan,
    sources,
    digests,
    table,
    table_ids=None,
    engine=None,
    engine_version=None,
    sverify=None,
    semantics=None,
    package=None,
    conditions=None,
    contract=None,
    keeps_retired=False,
    _commit_id=None,
    _fields=dict()
)
```


refresh resumes from ([DeltaSource.stored](io.DeltaSource.md#sverify.io.DeltaSource.stored), [IcebergSource.stored](io.IcebergSource.md#sverify.io.IcebergSource.stored)). Trusted: the sink's table holds exactly the node's rows at [sources](io.Stored.md#sverify.io.Stored.sources); it does while the sink is the only writer, and the sources check that the last commit is the sink's.


## Parameter Attributes


`location: str`  
E.g. "data/big@v7".

`location_key: str`  
The table the sink writes (its uri or identifier).

`plan: str`  
`plan_digest` of the view's plan.

`sources: dict[str, int]`  
The version of each source the state is at.

`digests: dict[str, str]`  
`table_digest` of each static table the view read.

`table: pa.Table`  
The state's rows.

`table_ids: dict[str, str] | None = None`  
The source tables' ids the record names ([Contract.table_ids](io.Contract.md#sverify.io.Contract.table_ids)), or None if the sink did not say: then they are read from its contract.

`engine: str | None = None`  
The engine that computed the state ([Contract.engine](io.Contract.md#sverify.io.Contract.engine)), or None where the record does not say; likewise the four below.

`engine_version: str | None = None`  
The version of the engine's library ([Contract.engine_version](io.Contract.md#sverify.io.Contract.engine_version)).

`sverify: str | None = None`  
The version of sverify that wrote the record ([Contract.sverify](io.Contract.md#sverify.io.Contract.sverify)).

`semantics: str | None = None`  
The semantics the plan was verified under ([Contract.semantics](io.Contract.md#sverify.io.Contract.semantics)).

`package: str | None = None`  
The engine's package as `name==version`, for an engine from another package than sverify ([Contract.package](io.Contract.md#sverify.io.Contract.package)).

`conditions: dict[str, dict[str, str]] | None = None`  
The conditions that set rows aside, by source table ([Contract.conditions](io.Contract.md#sverify.io.Contract.conditions)), or None where the record does not say.

`contract: Contract | None = None`  
The record itself: what it promises of every row (`not_null`, [checks](io.Contract.md#sverify.io.Contract.checks), [unique](unique.md#sverify.unique)), which a resume checks a new guarantee against.

`keeps_retired: bool = ``False`  
Whether the sink keeps the final buckets a view drops ([Sink.keeps_retired](io.Sink.md#sverify.io.Sink.keeps_retired)), so that it may hold the only copy.

`_commit_id: str | None = None`  
The id of the commit that wrote the rows (`Sink._drawn`), or None where it has none.

`_fields: dict[str, dict[str, list[int]]] = dict()`  
By source, the field ids its column names stood for, where the table may forget them (`_TableSink._beside`).


## Attributes

| Name | Description |
|----|----|
| [retention](#retention) | The bucket column and the last final bucket ([Contract.retention](io.Contract.md#sverify.io.Contract.retention)), |

------------------------------------------------------------------------


#### retention


The bucket column and the last final bucket ([Contract.retention](io.Contract.md#sverify.io.Contract.retention)),


`retention: dict[str, Any] | None`


or None where the record does not say.


## Methods

| Name | Description |
|----|----|
| [of()](#of) | The state [contract](io.Sink.md#sverify.io.Sink.contract) records, with its rows [table](Node.table.md#sverify.Node.table). |

------------------------------------------------------------------------


#### of()


The state [contract](io.Sink.md#sverify.io.Sink.contract) records, with its rows [table](Node.table.md#sverify.Node.table).


Usage

``` python
of(location, location_key, contract, table)
```
