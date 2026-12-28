### Ctrl-C no longer leaves sverify waiting for itself

At an unlucky moment, Ctrl-C in a refresh, or another interrupt, could make sverify hang until a second one: it waited for a lock that the first had left held. This could happen in three places: with DuckDB's cursors, in a request to the checker, and while a Delta table's log is read. The stored tables weren't affected. The first two are in 0.12.1 and 0.12.2 as well ([#6184](https://github.com/AlexanderNenninger/sverify/issues/6184)).

Threads of your own that run on DuckDB now work at the same time, where one used to wait for another.
