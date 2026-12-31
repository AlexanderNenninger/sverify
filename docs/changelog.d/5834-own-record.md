### `DeltaSink.contract()` returns the sink's own record

Where a sink with another `app_id` had written the table since, `DeltaSink.contract()` returned that sink's contract
with this one's epoch. It now returns the contract of this sink's last commit, as `IcebergSink.contract()` does
([#5834](https://github.com/AlexanderNenninger/sverify/issues/5834),
[#5757](https://github.com/AlexanderNenninger/sverify/issues/5757)). The stored rows were right before too.
