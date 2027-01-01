### sverify-dbt checks the models after a refused one

A model that reads a refused model was refused too, however simple its own SQL. Sverify-dbt now checks it over the column types that the project states for the refused model, in `target/catalog.json` or its YAML, and over those of its tests whose failure stops `dbt build` ([#6497](https://github.com/AlexanderNenninger/sverify/issues/6497)).

Its tests are reported as proved where they are, and `dbt build` still runs them, with a note that names the assumed types. They can be skipped if the refused model has an enforced contract and is materialized as a table, because dbt then creates the table with those types ([dbt reference](dbt-reference.md#materializations)).

If the project states no types, the reader is still refused. The message then gives the reason of the model where the chain starts, once, and `cause` in the JSON has that model's id.
