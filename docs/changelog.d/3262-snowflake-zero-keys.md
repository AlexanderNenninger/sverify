### Snowflake's own verdict covers joins, groupings and windows

A report's `meaning` under Snowflake's profile no longer leaves `zero_sign` open just because a plan groups, joins, removes duplicates or partitions a window. The profile now states that `-0.0` and `0.0` are one key. A plan that computes with doubles, or joins on them, keeps the option open. Snowflake's SQL and results stay the same.
