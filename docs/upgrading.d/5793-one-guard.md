A refresh after a restart can raise `SinkKept` where it replaced the sink's rows
before. This concerns a node that reads a source whose old rows can go without sverify
seeing a delete: a `from_query` query with a cursor, `from_files`, or a `Source` of
your own with `restore`. It also concerns a node with an `arrives_within` whose sink
holds final time buckets, over any source. If the node is computed again and a stored
row isn't in the new result, nothing is written.

That now includes a query that you changed, which used to be replaced with a warning.
A changed query usually needs a new sink there, as a changed measure or a new column
changes the stored rows. Write the node to a new sink to compute it from
what is left, and keep the old one as the record. To go on at the same place, move the
old table away and refresh again.

If the message names a condition without a stable text, state the condition as an Ibis
deferred (`_.amount >= 0`) or SQL before the source purges any rows.
