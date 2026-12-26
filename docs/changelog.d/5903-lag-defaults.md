### `lag` and `lead` refuse a default that the column's type changes

In Ibis, `t.i.lag(1, 2.5)` over an integer column gave 2 in a proved plan, where DuckDB gives 3, and
an integer default over a date or timestamp column was read as days or microseconds since 1970. Both
are refused now: write a default of the column's type, or cast the column in an earlier step. A
default without a fraction, such as 2.0, still works.
