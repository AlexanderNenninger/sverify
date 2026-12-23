Sverify refuses every run on DuckDB while its setting `ieee_floating_point_ops` is off,
also for a plan without doubles. Before, most plans ran with a warning. The setting is on by
default. If you turned it off, turn it on again before the run:

```sql
SET GLOBAL ieee_floating_point_ops = true
```
