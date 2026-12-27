### A job with `arrives_within` goes on after its source was vacuumed

Where a vacuum removed the files that a running job had read last, the job took every row still in the table for a new one. It refused the older ones as late, at each refresh until it was restarted ([#5812](https://github.com/AlexanderNenninger/sverify/issues/5812)). No wrong rows were stored.

sverify now checks only the rows that the table's change feed names, as without a vacuum: a late row is still refused. A table without a change feed can't say which rows are new. The job still stops there if the table has a row before the watermark, and the error now says why and to build the job again. To avoid it, turn on the table's change feed, or keep its old files longer than the longest time between two refreshes.
