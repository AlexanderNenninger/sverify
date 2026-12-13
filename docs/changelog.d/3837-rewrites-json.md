### The report's JSON writes `rewrites` as `report.rewrites` gives it

`report.rewrites.rules` lists the rules of the rewrite the checker gives a
run, in the order they fired, and is empty where `gate` keeps the plan as
written. Before, it listed every rule the checker's analysis applied with all
rules on, including rules a run never takes. The report's JSON is format 6:
`rewrites` is an object with those rules by id (`distinct_key`), the gate and
each run's reason, and the top-level `run_gate` is gone. `Report.from_json` reads formats
2 to 5 as before ([Upgrading](upgrading.md#after-010)). `Rewrites.gate` and
`Rewrites.runs` are typed by `sverify.report.RewriteGate` and
`RewriteRunReason`. `run`'s and `to_sql`'s `optimize` is the final name, and
both docstrings state the rule behind their defaults: a rewrite is taken by
default exactly where its preconditions are checked on the data
([#3837](https://github.com/AlexanderNenninger/sverify/issues/3837)).
