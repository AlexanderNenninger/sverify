### The checker decides when the check of assumed preconditions runs on its own

The check of a report's assumed preconditions runs as a statement of its own.
Sverify now asks the checker whether that statement's plan is free of choices
(`assumed_check.standalone`), and where it is, the check runs on any engine
and the run drops its row numbering on DuckDB, even when the report is not
determined ([#4641](https://github.com/AlexanderNenninger/sverify/issues/4641)).

Where the checker finds a choice that sverify can't name, such as an open
measure like `QUANTILE_CONT` or a double group key below an assumed site, a
run on an engine whose rows are open (Spark) refuses the check, as it does a
`LIMIT` without a total order. Run on an engine that numbers its rows, or
with `on_inferred="warn"`.
