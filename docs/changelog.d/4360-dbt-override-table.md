### sverify-dbt and an overridden table materialization

Where your project overrides the `table` or `incremental` materialization, a contract no longer fixes the column order of the built table (a model whose contract orders its columns differently is refused), and its `not_null` constraints are no guarantee. sverify-dbt also reads `dbt_project.yml` once per run.
