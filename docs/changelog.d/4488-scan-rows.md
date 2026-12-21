### Polars and Spark scans keep the rows an equality delete does not reach

When consecutive files an equality delete does not apply to shared one read,
the engine had no file name for that run, and a row matching the delete's key
was dropped from every file of the run. Polars scans also lost rows when every
requested column was missing from a file or came from a partition value: the
file's rows collapsed to one. Both keep their rows now
([#4488](https://github.com/AlexanderNenninger/sverify/issues/4488),
[#4489](https://github.com/AlexanderNenninger/sverify/issues/4489)).
