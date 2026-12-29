### Tables with a dropped column on Polars

On Polars, a refresh over an Iceberg table could stop after a column was dropped from the table, with
`SchemaError: extra column in file outside of expected schema`
([#6606](https://github.com/AlexanderNenninger/sverify/issues/6606)). Whether it stopped depended on
the order of the table's files, so it went on stopping at each refresh. sverify now reads such files
and leaves the dropped column out. No wrong rows were stored.
