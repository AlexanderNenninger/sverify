### A proved join no longer raises on rows it drops, on DuckDB

DuckDB copies a condition in a join's `ON` over the key equality to the other
table. A condition such as `t.i = u.k AND t.i + t.i = 2` could then overflow on
a row of `u` that meets no row of `t`, although the plan was proved
([#5464](https://github.com/AlexanderNenninger/sverify/issues/5464)). sverify
now writes such a condition in a form that DuckDB leaves in place. The
proof holds for the SQL sverify writes; your own SQL, run on DuckDB directly,
can still raise.
