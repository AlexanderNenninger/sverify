### sverify-dbt claims no determinism without a verdict

- `ModelResult.deterministic` is `False` for a model that was refused or has no verdict, such as a Python model or an ephemeral model, and for one `check` did not finish. It was `True` there, and `to_dict()` carried that into the JSON ([#5976](https://github.com/AlexanderNenninger/sverify/issues/5976)).
- `sverify_dbt.check` raises `ValueError` for a negative `counterexamples`, as `sv.verify` does, instead of refusing each model ([#5977](https://github.com/AlexanderNenninger/sverify/issues/5977)).
- `sverify_dbt.check` raises `ValueError` when `target_path` comes with a loaded `Project`, which has its own; `target_path` now defaults to `None`, meaning `target` ([#5981](https://github.com/AlexanderNenninger/sverify/issues/5981)).

The note on a model whose result may differ between runs no longer says rows tie in an ORDER BY when the cause is a double sum, a median or a `LIMIT` with no ORDER BY.
