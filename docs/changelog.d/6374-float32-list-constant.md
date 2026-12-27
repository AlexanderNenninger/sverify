### A list of a float32 column and a constant like 0.1 is refused

`ibis.array([t.f, 0.1])` of a `float32` column `f` held 0.1, where Ibis on DuckDB gives
0.10000000149011612: DuckDB rounds the constant to a `FLOAT` first. Such a list is refused now.
Cast the column with `.cast("float64")`. Constants that a `float32` holds exactly, like 0 and 0.5,
still work ([#6374](https://github.com/AlexanderNenninger/sverify/issues/6374)).
