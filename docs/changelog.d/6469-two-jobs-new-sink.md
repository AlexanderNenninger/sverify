### Two jobs that refresh a node at once no longer ask for a new sink

If two jobs refreshed a node with final time buckets (`sv.arrives_within`) at the same moment, and the second had to compute the node, it could stop with a `SinkKept` that blamed another writer and advised a new sink. No stored table was wrong. Now that job reads the sink again and goes on from the other job's commit. If you got this error in 0.13.0 and only sverify's jobs write the table, refresh again: you don't need a new sink ([#6469](https://github.com/AlexanderNenninger/sverify/issues/6469)).
