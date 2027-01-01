### Plugin interface 22

If you use sverify's own engine packages, update them together with sverify.

If you maintain an engine package, build it for plugin interface 22. Sverify skips packages built for an older one.
The engine's manifest now states its versions, its functions and its choices, so a package no longer ships a checker or
repeats these facts in Python. Every route now asks `Runner.refuse_plan`. [Upgrading](upgrading.md) lists each change
([#6904](https://github.com/AlexanderNenninger/sverify/issues/6904)).

### Snowflake's package holds no binary

`sverify-snowflake` is one wheel for every platform. Installing it used to make its checker answer for every engine,
and some routes to DuckDB, Polars and Spark then read `tested` where they are proved. Sverify's own checker now
answers for all of them. `sverify_snowflake.checker()` is gone, and `SVERIFY_CHECKER` replaces
`SVERIFY_SNOWFLAKE_CHECKER` ([#6904](https://github.com/AlexanderNenninger/sverify/issues/6904)).
