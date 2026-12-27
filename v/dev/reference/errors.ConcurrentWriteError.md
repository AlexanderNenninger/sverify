## errors.ConcurrentWriteError


Another writer committed to a sink between the moment this refresh


Usage

``` python
errors.ConcurrentWriteError()
```


read what the sink holds ([Sink.contract()](io.Sink.md#sverify.io.Sink.contract)) and its own commit: two processes refreshing the same sink. This refresh's write was not committed, and the sink keeps the other writer's state. A refresh tries twice, reading the sink and the sources again, before it raises this, but once where the other state is another plan's. The next refresh writes this process's state, or skips if the sink already holds it.
