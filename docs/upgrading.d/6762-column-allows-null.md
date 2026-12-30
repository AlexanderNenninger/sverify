On DuckDB, an earlier release could store a NULL in a `NOT NULL` column of a Delta sink, after you dropped the precondition or guarantee that ruled it out ([#6762](https://github.com/AlexanderNenninger/sverify/issues/6762)). Every refresh of such a sink stops, also after a restart and after the upgrade:

```text
ValueError: Casting field 'amount' with null values to non-nullable
```

To get the job going again, let the column be NULL, once for each column that the error names:

```python
from deltalake import DeltaTable

DeltaTable("lake/orders").alter.drop_column_not_null("amount")
```

The next refresh goes on from the stored rows. A sink that hasn't stopped needs no change: its column now allows NULL before such a row is written.
