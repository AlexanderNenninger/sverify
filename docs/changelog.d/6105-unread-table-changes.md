### A job goes on when a table changes that its query doesn't read

A transform can take a table that its query doesn't read, for example one that only `sv.references("id", to=("c", "cid"))` names. Once that table changed, each later refresh of a running job failed with `ValueError: no view reads ['c']` ([#6105](https://github.com/AlexanderNenninger/sverify/issues/6105)). The refresh now takes the change. A `references()` in `ensures` that names the table is checked against its new rows, also for the rows stored before.
