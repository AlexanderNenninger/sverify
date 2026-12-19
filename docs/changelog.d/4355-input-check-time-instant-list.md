### Input checks compare TIME, instant and list columns

A table passed to a plan that reads a `TIME`, a UTC instant or a list column
was accepted whatever type the column had (a string for a `TIME`, for
example). The check now expects `time64` of the plan's unit, a timestamp of
that unit in UTC, and a list whose elements are read the same way
([#4355](https://github.com/AlexanderNenninger/sverify/issues/4355)). Interval
columns are still passed on as they are.
