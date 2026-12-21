### sverify-dbt reads names as the engine does

- A table name in a model's compiled SQL reads a ref or source only when it spells that relation in full. A bare or partly qualified name, which the engine resolves in its default schema, is refused as no ref or source instead of reading a suffix match (#4521).
- A CTE is found whatever the case of the name that reads it, so a `t` that reads the CTE `T` no longer reads the source `t` (#4522).
- `expect_column_to_exist` on a `quote: true` column compares the name with its quotes, as the macro does, so a test that fails in dbt is no longer proved (#4529).
