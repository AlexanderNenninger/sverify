### Ibis output columns of intervals that came back as integers are refused

An Ibis query that returned an interval, such as `ibis.interval(days=3)`, `n.as_interval("D")` or the difference of
two dates, or a list of these, was proved and gave an integer of microseconds, though Ibis types the column an interval
([#6739](https://github.com/AlexanderNenninger/sverify/issues/6739)). sverify now refuses such an output column, as it
does in SQL. The time between two timestamps, `b - a`, still comes back as an interval. Return a number instead:
the count itself, or `b.delta(a, unit="day")` for two dates.
