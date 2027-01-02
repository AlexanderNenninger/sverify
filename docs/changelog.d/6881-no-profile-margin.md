### A filter on a double sum is refused on an engine without a profile

A filter on a grouped double `SUM` or `AVG`, such as `HAVING sum(x) > 3.3`, ran on an engine without a profile without the check that DuckDB, Polars and Spark get, so a verified run could keep or drop groups wrongly. Now the plan has no verified route there. It takes an engine from outside sverify whose manifest has no table ([#6881](https://github.com/AlexanderNenninger/sverify/issues/6881)).
