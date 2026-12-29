### A job with `arrives_within` goes on after its source was vacuumed, also without a change feed

After a vacuum removed files that were added since the job's last refresh, or over a table without a change feed, a job with `arrives_within` stopped if the table had a row before the watermark. It now goes on if the Delta log shows that rows were only added, and none before the watermark. Otherwise it still stops, for example after a delete, and the error says why and how to go on ([#5812](https://github.com/AlexanderNenninger/sverify/issues/5812)).
