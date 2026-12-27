### A job with `arrives_within` goes on after its source was vacuumed

Where a vacuum removed the files that a running job had read last, the job took every row still in the table for a new one. It refused the older ones as late, at each refresh ([#5812](https://github.com/AlexanderNenninger/sverify/issues/5812)). No wrong rows were stored.

sverify now checks only the rows that the table's change feed names, as without a vacuum: a late row is still refused. The feed can't name them where the vacuum also removed files that were added since the job's last refresh, and a table without a feed never does. The job still stops there if the table has a row before the watermark, and the error now says why and how to go on. To avoid it, keep the table's old files longer than the longest time between two refreshes.
