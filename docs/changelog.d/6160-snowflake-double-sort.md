### Snowflake: `-0.0` and `0.0` are one in sorts and window partitions

Fixed: on Snowflake, a plan that sorts, ranks or partitions a window by a double could give wrong rows where that column holds both `-0.0` and `0.0` ([#6160](https://github.com/AlexanderNenninger/sverify/issues/6160)). Snowflake sorts `-0.0` before `0.0` and may put them in two partitions, where sverify's semantics has one zero. An aggregate with `DISTINCT`, such as `SUM(DISTINCT v)`, was affected too, where it is grouped by such a column or taken over it.

- The SQL sverify writes now makes the two zeros one in those keys. The values it returns keep their sign.
- A window partitioned by a list of doubles is refused on Snowflake, since the zeros inside a list stay as they are.
- Under `semantics="snowflake"`, a plan that sorts by a double is no longer proved: the report leaves it open at `zero_sign`, since Snowflake itself tells the zeros apart.
- For engine packages: `Dialect.canon_key(expr, kind)` writes a sort or partition key in the form in which values the portable semantics holds equal are one. It returns `expr` unless a dialect overrides it, so other engines' SQL doesn't change.
