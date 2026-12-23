### Spark SQL: select lists that Spark rejects are refused

The Spark SQL lift refuses `* EXCLUDE (…)`, `* REPLACE (…)`, `* RENAME (…)`, `* ILIKE '…'`, `* EXCEPT` without parentheses, and a comma with nothing after it, as before `FROM`. It read them, as SQLGlot does, though Spark rejects the text ([#5397](https://github.com/AlexanderNenninger/sverify/issues/5397)). To leave columns out, write `* EXCEPT (…)`.
