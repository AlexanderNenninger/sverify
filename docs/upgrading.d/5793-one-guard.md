A refresh after a restart can raise `SinkKept` where it replaced the sink's rows
before. This concerns a node that reads a source whose old rows can go without sverify
seeing a delete: a `from_query` query with a cursor, `from_files`, or a `Source` of
your own with `restore`. If the node is computed again and a stored row isn't in the
new result, nothing is written.

That now includes a query that you changed, which used to be replaced with a warning.
A changed query over such a source usually needs a new sink, as a changed measure or a
new column changes the stored rows. Write the node to a new sink to compute it from
what is left, and keep the old one as the record. To go on at the same place, move the
old table away and refresh again.

A job that went on until now can stop, and then stops at every refresh: one whose node
reads both such a source and a Delta or Iceberg table, if rows of the table were updated
and a vacuum then removed the files of the version that the job had read. sverify can't
tell an updated row from one that the source no longer returns. Write the node to a new
sink, and keep the old table until you have compared the two. To avoid the stop, keep the
table's old files (Delta's retention, an Iceberg table's snapshots) for longer than the
job ever goes without a refresh.

If the message names a condition without a stable text, state the condition as an Ibis
deferred (`_.amount >= 0`) or SQL before the source purges any rows.
