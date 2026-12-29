### Verifying a query over a wide table is faster

For each column, the checker read the plan's whole text again, went over all of its calls and looked up every column of the table one by one. `describe()` on 100 columns took 38 % longer to verify than in 0.12.2 ([#6485](https://github.com/AlexanderNenninger/sverify/issues/6485)). It now does each of these once.
