### A delete from a direct source writes only the change

On Polars and Spark, a refresh that deletes rows from a direct source's
stored input no longer rewrites the rest of the input. The store checks
that the deleted rows are there and keeps the delete as a part of its own.
A view that reads the whole input then adds up only the rows equal to a
deleted one
([#4125](https://github.com/AlexanderNenninger/sverify/issues/4125)).
