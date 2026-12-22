### Upgrading keeps the final time buckets of a 0.11 sink

A node that drops its final time buckets (`arrives_within`), on a `DeltaSink` or
your own sink with `keeps_retired = True` that sverify 0.11 wrote, resumes with
those buckets as 0.11 computed them
([#4303](https://github.com/AlexanderNenninger/sverify/issues/4303)). A warning
at each refresh, `RetentionReport.unchecked_since` and
`retention.unchecked_since` in the sink's record say that the buckets aren't
checked against the fixes since.

The refresh raises a `ValueError` instead, and the sink keeps its rows, where:

- sverify 0.10.1 or earlier last wrote the sink;
- a fix is known to touch the plan: `abs`, a regular expression search, `log`
  with a base, or a variance, standard deviation, covariance or correlation;
- sverify reads the query into another plan since 0.11, such as a cast of an
  integer list to a narrower integer type, Ibis's `substr`, and in SQL a `DATE`
  plus or minus an `INTERVAL`, `date_trunc` of a `DATE` in a comparison, or
  `unnest` of a list whose elements have different types;
- a `where` on the source or a quarantining condition decides the rows;
- the source is a `from_query`, whose cursor 0.11 stored without its column;
- the engine or its version changed too, and the plan leaves a value open, such
  as a sum of doubles;
- the node dropped buckets under 0.11 and keeps every one now.
