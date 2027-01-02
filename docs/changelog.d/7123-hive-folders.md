### DuckDB reads a Delta table below a folder such as `region=eu/` with its own values

If a Delta table lay below a folder `name=value`, such as `lake/region=eu/orders`, and had a column `name`, DuckDB gave
that folder's value in every row of the column. A node stored those rows, and the report said `proved`. A `DeltaSink`
below such a folder could delete the wrong stored row and overwrite the column in the others, or stop with a
`ConversionException`. sverify now reads each file's own values ([#7123](https://github.com/AlexanderNenninger/sverify/issues/7123)).
Tables that an earlier release stored can hold wrong rows ([Upgrading](upgrading.md)).
