## openlineage.Events


OpenLineage events, as [read](odcs.read.md#sverify.odcs.read) gives them.


Usage

``` python
openlineage.Events(events)
```


## Attributes


`events`  
The run events, in the order read.


## Methods

| Name | Description |
|----|----|
| [dataset()](#dataset) | What the events say of a dataset: the last COMPLETE run that |
| [queries()](#queries) | The SQL queries jobs ran that read a dataset: each [sql](types.Needed.md#sverify.types.Needed.sql) facet |

------------------------------------------------------------------------


#### dataset()


What the events say of a dataset: the last COMPLETE run that


Usage

``` python
dataset(dataset, name=None)
```


wrote it, and every check any run made of it.


##### Parameters


`dataset: Any`  
A source or sink ([DeltaSource](io.DeltaSource.md#sverify.io.DeltaSource), [IcebergSink](io.IcebergSink.md#sverify.io.IcebergSink), …), named as [refresh](Node.refresh.md#sverify.Node.refresh) names it, or a namespace with [name](io.Secret.md#sverify.io.Secret.name).

`name: str | None = None`  
The dataset's name, with a namespace for [dataset](openlineage.Events.md#sverify.openlineage.Events.dataset).


##### Returns


`Upstream`  
An [Upstream](openlineage.Upstream.md#sverify.openlineage.Upstream); empty where no event names the dataset.


------------------------------------------------------------------------


#### queries()


The SQL queries jobs ran that read a dataset: each [sql](types.Needed.md#sverify.types.Needed.sql) facet


Usage

``` python
queries()
```


whose statement holds a select over one of its job's input datasets. dbt-ol puts the facet on child jobs of the model's job and the datasets on the model's, so a facet takes the datasets of its own run or of its parent's run. Only the latest COMPLETE run of a job counts: the statements of an older run, and of a newer run that only started or failed, are left out, as are statements that hold no query (`BEGIN`, `COPY`, `alter view`) and queries that read none of the inputs (a catalog lookup).


##### Returns


`list[Query]`  
The [Query](openlineage.Query.md#sverify.openlineage.Query)s, in the order read, each once.
