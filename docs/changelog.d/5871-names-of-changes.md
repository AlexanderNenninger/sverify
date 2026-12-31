### A column named `__Weight` no longer gives wrong rows

Over a source with a column `__Weight`, or another spelling of `__weight` with capitals, a refresh read the column as
the weight of a changed row. On Polars and Spark a node then stored rows as many times as the column said, with no error;
a recomputed node did on DuckDB too ([#6778](https://github.com/AlexanderNenninger/sverify/issues/6778)). Such a column is
now refused in any case, in a source and in a node's result, before anything is computed. If a sink already holds such rows, rename the
column in the source and write the node to a new sink.

`sverify.engines.plan.delta_plans` and `substrait-check --delta` also gave a plan that read one name as two tables, for a
table named `t$delta`. They now refuse such a table, and a table with a column `__weight`, in any case
([#5871](https://github.com/AlexanderNenninger/sverify/issues/5871)).
