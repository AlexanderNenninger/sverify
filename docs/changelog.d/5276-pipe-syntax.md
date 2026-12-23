### SQL lift: pipe syntax is refused

The SQL lift refuses pipe syntax (`FROM t |> LIMIT 1 |> WHERE x > 1`) in every dialect, in a dbt model and in the SQL of an OpenLineage event too. It read Spark's with the steps in another order, so that query filtered before the limit and a verified plan could return other rows than Spark. Write each step as a CTE instead ([#5276](https://github.com/AlexanderNenninger/sverify/issues/5276)).
