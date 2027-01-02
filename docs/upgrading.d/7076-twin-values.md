The first refresh after this upgrade computes some Delta and Iceberg tables again in full, once, and
corrects their column types ([#7076](https://github.com/AlexanderNenninger/sverify/issues/7076)).
The values were right. These steps are affected:

- a step that reads two `ibis.memtable`s, or two `VALUES` lists, with equal rows and different
  column types: one type was stored for both;
- a step that reads a memtable with UTC timestamps: the time zone was lost where the column had no
  `NULL`. The table is computed again also where its type was already right.

In an Iceberg table, a corrected column moves to the end, so check any reader that takes the columns
by position. A column that was stored too wide keeps its wider type, which holds every value: a
`BIGINT` that should be an `INTEGER`, or a `DECIMAL(38, 2)` that should be a `DECIMAL(5, 2)`. To get
the narrower type, write the step to a new sink.
