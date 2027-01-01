### DuckDB SQL: `first(x)` and `last(x)` keep the sign of a zero and of a NaN

`first(x)` and `last(x)` over a `DOUBLE` return the value DuckDB itself returns. They returned `0.0` for `-0.0`, and a NaN without its sign, so `signbit(first(x))` gave a wrong result although sverify had proved the query ([#7007](https://github.com/AlexanderNenninger/sverify/issues/7007)).
