### Each node of a restarted job resumes, also over a shared source

If a job stored two or more nodes over one `from_query` or `from_files` source, or over one source
of your own with `restore`, only the first node could resume when the job was started again and
there was new data. The others were computed again at every start, and their sinks lost the
stored rows that the source had forgotten. In 0.12.0, a second node with final time buckets
stopped at each start. Each node now resumes from its own sink if the job refreshes its nodes
together, and then needs no source object of its own any more
([#5356](https://github.com/AlexanderNenninger/sverify/issues/5356)). Nodes that are refreshed
separately still do: one can stop after a restart, or be computed again
([#5384](https://github.com/AlexanderNenninger/sverify/issues/5384)).

If the nodes were refreshed separately, two sinks could record one version number for different
reads. After a restart, a node could then resume from the other's read, and its sink lacked rows
under `resumed`. A node now resumes only where its recorded cursor, or the digest of a source
without cursors, is that of the source's version; else it is computed again
([#5368](https://github.com/AlexanderNenninger/sverify/issues/5368)). A sink that already lacks
rows isn't repaired: compare it with its source, or write the node to a new sink.
