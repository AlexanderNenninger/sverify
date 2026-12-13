### A delete from a direct source no longer reads the whole stored input

On Polars and Spark, a refresh that deletes rows from a direct source's
stored input used to add up the whole input in the driver. It now
finds the deleted rows' matches with a filter on the engine and keeps
the other rows as they lie, so the driver holds only the change. On homelab, deleting 1,000 rows from
an 8,000,000-row input on Polars adds 138 MB to the driver's peak, down
from 1,058 MB
([#4125](https://github.com/AlexanderNenninger/sverify/issues/4125)).

On Polars, the store caps Polars's Parquet read-ahead at 4 row groups
(`POLARS_ROW_GROUP_PREFETCH_SIZE`) while it runs a query over its own
state, and puts back what was there after. A value you set yourself wins.
By default Polars reads ahead in proportion to the file, so a small
change's refresh held memory in proportion to the state
([polars-streaming-parquet-memory](../engines/polars/facts/polars-streaming-parquet-memory.json)).
