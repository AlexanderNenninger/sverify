A refresh after a restart can raise `SinkKept` where it replaced the sink's rows
before: if a source of the node may have purged old rows, a stored row isn't in the new
result, and you haven't changed the node. Nothing is written. Write the node to a new
sink to compute it from what is left, and keep the old one as the record. To go on at
the same place, move the old table away and refresh again. If the message names a
condition without a stable text, state the condition as an Ibis deferred
(`_.amount >= 0`) or SQL. The next refresh takes that as your change and replaces the
rows, so do it before the source purges any.
