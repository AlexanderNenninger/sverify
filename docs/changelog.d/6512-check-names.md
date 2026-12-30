### A condition can be on a column of any name

A run stopped with `RelationError: Cannot add {'n'} to aggregate` where `sv.unique` was on a column named `n`, or `sv.rows_per` on one named `rows`, also where the data met the condition ([#6512](https://github.com/AlexanderNenninger/sverify/issues/6512)). The count's own column now has a name that no key has.
