### Spark: an ORDER BY beside a HAVING over a NATURAL JOIN is refused when Spark can't resolve it

Spark rejects an `ORDER BY` key such as `max(k)` or `1 + min(k)` in a grouped query over a `NATURAL JOIN` that has a `HAVING`. The SQL lift read some of these queries. It now refuses them as SQL Spark rejects. A grouped column, an output column's alias or a position still lifts ([#4667](https://github.com/AlexanderNenninger/sverify/issues/4667)).
