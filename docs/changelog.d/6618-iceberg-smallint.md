### A stored node over a `SMALLINT` column on Iceberg goes on after a restart

A node on Iceberg that read a `SMALLINT` or `TINYINT` column of another stored node could stop at each refresh after the job restarted, with `Cannot promote long to int` ([#6618](https://github.com/AlexanderNenninger/sverify/issues/6618)). It now goes on, and its table keeps its types. No wrong rows were written, and nothing needs doing to a table that had stopped.
