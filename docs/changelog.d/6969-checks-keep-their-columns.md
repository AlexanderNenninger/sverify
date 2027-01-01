### A refresh checks an assumption on the values themselves

A node may assume something of a column that its output doesn't use, such as that `x * 10.0` stays
finite. A refresh then checked an empty copy of the column, committed a batch that breaks the
assumption and reported `every input row checked`. It now keeps the column and holds the batch, as
the first build and `report.run` do
([#6969](https://github.com/AlexanderNenninger/sverify/issues/6969)).
