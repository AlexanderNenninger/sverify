### Known issue: a running job misses rows after a Delta CHECK constraint is dropped

If you drop or loosen a CHECK constraint on a Delta table while a job that joins this table keeps running,
the job can miss rows from then on, in a proved node ([#5710](https://github.com/AlexanderNenninger/sverify/issues/5710)). sverify
uses the constraint to filter the other table of the join, and keeps the filter after the constraint is gone.

This can also happen between your own nodes. sverify writes a node's guarantee as a CHECK constraint on its
table. When you loosen the guarantee, the refresh stops, and its error offers dropping that constraint as one
way on. If you drop it, a job that joins the table and keeps running is affected.

- Start every job that joins the table again before new rows arrive. Jobs that start a new process for each
  refresh aren't affected.
- If rows are already missing, starting the job again isn't enough: it keeps the wrong result. Delete the
  rows of the node's table, `DeltaTable(path).delete()`, and then start the job again. The table is computed
  from the rows that the sources hold now.
