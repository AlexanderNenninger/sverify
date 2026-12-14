### Iceberg sink finds removed rows with Arrow compute

When `IcebergSink` writes a change as position deletes through Arrow, it now finds the positions of the removed rows with Arrow compute instead of walking each data file row by row in Python. On 1,000 rows removed from a 1,000,000-row table in four files, the search takes 0.1 s instead of 0.42 s. The positions it writes are unchanged ([#4062](https://github.com/AlexanderNenninger/sverify/issues/4062)).
