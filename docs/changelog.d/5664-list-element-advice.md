### A cast inside a list no longer asks for bounds on another column

Where a cast or an operation inside a list could overflow, such as `CAST(y AS DECIMAL(10)[])`,
the report named the table's first column and asked for bounds on it, which could not help. It
now names the `element` and says that no bound on a column covers it. The verdict is the same
([#5664](https://github.com/AlexanderNenninger/sverify/issues/5664)).
