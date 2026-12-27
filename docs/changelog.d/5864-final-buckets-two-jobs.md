### Two jobs on one sink keep its final time buckets

Two jobs can write the same `DeltaSink`, for example during a rolling deploy. If the node drops final time buckets (`arrives_within`), one job could damage the buckets that the other had made final ([#5864](https://github.com/AlexanderNenninger/sverify/issues/5864)):

- With the same query, the slower job deleted a final bucket whose rows the source had expired since. The sink had the only copy.
- With another query, or other conditions that set rows aside, the job kept the other query's values in the final buckets and recorded them as its own.

A job now starts over from the sink in these cases. With another query it computes every bucket again, or raises `SinkKept` if the source has expired rows of a final bucket.
