### An export of a query over a struct column can be read back

`Report.from_substrait` took the names of a struct's fields for columns of the table, and refused
the plan that `to_substrait` had written
([#6213](https://github.com/AlexanderNenninger/sverify/issues/6213)).
