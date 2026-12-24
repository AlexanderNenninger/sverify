### Semi and anti joins run as hash joins on Spark and DuckDB

The SQL written for `EXISTS`, `IN`, and semi and anti joins hid the equality
of its keys from the engine, which then compared every pair of rows. TPC-H's
q21 at scale 1 took over a minute on DuckDB and now takes 0.4 seconds
([#5244](https://github.com/AlexanderNenninger/sverify/issues/5244)). The rows
are the same.
