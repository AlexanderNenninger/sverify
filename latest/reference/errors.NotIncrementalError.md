## errors.NotIncrementalError


The plan is outside the fragment with verified delta rules.


Usage

``` python
errors.NotIncrementalError()
```


Raised by [sverify.engines.plan.delta_plans](engines.plan.delta_plans.md#sverify.engines.plan.delta_plans) for a plan with an operator without a delta rule (a left, semi or anti join, an aggregate, a window, `DISTINCT`, `LIMIT` or `UNNEST`). A node over such a plan is maintained from a state per group or key where sverify keeps one (`sverify._linear`, `sverify._semi`), and recomputed otherwise, so refreshing it does not raise this. The message is the checker's reason.
