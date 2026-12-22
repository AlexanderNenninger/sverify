### Upgrading keeps the rows of a 0.11 sink that can't be computed again

Two kinds of node resume on a sink that sverify 0.11 or earlier wrote, with the
rows as that release computed them
([#4303](https://github.com/AlexanderNenninger/sverify/issues/4303)):

- a node over a source with `arrives_within`, on a `DeltaSink` or your own sink
  with `keeps_retired = True`: the sink may have the only copy of final buckets.
- a node over `from_query` or a custom source with `restore`, where the source no
  longer gives the rows that some stored rows came from.

A warning at each refresh, `StageRefresh.unchecked_since` and `unchecked_since`
in the sink's record say that the rows aren't checked against the fixes since.
A batch that would replace a row its source can no longer reproduce, such as a
late row for a day the source has purged, is refused, and the sink keeps its rows.

The first refresh is refused where a fix is known to touch the node's plan
(`abs`, a regular expression search, `log` with a base, or a variance, standard
deviation, covariance or correlation), under a source's `where` or a
quarantining condition, where 0.11 may have stored a wrong bucket (a metric that
reads other groups, or a cast that floors past a bucket's edge), and where a
`from_query` source no longer has the last row it had read.
