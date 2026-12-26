A node that may choose among tied rows, such as a window whose `ORDER BY` may leave ties or an aggregate with `arbitrary()`, no longer recomputes only the groups or partitions a batch touches. Each refresh with new data computes it as a whole, because the kept rows could stop matching the input. This also holds for a window whose data has no ties, if sverify can't tell: the key that shows it has to be declared. On a table of a million rows, a refresh after one deleted row took 0.14 s instead of 0.07 s on DuckDB, and 0.12 s instead of 0.07 s on Polars.

To recompute only the touched partitions of a window again, end the window's `ORDER BY` in a key, and declare the key with `sv.unique` if you haven't:

```python
@sv.transform(requires={"readings": [sv.unique("device_id", "ts")]})
def with_previous(readings):
    w = ibis.window(group_by="device_id", order_by="ts")
    return readings.mutate(previous=readings.temperature.lag(1).over(w))
```

`node.status()` names a node that this concerns: "no touched groups: it may choose among tied rows".
