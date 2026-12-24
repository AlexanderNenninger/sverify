An Ibis expression that compares a float32 column with a constant can give other rows.
The constant is rounded to single precision and compared there, as Ibis does on DuckDB.
Before, the column was widened to a double, so `t.f == 0.1` never held
([#5483](https://github.com/AlexanderNenninger/sverify/issues/5483)). SQL queries are not
affected. To keep the old result, cast the column:

```python
t.filter(t.f.cast("float64") > 0.1)
```

A float32 constant with an exponent is a double to DuckDB too, so
`t.f == ibis.literal(1e-05, "float32")` finds no row now. Write
`ibis.literal(1e-05).cast("float32")`.

A stored node with such a comparison counts as changed. Its next refresh computes it
again, or stops if it keeps final time buckets. A node that had the cast already has the
plan 0.12 wrote, and resumes.
