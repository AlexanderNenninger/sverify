### sverify-dbt keeps the tests of a seed's and a snapshot's readers in the build

A plain `dbt build` loads a seed into the table that is there. When the seed's `column_types` had changed, that table kept its old types, while sverify-dbt proved the readers' tests over the new ones, and `sverify_proved` could hold a test that fails. A stale `target/catalog.json` gave the wrong types the other way round, in a new schema. 0.12.2 and 0.13.0 have this bug too. Now every test of a model that reads a seed or a snapshot, directly or through other models, runs in `dbt build`. The report lists the proved ones with a note that names the seed ([#6491](https://github.com/AlexanderNenninger/sverify/issues/6491)).

This takes tests out of the selector in every project whose models read seeds. On DuckDB, bring them back with `full_refresh: true` in the seed's config and a type in `column_types` for each column of its CSV ([materializations](dbt-reference.md#materializations)):

```yaml
seeds:
  - name: raw_orders
    config:
      full_refresh: true
      column_types: {id: integer, order_date: date, status: varchar}
```
