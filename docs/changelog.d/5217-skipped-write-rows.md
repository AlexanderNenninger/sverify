### Two jobs that refresh one node no longer leave rows in its sink twice

A job that finds its epoch already stored by another job skips its write. It then
took the stored rows for its own. Where the two had computed a double `SUM` that
differs in its last digits, which a sink allows by default, the job's next refresh
left both rows in the table, or failed with a `DeltaError` until the job was
restarted. The job now goes on from the rows the sink holds
([#5217](https://github.com/AlexanderNenninger/sverify/issues/5217)).

A sink of your own that can't be read back (no `source()`, or not
`writes_atomically`) is replaced once after each restart that finds its epoch stored,
where it got a change. One with `keeps_retired = True` still gets changes only.
