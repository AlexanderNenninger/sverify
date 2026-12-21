### A SQL postcondition reads its columns in any case

A SQL postcondition that names an output column in another case, such as `A <= 0.1` for the output `a`, now reads that column. The route used to drop the name and skip the column's checks, so it could run a plan whose engine value breaks the proved bound ([#4473](https://github.com/AlexanderNenninger/sverify/issues/4473)). An unresolved name now counts as reading every column.
