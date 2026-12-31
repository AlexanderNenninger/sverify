### sverify-dbt reports every reason a model is refused, and the model at the root

`sverify-dbt check` lists the other reasons sverify can't read a model below the first, so you don't find them one run at a time. A model that reads a refused one names the model where the chain starts, and only that model's reason. In the JSON these are `blockers` and `cause`. The advice for a model that reads its own table fits models that aren't incremental, and no refusal tells you to write a dbt model in Ibis ([#6915](https://github.com/AlexanderNenninger/sverify/issues/6915)).

A model without tests, constraints or an enforced contract has the status `ok` in the JSON, no longer `proved` ([Upgrading](upgrading.md#reports-exit-codes-and-exports)).

For Snowflake, [a macro](dbt-reference.md#column-types) makes `dbt docs generate` write each number's precision and scale into the catalog, so the YAML doesn't have to.
