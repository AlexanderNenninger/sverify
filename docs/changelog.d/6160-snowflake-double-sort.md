### Snowflake: `-0.0` and `0.0` are one in sorts and window partitions

Fixed: the SQL sverify writes for Snowflake now treats `-0.0` and `0.0` as one value where a plan sorts, ranks or partitions a window by a double, as sverify's semantics does ([#6160](https://github.com/AlexanderNenninger/sverify/issues/6160)). Before, such a plan could give wrong rows where the column holds both. An aggregate with `DISTINCT`, such as `SUM(DISTINCT v)`, was affected too, where it is grouped by such a column or taken over it.

- The values a query returns keep their sign.
- A window partitioned by a list of doubles is refused on Snowflake.
- Under `semantics="snowflake"`, a plan that sorts by a double is no longer proved: the report leaves it open at `zero_sign`.
- For engine packages: `Dialect.canon_key(expr, kind)` writes a sort or partition key in the form in which values the portable semantics holds equal are one. It returns `expr` unless a dialect overrides it, so other engines' SQL doesn't change.
