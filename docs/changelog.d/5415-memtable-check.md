### A condition in SQL is checked on an `ibis.memtable` nothing has run yet

The check of a precondition ran as SQL text over a table Ibis registers only at its first run, so on
a new memtable it failed with DuckDB's "Table with name … does not exist"
([#5415](https://github.com/AlexanderNenninger/sverify/issues/5415)).
