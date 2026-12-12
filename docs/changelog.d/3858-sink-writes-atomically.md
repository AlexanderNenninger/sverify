### Custom sinks can resume a restarted job

A custom `Sink` that sets `writes_atomically = True` and implements `contract()`
and `source()` resumes a restarted job from the rows it holds, as `DeltaSink`
and `IcebergSink` do, instead of computing the node again. The attribute
promises that each write commits its rows and its contract together and that
nothing else writes the table. Sverify reads the contract before and after
the rows and resumes only when the two agree. Sinks that don't set it work
as before ([#3858](https://github.com/AlexanderNenninger/sverify/issues/3858)).
