### Rewritten plans read back as the plan the checker proved

A rewrite that empties a filter the contract rules out leaves an empty `VALUES`
with no column types. The checker wrote it as `BIGINT`, so a `UNION ALL` whose
first branch was emptied read back with integer columns, and a double `SUM` or
`/` above it ran as an integer one
([#4260](https://github.com/AlexanderNenninger/sverify/issues/4260)). The writer
now types such a branch as the union's other branch, and the checker reads every
plan it builds back before it hands it on. A plan to run that doesn't read back
stays as written (`report.rewrites.gate == "written"`), and `--confirm` refuses
such a proposal.

A plan whose only outputs are a double `SUM`'s grouping keys, or a window's
input columns, is now determined at the exact level, as `zeros="exact"` reads it
([#4263](https://github.com/AlexanderNenninger/sverify/issues/4263)). An as-of join
with a tolerance is written as the engine's own join only in a plan without a
quantile above it, the plans its proof covers
([#4265](https://github.com/AlexanderNenninger/sverify/issues/4265)).
