### sverify-dbt: proofs follow the relation dbt builds

sverify-dbt took three facts about a model's table from its SELECT, which
dbt does not build as written (#4518, #4526, #4527):

- A contract's constraints proved of an incremental model's SELECT, or
  declared on a view, no longer count as facts about the relation its readers
  see. A `unique` test on a view's column is a strict key downstream only
  where a `not_null` test or a proved constraint covers it.
- A table with an enforced contract has its columns in the contract's order,
  as dbt creates it. A schema test such as
  `expect_table_columns_to_match_ordered_list`, and a reader's positional
  column aliases, no longer follow the SELECT's order.
- A model that reads a snapshot is refused without `target/catalog.json`,
  since dbt adds columns to a snapshot that its YAML does not list.
