### An interrupted DuckDB query no longer blocks the process's later refreshes

An interrupt (Ctrl-C) that arrived while DuckDB created a temporary view for one of sverify's
queries left the view on the cursor the whole process shares. Every later refresh in that
process, other jobs' too, then failed with `View with name "z" already exists`, until the process
restarted. The stored rows were right. A DuckDB block that ends with an exception now gives its
cursor up, and the next call makes a new one
([#6114](https://github.com/AlexanderNenninger/sverify/issues/6114)).
