Sverify refuses every run on a Snowflake session of your own where `DEFAULT_NULL_ORDERING`
isn't `LAST` or `TIMESTAMP_TYPE_MAPPING` isn't `TIMESTAMP_NTZ`, also for a query that isn't
written in Snowflake SQL. Before, such a run went ahead: the first parameter only warned, and
the second wasn't checked. Both have these values by default. If yours differ, set them back
before the run:

```sql
ALTER SESSION SET DEFAULT_NULL_ORDERING = 'LAST', TIMESTAMP_TYPE_MAPPING = 'TIMESTAMP_NTZ'
```

A connection that sverify opens itself needs nothing.
