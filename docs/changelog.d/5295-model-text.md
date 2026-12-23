### sverify-dbt and OpenLineage: a query reaches the lift as written

sverify-dbt gave the SQL lift a model written back by SQLGlot, and so did the OpenLineage reader for the query of a `CREATE TABLE AS`. What SQLGlot had dropped or misread, the lift could no longer refuse: `interval '1 day ago'` in DuckDB counted as a day later, and a test that is false could be proved. Both now pass on the text as written, with only the names of a model's relations replaced, and such queries are refused ([#5295](https://github.com/AlexanderNenninger/sverify/issues/5295)).
