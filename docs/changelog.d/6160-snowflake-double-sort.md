### Snowflake: a sort by a double isn't proved

Under `semantics="snowflake"`, a plan that sorts or ranks by a double is no longer proved: the report leaves it open at `zero_sign` ([#6160](https://github.com/AlexanderNenninger/sverify/issues/6160)). A portable plan with such a sort is refused on Snowflake where its postcondition is `sv.equivalent()`, which tells the two zeros apart; under the default postcondition it runs as before.

Snowflake sorts `-0.0` before `0.0`, where the portable semantics ties them, so the rows can differ where a column holds both. The SQL sverify writes is the same as before. A sort by `(t.x == 0).ifelse(0.0, t.x)` gives the right rows. It doesn't bring the proof back, since that key is a double too.
