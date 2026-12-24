### No stored row disappears without a word when a node's sources change

- If a stored node moves to a new sink, the nodes that read it are computed again from its new
  table. Their sinks lost the rows that only the old table had, without a message. Such a node
  now raises a `ValueError` and writes nothing if a stored row is missing from its result and a
  stored node before it may have lost rows: one that drops final time buckets, or that reads a
  source that forgets rows. This holds for every sink that sverify can read back, Iceberg tables
  included. Write the node to a new sink as well
  ([#5249](https://github.com/AlexanderNenninger/sverify/issues/5249)).
- Wherever a node is computed again because its sources changed, the refresh report counts the
  stored rows that the result lacks, and a warning says so if there are any.
- After a node stops dropping final time buckets, a late row or an expiry could add a row to a
  final bucket, computed from what was left of it. Such a change is refused, as deletes and
  replacements were. For a node that filters its groups, such as `n < 4`, the sink's record now
  names the last final bucket also if the filter left it out. A restart that can't resume then
  stops too ([#5172](https://github.com/AlexanderNenninger/sverify/issues/5172)).
- A sink that got another name or `app_id` in the same step as an outside change of its table was
  replaced, and lost final time buckets that only it had. The refresh now stops, as it does under
  the old name ([#4595](https://github.com/AlexanderNenninger/sverify/issues/4595)).
- On an upgrade from 0.11, a node whose `arrives_within` was removed and whose query was rewritten
  in SQL or with a join is compared too, and stops if a stored row is missing. So is any query
  that you change in the step of the upgrade, and a query in SQL that groups by a time bucket
  ([#5250](https://github.com/AlexanderNenninger/sverify/issues/5250)). So does one that now reads
  a table in memory instead ([#5252](https://github.com/AlexanderNenninger/sverify/issues/5252)).
