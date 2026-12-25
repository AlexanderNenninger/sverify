### Known limit: nodes that share a source which drops old rows

If a job stores several nodes over one `from_query` source that stops
returning old rows, a restart that finds new rows computes every node after the
first again, from what the source returns now. The rows it no longer returns
are lost from those tables, and only the refresh report says so (`rebuilt from
what … returns now`). `sv.group` doesn't prevent it. Give each node a source
object of its own: `from_query(…)` once per node
([#5412](https://github.com/AlexanderNenninger/sverify/issues/5412),
[#5605](https://github.com/AlexanderNenninger/sverify/issues/5605)). Over
`from_files`, a restart after a file was removed does the same to every node,
also with a source of its own: keep the files that were read. 0.11.0, 0.12.0
and 0.12.1 have the same limit, and 0.11.0's report doesn't say that rows are gone.
