### Ibis: `asof_join`

Sverify now reads Ibis's `Table.asof_join`, with the plan `ASOF LEFT JOIN` gets in
SQL. If two right rows can share the key and the time, which one matches is the
engine's choice, and the report says so: state `sv.unique(…)` on the right table to rule it
out. With `tolerance=`, Ibis repeats left rows that share a key and a time, and so
does the plan; `sverify.asof_join` gives one row per left row
([#60](https://github.com/AlexanderNenninger/sverify/issues/60)).
