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
- A document that names a schema object, or one object's property, twice now
  raises, as does a `required`, `unique` or `primaryKey` that is not `true`
  or `false`. Before, the import paired one object's schema with the other's
  conditions, dropped a property's conditions, or read `"false"` as true
  ([#4354](https://github.com/AlexanderNenninger/sverify/issues/4354)).
- `{object}` and `{property}` inside a quoted value of a SQL rule stay as
  written; only the query's code has its placeholders filled in.
- Reading an ODCS YAML document uses libyaml's parser where PyYAML has it:
  the 68-object AdventureWorks example reads in 26 ms instead of 124 ms.
