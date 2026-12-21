### Spark: GROUP BY ALL beside a column named all is refused

Where an input column or an output column's alias is named `all`, Spark reads `GROUP BY all` as a group by that column, and rejects the query when another selected column isn't grouped. The Spark SQL lift read it as `GROUP BY ALL`. It now refuses such a query, and one whose input columns it can't read by name, until it reads them. The Spark replay counts a query that Spark rejects when it parses or analyses it, and that the lift reads, as a disagreement ([#4667](https://github.com/AlexanderNenninger/sverify/issues/4667)).
