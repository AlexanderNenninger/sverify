### `to_sql(optimize=True)` writes the plan its route runs

`Report.to_sql(optimize=True)` wrote the checker's rewrite on every route.
It now writes it only where `run` would run it, on the routes that rest on
the portable report, and writes the plan as written on a native or
re-checked route. Where the dialect refuses the rewrite but not the plan as
written, it writes the plan as written, without the rewrite's comment,
instead of raising
([#4641](https://github.com/AlexanderNenninger/sverify/issues/4641)).
