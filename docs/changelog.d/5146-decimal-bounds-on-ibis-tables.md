### A `Decimal` bound keeps its value on Ibis tables and in exported contracts

Ibis writes a bare `Decimal` at its backend's default type, `DECIMAL(18, 3)` on DuckDB. A
data check on a memtable or a table of your own Ibis backend then read
`_.h >= Decimal("1.1234")` as `h >= 1.123` and accepted 1.1231, and `sverify.odcs.export` and
the OpenLineage facet published the rounded bound. Sverify now gives the number a type that
holds it. Tables of `sv.connect()`, sources and nodes were not affected
([#5146](https://github.com/AlexanderNenninger/sverify/issues/5146)).
