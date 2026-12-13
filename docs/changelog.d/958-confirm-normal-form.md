### A proposed plan is confirmed by #958's normal form

`propose_rewrite` and `substrait-check --confirm` confirm a proposed plan whose joins are reordered, whose conditions moved between joins and filters, or whose projections are nested otherwise, when a proved normal form shows it gives the transformation's rows up to their order ([#958](https://github.com/AlexanderNenninger/sverify/issues/958)). A bare plan is `Script(steps=(), plan=...)`. The answer's `proved_by` names `normal-form`, and the plan returned is the proposed one.
