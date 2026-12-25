### Known issue: `StaticSource.apply` can delete another `float32` row

`StaticSource.apply` rounds a delete to `float32` where the column has that type. A value that `float32`
can't hold can then delete a neighbouring row: a delete of 16777217.0 removes the row 16777216.0
([#5713](https://github.com/AlexanderNenninger/sverify/issues/5713)). It should raise `no such row`.

Leave out such values, or declare the column `float64`. To repair the source, insert the lost row again with
`apply(Changes(inserts=…))`; the node's table then has it too.
