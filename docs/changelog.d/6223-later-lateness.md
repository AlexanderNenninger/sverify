### A node that gets an `arrives_within` later can change its query

A node on a `DeltaSink`, or on a sink of your own with `keeps_retired = True`, that was stored
without an `arrives_within` never dropped a time bucket. If you added one and then changed the
query, the refresh stopped with `SinkKept` for no reason. Now sverify computes the node again. It
still stops where 0.11 or earlier wrote the sink, whose record doesn't say whether buckets were
dropped ([#6223](https://github.com/AlexanderNenninger/sverify/issues/6223)).
