### A DECIMAL cast of non-ASCII digits is refused

`CAST('١٢' AS DECIMAL(5,1))` was proved equal to 12, while DuckDB raises on any digits outside ASCII. The SQL lift now refuses such text ([#4599](https://github.com/AlexanderNenninger/sverify/issues/4599)).
