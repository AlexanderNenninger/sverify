### ODCS import reads tolerant and filtered rules as what they state

`sverify.odcs` keeps a rule that lets rows fail out of the preconditions
([#4273](https://github.com/AlexanderNenninger/sverify/issues/4273)):

- A percentage threshold under 1 (`unit: percent`, `mustBeLessThan: 1`) reads
  as a `threshold`, proved by no row failing and never assumed of an input.
  Under one row still reads as none.
- A SQL rule reads as `rows_per` only in the exact shape `export` writes. A
  filter, a join, another table or `COUNT(column)` leaves it unread, with the
  reason.
- `export` writes `sv.unique()` of no column, at most one row, as a `rowCount`
  rule of at most 1, which reads back.
- Reading an ODCS YAML document uses libyaml's parser where PyYAML has it:
  the 68-object AdventureWorks example reads in 26 ms instead of 124 ms.
