### The documentation promises what sverify does

Eleven sentences said more than the code does, from the re-review of the published docs:

- `Report.to_sql` writes the proved plan and leaves the checks `run` makes on the data to you ([#6066](https://github.com/AlexanderNenninger/sverify/issues/6066)).
- An audited restart compares stored rows only for a sink that writes atomically and reads back ([#6067](https://github.com/AlexanderNenninger/sverify/issues/6067)).
- A refresh that fails after its commit leaves the commit; the next refresh finds it ([#6068](https://github.com/AlexanderNenninger/sverify/issues/6068)).
- A stored node has a default quarantine table for Delta by path and Iceberg, not for Unity Catalog or a sink of your own ([#6069](https://github.com/AlexanderNenninger/sverify/issues/6069)).
- Sharded doubles agree within a bound, and a `HAVING` on one can change which groups survive ([#6070](https://github.com/AlexanderNenninger/sverify/issues/6070)).
- Ties leave only what holds for every order proved, not nothing ([#6073](https://github.com/AlexanderNenninger/sverify/issues/6073)); `deterministic` is up to a double's class ([#6074](https://github.com/AlexanderNenninger/sverify/issues/6074)); the portable sum of doubles is exact ([#6075](https://github.com/AlexanderNenninger/sverify/issues/6075)).
- A batch's keys are checked against the whole table, and its row caps on the whole table ([#6076](https://github.com/AlexanderNenninger/sverify/issues/6076)).
- The contracts notebook says which preconditions `amount > 0` gives, and that an operator keeps a fact where its own rule proves it ([#6077](https://github.com/AlexanderNenninger/sverify/issues/6077), [#6084](https://github.com/AlexanderNenninger/sverify/issues/6084)).
- The dbt guide says Spark's profile can leave a test unproved ([#6079](https://github.com/AlexanderNenninger/sverify/issues/6079)).
