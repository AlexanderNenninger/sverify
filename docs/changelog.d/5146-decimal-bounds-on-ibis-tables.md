### A `Decimal` bound keeps its value where Ibis runs or writes it

Ibis writes a bare `Decimal` at its backend's default type, `DECIMAL(18, 3)` on DuckDB, which
rounds a bound with more than three decimals. Sverify now gives the number a type that holds
it ([#5146](https://github.com/AlexanderNenninger/sverify/issues/5146)):

- A data check on a memtable or a table of your own Ibis backend read
  `_.h >= Decimal("1.1234")` as `h >= 1.123` and accepted 1.1231.
- `sverify.odcs.export` and the OpenLineage facet published the rounded bound.
- With `on_violation="quarantine"`, a row between the two bounds held the node. It is now set
  aside, and the other rows are stored.
- Two conditions on a parameter that differ past the third decimal had one label.

A plan sverify writes and runs was not affected.
