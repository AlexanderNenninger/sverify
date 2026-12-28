### Each node of a restarted job goes on from its own record

If a job stored two or more nodes over one `from_query` or `from_files` source, or over one source of your own with `restore`, a restart could compute every node after the first again as a whole. Their sinks then lost the stored rows that the source had forgotten, or the refresh stopped, at each start in 0.12.0 for a second node with final time buckets ([#5356](https://github.com/AlexanderNenninger/sverify/issues/5356)). Each node now resumes from its own sink, whether the job refreshes its nodes together or one by one ([#5358](https://github.com/AlexanderNenninger/sverify/issues/5358), [#5384](https://github.com/AlexanderNenninger/sverify/issues/5384)). A node whose record is of a later read than the first node's catches up from its own record, and the report says so. It stops with `SinkKept` where a row that the job had read has left the source before the node's turn, or where a new row changes a group that lost rows. `sv.group` also reads a source that several nodes share only once for each refresh, so all of them see the same read.

If the nodes were refreshed separately, two sinks could record one version number for different
reads. After a restart, a node could then resume from the other's read, and its sink lacked rows
under `resumed`. A node now resumes only where its record names the read that the source gives, and goes on from its own record otherwise
([#5368](https://github.com/AlexanderNenninger/sverify/issues/5368)). A sink that already lacks
rows isn't repaired: compare it with its source, or write the node to a new sink.
