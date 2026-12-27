### `LAG`, `LEAD`, `MIN` and `MAX` give a column of their argument's type

The checker treated the column of `LAG`, `LEAD`, `FIRST_VALUE`, `LAST_VALUE`, `NTH_VALUE`, `MIN`,
`MAX`, `FIRST`, `LAST`, `MODE` and `QUANTILE_DISC` as one of any type. It now has the type of the
values the function reads. A plan that uses such a column at another type is refused, as it is
for the argument itself
([#6148](https://github.com/AlexanderNenninger/sverify/issues/6148)).
