### Two jobs on one sink no longer take a source back

If two jobs over the same two sources had each read a newer version of another one, the second
to write replaced the first's rows, and rows of one source were gone from the sink until the
next refresh ([#5867](https://github.com/AlexanderNenninger/sverify/issues/5867)). Now a job
writes only a state that is at or after the sink's in every Delta and Iceberg source.

A refresh that loses to another job's write, or is behind the sink in one source, reads the sink
and its sources again and tries once more, where it used to raise `ConcurrentWriteError` at once.
It still raises if the second try fails too, or if the sink then holds another plan's state, as
after a deploy.
