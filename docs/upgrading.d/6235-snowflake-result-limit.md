Sverify refuses every run on a Snowflake session of your own where `ROWS_PER_RESULTSET`
isn't 0, Snowflake's default. Before, such a run went ahead. If your account, user or session
sets a limit, lift it before the run:

```sql
ALTER SESSION SET ROWS_PER_RESULTSET = 0
```

A connection that sverify opens itself needs nothing.
