### A job whose lock failed keeps its state on disk

On Polars and Spark a job keeps its state in a directory that it holds locked, and the next job removes the directories
that nobody holds. If the lock failed, as it can on a network drive that ran out of locks, another job starting on the
same host removed the running job's directory, and each later refresh stopped with an error until the job was restarted.
No wrong row was written. Such a directory now has a
name that no job removes. It is removed when its own job ends, and stays there if that job crashes
([#5826](https://github.com/AlexanderNenninger/sverify/issues/5826)).
