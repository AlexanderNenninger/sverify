## types.BatchRefresh


What one refresh did to a node's state: what it read from each


Usage

``` python
types.BatchRefresh(
    sources,
    preconditions,
    versions,
    audited=False,
    retention=list(),
    postconditions=list(),
    touched=dict(),
    framed=dict(),
    diffed=dict(),
    assumed=dict(),
    quarantine=list()
)
```


source, how the preconditions on the batch were established, and how each view was brought up to date. `str()` gives one line per fact; [notable](types.Refresh.md#sverify.types.Refresh.notable) lists what a log should show in full.


## Parameter Attributes


`sources: list[SourceRefresh]`  
What the refresh read from each source.

`preconditions: list[Discharged]`  
How each precondition on the batch was established.

`versions: dict[str, dict[str, int]]`  
For each view, the version of every source it reads.

`audited: bool = ``False`  
The batch was compared with the new snapshot, and each view with its recomputation, and they agreed.

`retention: list[RetentionReport] = list()`  
For each view over a source with [arrives_within](arrives_within.md#sverify.arrives_within): its open buckets, those retired in this refresh, and the bound (`sverify._retention`).

`postconditions: list[Discharged] = list()`  
The unproved postconditions (`on_unproved="check"`) checked on the rows the batch inserts into each view, by view.

`touched: dict[str, int] = dict()`  
For each view maintained by touched groups (`sverify._touched`): how many groups the batch touched, which were recomputed.

`framed: dict[str, int] = dict()`  
For each window view maintained by touched frames (`sverify._touched`): how many output rows near the change were recomputed (`TouchedFrames.framed_batch`).

`diffed: dict[str, str] = dict()`  
The views the batch recomputed in full and diffed, each with why.

`assumed: dict[str, str] = dict()`  
The views whose assumed preconditions the batch checked on every row of their inputs (`IncrementalView.assumed`): by view, what they assume, as text in the report's words (ruling 489 B7; not `Report.assumed`'s issues).

`quarantine: list[QuarantineReport] = list()`  
For each source with rows set aside (`on_violation="quarantine"`, \#184): what the batch set aside, released and deleted, and how many rows are held.


## Attributes

| Name | Description |
|----|----|
| [notable](#notable) | What a log should show in full: sources whose change could not be |
| [recomputed](#recomputed) | The sources whose change could not be applied incrementally. |

------------------------------------------------------------------------


#### notable


What a log should show in full: sources whose change could not be


`notable: list[str]`


applied incrementally, and schema changes.


------------------------------------------------------------------------


#### recomputed


The sources whose change could not be applied incrementally.


`recomputed: list[str]`
