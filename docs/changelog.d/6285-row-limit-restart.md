### A restart counts the stored rows against a row limit

After a restart, a node could store more rows than an `ensures` such as
`sv.max_rows(3)` allows, if it was proved from a row limit of the source and the
source no longer returned an old row (`from_query` or `from_files`). The node now
counts its stored rows too, at the restart and with each batch, and raises
`PostconditionError` before it writes too many
([#6285](https://github.com/AlexanderNenninger/sverify/issues/6285)).

The same holds for an `ensures` about the whole output that you add to a node
whose sink keeps final time buckets. It was proved from the source alone, though
the sink could already break it, or break it with a later batch
([#4596](https://github.com/AlexanderNenninger/sverify/issues/4596),
[#4516](https://github.com/AlexanderNenninger/sverify/issues/4516)). Over a sink
of your own that can't be read back, nothing can count those buckets, so the
restart raises `SinkKept`.

A release up to 0.13.0 may have stored too many rows. The first restart after the
upgrade then stops: `SELECT count(*)` over the sink's table shows how many it
holds. Raise the limit, or write the node to a new sink.
