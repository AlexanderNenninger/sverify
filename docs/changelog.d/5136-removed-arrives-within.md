### Upgrading keeps final time buckets after `arrives_within` was removed

A node that once dropped its final time buckets into its sink and no longer has
the `arrives_within` looked like any other to the upgrade, which replaced the sink
with what the source still had. On a sink that sverify 0.11 or earlier wrote, a node
grouped by a time bucket is now compared first: if the sink holds a row the result
lacks, the refresh raises a `ValueError` and writes nothing
([#5136](https://github.com/AlexanderNenninger/sverify/issues/5136)).
