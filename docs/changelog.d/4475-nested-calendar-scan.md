### A nested date in a table read in place is checked against the calendar

A table an engine reads where it lies, with dates or timestamps inside a list
or a struct, is refused unless its Parquet statistics show those values lie
within 0001-01-01 to 9999-12-31. No engine checks nested values at its read,
and sverify takes a read value to lie in that range. Before, such a file could
prove a year of at most 9999 and return 10000
([#4475](https://github.com/AlexanderNenninger/sverify/issues/4475)).
