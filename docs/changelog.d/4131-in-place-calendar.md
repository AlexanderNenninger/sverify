### A view updated in place checks its new rows' dates and timestamps

On DuckDB, a view whose state is updated in place now refuses a refresh that would insert a date or timestamp outside 0001 to 9999 into it, as a view recomputed in full already did. Before, the rows reached the published view unchecked, and a later plan run on the pipeline's connection could compute a year past 9999 where the reference raises. A refused refresh changes nothing ([#4131](https://github.com/AlexanderNenninger/sverify/issues/4131)).
