### Plugin interface 22

An engine's manifest is now the only place for its versions, its functions and its choices, so an engine package no
longer ships a checker or repeats these facts in Python. `Profile.checker`, `versions`, `version_range` and
`floor_division` are gone, and `EnginePlugin.refuses` keeps only pairs of a function and a window frame. The optional
fields of `Profile`, `SQLFrontEnd` and `Lifted` are passed by name. Sverify asks `Runner.refuse_plan` for every engine,
before a refresh writes anything. It skips packages built for an older interface, and
[Upgrading](upgrading.md) lists each change for an author
([#6904](https://github.com/AlexanderNenninger/sverify/issues/6904)).

### Snowflake's package holds no binary

`sverify-snowflake` is one wheel for every platform. Installing it used to make its checker answer for every engine,
and some routes to DuckDB, Polars and Spark then read `tested` where they are proved. Sverify's own checker now answers
for all of them ([#6904](https://github.com/AlexanderNenninger/sverify/issues/6904)).
