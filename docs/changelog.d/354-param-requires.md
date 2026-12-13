### `requires` keys a parameter's conditions by the parameter

`sv.verify(expr, requires={"orders": [...], threshold: [_ > 0]})` states a
condition on an unbound `ibis.param`, where `_` is the parameter. The
condition reads parameters only, the report lists it under
`sverify_context`, the context's name,
and each `Report.run` checks it on the binding before anything runs. A
precondition sverify infers on a parameter is suggested in that form
([parameters](reference-semantics.md#parameters),
[#354](https://github.com/AlexanderNenninger/sverify/issues/354)).
