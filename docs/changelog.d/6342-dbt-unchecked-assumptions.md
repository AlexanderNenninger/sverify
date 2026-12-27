### sverify-dbt keeps a proved test in the build where dbt doesn't check its assumption

Some proofs assume that an integer `SUM` fits its type or that a double stays finite. `Report.run` checks that, but dbt doesn't: DuckDB returns a wider integer or an infinity there, and the build goes on. sverify-dbt still listed the model's proved tests as ones `dbt build` may skip. Now it lists them as proved of the model's SELECT, with a note that names the assumption, and `sverify_proved` leaves them out, so `dbt build` runs them. A contract's constraint proved the same way is no longer a precondition of the models downstream, since dbt runs no test for it ([#6342](https://github.com/AlexanderNenninger/sverify/issues/6342)).

This takes tests out of the selector: on the [measured projects](dbt-measurements.md) 11 of 177, and on jaffle_shop as published all 5. An `accepted_range` test on the columns a model reads, and for an integer `SUM` a cap on the rows too, make its tests skippable again.
