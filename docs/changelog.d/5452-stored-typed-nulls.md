### A stored column of typed NULLs has its type

If a node joins two tables that each have a column of typed `NULL`s, such as `ibis.null("date")`, its sink got those columns without a type on DuckDB, and as integers on Polars. The values were right. The table now has the types that the node's query states, and they stay at each later refresh. A table that an earlier release stored gets them with its next write ([#5452](https://github.com/AlexanderNenninger/sverify/issues/5452)).
