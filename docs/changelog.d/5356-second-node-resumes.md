### Each node of a restarted job resumes, also over a shared source

If a job stored two or more nodes over one `from_query` or `from_files` source, or over one
source of your own with `restore`, only the first node could resume after a restart with new
data. The others were computed again. That lost their stored rows that the source had forgotten,
and a node with final time buckets stopped with a `ValueError`, although nothing was missing.
Each node now resumes from its own sink
([#5356](https://github.com/AlexanderNenninger/sverify/issues/5356)).
