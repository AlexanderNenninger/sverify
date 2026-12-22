### Upgrading keeps the final time buckets of a 0.11 sink

A node that drops its final time buckets into a Delta sink, or into your own
sink with `keeps_retired = True`, may hold their only copy there, and the
record of sverify 0.11 or earlier doesn't say so
([#4303](https://github.com/AlexanderNenninger/sverify/issues/4303)).

- Such a node resumes on that sink with the final buckets as 0.11 computed
  them. It is not computed again, as every other stored node is once. A
  warning at each refresh, `RetentionReport.unchecked_since` and
  `retention.unchecked_since` in the sink's record say that the buckets aren't
  checked against the fixes since.
- It is refused where a fix is known to touch its plan: `abs`, a regular
  expression search, `log` with a base, a cast of a list, or a variance,
  standard deviation, covariance or correlation. It is refused too under a
  source's `where` or a quarantining condition.
- A node that keeps every bucket now but dropped them under 0.11, for example
  one with `max_rows` in its `ensures`, is refused. Its sink would have been
  replaced with the buckets the source still has.
- The reason "the plan changed" says where the query may be the same and
  sverify reads it in another way since the release that wrote the sink.
