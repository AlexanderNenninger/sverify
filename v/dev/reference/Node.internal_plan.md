## Node.internal_plan


The Substrait plan (JSON) of the node's stage, as Lean checked and


`Node.internal_plan: str`


wrote it: what every engine runs. It uses sverify's own extension URNs, so only sverify reads it ([sverify.engines.plan.to_sql](engines.plan.to_sql.md#sverify.engines.plan.to_sql), [run](Report.run.md#sverify.Report.run), [delta_plans](engines.plan.delta_plans.md#sverify.engines.plan.delta_plans)); [Report.to_substrait()](Report.to_substrait.md#sverify.Report.to_substrait) is the portable plan. Where every operator of it has a delta rule, `sverify.engines.plan.delta_plans(plan)` are the plans that maintain it from changes. For any other plan, such as one with an aggregate or a semi join, it raises [NotIncrementalError](errors.NotIncrementalError.md#sverify.errors.NotIncrementalError): sverify maintains the node from a state per group or key, or recomputes it.

The stage reads the sources and stored nodes upstream under their names, so a stored node's plan is that of the node it stores.
