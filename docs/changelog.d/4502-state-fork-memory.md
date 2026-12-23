### Forked processes, threads and the checker's memory cap

- A forked child that exits leaves its parent's local incremental state, and
  writes its own to a directory of its own. Threads that start the state at
  once share one directory
  ([#4502](https://github.com/AlexanderNenninger/sverify/issues/4502)).
- A child forked while another thread runs DuckDB no longer blocks. It opens a
  new database, without the tables the parent's DuckDB holds.
- The counterexample search stops with `MemoryLimitError` when the checker goes
  over its memory cap, and the cap no longer stops a request for an earlier
  request's memory.
