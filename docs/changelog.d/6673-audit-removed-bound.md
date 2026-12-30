### An audit after `arrives_within` is removed leaves out the final buckets with expired rows

A sink keeps a final time bucket after the source has deleted its rows. If you then removed `arrives_within`, a refresh
with `audit=True` compared that bucket with the source, stopped with `AuditError` and suggested a bug in sverify, though
the sink was right ([#6673](https://github.com/AlexanderNenninger/sverify/issues/6673)). The audit now leaves out the
final buckets that the sink's record names if rows of them have expired, or if the source can forget rows without saying so, as with `from_query`.
The report says so, as it does with `arrives_within`. Otherwise it still compares every bucket.
