### A column added to a source that sets rows aside

With `on_violation="quarantine"` or `"hold"`, a job that was running when a column was added to its source never read
the column ([#6650](https://github.com/AlexanderNenninger/sverify/issues/6650)). Two rows of one key that differ only
in it then counted as one row sent twice, and the node kept one, where a new node sets both aside. A job that restarted
listed them as set aside while its sink still had one. Such a job now reads the column from the refresh that meets it,
and judges the rows it holds again, so a running, a restarted and a new job agree. A sink that has such a row from
an earlier release keeps it until the source changes a row with its key; write the node to a new sink to compute it anew.
