### Two jobs over a sink that can't be read back no longer lose rows of the next node

Two jobs could refresh the same two nodes, where the first node's sink can't be read back
(`sink_from`, or a sink of your own without `source()`). The next node then reads the rows from
its job's memory, whose versions count that job's own writes. Two jobs could give one number to
different rows, and a refresh reported "already committed" over a table that lacked some, for good
and under a proved verdict ([#6086](https://github.com/AlexanderNenninger/sverify/issues/6086)).

The record now names a digest of those rows as well, as it does for a `StaticSource`. Where the
digests differ, the table is replaced. Where they agree, nothing is written, whichever number each
job gave. A table that an earlier release left without rows is right after the first refresh.

The digest also took a NULL list for an empty one, and a NULL struct for one whose fields are all
NULL, and didn't see where a list inside a list ends. This affected a `Source` of your own without
`restore` as well. If only that changed between two runs of a job, the restarted job kept the old
rows. The digest now tells them apart. Tables that read a list, struct or map from such a source
are computed again once after the upgrade.
