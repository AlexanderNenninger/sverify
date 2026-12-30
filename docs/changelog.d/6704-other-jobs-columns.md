### An earlier job goes on after another job stored a changed query

Two jobs share a sink with `arrives_within`, and the newer one stores the node from a changed query before any time
bucket is final. The earlier job's next refresh then stopped with a bare `KeyError` if a column had another name, or an
`ArrowInvalid` if it had another type ([#6704](https://github.com/AlexanderNenninger/sverify/issues/6704)). If the newer
job had added a column, it stayed in the table, with NULL in the rows that the earlier job changed
([#6716](https://github.com/AlexanderNenninger/sverify/issues/6716)). The earlier job now replaces the rows with its own,
as it does once buckets are final. Stop the earlier job when you deploy a changed query, or it takes the sink back.
