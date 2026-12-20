### An UNNEST element read inside an expression has its list's type

`unnest([a, 0::DOUBLE]) = 9007199254740992` compared `a` as an integer, where DuckDB first casts every element to the list's type, DOUBLE. The SQL lift now reads such an element at the list's type ([#4598](https://github.com/AlexanderNenninger/sverify/issues/4598)).
