### Nodes reading a clock-dependent stored node see each run

A node that reads a stored node in the same process, through a sink without
a source of its own such as `sink_from`, now gets every rewrite of a view
that reads the context (`ibis.now()`, `ibis.today()`). Before, the rewrite
kept its epoch, so the reader kept the first run's rows
([#4301](https://github.com/AlexanderNenninger/sverify/issues/4301)).
