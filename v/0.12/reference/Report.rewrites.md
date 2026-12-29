## Report.rewrites


What the checker rewrote in the plan with the facts of [requires](ContractedTransform.md#sverify.ContractedTransform.requires), and


`Report.rewrites: Rewrites`


why a run took the plan as written where it did.

[run](Report.run.md#sverify.Report.run) takes the rewrite, and `to_sql(optimize=True)` writes it, where the preconditions are checked on the data; every rewrite is proved to give the plan's rows (`Rel.optimize_sound`). The read is a snapshot: [runs](types.Rewrites.md#sverify.types.Rewrites.runs) fills as runs happen.
