### `IcebergSource` refuses tables of format version 1

A format-v1 Iceberg table has no snapshot sequence numbers, so every
snapshot read as version 0 and a refresh missed the appends after the first.
`IcebergSource` now raises a `ValueError` that says how to upgrade the table
to format version 2
([#4307](https://github.com/AlexanderNenninger/sverify/issues/4307)).
