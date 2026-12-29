### NULL structs with a NOT NULL field

If a Delta or Iceberg table had a struct column with a NOT NULL field and one of the structs was NULL as a whole, a
refresh could stop with `ArrowInvalid: field … has nulls`
([#6614](https://github.com/AlexanderNenninger/sverify/issues/6614)). It did so after a delete, or over a source with
a `where`, whether or not the query used the column. sverify now reads such a table, also with the struct in a list,
a map or another struct. A NULL in the NOT NULL field of a struct that is there still stops the refresh. No release
stored wrong rows here.
