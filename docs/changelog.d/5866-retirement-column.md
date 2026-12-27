### Moving `arrives_within` to another column keeps the final buckets

If a node dropped its final buckets by one time column, and its `arrives_within` then moved to
another, the restarted job forgot which buckets were final. A late row could replace a final row
of the sink with what the source still held, for example a count of 2 with 1. The refresh now
raises a `ValueError` and writes nothing if the sink holds final buckets of the earlier column
([#5866](https://github.com/AlexanderNenninger/sverify/issues/5866)). Put the `arrives_within`
back on the earlier column, or write the node to a new sink.
