## types.Group


Nodes refreshed together; see [group](group.md#sverify.group).


Usage

``` python
types.Group(nodes)
```


## Attributes


`nodes`  
The nodes, in the order given.


## Methods

| Name | Description |
|----|----|
| [refresh()](#refresh) | Refresh every node against the same source versions (each |
| [status()](#status) | Where each node stands ([Node.status](Node.status.md#sverify.Node.status)). |

------------------------------------------------------------------------


#### refresh()


Refresh every node against the same source versions (each


Usage

``` python
refresh(
    *,
    engine=None,
    audit=False,
    route="auto",
    unverified=False,
    reproducible=None,
    lineage=None
)
```


source's latest when the refresh starts), sharing the stored nodes they read: each is refreshed and written once. See [Node.refresh](Node.refresh.md#sverify.Node.refresh).


##### Parameters


`engine: Any = None`  
What runs the plans: `"duckdb"`, `"polars"`, `"spark"` or a Spark session. Default None: the engine `SVERIFY_ENGINE` names, or else the only one installed.

`audit: bool = ``False`  
Whether to compare every batch with recomputation before applying it. Default False.

`route: RouteKind | Literal[``"auto"]`` = ``"auto"`  
How each node's proof reaches [engine](io.Stored.md#sverify.io.Stored.engine); see [Node.refresh](Node.refresh.md#sverify.Node.refresh).

`unverified: bool = ``False`  
Refresh nodes whose contract is not proved anyway; see [Node.refresh](Node.refresh.md#sverify.Node.refresh).

`reproducible: Lenses | None = None`  
What a rerun must reproduce; see [Node.refresh](Node.refresh.md#sverify.Node.refresh).

`lineage: Any = None`  
Where to send OpenLineage run events; see [Node.refresh](Node.refresh.md#sverify.Node.refresh).


##### Returns


`Refresh`  
A [Refresh](types.Refresh.md#sverify.types.Refresh) with an entry for every node refreshed: the nodes and

the stored nodes they read, each once, upstream first.


##### Raises


`sverify.errors.PreconditionError`  
A precondition on a source does not hold on its rows.

`sverify.errors.SchemaError`  
A source's schema changed in a way a contract cannot follow.

`sverify.errors.AuditError`  
With `audit`, a batch disagrees with recomputation; nothing was applied.

`sverify.errors.UnverifiedRunError`  
A node's contract is not proved; nothing was refreshed.

`sverify.errors.RouteError`  
A stored node is not determined up to row order, or no route takes a node's proof to [engine](io.Stored.md#sverify.io.Stored.engine); nothing was refreshed.

`sverify.errors.ConcurrentWriteError`  
Another writer committed to a sink during this refresh, at both of its tries, or another plan's state; the node's state moved on and the sink kept the other writer's rows. The next refresh replaces them with the node's state, or skips if the sink holds it already. Also where another job, at both tries, brought a stored node to other versions of a source than another node here reads: no node that reads it was written.

`sverify.errors.PostconditionError`  
Rows the node would write break a constraint the sink's table promises; nothing was committed.

`ValueError`  
A sink's table is out of step with the node, such as a delete of a row the table does not hold; nothing was committed.


------------------------------------------------------------------------


#### status()


Where each node stands ([Node.status](Node.status.md#sverify.Node.status)).


Usage

``` python
status()
```


##### Returns


`Status`  
A [Status](types.Status.md#sverify.types.Status) with one [NodeStatus](types.NodeStatus.md#sverify.types.NodeStatus) per node of the group (not the

stored nodes they read, unless they are in the group).
