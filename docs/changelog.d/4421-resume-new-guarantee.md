### A restarted job checks a new guarantee on its stored rows

A node writing to a sink that keeps final buckets, restarted with a guarantee
the sink's record lacks, resumed over stored rows that may break it, and the
next write failed inside the table format. The restart now checks each such
guarantee against the stored rows and raises `PostconditionError` naming the
row ([#4421](https://github.com/AlexanderNenninger/sverify/issues/4421)).
