### Upgrading keeps the final time buckets of a 0.11 sink

A node that drops its final time buckets (`arrives_within`), on a `DeltaSink` or
your own sink with `keeps_retired = True` that sverify 0.11 or earlier wrote,
resumes with those buckets as that release computed them
([#4303](https://github.com/AlexanderNenninger/sverify/issues/4303)). A warning
at each refresh, `RetentionReport.unchecked_since` and
`retention.unchecked_since` in the sink's record say that the buckets aren't
checked against the fixes since.

It is refused where a fix is known to touch its plan (`abs`, a regular
expression search, `log` with a base, or a variance, standard deviation,
covariance or correlation), under a source's `where` or a quarantining
condition, and where the node dropped buckets under 0.11 and keeps every one now.
