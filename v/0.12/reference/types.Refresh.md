## types.Refresh


What a refresh did, node by node, upstream first: returned by


Usage

``` python
types.Refresh(nodes)
```


[Node.refresh](Node.refresh.md#sverify.Node.refresh) and [Group.refresh](types.Group.md#sverify.types.Group.refresh). `str()` shows each node's entry; [summary()](cli.summary.md#sverify.cli.summary) one line per node, for a job that refreshes often; `refresh["paid"]` is the entry of the node named "paid".


## Attributes


`nodes: list[StageRefresh]`  
One [StageRefresh](types.StageRefresh.md#sverify.types.StageRefresh) per node refreshed: the nodes asked for and the stored nodes they read, each once, upstream first.


## Attributes

| Name | Description |
|----|----|
| [notable](#notable) | Whether any node's entry has something [StageRefresh.notable](types.StageRefresh.md#sverify.types.StageRefresh.notable). |
| [outcome](#outcome) | How the refresh ended, for a job's exit code: "held" if a node |
| [writes](#writes) | What each stored node's sink wrote ([sverify.io.SinkWrite](io.SinkWrite.md#sverify.io.SinkWrite)), |

------------------------------------------------------------------------


#### notable


Whether any node's entry has something [StageRefresh.notable](types.StageRefresh.md#sverify.types.StageRefresh.notable).


`notable: bool`


------------------------------------------------------------------------


#### outcome


How the refresh ended, for a job's exit code: "held" if a node


`outcome: str`


did not take its batch (`on_violation="hold"`), "quarantined" if rows of some node's sources are set aside (`on_violation="quarantine"`), else "ok". A refresh that fails raises instead.


------------------------------------------------------------------------


#### writes


What each stored node's sink wrote ([sverify.io.SinkWrite](io.SinkWrite.md#sverify.io.SinkWrite)),


`writes: list[SinkWrite]`


upstream first.


## Methods

| Name | Description |
|----|----|
| [alert()](#alert) | A short Markdown text for whoever is on call, when the outcome is |
| [summary()](#summary) | One line per node ([StageRefresh.summary](types.StageRefresh.md#sverify.types.StageRefresh.summary)), upstream first, in one |
| [to_dict()](#to_dict) | The refresh as JSON values: its format, [outcome](types.Refresh.md#sverify.types.Refresh.outcome) and one entry |
| [to_json()](#to_json) | [to_dict](types.Refresh.md#sverify.types.Refresh.to_dict) as JSON, for a CLI or a scheduled job. |

------------------------------------------------------------------------


#### alert()


A short Markdown text for whoever is on call, when the outcome is


Usage

``` python
alert(*, rows=False)
```


not "ok": per node, what broke, how many rows, where the rows are, and what to do. None when there is nothing to say.

A scheduled job posts it, for example as a GitHub issue.


##### Parameters


`rows: bool = ``False`  
Whether the text shows a few of the rows that broke a condition (rows of the user's data) as Markdown tables. Default False: counts, labels and where the rows are, so the text can go where more people read it than read the data. The rows stay on `PreconditionError.rows` and `QuarantineReport.examples`.


------------------------------------------------------------------------


#### summary()


One line per node ([StageRefresh.summary](types.StageRefresh.md#sverify.types.StageRefresh.summary)), upstream first, in one


Usage

``` python
summary()
```


format whatever the refresh did; what is notable (its first refresh, a recompute, a schema change, an overwrite) leads the node's line. `str()` gives each node's full entry.


##### Returns


`str`  
The summary, such as "paid: changes from orders v3→v4 (change

feed), requires checked on 2 row(s), merge v5: +2 −0".


------------------------------------------------------------------------


#### to_dict()


The refresh as JSON values: its format, [outcome](types.Refresh.md#sverify.types.Refresh.outcome) and one entry


Usage

``` python
to_dict(*, examples=False)
```


per node ([StageRefresh.to_dict](types.StageRefresh.md#sverify.types.StageRefresh.to_dict)).


##### Parameters


`examples: bool = ``False`  
Whether each quarantine entry's `examples` carries up to ten of the rows it set aside (rows of the user's data). Default False: `examples` is an empty list, so the document can go to a CI artifact or an issue.


------------------------------------------------------------------------


#### to_json()


[to_dict](types.Refresh.md#sverify.types.Refresh.to_dict) as JSON, for a CLI or a scheduled job.


Usage

``` python
to_json(*, examples=False)
```
