### sverify-dbt, OpenLineage and ODCS: SQL reaches the lift as written

sverify-dbt gave the SQL lift a model written back by SQLGlot. So did the OpenLineage reader for the query of a `CREATE TABLE AS`, and `sverify.odcs` for a contract's SQL rules, on import and export. What SQLGlot had dropped or misread, the lift could no longer refuse: `interval '1 day ago'` in DuckDB counted as a day later, so a false dbt test could be proved and a contract's rule assumed with another meaning. All of them now keep the text as written, and such SQL is refused. In a model, only the names of its relations are replaced ([#5295](https://github.com/AlexanderNenninger/sverify/issues/5295)).

If you exported a contract from a condition with `INTERVAL '… ago'`, export it again: the published rule has the interval's sign reversed.
