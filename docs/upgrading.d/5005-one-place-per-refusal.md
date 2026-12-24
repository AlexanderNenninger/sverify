If you maintain an engine plugin, move what its dialect refuses into the
record: `Dialect.refusals` is gone, and `EnginePlugin.refuses` lists every
function the engine refuses. Each entry is the reason and what tracks it, `""`
where the engine refuses the function for good:

```python
PLUGIN = EnginePlugin(
    engine="toysql",
    refuses={"atan2": ("Toy SQL's ATAN2 loses the sign of a zero", "")},
    ...,
)
```

Sverify no longer reads a `refusals` left on the dialect. That includes one a
dialect inherits: if yours subclasses Spark's, state Spark's `atan2` in your own
record. Rename `Profile(refuse=...)` to `Profile(refuse_plan=...)`
([#5005](https://github.com/AlexanderNenninger/sverify/issues/5005)).
