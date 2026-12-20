### The checker reads keys, column names and nanosecond timestamps as stated

- A key that names a column instead of giving its position is refused. It
  used to drop out, leaving the empty key, which says the table has at most
  one row ([#4475](https://github.com/AlexanderNenninger/sverify/issues/4475)).
- Two plans that read one table under different column names are refused,
  as two that differ in types already were.
- A timestamp column's range follows its precision: a count of nanoseconds
  is bounded by its 64 bits, not by the microseconds' calendar.
