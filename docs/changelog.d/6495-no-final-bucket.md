### A restart goes on where a node had no final bucket yet

A node with `arrives_within` whose source table was dropped and created again, or vacuumed
between two refreshes, could stop with `SinkKept` at a later restart, although none of its
time buckets had been final. The job then needed a new sink. It now computes the node
again ([#6495](https://github.com/AlexanderNenninger/sverify/issues/6495)). A sink that an
earlier release wrote in such a case still stops.

The message, and the report of a restart that can't resume, now name the version that the
source table no longer keeps, where they showed the engine's error.
