### Two messages match what the checks do

- A `CORR` column's report says that no precondition can state the variance bound yet ([#918](https://github.com/AlexanderNenninger/sverify/issues/918), after 1.0), where it said the run checks one.
- DuckDB's `quantile_interp` row states the count limit of 10¹⁴ and the refusal above 21 decimals, as the writer has done since [#900](https://github.com/AlexanderNenninger/sverify/issues/900), where it named a limit of 2⁵² ([#3826](https://github.com/AlexanderNenninger/sverify/issues/3826)).
