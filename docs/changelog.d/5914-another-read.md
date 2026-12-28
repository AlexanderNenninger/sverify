### A commit from another read of a source is no longer taken for this job's

Two jobs that read one table with `from_query` and wrote to one sink at the same moment could
store a row twice, under a proved verdict
([#5914](https://github.com/AlexanderNenninger/sverify/issues/5914)). Each job numbers its own
reads, so a commit could have the same number and other rows. The job whose write lost then took
the other's commit for its own, and added those rows again with its next batch. Now it reads the
sink and its source again. In 0.12.1 and 0.12.2 this happens on DuckDB and Polars. `refresh(audit=True)`
after a restart finds such a row with an `AuditError`.
