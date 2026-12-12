### A contract's plans agree on each table's column types

The checker refuses a request whose plans read one table with other column
types or nullability, as it refused one with another width
([#3604](https://github.com/AlexanderNenninger/sverify/issues/3604)). Before,
the first plan's schema stood for the table in every analysis. Requests built
by `verify` from one `schemas` dict were never affected; a request imported
with `Report.from_substrait`, or written by another producer, could be.
