### Splitting a node no longer drops final time buckets from its 0.11 sink

A node with `arrives_within` that 0.11 stored may hold final time buckets that its
source has deleted. If you split such a node in two and kept its sink for the last
step, the first refresh replaced the sink and lost them. It now raises a `ValueError`
and writes nothing if the sink holds a row that the new result lacks
([#5247](https://github.com/AlexanderNenninger/sverify/issues/5247)). Write the last node
to a new sink, and keep the old one as the record. This applies to a `DeltaSink` or a
sink of your own with `keeps_retired = True`, whose table has a date or time column.
