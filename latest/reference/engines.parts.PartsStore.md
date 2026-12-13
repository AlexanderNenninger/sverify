## engines.parts.PartsStore


A view's state as parts of Parquet files that the engine writes


Usage

``` python
engines.parts.PartsStore()
```


([PartsState](engines.parts.PartsState.md#sverify.engines.parts.PartsState)). A weighted table that is an Arrow table (a change, the state per group) is handled in memory. An engine's store names its [Backend](engines.parts.Backend.md#sverify.engines.parts.Backend) in [default_backend](engines.parts.PartsStore.md#sverify.engines.parts.PartsStore.default_backend).


## Methods

| Name | Description |
|----|----|
| [default_backend()](#default_backend) | The engine's own backend, for a table that holds none. |
| [expanded()](#expanded) | Each row as many times as its weight, as parts of its own (without |
| [kept()](#kept) | [table](Node.table.md#sverify.Node.table) as one part, taken as added up already; a table that may |

------------------------------------------------------------------------


#### default_backend()


The engine's own backend, for a table that holds none.


Usage

``` python
default_backend()
```


------------------------------------------------------------------------


#### expanded()


Each row as many times as its weight, as parts of its own (without


Usage

``` python
expanded(z)
```


[WEIGHT](profiles.WEIGHT.md#sverify.profiles.WEIGHT)). Where every weight is positive the parts alone give the copies; otherwise the parts are added up first, and a negative weight left is an error.


------------------------------------------------------------------------


#### kept()


[table](Node.table.md#sverify.Node.table) as one part, taken as added up already; a table that may


Usage

``` python
kept(table)
```


repeat a row goes through a merge instead.
