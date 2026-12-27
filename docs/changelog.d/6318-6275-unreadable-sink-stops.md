### A sink that can't be read back stops fewer jobs

A job that keeps final time buckets (`sv.arrives_within`) in a sink of its own without a `source()` went on stopping until it was restarted, in two cases where no row could be lost. It now computes the node again, as a restarted job does:

- after a fault part-way through a refresh, where the sink's record says that no row of a final bucket has expired ([#6318](https://github.com/AlexanderNenninger/sverify/issues/6318));
- after a source table was deleted and created again, where no bucket was final yet ([#6275](https://github.com/AlexanderNenninger/sverify/issues/6275)).
