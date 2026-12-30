### An error that says why a job can't go on from another job's columns

If two jobs share a sink that keeps final time buckets, and the newer one stores the node with a renamed column, each
refresh of the earlier job stopped with a bare `KeyError`. It now raises `SinkKept`, which names the sink, the column and
what to do ([#6704](https://github.com/AlexanderNenninger/sverify/issues/6704)). No rows were wrong.
