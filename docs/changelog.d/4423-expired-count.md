### The arrival check counts every copy of a row

A batch that deletes two identical rows carries them as one entry of
weight -2. The refresh report counted it as one expired row, and late rows
and NULL times were undercounted the same way. Each count now adds up the
copies
([#4423](https://github.com/AlexanderNenninger/sverify/issues/4423)).
