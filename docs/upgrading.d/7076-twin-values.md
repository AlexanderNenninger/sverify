Two kinds of step can have stored a Delta or Iceberg table with a wrong column type
([#7076](https://github.com/AlexanderNenninger/sverify/issues/7076)):

- a step that reads two `ibis.memtable`s, or two `VALUES` lists, with equal rows and different
  column types, where one type was stored for both;
- a step that reads a memtable with UTC timestamps, whose time zone was lost where the column had no
  `NULL`.

The values are right. The first refresh after this upgrade computes such a table again in full,
once, and corrects the types. A column that was stored too wide keeps its wider type, which holds
every value: a `BIGINT` that should be an `INTEGER`, or a `DECIMAL(38, 2)` that should be a
`DECIMAL(5, 2)`. To get the narrower type, write the step to a new sink. In an Iceberg table, a
corrected column moves to the end.
