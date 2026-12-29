### The warning on rows deleted from final buckets comes before the commit

If another writer deleted rows from the final buckets of a `DeltaSink` or `IcebergSink`, the refresh that recorded the
table without them warned only after its commit. If it stopped in between, as on a lost connection or Ctrl-C, no
refresh ever said that rows were gone ([#6607](https://github.com/AlexanderNenninger/sverify/issues/6607)). It now
warns just before it writes. If the write fails without a commit, the next refresh warns again. With Python's
warnings turned into errors, the refresh stops before it writes anything.
