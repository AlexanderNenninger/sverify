## Node.refresh()


Bring this node and every node it reads up to date, and write the


Usage

``` python
Node.refresh(
    *,
    engine=None,
    audit=False,
    route="auto",
    unverified=False,
    reproducible=None,
    lineage=None
)
```


stored ones. [engine](io.Stored.md#sverify.io.Stored.engine) runs the plans: `"duckdb"` (in memory, the default), `"polars"`, `"spark"` or a Spark session. With `audit`, every batch is compared with recomputation before it is applied ([AuditError](errors.AuditError.md#sverify.errors.AuditError)).

A stored node's sink commits each state once, by its epoch, so a rerun must reproduce its rows up to the sink's [reproducible](types.Route.md#sverify.types.Route.reproducible) (by default rows and list elements as multisets, one zero and one NaN, doubles within the plan's bound and other values exact, `sverify.observation.PLAN_BOUND`): a node whose result is not determined up to row order, or whose engine varies between runs more than that, is refused before anything runs. Each node with a contract is refused unless its report is proved, or `unverified=True` ([Report.run](Report.run.md#sverify.Report.run)), or its transform says `on_unproved="warn"`; its proof is taken to [engine](io.Stored.md#sverify.io.Stored.engine) by a route (`sverify.routes.choose`), or the refresh is refused. [StageRefresh.route](types.StageRefresh.md#sverify.types.StageRefresh.route) records it. A node fused into a later stage, one that is not written, is held to the same rule: storing it or not changes no refusal. Where that stage is stored, a rerun must reproduce the fused node's values exactly, as the stage's proof reads them as one fixed table; writing the node to a sink of its own fixes them.

Each node is refreshed once per call, upstream first, against each source's latest version when the call starts, and every stored node is written once. The first refresh computes a node in full, or resumes a stored node from its table; later ones apply the changes to the sources with the delta plans Lean derives, or recompute and diff a node that has none ([status](Node.status.md#sverify.Node.status) says which).

Threads may refresh nodes at the same time. Refreshes that share a node, or a source that keeps its last read ([sverify.io.Source](io.Source.md#sverify.io.Source)), wait for each other. A source's own function may call [refresh()](Node.refresh.md#sverify.Node.refresh) too, but gets a [ConcurrentWriteError](errors.ConcurrentWriteError.md#sverify.errors.ConcurrentWriteError) while another thread refreshes one of the same nodes or sources: refresh the inner node before or after the outer one.


## Parameters


`engine: Any = None`  
What runs the plans: `"duckdb"`, `"polars"`, `"spark"` or a Spark session. It may differ from one refresh to the next. Default None: the engine `SVERIFY_ENGINE` names, or else the only one installed (as [Report.run](Report.run.md#sverify.Report.run)'s None is its connection's).

`audit: bool = ``False`  
Whether to compare every batch with recomputation before applying it. A restarted job's first audited refresh also compares the rows its sink stored, except those in final time buckets, and says so. Default False.

`route: RouteKind | Literal[``"auto"]`` = ``"auto"`  
`"auto"` (the default) chooses a route for each node with a contract; `"native"`, `"translated"` or `"transfer"` takes that one or refuses.

`unverified: bool = ``False`  
Refresh nodes whose contract is not proved anyway; their route is `"unverified"`, with what was not proved, and an [UnverifiedRunWarning](errors.UnverifiedRunWarning.md#sverify.errors.UnverifiedRunWarning) says so. Default False: such a node refuses the refresh, unless its transform says `on_unproved="warn"`.

`reproducible: Lenses | None = None`  
What a rerun must reproduce for every node (`sv.equivalent(...)`), beside each sink's own: a stored node meets both, and the refusal names the one it misses. Default None: a stored node needs its sink's, another node nothing.

`lineage: Any = None`  
Where to send OpenLineage run events, one run per node ([sverify.openlineage.Lineage](openlineage.Lineage.md#sverify.openlineage.Lineage)): a [Lineage](openlineage.Lineage.md#sverify.openlineage.Lineage), or what `Lineage(...)` takes (a file, `"console"`, a URL), or True for the OpenLineage client's own configuration. Default None: no events, and no connection.


## Returns


`Refresh`  
A [Refresh](types.Refresh.md#sverify.types.Refresh): what was done to each node, upstream first.

`print` it for the full report, or log [summary()](cli.summary.md#sverify.cli.summary) for one line

per node.


## Raises


`sverify.errors.PreconditionError`  
A precondition on a source does not hold on its rows (checked in full on the first refresh, then on each batch).

`sverify.errors.SchemaError`  
A source's schema changed in a way the contract, proved against the old schema, cannot follow.

`sverify.errors.AuditError`  
With `audit`, a batch disagrees with recomputation; nothing was applied.

`sverify.errors.UnverifiedRunError`  
A node's contract is not proved (a [VerificationError](errors.VerificationError.md#sverify.errors.VerificationError) and a [RouteError](errors.RouteError.md#sverify.errors.RouteError)); nothing was refreshed.

`sverify.errors.RouteError`  
A stored node's result is not determined up to row order, or no route takes a node's proof to [engine](io.Stored.md#sverify.io.Stored.engine); nothing was refreshed.

`sverify.errors.ConcurrentWriteError`  
Another writer committed to a sink during this refresh, at both of its tries, or another plan's state; the node's state moved on and the sink kept the other writer's rows. The next refresh replaces them with the node's state, or skips if the sink holds it already. Also where another job, at both tries, brought a stored node to other versions of a source than another node here reads: no node that reads it was written.

`sverify.errors.PostconditionError`  
Rows the node would write break a constraint the sink's table promises; nothing was committed.

`ValueError`  
A sink's table is out of step with the node, such as a delete of a row the table does not hold; nothing was committed.


## Examples

With `r` from the [Node](Node.md#sverify.Node) example:

``` python
result = r.refresh(engine="polars")
print(result)  # one entry per node, upstream first
r.to_arrow().to_pylist()  # [{'id': 3, 'doubled': 100}]
```
