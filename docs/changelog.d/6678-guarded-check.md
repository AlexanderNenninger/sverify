### A guarded division no longer stops on Polars

`CASE WHEN d > 0 THEN 1.0 / d ELSE 0.0 END` stopped with "divide by zero" on Polars where `d` was 0. The query itself ran right there. The check for an overflow, which runs first, had lost the guard and divided on every row. It now divides only where the query does, also inside a lambda, and still stops a run whose quotient overflows ([#6678](https://github.com/AlexanderNenninger/sverify/issues/6678)). No wrong row was returned.
