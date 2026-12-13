### A delete from a direct source no longer reads the whole stored input

On Polars and Spark, a refresh that deletes rows from a direct source's
stored input used to add up the whole input in the driver. It now
matches the deleted rows against the stored input on the engine and
rewrites only the parts they touch. On homelab, deleting 1,000 rows from
an 8,000,000-row input on Polars adds 138 MB to the driver's peak, down
from 1,058 MB
([#4125](https://github.com/AlexanderNenninger/sverify/issues/4125)).
