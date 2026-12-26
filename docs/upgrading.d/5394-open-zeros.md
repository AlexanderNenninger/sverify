`sv.equivalent()` tells `-0.0` from `0.0`, and sverify now refuses to run such a contract on
an engine that leaves the sign of a zero open: arithmetic on doubles on Polars, and on every
engine a `MIN`, a `MAX` and a `DISTINCT` or `GROUP BY` key of doubles. If the sign doesn't
matter to you, say so:

```python
ensures = [sv.equivalent(zeros="canon")]
```

If it does, [fix the zero in an outer query](how-to-engines-and-sql.md#fixing-a-zeros-or-a-nans-member).
A contract without `sv.equivalent` reads both zeros as one and isn't affected.
