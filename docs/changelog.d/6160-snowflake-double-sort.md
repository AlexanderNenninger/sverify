### Snowflake: a sort by a double isn't proved

Under `semantics="snowflake"`, a plan that sorts or ranks by a double is no longer proved: the report leaves it open at `zero_sign` ([#6160](https://github.com/AlexanderNenninger/sverify/issues/6160)). Snowflake sorts `-0.0` before `0.0`, where sverify's semantics ties them, so the order of the rows can differ where a column holds both. The SQL sverify writes is the same as before. To keep the two as one, sort by `(t.x == 0).ifelse(0.0, t.x)`.
