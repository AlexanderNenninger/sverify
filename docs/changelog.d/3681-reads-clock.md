### A refusal says whether it reads the clock

`UnsupportedError.reads_clock` is true when the refused construct reads the clock, such as `CURRENT_TIMESTAMP` or `NOW()`, and false for `random()` and `uuid()`. A tool that can supply the run's time as a constant can offer it in the construct's place. sverify-dbt now reads it to point a clock function at dbt's `run_started_at`, so every clock function the SQL lift refuses gets that hint ([#3681](https://github.com/AlexanderNenninger/sverify/issues/3681)).
