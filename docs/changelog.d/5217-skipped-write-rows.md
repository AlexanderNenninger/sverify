### Two jobs that refresh one node no longer leave rows in its sink twice

A job that finds its epoch already stored by another job skips its write. It then
took the stored rows for its own. Where the two had computed a double `SUM` that
differs in its last digits, which a sink allows by default, the job's next refresh
left both rows in the table, or failed with a `DeltaError` until the job was
restarted. The job now compares the stored rows with its own, and replaces the
table at its next write if they differ
([#5217](https://github.com/AlexanderNenninger/sverify/issues/5217)).
