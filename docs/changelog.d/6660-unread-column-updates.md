### `arrives_within` ignores an update of a column that nothing reads

The meaning of `arrives_within` changes ([#6660](https://github.com/AlexanderNenninger/sverify/issues/6660)). An
update that changes only columns which no view and no condition of the job reads no longer counts as a late row, however
old the row is. Before, such an update of a row before the watermark stopped the job for good: each refresh raised
`PreconditionError`, or held the node. Filling a new column for old rows was enough. No time bucket changes with such an
update. An update that also changes a column the job reads is late as before. If a source sets rows aside and the update moves
a row into or out of the quarantine, a [final bucket stays as it is](how-to-quarantine.md#final-time-buckets), and the
report counts the move.
