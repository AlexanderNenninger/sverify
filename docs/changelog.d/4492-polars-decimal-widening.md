### Polars reads a narrower decimal column

Polars reads a decimal column of a smaller precision than the plan declares, at the same scale, also inside a list. It refused such a column, which the input check accepts. ([#4492](https://github.com/AlexanderNenninger/sverify/issues/4492))
