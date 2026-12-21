### Input checks compare TIME, instant, interval and list columns

A table passed to a plan that reads a `TIME`, a UTC instant or a list column
was accepted whatever type the column had (a string for a `TIME`, for
example). The check now expects `time64` of the plan's unit, a timestamp of
that unit in UTC, an Arrow interval or duration for an interval, and a list
whose elements are read the same way
([#4355](https://github.com/AlexanderNenninger/sverify/issues/4355)).
