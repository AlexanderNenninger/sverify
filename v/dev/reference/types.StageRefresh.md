## types.StageRefresh


What one refresh did to one node: how its state started (on the first


Usage

``` python
types.StageRefresh(
    node,
    report,
    started=None,
    record_changes=dict(),
    write=None,
    preconditions=list(),
    retention=list(),
    postconditions=list(),
    route=None,
    status=None,
    transform=None,
    quarantine=list(),
    quarantined=0,
    quarantine_table=None,
    held=None,
    held_error=None,
    credentials=list()
)
```


refresh), what the batch was, and what its sink wrote. `str()` shows them in that order; [summary()](cli.summary.md#sverify.cli.summary) gives one line, unless the refresh did something [notable](types.Refresh.md#sverify.types.Refresh.notable).


## Parameter Attributes


`node: str`  
The node's name.

`report: BatchRefresh | None`  
The batch: the source versions it went from and to, the changes, how they were applied and the preconditions checked on them. None on a first refresh that computed or resumed the state at the latest versions.

`started: str | None = None`  
"computed", or "resumed from

<span class="citation" data-cites="v<n">@v\<n</span>\>", on the first refresh.

`record_changes: dict[str, list[str | None]] = dict()`  
On a first refresh that resumed: what the record names differently from this run, by field ([engine](io.Stored.md#sverify.io.Stored.engine), [engine_version](io.Stored.md#sverify.io.Stored.engine_version), [sverify](io.Stored.md#sverify.io.Stored.sverify), [package](io.Stored.md#sverify.io.Stored.package)), as `[recorded, now]`. A changed engine or engine version is also in [started](types.StageRefresh.md#sverify.types.StageRefresh.started).

`write: SinkWrite | None = None`  
What the node's sink committed in this refresh, or None without a sink.

`preconditions: list[Discharged] = list()`  
On the first refresh: how each precondition on the sources was established on the full tables (later batches: `report.preconditions`).

`retention: list[RetentionReport] = list()`  
For a node over a source with [arrives_within](arrives_within.md#sverify.arrives_within): its open time buckets, those dropped from its state after the write, and the bound.

`postconditions: list[Discharged] = list()`  
On the first refresh: the postconditions the node's transform did not prove and checks on its output (`on_unproved="check"`), checked on the full result (later batches: `report.postconditions`).

`route: Route | None = None`  
With `refresh(route=...)`: how the node's proof reached the engine, with its class; None without a route or a contract. Where nodes are fused into the node's plan, the class is the worst over their proofs, each step against the values it reads: no bound on the result against the portable value of the whole pipeline.

`status: ProofStatus | None = None`  
What stands behind the node's rows: `"proved"`, the contracts of its stage; `"checked"`, what isn't proved is checked on the data (`on_unproved="check"`); or `"unverified"`, the refresh ran anyway (`on_unproved="warn"` or `refresh(unverified=True)`). None for a node that waits for another. Where the node's state stands is [Node.status()](Node.status.md#sverify.Node.status).

`transform: str | None = None`  
For a stored node, the transform that made it, where its name differs from the node's (the sink's): the entry is headed `daily_revenue → daily:`.

`quarantine: list[QuarantineReport] = list()`  
For each source with rows set aside (`on_violation="quarantine"`): what this refresh set aside, released and deleted.

`quarantined: int = ``0`  
The rows of the node's sources quarantined after the refresh, in all.

`quarantine_table: str | None = None`  
Where they are stored, if the node writes them to a table.

`held: str | None = None`  
Why the node did not take the batch (`on_violation="hold"`, or a condition no row rule covers), or "waiting for " when a stored node it reads has no state yet; None if it took it.

`held_error: Exception | None = None`  
The [PreconditionError](errors.PreconditionError.md#sverify.errors.PreconditionError) that held it, with `.rows`; or, for a run-time check that fired, the engine's error.

`credentials: list[CredentialUse] = list()`  
The credentials the node's stage used, by name, for reading its sources and writing its sink; never a value.


## Methods

| Name | Description |
|----|----|
| [summary()](#summary) | One line, for the log of a job that refreshes often, in one format |
| [to_dict()](#to_dict) | The entry as JSON values ([Refresh.to_json](types.Refresh.md#sverify.types.Refresh.to_json)). |

------------------------------------------------------------------------


#### summary()


One line, for the log of a job that refreshes often, in one format


Usage

``` python
summary()
```


for every refresh (#1997): "paid: changes from orders v3→v4 (change feed), requires checked on 2 row(s), merge v5: +2 −0", and for a first refresh "paid: computed, requires checked on data, created v1: +2 −0". What is [notable](types.Refresh.md#sverify.types.Refresh.notable) comes first, in short; `str()` is the full entry.


------------------------------------------------------------------------


#### to_dict()


The entry as JSON values ([Refresh.to_json](types.Refresh.md#sverify.types.Refresh.to_json)).


Usage

``` python
to_dict(*, examples=False)
```
