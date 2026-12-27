`openlineage.Upstream.schema` gives the type `unknown` for a Snowflake column that the event
lists as `NUMBER`, `DECIMAL` or `NUMERIC` without precision and scale. Before, it gave
`decimal(38, 0)`, which is wrong for a column with a scale. If you pass such a schema to
`verify(tables=…)`, state the column's type yourself:

```python
# skip: needs an upstream dataset
tables = {"orders": {**upstream.schema, "AMOUNT": "decimal(12, 2)"}}
```
