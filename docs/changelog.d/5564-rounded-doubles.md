### A mean of doubles no longer stops a restarted job

A node with a mean, sum or statistic of doubles beside a `max` or `min`, or in a window, over a source such as `from_query`, could stop with `SinkKept` at a restart, though the source still had every row ([#5564](https://github.com/AlexanderNenninger/sverify/issues/5564)). An engine adds such doubles in an order of its own, so the stored value and the one computed again can differ in their last digits. sverify now takes the two for the same row. `refresh(audit=True)` does too. A row that the source dropped still stops the refresh.
