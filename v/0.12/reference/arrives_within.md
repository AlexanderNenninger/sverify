## arrives_within()


A bound on lateness: every row a batch inserts has `col` at most this


Usage

``` python
arrives_within(
    col,
    within,
)
```


far behind the largest `col` seen before the batch.

Only for [requires](ContractedTransform.md#sverify.ContractedTransform.requires) on a source. The first refresh checks that `col` has no NULLs, and every later batch is checked against the watermark, the largest `col` seen minus the lateness. An inserted row before it, or a NULL, breaks the precondition and the batch is rejected ([PreconditionError](errors.PreconditionError.md#sverify.errors.PreconditionError)), so nothing is applied. A deleted row before it is an expiry, the source's own retention, where it lies in a final bucket of every view that drops buckets of `col`; one in a bucket still open rejects the batch. An incremental node that aggregates by a time bucket of `col` (`ts.truncate("h")`, `ts.bucket(...)`) then drops the buckets that end at or before the watermark from its state, since no admissible batch changes them (`Retention.final_unchanged` in `analysis/Sverify/Analysis/Retention.lean`), and keeps at most `⌈lateness / width⌉ + 1` buckets (`Retention.open_buckets_le`).


## Parameters


`col: str`  
The time column of the input, a timestamp.

`within: Duration`  
The lateness, a `timedelta` or an ISO 8601 duration: `arrives_within("ts", "PT15M")`.


## Returns


`ArrivesWithin`  
An [ArrivesWithin](types.ArrivesWithin.md#sverify.types.ArrivesWithin) condition, for [requires](ContractedTransform.md#sverify.ContractedTransform.requires).


## Raises


`ValueError`  
The lateness is negative.
