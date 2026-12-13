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
