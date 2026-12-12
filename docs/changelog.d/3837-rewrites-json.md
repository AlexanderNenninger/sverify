### The report's JSON writes `rewrites` as `report.rewrites` gives it

The report's JSON is format 6: `rewrites` is an object with the rules applied
by id (`distinct_key`), the gate that kept the plan as written and each run's
reason, and the top-level `run_gate` is gone. `Report.from_json` reads formats
2 to 5 as before ([Upgrading](upgrading.md#after-010)). `Rewrites.gate` and
`Rewrites.runs` are typed by `sverify.report.RewriteGate` and
`RewriteRunReason`. `run`'s and `to_sql`'s `optimize` is the final name, and
both docstrings state the rule behind their defaults: a rewrite is taken by
default exactly where its preconditions are checked on the data
([#3837](https://github.com/AlexanderNenninger/sverify/issues/3837)).
