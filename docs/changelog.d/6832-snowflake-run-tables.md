### Snowflake: a run's temporary tables are its own

Two runs at once on one Snowflake connection could read each other's rows, under a report that says "proved": both loaded their inputs as temporary tables of the plan's names, in one session. A run without a connection of its own was affected too, since all of those share one ([#6832](https://github.com/AlexanderNenninger/sverify/issues/6832)). Each run now loads its inputs under names that no other run uses, and drops them when it ends.

A run on a connection you pass also no longer replaces your own temporary table of the same name.
