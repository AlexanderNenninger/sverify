### Each node of a restarted job resumes, also over a shared source

If a job stored two or more nodes over one `from_query` or `from_files` source, or over one source
of your own with `restore`, only the first node could resume when the job was started again and
there was new data. 0.11.0 computed the others again at every start, and their sinks lost the
stored rows that the source had forgotten. Each node now resumes from its own sink. 0.12.0 has
this fix too ([#5356](https://github.com/AlexanderNenninger/sverify/issues/5356)).
