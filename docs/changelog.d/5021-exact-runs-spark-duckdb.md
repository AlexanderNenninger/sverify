### Spark's and DuckDB's exact runs are covered by theorems

A run on Spark or DuckDB on the exact route (`Request.exactRoute`) now names the theorem that covers it
end to end, as a run on Polars does: `ContractCheck.verified_spark_runs_exact` and
`ContractCheck.keys_spark_runs_exact`, and DuckDB's twins, each a corollary of
`ContractCheck.runs_exact_allowed`. The route's line gains them where its conditions hold
([#5021](https://github.com/AlexanderNenninger/sverify/issues/5021)).
