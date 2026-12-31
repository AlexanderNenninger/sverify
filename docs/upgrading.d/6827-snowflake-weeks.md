Sverify refuses every run on a Snowflake session of your own where `WEEK_START` or
`WEEK_OF_YEAR_POLICY` isn't 0, Snowflake's default, also for a query without weeks. Before, such
a run went ahead. If your account, user or session sets one, reset it before the run:

```sql
ALTER SESSION SET WEEK_START = 0, WEEK_OF_YEAR_POLICY = 0
```

A connection that sverify opens itself needs nothing.
