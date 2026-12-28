### A sink that can't be read back stops fewer jobs

A job that keeps final time buckets (`sv.arrives_within`) in a sink of its own without a `source()` stopped in two cases until it was restarted. It now goes on by itself, as a restarted job does:

- After a fault part-way through a refresh, where the sink's record counts no expired rows of final buckets, the node is computed again from what its sources hold now ([#6318](https://github.com/AlexanderNenninger/sverify/issues/6318)). Rows of final buckets that the sources expired since the sink's last commit are lost from it, and a warning says so. The same was already true at a restart. To avoid it, implement `source()` and set `writes_atomically = True`.
- After a source table was deleted and created again, where no bucket was final yet, the sink's rows are replaced ([#6275](https://github.com/AlexanderNenninger/sverify/issues/6275)). No row is lost here.
