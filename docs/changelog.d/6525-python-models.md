### sverify-dbt skips no test in a project with a Python model

A Python model gets dbt's connection, so its code can write to any table or file, also after dbt has tested it. In such a project, 0.13.0 can list a test in `sverify_proved` that fails in the same `dbt build`. Now a Python model counts as a hook does: in a project with an enabled one, a package's included, every proved test runs in `dbt build`, and the report names the model. Such a project gets no skips; its proofs and verdicts stay ([#6525](https://github.com/AlexanderNenninger/sverify/issues/6525)).
