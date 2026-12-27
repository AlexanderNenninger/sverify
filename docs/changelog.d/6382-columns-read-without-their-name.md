### A column list or a `NATURAL JOIN` no longer skips a column

`FROM z r(x, y, w)` and `NATURAL JOIN` read columns that the query never names. Where such a column had a type the plan can't hold, such as `UUID`, `STRUCT` or `INTERVAL`, sverify left it out: the list's later names each read the next column, and the join lost that key. Both were `proved` with wrong rows. sverify keeps the column now. It refuses a query over a type it can't read, such as `UUID`, and names the column ([#6382](https://github.com/AlexanderNenninger/sverify/issues/6382)).
