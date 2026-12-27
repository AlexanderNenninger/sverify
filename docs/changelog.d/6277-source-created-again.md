### A resumed job goes on where its Delta source was created again

A job that resumed from its sink stopped at every refresh with `No files found that match the pattern`, until the next restart, where one of its sources forgets rows (such as `from_query`) and a Delta table beside it was deleted and created again at the same or a higher version ([#6277](https://github.com/AlexanderNenninger/sverify/issues/6277)). It now does what a restarted job does: it computes the node again, and stops with `SinkKept` if the sink holds a row that the result lacks. The sink was never written wrongly.
