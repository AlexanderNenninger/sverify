### A struct column of an `ibis.memtable` runs on Polars

Polars takes the field names of a memtable's struct from the plan ([#7039](https://github.com/AlexanderNenninger/sverify/issues/7039)). In 0.13.3 and before, they came back as `f0` and `f1`; since the fix of [#6896](https://github.com/AlexanderNenninger/sverify/issues/6896) such a query was refused. A memtable with a struct inside a struct that is NULL runs too.
